"""Structured, locked execution memory (src/executor/middleware/memory.py)."""

import threading
from pathlib import Path

import pytest
from langchain_core.messages import SystemMessage
from pydantic import ValidationError

from executor.middleware.memory import (
    MAX_VARIABLES,
    ExecutorMemoryMiddleware,
    MemoryDocument,
    MemoryError,
    MemoryFormatError,
    MemoryMetadata,
    MemoryStore,
    MemoryDocumentUpdate,
    MemoryVariableUpdate,
    MemoryVariable,
)


def make_document(**overrides: object) -> MemoryDocument:
    defaults: dict[str, object] = {
        "metadata": MemoryMetadata(execution_id="exec_1", graph_id="graph_1"),
        "predefined_variables": {
            "employer_name": {
                "definition": "Employer name on the paystub.",
                "scope": "The current run",
                "scope_kind": "Execution",
                "type": "str",
                "value": None,
            },
            "current_ei": {
                "definition": "Current-period EI deduction in CAD.",
                "scope": "The document under review",
                "scope_kind": "Document",
                "type": "dict",
                "value": {"document_1": 20.04},
            },
        },
    }
    defaults.update(overrides)
    return MemoryDocument.model_validate(defaults)


# -- MemoryDocument fixed schema ---------------------------------------------


def test_document_rejects_unknown_top_level_fields() -> None:
    with pytest.raises(ValidationError):
        MemoryDocument.model_validate(
            {
                "metadata": {"execution_id": "e", "graph_id": "g"},
                "unexpected": "value",
            }
        )


def test_document_rejects_working_variable_colliding_with_predefined() -> None:
    with pytest.raises(ValidationError):
        make_document(
            working_variables={
                "employer_name": {
                    "definition": "duplicate",
                    "scope": "The current run",
                    "scope_kind": "Execution",
                    "type": "str",
                    "value": "x",
                }
            }
        )


def test_document_enforces_variable_budget() -> None:
    too_many = {
        f"var_{i}": {
            "definition": "d",
            "scope": "The current run",
            "scope_kind": "Execution",
            "type": "str",
            "value": None,
        }
        for i in range(MAX_VARIABLES + 1)
    }
    with pytest.raises(ValidationError):
        make_document(predefined_variables=too_many)


def test_set_predefined_value_updates_only_the_named_variable() -> None:
    document = make_document()
    updated = document.set_predefined_value("employer_name", "Wal-Mart Canada Corp")

    assert updated.predefined_variables["employer_name"].value == "Wal-Mart Canada Corp"
    assert updated.predefined_variables["employer_name"].definition == (
        document.predefined_variables["employer_name"].definition
    )
    # Original document is untouched.
    assert document.predefined_variables["employer_name"].value is None


def test_set_predefined_value_rejects_unknown_variable() -> None:
    document = make_document()
    with pytest.raises(MemoryError):
        document.set_predefined_value("does_not_exist", "value")


def test_set_working_variable_merges_a_dict_value_field_by_field() -> None:
    document = make_document().set_working_variable(
        "cap_reference",
        definition="d",
        scope_kind="Execution",
        type="dict",
        value={"Base_Cap": 68.5, "Year": 2026},
    ).set_working_variable(
        "cap_reference",
        definition="d",
        scope_kind="Execution",
        type="dict",
        value={"Year": 2027},
    )

    assert document.working_variables["cap_reference"].value == {
        "Base_Cap": 68.5,
        "Year": 2027,
    }


def test_set_working_variable_keeps_its_value_for_none() -> None:
    document = make_document().set_working_variable(
        "probe", definition="d", scope_kind="Execution", type="str", value="kept"
    ).set_working_variable(
        "probe", definition="d", scope_kind="Execution", type="str", value=None
    )

    assert document.working_variables["probe"].value == "kept"


def test_set_working_variable_rejects_a_non_dict_value_for_a_dict_variable() -> None:
    document = make_document().set_working_variable(
        "cap_reference",
        definition="d",
        scope_kind="Execution",
        type="dict",
        value={"Year": 2026},
    )

    with pytest.raises(ValidationError, match="expected dict"):
        document.set_working_variable(
            "cap_reference",
            definition="d",
            scope_kind="Execution",
            type="dict",
            value=[1, 2],
        )


def test_set_working_variable_creates_and_updates() -> None:
    document = make_document()
    created = document.set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The document under review",
        scope_kind="Document",
        type="dict",
        value={"document_1": 74.45},
    )
    assert created.working_variables["ei_cap_variance"].value == {"document_1": 74.45}

    updated = created.set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The document under review",
        scope_kind="Document",
        type="dict",
        value={"document_1": 80.0},
    )
    assert updated.working_variables["ei_cap_variance"].value == {"document_1": 80.0}


