import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from jsonschema import FormatChecker

import executor.workspace.history as history_module
import executor.utils as utils_module
from executor.graph import PolicyGraph
from executor.workspace.history import HistorySession
from executor.middleware.memory import MemoryDocumentUpdate
from executor.validation import (
    DEFAULT_HISTORY_SCHEMA,
    HistoryGraphValidationError,
    HistoryValidationError,
    ValidationError,
)
from tests.executor.runtime_helpers import node as synthetic_node, write_package


@pytest.fixture
def graph(tmp_path: Path) -> PolicyGraph:
    package = write_package(
        tmp_path,
        entries=["process_a"],
        nodes={
            "process_a": synthetic_node("process", next_nodes=["process_b"]),
            "process_b": synthetic_node("process"),
        },
    )
    return PolicyGraph.load(package)


@pytest.fixture
def history_path(tmp_path: Path, graph: PolicyGraph) -> Path:
    path = tmp_path / "node-history.json"
    HistorySession.initialize(
        path,
        execution_id="execution_001",
        graph=graph,
        created_at=datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc),
    )
    return path


@pytest.fixture
def completed_entry(graph: PolicyGraph) -> dict:
    node_id = graph.entry_nodes[0]
    node = graph.node(node_id)
    return {
        "node_id": node_id,
        "attempt": 1,
        "category": node["category"],
        "status": "completed",
        "started_at": "2026-07-29T12:00:01Z",
        "completed_at": "2026-07-29T12:00:02Z",
        "result": {
            "summary": "Prepared the requested comparison.",
            "evidence_refs": [],
            "reason_codes": [],
        },
        "next_nodes": list(node["next"]),
        "agent_record": {
            "model_id": "example-agent-model",
            "provider": "bedrock",
            "parameters": {"reasoning_effort": "high"},
        },
        "usage": {
            "input_tokens": 1_000,
            "output_tokens": 100,
            "cache_read_tokens": 600,
            "cache_write_tokens": 200,
            "model_latency_ms": 750,
            "call_latency_ms": 820,
        },
        "errors": [],
    }


def test_initialize_creates_graph_bound_empty_history(
    history_path: Path,
    graph: PolicyGraph,
) -> None:
    document = json.loads(history_path.read_text(encoding="utf-8"))
    schema = json.loads(DEFAULT_HISTORY_SCHEMA.read_text(encoding="utf-8"))
    properties = schema["$defs"]["HistoryMetadata"]["properties"]
    assert document["hook_entries"] == []
    assert document["entries"] == []
    assert document["history_metadata"] == {
        "schema_version": properties["schema_version"]["const"],
        "execution_id": "execution_001",
        "graph_id": graph.graph_id,
        "graph_version": graph.graph_version,
        "graph_hash": graph.graph_hash,
        "created_at": "2026-07-29T12:00:00Z",
    }


def test_history_session_keeps_populated_history_schema_valid(
    history_path: Path,
    graph: PolicyGraph,
    completed_entry: dict,
) -> None:
    session = HistorySession.load(
        history_path,
        execution_id="execution_001",
        graph=graph,
    )
    session.append(completed_entry)
    persisted = json.loads(history_path.read_text(encoding="utf-8"))
    assert session.document == persisted
    assert session.entries == (completed_entry,)


def test_history_accepts_a_result_carrying_variable_notes(
    history_path: Path,
    graph: PolicyGraph,
    completed_entry: dict,
) -> None:
    """A note-bearing delta must pass history validation, not fail the attempt.

    `MemoryDocumentUpdate` is `additionalProperties: false` in the schema, so a
    field the schema does not list is rejected and the node is retried as
    `invalid_output` until it fails. Dumping the real model keeps the schema
    honest about every field pydantic can actually emit.
    """

    update = MemoryDocumentUpdate.model_validate(
        {
            "predefined_variable_updates": {
                "payment_date": {
                    "value": "2026-08-14",
                    "note": 'Shown as "Check Date" on this paystub.',
                }
            },
            "working_variables_overrides": {
                "ei_cap_variance": {
                    "definition": "Difference between YTD EI and the cap.",
                    "scope": "The paystub under review",
                    "scope_kind": "Document",
                    "value": 74.45,
                    "note": "Cap taken from CPP.csv.",
                }
            },
            "append_notes": "Reviewed the Employee Taxes table.",
        }
    )
    entry = copy.deepcopy(completed_entry)
    entry["result"]["memory"] = update.model_dump(mode="json")

    session = HistorySession.load(history_path, "execution_001", graph)
    session.append(entry)

    persisted = json.loads(history_path.read_text(encoding="utf-8"))
    memory = persisted["entries"][0]["result"]["memory"]
    assert memory["predefined_variable_updates"]["payment_date"]["note"] == (
        'Shown as "Check Date" on this paystub.'
    )
    assert memory["working_variables_overrides"]["ei_cap_variance"]["note"] == (
        "Cap taken from CPP.csv."
    )


