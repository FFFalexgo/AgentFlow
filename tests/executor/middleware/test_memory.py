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
    MemoryUpdate,
)


def make_document(**overrides: object) -> MemoryDocument:
    defaults: dict[str, object] = {
        "metadata": MemoryMetadata(execution_id="exec_1", graph_id="graph_1"),
        "predefined_variables": {
            "employer_name": {
                "definition": "Employer name on the paystub.",
                "scope": "The current run",
                "scope_kind": "Execution",
                "value": None,
            },
            "current_ei": {
                "definition": "Current-period EI deduction in CAD.",
                "scope": "The document under review",
                "scope_kind": "Document",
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


def test_set_working_variable_creates_and_updates() -> None:
    document = make_document()
    created = document.set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The document under review",
        scope_kind="Document",
        value={"document_1": 74.45},
    )
    assert created.working_variables["ei_cap_variance"].value == {"document_1": 74.45}

    updated = created.set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The document under review",
        scope_kind="Document",
        value={"document_1": 80.0},
    )
    assert updated.working_variables["ei_cap_variance"].value == {"document_1": 80.0}


def test_set_working_variable_rejects_definition_or_scope_drift() -> None:
    document = make_document().set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The document under review",
        scope_kind="Document",
        value=1,
    )
    with pytest.raises(MemoryError):
        document.set_working_variable(
            "ei_cap_variance",
            definition="A different meaning entirely.",
            scope="The document under review",
            scope_kind="Document",
            value=2,
        )


def test_set_working_variable_tracks_scope_kind() -> None:
    document = make_document().set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The document under review",
        scope_kind="Document",
        value=1,
    )
    assert document.working_variables["ei_cap_variance"].scope_kind == "Document"

    with pytest.raises(MemoryError):
        document.set_working_variable(
            "ei_cap_variance",
            definition="Difference between YTD EI and the cap.",
            scope="The document under review",
            scope_kind="Execution",
            value=2,
        )


def test_scope_kind_rejects_unknown_value() -> None:
    with pytest.raises(ValidationError):
        make_document().set_working_variable(
            "ei_cap_variance",
            definition="d",
            scope="The document under review",
            scope_kind="bogus",  # type: ignore[arg-type]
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
            value="y",
        )


# -- Serialization ------------------------------------------------------------


def test_json_round_trip() -> None:
    document = make_document().set_predefined_value("employer_name", "Acme Inc.")
    text = document.serialize("json")
    assert MemoryDocument.parse(text, "json") == document


def test_markdown_round_trip_is_idempotent() -> None:
    document = make_document().set_predefined_value("employer_name", "Acme Inc.")
    document = document.set_working_variable(
        "ei_cap_variance",
        definition="Difference between YTD EI and the cap.",
        scope="The document under review",
        scope_kind="Document",
        value={"document_1": 74.45},
    )
    document = document.model_copy(update={"notes": "Waiting on a second paystub."})

    rendered = document.serialize("md")
    reparsed = MemoryDocument.parse(rendered, "md")
    assert reparsed == document
    assert reparsed.serialize("md") == rendered
    assert reparsed.working_variables["ei_cap_variance"].scope_kind == "Document"


def test_markdown_round_trip_survives_empty_predefined_section() -> None:
    """A graph with no predefined variables must not swallow working memory.

    Regression test for a boundary bug: an empty Predefined variables
    section is joined to the next header by one blank line instead of two,
    which previously made the section regex consume the rest of the
    document (including Agent working memory) instead of matching nothing.
    """

    document = make_document(predefined_variables={}).set_working_variable(
        "customer_contact_note",
        definition="Free-form note recorded during execution.",
        scope_kind="Execution",
        value="Customer contacted.",
    )

    rendered = document.serialize("md")
    reparsed = MemoryDocument.parse(rendered, "md")
    assert reparsed == document
    assert reparsed.predefined_variables == {}
    assert reparsed.working_variables["customer_contact_note"].value == (
        "Customer contacted."
    )


def test_markdown_round_trip_keeps_every_empty_valued_variable() -> None:
    """Unset variables must survive a round trip, not just the first one.

    Regression test: a rendered empty `Value:` is followed directly by the
    next `### ` header, which the block regex could not treat as the end of
    the block, so one block's body swallowed the following variable whole.
    Every predefined variable after the first was silently lost the moment
    the executor re-serialized the document, which is exactly what a graph
    template full of unset variables looks like at the start of a run.
    """

    document = MemoryDocument.model_validate({
        "metadata": MemoryMetadata(execution_id="exec_1", graph_id="graph_1"),
        "predefined_variables": {
            name: {
                "definition": f"Captured {name}.",
                "scope": "The document under review",
                "scope_kind": "Document",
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
                "value": "recorded",
            },
            # A trailing block with no value ends the document as "Value:\n".
            "second_note": {
                "definition": "Second note.",
                "scope_kind": "Execution",
                "value": None,
            },
        },
    })

    reparsed = MemoryDocument.parse(document.serialize("md"), "md")

    assert reparsed == document
    assert list(reparsed.predefined_variables) == [
        "payment_date",
        "current_ei",
        "year_to_date_ei",
        "current_cpp_qpp",
    ]
    assert list(reparsed.working_variables) == ["first_note", "second_note"]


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
    store = MemoryStore(path, format="json")
    document = make_document()

    store.initialize(document)
    assert store.read() == document

    updated = document.set_predefined_value("employer_name", "Acme Inc.")
    store.write(updated)
    assert store.read() == updated