def test_set_working_variable_overrides_a_drifted_definition_or_scope() -> None:
    """Working variables belong to the agents, so restating one replaces it.

    Rejecting the drift raised through `apply_to`, which the runtime records as
    `invalid_output` — discarding an already-validated node result over a
    reworded definition.
    """

    document = make_document().set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The document under review",
        scope_kind="Document",
        type="int",
        value=1,
    )

    overridden = document.set_working_variable(
        "ei_cap_variance",
        definition="A different meaning entirely.",
        scope="The execution",
        scope_kind="Execution",
        type="int",
        value=2,
    )

    variable = overridden.working_variables["ei_cap_variance"]
    assert variable.definition == "A different meaning entirely."
    assert variable.scope == "The execution"
    assert variable.scope_kind == "Execution"
    assert variable.value == 2


def test_set_working_variable_tracks_scope_kind() -> None:
    document = make_document().set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The document under review",
        scope_kind="Document",
        type="int",
        value=1,
    )
    assert document.working_variables["ei_cap_variance"].scope_kind == "Document"

    rescoped = document.set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The document under review",
        scope_kind="Execution",
        type="int",
        value=2,
    )
    assert rescoped.working_variables["ei_cap_variance"].scope_kind == "Execution"


def test_set_working_variable_rejects_restating_an_existing_type() -> None:
    document = make_document().set_working_variable(
        "probe", definition="d", scope_kind="Execution", type="int", value=1
    )

    with pytest.raises(MemoryError, match="existing working variable of type int"):
        document.set_working_variable(
            "probe", definition="d", scope_kind="Execution", type="str", value="1"
        )

    assert document.working_variables["probe"].value == 1


def test_memory_update_reports_a_restated_type_with_the_other_rejections(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(
        make_document().set_working_variable(
            "probe", definition="d", scope_kind="Execution", type="int", value=1
        )
    )

    with pytest.raises(MemoryError) as raised:
        store.update(
            MemoryDocumentUpdate.model_validate(
                {
                    "predefined_variable_updates": {"employer_name": {"value": 7}},
                    "working_variables_overrides": {
                        "probe": {
                            "definition": "d",
                            "scope_kind": "Execution",
                            "type": "str",
                            "value": "1",
                        }
                    },
                }
            ).apply_to
        )

    message = str(raised.value)
    assert "'employer_name': expected str, got int" in message
    assert "'probe' is an existing working variable of type int" in message
    assert "'probe': 'probe'" not in message
    assert store.read().working_variables["probe"].value == 1


def test_scope_kind_rejects_unknown_value() -> None:
    with pytest.raises(ValidationError):
        make_document().set_working_variable(
            "ei_cap_variance",
            definition="d",
            scope="The document under review",
            scope_kind="bogus",  # type: ignore[arg-type]
            type="int",
            value=1,
        )


def test_set_working_variable_rejects_collision_with_predefined() -> None:
    document = make_document()
    with pytest.raises(MemoryError):
        document.set_working_variable(
            "employer_name",
            definition="x",
            scope="The current run",
            scope_kind="Execution",
            type="str",
            value="y",
        )


# -- Serialization ------------------------------------------------------------


def test_json_round_trip() -> None:
    document = make_document().set_predefined_value("employer_name", "Acme Inc.")
    text = document.serialize("json")
    assert MemoryDocument.parse(text, "json") == document


def test_markdown_rendering_is_deterministic_and_shows_every_value() -> None:
    document = make_document().set_predefined_value("employer_name", "Acme Inc.")
    document = document.set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The document under review",
        scope_kind="Document",
        type="dict",
        value={"document_1": 74.45},
    )
    document = document.append_notes("Waiting on a second paystub.")

    rendered = document.to_markdown()

    assert rendered == document.to_markdown()
    assert "Acme Inc." in rendered
    assert "ei_cap_variance" in rendered
    assert "74.45" in rendered
    assert "Waiting on a second paystub." in rendered


def test_markdown_view_shows_working_memory_without_predefined_variables() -> None:
    document = make_document(predefined_variables={}).set_working_variable(
        "customer_contact_note",
        definition="Free-form note recorded during execution.",
        scope_kind="Execution",
        type="str",
        value="Customer contacted.",
    )

    rendered = document.to_markdown()

    assert "## Predefined variables" in rendered
    assert "customer_contact_note" in rendered
    assert "Customer contacted." in rendered


