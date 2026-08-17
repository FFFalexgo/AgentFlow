import json
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from executor.graph import PolicyGraph
from executor.hooks import HookExecutor
from executor.request import RunRequest
from executor.runtime import ExecutionCoordinator
from executor.usage import ModelCall
from executor.validation import canonical_graph_hash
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
    hook_classes: dict[str, str] | None = None,
    hook_module: str | None = None,
    skill_names: Sequence[str] = (),
    output_schemas: dict[str, dict[str, Any]] | None = None,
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
    if hook_classes is not None or output_schemas is not None:
        hooks_directory = package / "hooks"
        if hook_classes is not None:
            hooks_directory.mkdir()
            (hooks_directory / "runtime_hooks.py").write_text(
                hook_module or "",
                encoding="utf-8",
            )
        overlay = {
            "overlay_metadata": {
                "overlay_id": "runtime_test_overlay",
                "version": "1.0.0",
                "target_graph": {
                    "graph_id": graph_document["graph_metadata"]["graph_id"],
                    "graph_hash": canonical_graph_hash(graph_document),
                },
            },
            "nodes": {
                node_id: {"output_schema": schema}
                for node_id, schema in (output_schemas or {}).items()
            },
        }
        if hook_classes is not None:
            overlay["hooks"] = hook_classes
        (package / "overlay.json").write_text(
            json.dumps(overlay, indent=2) + "\n",
            encoding="utf-8",
        )
    resources = package / "resources"
    resources.mkdir()
    (resources / "case.txt").write_text("Evidence.\n", encoding="utf-8")
    for name in skill_names:
        skill_directory = package / "skills" / name
        skill_directory.mkdir(parents=True)
        (skill_directory / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: {name} test skill.\n---\n",
            encoding="utf-8",
        )
    graph = PolicyGraph.load(package)
    workspace = ExecutionWorkspace.initialize(
        graph=graph,
        request=RunRequest(
            text="Run the test graph.",
            documents=(),
            retain_documents=False,
        ),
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


class ScriptedNodeExecutor:
    def __init__(
        self,
        workspace: ExecutionWorkspace,
        runner: Any,
        *,
        has_checkpoint: bool,
    ) -> None:
        self.workspace = workspace
        self.runner = runner
        self.model_id = "test-model-id"
        self.provider = "test-provider"
        self.reasoning_effort = "none"
        self.record_model_calls = False
        self.has_checkpoint = has_checkpoint
        self.current_usage: dict[str, int] | None = None
        self.current_model_calls: list[ModelCall] = []

    def run_attempt(self, **arguments: Any) -> Any:
        return self.runner.run_attempt(**arguments)

    def has_attempt_checkpoint(self, *_: Any) -> bool:
        return self.has_checkpoint


def coordinator(
    workspace: ExecutionWorkspace,
    runner: Any,
    _monkeypatch: Any,
    *,
    has_checkpoint: bool = False,
) -> ExecutionCoordinator:
    executor = ScriptedNodeExecutor(
        workspace,
        runner,
        has_checkpoint=has_checkpoint,
    )
    return ExecutionCoordinator(
        workspace=workspace,
        executor=executor,  # type: ignore[arg-type]
        hook=HookExecutor(workspace=workspace),
    )