def test_load_rejects_old_history_without_changing_the_file(
    history_path: Path,
    graph: PolicyGraph,
) -> None:
    document = json.loads(history_path.read_text(encoding="utf-8"))
    document["history_metadata"]["schema_version"] = "1.0.0"
    del document["hook_entries"]
    history_path.write_text(json.dumps(document), encoding="utf-8")
    original_bytes = history_path.read_bytes()

    with pytest.raises(HistoryValidationError, match="schema_version"):
        HistorySession.load(history_path, "execution_001", graph)

    assert history_path.read_bytes() == original_bytes


def test_load_defaults_optional_hooks_without_changing_version(
    history_path: Path,
    graph: PolicyGraph,
) -> None:
    document = json.loads(history_path.read_text(encoding="utf-8"))
    del document["hook_entries"]
    history_path.write_text(json.dumps(document), encoding="utf-8")
    original_bytes = history_path.read_bytes()

    session = HistorySession.load(
        history_path,
        execution_id="execution_001",
        graph=graph,
    )

    assert session.hook_entries == ()
    assert session.document["history_metadata"] == document["history_metadata"]
    assert history_path.read_bytes() == original_bytes


def test_initialize_uses_selected_schema_version(
    tmp_path: Path,
    graph: PolicyGraph,
) -> None:
    schema = json.loads(DEFAULT_HISTORY_SCHEMA.read_text(encoding="utf-8"))
    properties = schema["$defs"]["HistoryMetadata"]["properties"]
    properties["schema_version"]["const"] = "test-version"
    schema_path = tmp_path / "history.schema.json"
    schema_path.write_text(json.dumps(schema), encoding="utf-8")

    session = HistorySession.initialize(
        tmp_path / "history.json", "execution_001", graph, schema_path=schema_path,
    )

    assert session.document["history_metadata"]["schema_version"] == "test-version"


def test_missing_history_is_reported_without_creating_a_file(
    tmp_path: Path,
    graph: PolicyGraph,
) -> None:
    path = tmp_path / "missing-node-history.json"
    with pytest.raises(ValidationError) as raised:
        HistorySession.load(
            path,
            execution_id="execution_001",
            graph=graph,
        )
    assert raised.value.issues[0].code == "invalid_json"
    assert not path.exists()


def test_custom_schema_enforces_collection_limit(tmp_path: Path, graph: PolicyGraph, completed_entry: dict) -> None:
    schema = json.loads(DEFAULT_HISTORY_SCHEMA.read_text(encoding="utf-8"))
    schema["properties"]["entries"]["maxItems"] = 1
    schema_path = tmp_path / "custom.json"
    schema_path.write_text(json.dumps(schema), encoding="utf-8")
    session = HistorySession.initialize(tmp_path / "history.json", "execution_001", graph, schema_path)
    session.append(completed_entry)
    before = session.path.read_bytes()

    with pytest.raises(HistoryValidationError, match="schema_maxItems"):
        session.append(completed_entry)
    assert session.path.read_bytes() == before
    assert session.entries == (completed_entry,)


def test_invalid_hook_and_summary_preserve_checkpoint(
    history_path: Path, graph: PolicyGraph, monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = HistorySession.load(history_path, "execution_001", graph)
    session.finalize()
    before = history_path.read_bytes()
    with pytest.raises(HistoryValidationError) as invalid_hook:
        session.append_hook({})
    assert invalid_hook.value.issues[0].path == "$.hook_entries[0]"

    monkeypatch.setattr(history_module, "build_execution_summary", lambda *_: {"total_nodes": -1})
    with pytest.raises(HistoryValidationError) as invalid_summary:
        session.finalize()
    assert any(issue.path == "$.execution_graph_summary.total_nodes" for issue in invalid_summary.value.issues)
    assert history_path.read_bytes() == before
    assert session.document == json.loads(before)


def test_append_does_not_retain_caller_entry_object(
    history_path: Path,
    graph: PolicyGraph,
    completed_entry: dict,
) -> None:
    entry_before = copy.deepcopy(completed_entry)
    session = HistorySession.load(
        history_path,
        execution_id="execution_001",
        graph=graph,
    )
    session.append(completed_entry)
    completed_entry["result"]["summary"] = "Changed by caller."
    assert session.entries[0] == entry_before


def test_invalid_entry_rolls_back_memory_and_preserves_file(
    history_path: Path,
    graph: PolicyGraph,
    completed_entry: dict,
) -> None:
    before = history_path.read_bytes()
    session = HistorySession.load(
        history_path,
        execution_id="execution_001",
        graph=graph,
    )
    del completed_entry["completed_at"]
    with pytest.raises(HistoryValidationError) as raised:
        session.append(completed_entry)
    assert any(
        issue.code == "schema_required" and issue.path == "$.entries[0]"
        for issue in raised.value.issues
    )
    assert history_path.read_bytes() == before
    assert session.entries == ()


def test_load_rejects_graph_inconsistent_route(
    history_path: Path,
    graph: PolicyGraph,
    completed_entry: dict,
) -> None:
    session = HistorySession.load(
        history_path,
        execution_id="execution_001",
        graph=graph,
    )
    completed_entry["next_nodes"] = []
    session.append(completed_entry)

    with pytest.raises(HistoryGraphValidationError, match="next_nodes"):
        HistorySession.load(
            history_path,
            execution_id="execution_001",
            graph=graph,
        )


def test_load_rejects_graph_inconsistent_attempt_gap(
    history_path: Path,
    graph: PolicyGraph,
    completed_entry: dict,
) -> None:
    session = HistorySession.load(
        history_path,
        execution_id="execution_001",
        graph=graph,
    )
    completed_entry["attempt"] = 2
    session.append(completed_entry)

    with pytest.raises(HistoryGraphValidationError, match="contiguous"):
        HistorySession.load(
            history_path,
            execution_id="execution_001",
            graph=graph,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("summary", "x" * 10_001),
        ("evidence_refs", ["x" * 2_049]),
        ("evidence_refs", [f"evidence_{index}" for index in range(51)]),
        ("reason_codes", ["INVALID_CODE"]),
        ("reason_codes", [f"reason_{index}" for index in range(51)]),
    ],
)
def test_history_rejects_results_outside_bounded_contract(
    history_path: Path,
    graph: PolicyGraph,
    completed_entry: dict,
    field: str,
    value: object,
) -> None:
    session = HistorySession.load(
        history_path,
        execution_id="execution_001",
        graph=graph,
    )
    completed_entry["result"][field] = value
    with pytest.raises(HistoryValidationError):
        session.append(completed_entry)
    assert session.entries == ()