def test_json_round_trip_keeps_every_empty_valued_variable() -> None:
    """Unset variables survive a store round trip, not just the first one.

    A graph template starts out full of unset variables, and recovering them
    from the Markdown view used to lose every one after the first, because a
    rendered empty `Value:` is followed directly by the next header. JSON has
    no such boundary ambiguity; this pins the property that matters.
    """

    document = MemoryDocument.model_validate({
        "metadata": MemoryMetadata(execution_id="exec_1", graph_id="graph_1"),
        "predefined_variables": {
            name: {
                "definition": f"Captured {name}.",
                "scope": "The document under review",
                "scope_kind": "Document",
                "type": "str",
                "value": None,
            }
            for name in (
                "payment_date",
                "current_ei",
                "year_to_date_ei",
                "current_cpp_qpp",
            )
        },
        "working_variables": {
            "first_note": {
                "definition": "First note.",
                "scope_kind": "Execution",
                "type": "str",
                "value": "recorded",
            },
            "second_note": {
                "definition": "Second note.",
                "scope_kind": "Execution",
                "type": "str",
                "value": None,
            },
        },
    })

    reparsed = MemoryDocument.from_json(document.to_json())

    assert reparsed == document
    assert list(reparsed.predefined_variables) == [
        "payment_date",
        "current_ei",
        "year_to_date_ei",
        "current_cpp_qpp",
    ]
    assert list(reparsed.working_variables) == ["first_note", "second_note"]
    # Every variable is still visible in the rendered view.
    rendered = reparsed.to_markdown()
    for name in (*reparsed.predefined_variables, *reparsed.working_variables):
        assert f"### `{name}`" in rendered
    # A Markdown round trip must not silently drop any empty-valued variable
    # after the first one either; this is the exact case that regressed.
    assert MemoryDocument.parse(rendered, "md") == reparsed


def test_json_parses_repository_example() -> None:
    text = Path("schema/memory.example.json").read_text(encoding="utf-8")
    document = MemoryDocument.from_json(text)

    assert document.metadata.execution_id == "execution_paystub_20260728_001"
    assert document.predefined_variables["current_period_ei"].value == {
        "document_17": 42.15,
        "document_18": 38.2,
    }


def test_markdown_round_trip() -> None:
    document = make_document().set_predefined_value("employer_name", "Acme Inc.")
    document = document.set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The document under review",
        scope_kind="Document",
        type="dict",
        value={"document_1": 74.45},
        note="Flagged for review.",
    )
    document = document.append_notes("Waiting on a second paystub.")

    assert MemoryDocument.parse(document.to_markdown(), "md") == document


def test_markdown_round_trip_keeps_dict_keys_with_empty_string_values() -> None:
    """An empty-string entry in a `Values:` dict must not swallow the next bullet.

    Regression test: `_VALUES_BULLET_RE` used `\\s*` after the colon, which
    matched the newline following an empty value and then captured the
    entire next bullet line as part of the current value, merging two
    entries into one and dropping the following key.
    """

    document = MemoryDocument.model_validate({
        "metadata": MemoryMetadata(execution_id="exec_1", graph_id="graph_1"),
        "predefined_variables": {
            "document_fields": {
                "definition": "Fields extracted from the document.",
                "scope": "The document under review",
                "scope_kind": "Document",
                "type": "dict",
                "value": {
                    "Employee_Address": None,
                    "Employer_Name": "Acme Inc.",
                    "Province": None,
                    "Start_Date": 20260510,
                },
            },
        },
        "working_variables": {},
    })

    rendered = document.serialize("md")
    reparsed = MemoryDocument.parse(rendered, "md")

    assert reparsed == document
    assert reparsed.predefined_variables["document_fields"].value == {
        "Employee_Address": None,
        "Employer_Name": "Acme Inc.",
        "Province": None,
        "Start_Date": 20260510,
    }
    assert reparsed.serialize("md") == rendered


def test_markdown_round_trip_keeps_a_declared_string_that_looks_like_a_number() -> None:
    document = make_document().set_predefined_value("employer_name", "0.00")

    reparsed = MemoryDocument.parse(document.to_markdown(), "md")

    assert reparsed.predefined_variables["employer_name"].value == "0.00"
    assert reparsed == document


def test_markdown_round_trip_keeps_a_list_variable() -> None:
    document = make_document().set_working_variable(
        "methods", definition="d", scope_kind="Execution", type="list", value=["email", "mail"]
    )

    assert MemoryDocument.parse(document.to_markdown(), "md") == document


