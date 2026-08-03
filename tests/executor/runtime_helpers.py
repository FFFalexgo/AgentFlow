import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)


from executor.graph import PolicyGraph
from executor.runtime import ExecutionCoordinator
from executor.workspace import ExecutionWorkspace


def control(
    *,
    missing: str = "fail",
    invalid: str = "fail",
    error: str = "fail",
    max_attempts: int = 2,
) -> dict[str, Any]:
    return {
        "on_missing_input": missing,
        "on_invalid_output": invalid,
        "on_error": error,
        "max_attempts": max_attempts,
    }


def node(
    category: str,
    *,
    next_nodes: list[str] | None = None,
    branches: dict[str, list[str]] | None = None,
    node_control: dict[str, Any] | None = None,
) -> dict[str, Any]:
    value = {
        "title": f"{category.title()} node",
        "category": category,
        "prompt": "Execute this deterministic test node.",
        "result_requirement": "Return the required structured result.",
        "policy_refs": [{"source_id": "policy", "segment_id": "section"}],
        "knowledge_refs": [],
        "skills": [],
        "control": node_control or control(),
    }
    if category == "decide":
        value["branches"] = {
            outcome: {"description": outcome, "next": targets}
            for outcome, targets in (branches or {}).items()
        }
    else:
        value["next"] = next_nodes or []
    return value


def create_workspace(
    tmp_path: Path,
    *,
    nodes: dict[str, dict[str, Any]],
    entries: list[str],
    execution_id: str = "execution_001",
) -> tuple[ExecutionWorkspace, Path]:
    package = tmp_path / "package"
    package.mkdir()
    graph_document = {
        "graph_metadata": {
            "graph_id": "runtime_test_graph",
            "graph_version": "1.0.0",
            "schema_version": "2.0.0",
            "policy_id": "runtime_test_policy",
            "generated_at": "2026-08-02T12:00:00Z",
            "lifecycle_status": "approved",
            "generator": {"model": "test", "reasoning_effort": "none"},
        },
        "policy_sources": {
            "policy": {
                "title": "Test policy",
                "version": "1",
                "uri": "test://policy",
            }
        },
        "entry_nodes": entries,
        "nodes": nodes,
    }
    (package / "graph.json").write_text(
        json.dumps(graph_document, indent=2) + "\n",
        encoding="utf-8",
    )
    (package / "memory.md").write_text(
        "# Memory\n\nExecution ID: <execution_id>\n",
        encoding="utf-8",
    )
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "case.txt").write_text("Evidence.\n", encoding="utf-8")
    graph = PolicyGraph.load(package)
    workspace = ExecutionWorkspace.initialize(
        execution_id=execution_id,
        source_inputs_directory=inputs,
        graph=graph,
        workspace_store_root=tmp_path / "runtime",
    )
    return workspace, package


class ScriptedRunner:
    def __init__(self, script: dict[str, list[Any]]) -> None:
        self.script = {key: list(values) for key, values in script.items()}
        self.calls: list[tuple[str, int]] = []
        self.counts: defaultdict[str, int] = defaultdict(int)

    def run_attempt(self, *, node: Any, attempt: int, messages: Any) -> Any:
        self.calls.append((node.node_id, attempt))
        index = self.counts[node.node_id]
        self.counts[node.node_id] += 1
        value = self.script[node.node_id][index]
        if isinstance(value, BaseException):
            raise value
        return {"structured_response": value}


def coordinator(
    workspace: ExecutionWorkspace,
    runner: Any,
    monkeypatch: Any,
    *,
    has_checkpoint: bool = False,
) -> ExecutionCoordinator:
    import executor.runtime as runtime_module

    monkeypatch.setattr(
        runtime_module,
        "create_bedrock_client",
        lambda _: object(),
    )
    monkeypatch.setattr(
        runtime_module,
        "load_bedrock_model_ids",
        lambda: {"executor": "test-model-id"},
    )
    monkeypatch.setattr(
        runtime_module,
        "ChatBedrockConverse",
        lambda **_: FakeMessagesListChatModel(responses=[]),
    )
    value = ExecutionCoordinator(workspace=workspace)
    monkeypatch.setattr(
        value.node_executor,
        "run_attempt",
        runner.run_attempt,
    )
    monkeypatch.setattr(
        value.node_executor,
        "has_attempt_checkpoint",
        lambda *_: has_checkpoint,
    )
    return value