def test_store_update_applies_and_persists_mutation(tmp_path: Path) -> None:
    path = tmp_path / "memory.md"
    store = MemoryStore(path, format="md")
    store.initialize(make_document())

    result = store.update(
        lambda document: document.set_predefined_value("employer_name", "Acme Inc.")
    )

    assert result.predefined_variables["employer_name"].value == "Acme Inc."
    assert store.read().predefined_variables["employer_name"].value == "Acme Inc."


def test_store_update_serializes_concurrent_writers(tmp_path: Path) -> None:
    path = tmp_path / "memory.json"
    store = MemoryStore(path, format="json")
    store.initialize(
        make_document().set_working_variable(
            "counter",
            definition="Test counter.",
            scope="The current run",
            scope_kind="Execution",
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
    store = MemoryStore(tmp_path / "memory.json", format="json")
    store.initialize(make_document())

    store.update(
        MemoryUpdate(predefined_values={"employer_name": "Acme Inc."}).apply_to
    )

    assert store.read().predefined_variables["employer_name"].value == "Acme Inc."


def test_memory_update_creates_working_variable(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.json", format="json")
    store.initialize(make_document())

    store.update(
        MemoryUpdate.model_validate(
            {
                "working_variables": {
                    "ei_cap_variance": {
                        "definition": "Difference between YTD EI and the cap.",
                        "scope": "The document under review",
                        "scope_kind": "Document",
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
    store = MemoryStore(tmp_path / "memory.json", format="json")
    store.initialize(make_document())

    # MemoryError subclasses ValueError, so the runtime records the attempt as
    # invalid_output and retries it.
    with pytest.raises(MemoryError):
        store.update(
            MemoryUpdate(predefined_values={"does_not_exist": "value"}).apply_to
        )

    assert "does_not_exist" not in store.read().predefined_variables


def test_absent_or_empty_memory_update_leaves_the_document_untouched(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "memory.json", format="json")
    store.initialize(make_document())
    before = store.read().serialize("json")

    # None or empty updates must never reach `store.update`.
    for update in (None, MemoryUpdate(), MemoryUpdate(append_notes="   \n  ")):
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

    store = MemoryStore(tmp_path / "memory.json", format="json")
    store.initialize(make_document())

    store.update(MemoryUpdate(append_notes="Recorded by the hook.").apply_to)
    store.update(MemoryUpdate(append_notes="Added by a node.").apply_to)

    notes = store.read().notes
    assert notes == "Recorded by the hook.\n\nAdded by a node."


def test_append_notes_rejects_prose_beyond_the_budget() -> None:
    document = make_document()

    with pytest.raises(ValidationError):
        document.append_notes("x" * (20_000 + 1))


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

    store = MemoryStore(tmp_path / "memory.md", format="md")
    store.initialize(make_document())

    assert not getattr(ExecutorMemoryMiddleware(store), "tools", None)


def test_injected_memory_block_is_stable_after_a_write(tmp_path: Path) -> None:
    """One instance reuses its first snapshot, keeping the system prompt stable.

    Mutable text in the system prompt invalidates the Bedrock cachePoint, so a
    memory change mid-run must not alter what later calls inject.
    """

    store = MemoryStore(tmp_path / "memory.md", format="md")
    store.initialize(make_document())
    middleware = ExecutorMemoryMiddleware(store)

    first = injected_text(middleware._inject(_FakeRequest()))
    store.update(MemoryUpdate(predefined_values={"employer_name": "Acme Inc."}).apply_to)
    second = injected_text(middleware._inject(_FakeRequest()))

    assert first == second
    assert "Acme Inc." not in second
    # The write itself still persisted.
    assert store.read().predefined_variables["employer_name"].value == "Acme Inc."


def test_a_new_instance_injects_memory_written_by_the_previous_node(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "memory.md", format="md")
    store.initialize(make_document())
    first_node = ExecutorMemoryMiddleware(store)
    first_node._inject(_FakeRequest())
    store.update(MemoryUpdate(predefined_values={"employer_name": "Acme Inc."}).apply_to)

    second_node = ExecutorMemoryMiddleware(store)

    assert "Acme Inc." in injected_text(second_node._inject(_FakeRequest()))