def test_markdown_round_trip_keeps_declared_numeric_and_boolean_types() -> None:
    document = make_document()
    for name, memory_type, value in (
        ("count", "int", 3),
        ("amount", "float", 12.5),
        ("flag", "bool", True),
    ):
        document = document.set_working_variable(
            name, definition="d", scope_kind="Execution", type=memory_type, value=value
        )

    assert MemoryDocument.parse(document.to_markdown(), "md") == document


def test_markdown_parses_repository_example() -> None:
    text = Path("schema/memory.example.md").read_text(encoding="utf-8")
    document = MemoryDocument.from_markdown(text)

    assert document.metadata.execution_id == "execution_paystub_20260728_001"
    assert document.predefined_variables["current_period_ei"].value == {
        "document_17": 42.15,
        "document_18": 38.2,
    }


def test_unsupported_format_is_rejected() -> None:
    document = make_document()
    with pytest.raises(MemoryFormatError):
        document.serialize("yaml")  # type: ignore[arg-type]


# -- MemoryStore: locked file access ------------------------------------------


def test_store_initialize_read_write_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "memory.json"
    store = MemoryStore(path)
    document = make_document()

    store.initialize(document)
    assert store.read() == document

    updated = document.set_predefined_value("employer_name", "Acme Inc.")
    store.write(updated)
    assert store.read() == updated


def test_store_update_applies_and_persists_mutation(tmp_path: Path) -> None:
    path = tmp_path / "memory.json"
    store = MemoryStore(path)
    store.initialize(make_document())

    result = store.update(
        lambda document: document.set_predefined_value("employer_name", "Acme Inc.")
    )

    assert result.predefined_variables["employer_name"].value == "Acme Inc."
    assert store.read().predefined_variables["employer_name"].value == "Acme Inc."


def test_store_keeps_the_markdown_view_in_step_with_the_json(tmp_path: Path) -> None:
    """Every write re-renders the whole view, so the two files cannot drift."""

    path = tmp_path / "memory.json"
    view = tmp_path / "memory.md"
    store = MemoryStore(path, view_path=view)

    store.initialize(make_document())
    assert view.read_text(encoding="utf-8") == store.read().to_markdown()

    store.update(
        lambda document: document.set_predefined_value("employer_name", "Acme Inc.")
    )
    rendered = view.read_text(encoding="utf-8")
    assert rendered == store.read().to_markdown()
    assert "Acme Inc." in rendered


def test_store_without_a_view_writes_only_the_json(tmp_path: Path) -> None:
    path = tmp_path / "memory.json"
    MemoryStore(path).initialize(make_document())

    assert path.is_file()
    assert not (tmp_path / "memory.md").exists()


def test_store_with_markdown_as_the_source_of_truth(tmp_path: Path) -> None:
    """A workspace configured for md mode stores and reads back Markdown.

    The view is always Markdown too, independent of the primary format, so
    both files hold the same rendering here.
    """

    path = tmp_path / "memory.md"
    view = tmp_path / "memory.view.md"
    store = MemoryStore(path, format="md", view_path=view)
    document = make_document()

    store.initialize(document)
    assert store.read() == document
    assert view.read_text(encoding="utf-8") == document.to_markdown()

    updated = document.set_predefined_value("employer_name", "Acme Inc.")
    store.update(lambda current: current.set_predefined_value("employer_name", "Acme Inc."))
    assert store.read() == updated
    assert view.read_text(encoding="utf-8") == updated.to_markdown()