def test_execution_id_mismatch_preserves_existing_history(
    history_path: Path,
    graph: PolicyGraph,
) -> None:
    before = history_path.read_bytes()
    with pytest.raises(
        HistoryValidationError,
        match="history_execution_id_mismatch",
    ):
        HistorySession.load(
            history_path,
            execution_id="another_execution",
            graph=graph,
        )
    assert history_path.read_bytes() == before


def test_graph_identity_mismatch_is_rejected(
    history_path: Path,
    graph: PolicyGraph,
) -> None:
    document = json.loads(history_path.read_text(encoding="utf-8"))
    document["history_metadata"]["graph_hash"] = "sha256:" + "0" * 64
    history_path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(HistoryValidationError) as raised:
        HistorySession.load(
            history_path,
            execution_id="execution_001",
            graph=graph,
        )
    assert any(
        issue.code == "history_graph_hash_mismatch"
        for issue in raised.value.issues
    )


def test_replace_failure_rolls_back_memory_and_preserves_file(
    history_path: Path,
    graph: PolicyGraph,
    completed_entry: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = history_path.read_bytes()
    session = HistorySession.load(
        history_path,
        execution_id="execution_001",
        graph=graph,
    )

    def fail_replace(source: Path, target: Path) -> None:
        raise OSError("simulated replacement failure")

    monkeypatch.setattr(utils_module.os, "replace", fail_replace)
    with pytest.raises(OSError, match="simulated replacement failure"):
        session.append(completed_entry)
    with pytest.raises(OSError, match="simulated replacement failure"):
        session.finalize()
    assert history_path.read_bytes() == before
    assert session.document == json.loads(before)
    assert list(history_path.parent.glob(".node-history.json.*.tmp")) == []


def test_multiple_appends_and_finalize_read_history_once_and_validate_only_new_entries(
    history_path: Path,
    graph: PolicyGraph,
    completed_entry: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load_count = 0
    original_loader = history_module.load_json_object

    def counted_loader(path: Path) -> dict:
        nonlocal load_count
        load_count += 1
        return original_loader(path)

    monkeypatch.setattr(history_module, "load_json_object", counted_loader)
    session = HistorySession.load(
        history_path,
        execution_id="execution_001",
        graph=graph,
    )
    session.append(completed_entry)
    second_node_id = completed_entry["next_nodes"][0]
    second_node = graph.node(second_node_id)
    second_entry = copy.deepcopy(completed_entry)
    second_entry["node_id"] = second_node_id
    second_entry["category"] = second_node["category"]
    second_entry["next_nodes"] = list(second_node["next"])
    second_entry["started_at"] = "2026-07-29T12:00:03Z"
    second_entry["completed_at"] = "2026-07-29T12:00:04Z"
    with patch.object(FormatChecker, "check", autospec=True, side_effect=FormatChecker.check) as checks:
        session.append(second_entry)
        session.finalize()
    checked_timestamps = [args[1] for args, _ in checks.call_args_list if args[2] == "date-time"]
    assert sorted(checked_timestamps) == [second_entry["started_at"], second_entry["completed_at"]]
    assert load_count == 1
    assert len(session.entries) == 2