def test_store_update_serializes_concurrent_writers(tmp_path: Path) -> None:
    path = tmp_path / "memory.json"
    store = MemoryStore(path)
    store.initialize(
        make_document().set_working_variable(
            "counter",
            definition="Test counter.",
            scope="The current run",
            scope_kind="Execution",
            type="int",
            value=0,
        )
    )

    def increment() -> None:
        store.update(
            lambda document: document.set_working_variable(
                "counter",
                definition="Test counter.",
                scope="The current run",
                scope_kind="Execution",
                type="int",
                value=document.working_variables["counter"].value + 1,
            )
        )

    threads = [threading.Thread(target=increment) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert store.read().working_variables["counter"].value == 20


# -- Structured memory updates -------------------------------------------------


def test_memory_update_applies_predefined_value(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(make_document())

    store.update(
        MemoryDocumentUpdate(
            predefined_variable_updates={
                "employer_name": MemoryVariableUpdate(value="Acme Inc.")
            }
        ).apply_to
    )

    assert store.read().predefined_variables["employer_name"].value == "Acme Inc."


def test_memory_update_creates_working_variable(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(make_document())

    store.update(
        MemoryDocumentUpdate.model_validate(
            {
                "working_variables_overrides": {
                    "ei_cap_variance": {
                        "definition": "Difference between YTD EI and the cap.",
                        "scope": "The document under review",
                        "scope_kind": "Document",
                        "type": "dict",
                        "value": {"document_1": 74.45},
                    }
                }
            }
        ).apply_to
    )

    variable = store.read().working_variables["ei_cap_variance"]
    assert variable.value == {"document_1": 74.45}
    assert variable.scope_kind == "Document"


def test_memory_update_rejects_unknown_variable(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(make_document())

    # MemoryError subclasses ValueError, so the runtime records the attempt as
    # invalid_output and retries it.
    with pytest.raises(MemoryError):
        store.update(
            MemoryDocumentUpdate(
                predefined_variable_updates={
                    "does_not_exist": MemoryVariableUpdate(value="value")
                }
            ).apply_to
        )

    assert "does_not_exist" not in store.read().predefined_variables


@pytest.mark.parametrize(
    ("memory_type", "value"),
    [
        ("int", True),
        ("int", 1.5),
        ("float", True),
        ("float", "1.5"),
        ("bool", 1),
        ("str", 1),
        ("dict", []),
        ("list", {}),
    ],
)
def test_variable_rejects_a_value_of_the_wrong_type(
    memory_type: str, value: object
) -> None:
    with pytest.raises(ValidationError, match=f"expected {memory_type}"):
        make_document(
            working_variables={
                "probe": {
                    "definition": "d",
                    "scope_kind": "Execution",
                    "type": memory_type,
                    "value": value,
                }
            }
        )


@pytest.mark.parametrize("memory_type", ["dict", "list", "str", "int", "float", "bool"])
def test_an_unset_value_fits_every_type(memory_type: str) -> None:
    document = make_document(
        working_variables={
            "probe": {
                "definition": "d",
                "scope_kind": "Execution",
                "type": memory_type,
                "value": None,
            }
        }
    )

    assert document.working_variables["probe"].value is None


def test_memory_value_schema_lists_supported_value_types() -> None:
    schema = MemoryVariable.model_json_schema()
    value_schema = schema["properties"]["value"]
    value_types = {
        item.get("type")
        for item in value_schema["anyOf"]
        if item.get("type") not in (None, "null")
    }

    assert value_types == {"object", "array", "string", "integer", "number", "boolean"}
    assert {"type": "null"} in value_schema["anyOf"]


def test_a_float_variable_accepts_a_whole_number() -> None:
    document = make_document().set_working_variable(
        "probe", definition="d", scope_kind="Execution", type="float", value=2
    )

    assert document.working_variables["probe"].value == 2


def test_set_predefined_value_rejects_a_value_of_the_wrong_type() -> None:
    with pytest.raises(MemoryError, match="'employer_name': expected str, got int"):
        make_document().set_predefined_value("employer_name", 7)


def test_set_predefined_value_changes_only_the_given_dict_fields() -> None:
    document = make_document().set_predefined_value("current_ei", {"document_2": 5.0})

    assert document.predefined_variables["current_ei"].value == {
        "document_1": 20.04,
        "document_2": 5.0,
    }
    # A given field is overwritten, not merged any deeper.
    document = document.set_predefined_value("current_ei", {"document_1": 1.0})
    assert document.predefined_variables["current_ei"].value == {
        "document_1": 1.0,
        "document_2": 5.0,
    }


def test_set_predefined_value_fills_an_unset_dict() -> None:
    document = make_document(
        predefined_variables={
            "fields": {
                "definition": "d",
                "scope_kind": "Document",
                "type": "dict",
                "value": None,
            }
        }
    ).set_predefined_value("fields", {"a": 1})

    assert document.predefined_variables["fields"].value == {"a": 1}


def test_set_predefined_value_leaves_a_dict_unchanged_for_none() -> None:
    document = make_document().set_predefined_value("current_ei", None)

    assert document.predefined_variables["current_ei"].value == {"document_1": 20.04}


def test_set_predefined_value_leaves_a_scalar_unchanged_for_none() -> None:
    document = make_document().set_predefined_value("employer_name", "Acme Inc.")

    unchanged = document.set_predefined_value("employer_name", None)

    assert unchanged.predefined_variables["employer_name"].value == "Acme Inc."


def test_memory_update_reports_every_rejected_change_at_once(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(make_document())
    before = store.read().serialize("json")

    with pytest.raises(MemoryError) as raised:
        store.update(
            MemoryDocumentUpdate(
                predefined_variable_updates={
                    "employer_name": MemoryVariableUpdate(value=7),
                    "current_ei": MemoryVariableUpdate(value="20.04"),
                    "does_not_exist": MemoryVariableUpdate(value="x"),
                    "employer_name_ok": MemoryVariableUpdate(value="y"),
                }
            ).apply_to
        )

    message = str(raised.value)
    assert "'employer_name': expected str, got int" in message
    assert "'current_ei': expected dict, got str" in message
    assert "'does_not_exist'" in message
    assert "'employer_name_ok'" in message
    assert store.read().serialize("json") == before


def test_memory_update_applies_nothing_when_any_change_is_rejected(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(make_document())

    with pytest.raises(MemoryError):
        store.update(
            MemoryDocumentUpdate(
                predefined_variable_updates={
                    "employer_name": MemoryVariableUpdate(value="Acme Inc."),
                    "current_ei": MemoryVariableUpdate(value=1),
                }
            ).apply_to
        )

    assert store.read().predefined_variables["employer_name"].value is None


def test_absent_or_empty_memory_update_leaves_the_document_untouched(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(make_document())
    before = store.read().serialize("json")

    # None or empty updates must never reach `store.update`.
    for update in (
        None,
        MemoryDocumentUpdate(),
        MemoryDocumentUpdate(append_notes="   \n  "),
    ):
        if update is not None and not update.is_empty():
            store.update(update.apply_to)

    assert store.read().serialize("json") == before


def test_memory_update_appends_notes_without_discarding_earlier_prose(
    tmp_path: Path,
) -> None:
    """Notes accumulate across writers instead of one replacing another.

    A hook records run context and a later node adds its own; neither may drop
    what the other wrote, which a replacement field could not guarantee.
    """

    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(make_document())

    store.update(
        MemoryDocumentUpdate(append_notes="Recorded by the hook.").apply_to
    )
    store.update(MemoryDocumentUpdate(append_notes="Added by a node.").apply_to)

    notes = store.read().notes
    assert notes == "Recorded by the hook.\n\nAdded by a node."


def test_append_notes_rejects_prose_beyond_the_budget() -> None:
    document = make_document()

    with pytest.raises(ValidationError):
        document.append_notes("x" * (20_000 + 1))


# -- Variable notes ------------------------------------------------------------


def test_set_variable_note_annotates_predefined_and_working_variables() -> None:
    """A note is an execution-time observation, so it is not graph-owned.

    That is why it may be set on a predefined variable, whose definition and
    scope an agent must never touch.
    """

    document = make_document().set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The paystub under review",
        scope_kind="Document",
        type="float",
        value=74.45,
    )

    document = document.set_variable_note(
        "current_ei", 'Labelled "Employment Insurance - EI" on this paystub.'
    )
    document = document.set_variable_note("ei_cap_variance", "Cap taken from CPP.csv.")

    assert document.predefined_variables["current_ei"].note == (
        'Labelled "Employment Insurance - EI" on this paystub.'
    )
    assert document.working_variables["ei_cap_variance"].note == (
        "Cap taken from CPP.csv."
    )
    # Annotating leaves the graph-owned parts and the value alone.
    assert document.predefined_variables["current_ei"].definition == (
        "Current-period EI deduction in CAD."
    )
    assert document.predefined_variables["current_ei"].value == {"document_1": 20.04}


def test_set_variable_note_replaces_rather_than_appends() -> None:
    """A note matches a value: the latest observation is the current one."""

    document = make_document().set_variable_note("current_ei", "First reading.")
    document = document.set_variable_note("current_ei", "Corrected reading.")

    assert document.predefined_variables["current_ei"].note == "Corrected reading."


def test_set_variable_note_none_keeps_and_empty_string_clears() -> None:
    document = make_document().set_variable_note("current_ei", "Transient remark.")

    kept = document.set_variable_note("current_ei", None)
    cleared = document.set_variable_note("current_ei", "")

    assert kept.predefined_variables["current_ei"].note == "Transient remark."
    assert cleared.predefined_variables["current_ei"].note is None


def test_memory_update_with_only_a_note_keeps_the_scalar_value() -> None:
    document = (
        make_document()
        .set_predefined_value("employer_name", "Acme Inc.")
        .set_variable_note("employer_name", "Transient remark.")
    )

    kept = MemoryDocumentUpdate(
        predefined_variable_updates={"employer_name": MemoryVariableUpdate(note=None)}
    ).apply_to(document)
    renoted = MemoryDocumentUpdate(
        predefined_variable_updates={
            "employer_name": MemoryVariableUpdate(note="New remark.")
        }
    ).apply_to(document)
    cleared = MemoryDocumentUpdate(
        predefined_variable_updates={"employer_name": MemoryVariableUpdate(note="")}
    ).apply_to(document)

    assert kept.predefined_variables["employer_name"].note == "Transient remark."
    assert renoted.predefined_variables["employer_name"].value == "Acme Inc."
    assert renoted.predefined_variables["employer_name"].note == "New remark."
    assert cleared.predefined_variables["employer_name"].value == "Acme Inc."
    assert cleared.predefined_variables["employer_name"].note is None


def test_working_override_with_an_empty_note_clears_it_and_keeps_the_value() -> None:
    document = make_document().set_working_variable(
        "probe", definition="d", scope_kind="Execution", type="str", value="x", note="Remark."
    )

    cleared = MemoryDocumentUpdate(
        working_variables_overrides={
            "probe": MemoryVariable(definition="d", scope_kind="Execution", type="str", note="")
        }
    ).apply_to(document)

    assert cleared.working_variables["probe"].value == "x"
    assert cleared.working_variables["probe"].note is None


def test_document_rejects_a_stored_empty_note() -> None:
    with pytest.raises(ValidationError, match="must be non-empty or null"):
        make_document(
            working_variables={
                "probe": {
                    "definition": "d",
                    "scope_kind": "Execution",
                    "type": "str",
                    "value": "x",
                    "note": "",
                }
            }
        )


def test_set_variable_note_rejects_unknown_variable() -> None:
    """MemoryError, so the runtime retries the attempt as invalid_output."""

    with pytest.raises(MemoryError):
        make_document().set_variable_note("does_not_exist", "An observation.")


def test_set_working_variable_keeps_an_existing_note_when_none_is_given() -> None:
    """Updating a value must not silently discard the recorded observation.

    A node that only refreshes a value has no reason to restate the note, so
    omitting it means "unchanged" rather than "clear it".
    """

    document = make_document().set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The paystub under review",
        scope_kind="Document",
        type="float",
        value=74.45,
        note="Cap taken from CPP.csv.",
    )

    updated = document.set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The paystub under review",
        scope_kind="Document",
        type="float",
        value=80.0,
    )

    assert updated.working_variables["ei_cap_variance"].value == 80.0
    assert updated.working_variables["ei_cap_variance"].note == "Cap taken from CPP.csv."


def test_variable_note_is_rejected_beyond_its_budget() -> None:
    """Guards the mutator validation gate, not just the annotation.

    `set_variable_note` builds the new variable with `model_copy`, which does
    not validate, so the bound is only enforced because `MemoryVariable` sets
    `revalidate_instances="always"` and `_replace` revalidates the document.
    Without that, an unbounded note reached the file.
    """

    with pytest.raises(ValidationError):
        make_document().set_variable_note("current_ei", "x" * 501)

    # The bound itself is inclusive.
    assert (
        len(make_document().set_variable_note("current_ei", "x" * 500)
            .predefined_variables["current_ei"].note)
        == 500
    )


def test_variable_note_appears_in_the_rendered_view() -> None:
    document = make_document().set_variable_note(
        "current_ei", 'Labelled "Employment Insurance - EI" on this paystub.'
    )

    rendered = document.to_markdown()

    assert 'Note: Labelled "Employment Insurance - EI" on this paystub.' in rendered
    # The note sits between the scope kind and the value area.
    assert rendered.index("Scope kind:") < rendered.index("Note:") < rendered.index(
        "Values:"
    )


def test_variable_note_survives_a_json_round_trip() -> None:
    document = make_document().set_variable_note("current_ei", "An observation.")

    assert MemoryDocument.from_json(document.to_json()) == document


def test_memory_update_notes_annotate_variables_of_either_kind(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(
        make_document().set_working_variable(
            "ei_cap_variance",
            definition="Difference between YTD EI and the cap.",
            scope="The paystub under review",
            scope_kind="Document",
            type="float",
            value=74.45,
        )
    )

    store.update(
        MemoryDocumentUpdate.model_validate(
            {
                "predefined_variable_updates": {
                    "current_ei": {
                        "value": {"document_1": 74.45},
                        "note": "Read from the Employee Taxes table.",
                    }
                },
                "working_variables_overrides": {
                    "ei_cap_variance": {
                        "definition": "Difference between YTD EI and the cap.",
                        "scope": "The paystub under review",
                        "scope_kind": "Document",
                        "type": "float",
                        "value": 74.45,
                        "note": "Cap taken from CPP.csv.",
                    }
                },
            }
        ).apply_to
    )

    document = store.read()
    assert document.predefined_variables["current_ei"].note == (
        "Read from the Employee Taxes table."
    )
    assert document.working_variables["ei_cap_variance"].note == (
        "Cap taken from CPP.csv."
    )


def test_memory_update_can_annotate_a_variable_it_creates_in_the_same_delta(
    tmp_path: Path,
) -> None:
    """A note rides on the variable entry, so one delta can create and annotate.

    An earlier shape carried notes in a separate name-keyed field, where a
    mis-keyed name raised and cost the whole node result; here the name cannot
    be wrong, because there is no second name to get wrong.
    """

    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(make_document())

    store.update(
        MemoryDocumentUpdate.model_validate(
            {
                "working_variables_overrides": {
                    "ei_cap_variance": {
                        "definition": "Difference between YTD EI and the cap.",
                        "scope": "The paystub under review",
                        "scope_kind": "Document",
                        "type": "float",
                        "value": 74.45,
                        "note": "Cap taken from CPP.csv.",
                    }
                },
            }
        ).apply_to
    )

    variable = store.read().working_variables["ei_cap_variance"]
    assert variable.value == 74.45
    assert variable.note == "Cap taken from CPP.csv."


def test_per_variable_notes_replace_while_run_level_prose_accumulates(
    tmp_path: Path,
) -> None:
    """The two note fields are deliberately different, not aliases.

    A variable note answers "what should I know about this variable", so the
    latest one wins. Run-level prose belongs to no variable and is appended, so
    one writer cannot erase another's.
    """

    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(make_document())

    store.update(
        MemoryDocumentUpdate(
            predefined_variable_updates={
                "current_ei": MemoryVariableUpdate(
                    value={"document_1": 74.45}, note="First reading."
                )
            },
            append_notes="Hook context.",
        ).apply_to
    )
    store.update(
        MemoryDocumentUpdate(
            predefined_variable_updates={
                "current_ei": MemoryVariableUpdate(
                    value={"document_1": 74.45}, note="Corrected reading."
                )
            },
            append_notes="Node context.",
        ).apply_to
    )

    document = store.read()
    assert document.predefined_variables["current_ei"].note == "Corrected reading."
    assert document.notes == "Hook context.\n\nNode context."


def test_a_memory_update_carrying_only_a_variable_update_is_not_empty() -> None:
    """Otherwise the executor would silently drop it."""

    assert not MemoryDocumentUpdate(
        predefined_variable_updates={
            "current_ei": MemoryVariableUpdate(value=74.45)
        }
    ).is_empty()
    assert MemoryDocumentUpdate().is_empty()


# -- ExecutorMemoryMiddleware injection --------------------------------------


class _FakeRequest:
    """Minimal stand-in exposing the two attributes `_inject` touches."""

    def __init__(self, system_message: SystemMessage | None = None) -> None:
        self.system_message = system_message

    def override(self, *, system_message: SystemMessage) -> "_FakeRequest":
        return _FakeRequest(system_message)


def injected_text(request: _FakeRequest) -> str:
    assert request.system_message is not None
    return request.system_message.content_blocks[-1]["text"]


def test_the_middleware_registers_no_tools(tmp_path: Path) -> None:
    """Memory changes travel on the structured result, not through a tool.

    Matches Deep Agents' own MemoryMiddleware, which exposes no tools either.
    """

    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(make_document())

    assert not getattr(ExecutorMemoryMiddleware(store), "tools", None)


def test_injected_memory_block_is_stable_after_a_write(tmp_path: Path) -> None:
    """One instance reuses its first snapshot, keeping the system prompt stable.

    Mutable text in the system prompt invalidates the Bedrock cachePoint, so a
    memory change mid-run must not alter what later calls inject.
    """

    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(make_document())
    middleware = ExecutorMemoryMiddleware(store)

    first = injected_text(middleware._inject(_FakeRequest()))
    store.update(
        MemoryDocumentUpdate(
            predefined_variable_updates={
                "employer_name": MemoryVariableUpdate(value="Acme Inc.")
            }
        ).apply_to
    )
    second = injected_text(middleware._inject(_FakeRequest()))

    assert first == second
    assert "Acme Inc." not in second
    # The write itself still persisted.
    assert store.read().predefined_variables["employer_name"].value == "Acme Inc."


def test_a_new_instance_injects_memory_written_by_the_previous_node(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "memory.json")
    store.initialize(make_document())
    first_node = ExecutorMemoryMiddleware(store)
    first_node._inject(_FakeRequest())
    store.update(
        MemoryDocumentUpdate(
            predefined_variable_updates={
                "employer_name": MemoryVariableUpdate(value="Acme Inc.")
            }
        ).apply_to
    )

    second_node = ExecutorMemoryMiddleware(store)

    assert "Acme Inc." in injected_text(second_node._inject(_FakeRequest()))
