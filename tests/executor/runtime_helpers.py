import json
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from executor.graph import PolicyGraph
from executor.hook import HookExecutor
from executor.request import RunRequest
from executor.runtime import ExecutionCoordinator
from executor.validation import canonical_graph_hash
from executor.workspace import ExecutionWorkspace


def control(
    *,
    broken: str = "fail",
    missing: str = "fail",
    invalid: str = "fail",
    error: str = "fail",
    max_attempts: int = 2,
) -> dict[str, Any]:
    return {
        "control_action": {
            "on_broken_workspace": broken,
            "on_missing_input": missing,
            "on_invalid_output": invalid,
            "on_error": error,
        },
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


def graph_document(
    *,
    nodes: dict[str, dict[str, Any]],
    entries: list[str],
) -> dict[str, Any]:
    """Return the synthetic graph document write_package() would write."""

    return {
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


def write_package(
    tmp_path: Path,
    *,
    nodes: dict[str, dict[str, Any]],
    entries: list[str],
    hook_classes: dict[str, str] | None = None,
    node_hook_classes: dict[str, dict[str, str]] | None = None,
    hook_module: str | None = None,
    node_tools: dict[str, list[str]] | None = None,
    tools_module: str | None = None,
    skill_names: Sequence[str] = (),
    skill_extra_files: dict[str, dict[str, str]] | None = None,
) -> Path:
    """Write one synthetic policy package to disk without initializing it.

    Use this instead of create_workspace() when a test needs to add files to
    the package (e.g. extra skill scripts) before PolicyGraph.load() runs.
    """

    package = tmp_path / "package"
    package.mkdir(parents=True)
    graph_doc = graph_document(nodes=nodes, entries=entries)
    (package / "graph.json").write_text(
        json.dumps(graph_doc, indent=2) + "\n",
        encoding="utf-8",
    )
    (package / "memory.json").write_text(
        json.dumps(
            {
                "metadata": {
                    "format_version": "1.0.0",
                    "execution_id": "<execution_id>",
                    "graph_id": "runtime_test_graph",
                },
                "predefined_variables": {},
                "working_variables": {},
                "notes": "",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    if (
        hook_classes is not None
        or node_hook_classes is not None
        or node_tools is not None
    ):
        hooks_directory = package / "hooks"
        hooks_directory.mkdir()
        (hooks_directory / "runtime_hooks.py").write_text(
            hook_module or "",
            encoding="utf-8",
        )
        if node_tools is not None:
            tools_directory = package / "tools"
            tools_directory.mkdir()
            (tools_directory / "runtime_tools.py").write_text(
                tools_module or "",
                encoding="utf-8",
            )
        # Convert hook class strings to HookConfig objects.
        hooks_config = {
            phase: {"hook_class": cls_ref, "max_attempts": 3}
            for phase, cls_ref in (hook_classes or {}).items()
        }
        # Merge node hook and node tool configuration by node ID.
        nodes_config: dict[str, dict[str, Any]] = {}
        for node_id, phases in (node_hook_classes or {}).items():
            nodes_config.setdefault(node_id, {})["hooks"] = {
                phase: {"hook_class": cls_ref, "max_attempts": 3}
                for phase, cls_ref in phases.items()
            }
        for node_id, tool_refs in (node_tools or {}).items():
            nodes_config.setdefault(node_id, {})["tools"] = list(tool_refs)
        overlay = {
            "overlay_metadata": {
                "overlay_id": "runtime_test_overlay",
                "version": "1.0.0",
                "target_graph": {
                    "graph_id": graph_doc["graph_metadata"]["graph_id"],
                    "graph_hash": canonical_graph_hash(graph_doc),
                },
            },
            "hooks": hooks_config,
            "nodes": nodes_config,
        }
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
        for relative_path, content in (skill_extra_files or {}).get(
            name, {}
        ).items():
            extra_path = skill_directory / relative_path
            extra_path.parent.mkdir(parents=True, exist_ok=True)
            extra_path.write_text(content, encoding="utf-8")
    return package


def create_workspace(
    tmp_path: Path,
    *,
    nodes: dict[str, dict[str, Any]],
    entries: list[str],
    hook_classes: dict[str, str] | None = None,
    node_hook_classes: dict[str, dict[str, str]] | None = None,
    hook_module: str | None = None,
    node_tools: dict[str, list[str]] | None = None,
    tools_module: str | None = None,
    skill_names: Sequence[str] = (),
    skill_extra_files: dict[str, dict[str, str]] | None = None,
    request: RunRequest | None = None,
    copy_graph_files: bool = True,
) -> tuple[ExecutionWorkspace, Path]:
    package = write_package(
        tmp_path,
        nodes=nodes,
        entries=entries,
        hook_classes=hook_classes,
        node_hook_classes=node_hook_classes,
        hook_module=hook_module,
        node_tools=node_tools,
        tools_module=tools_module,
        skill_names=skill_names,
        skill_extra_files=skill_extra_files,
    )
    graph = PolicyGraph.load(package)
    workspace = ExecutionWorkspace.initialize(
        graph=graph,
        request=request
        or RunRequest(
            text="Run the test graph.",
            documents=(),
        ),
        workspace_store_root=tmp_path / "runtime",
        copy_graph_files=copy_graph_files,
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
        self.has_checkpoint = has_checkpoint
        self.current_usage: dict[str, int] | None = None

    def run_attempt(self, **arguments: Any) -> Any:
        return self.runner.run_attempt(**arguments)

    @property
    def current_model_id(self) -> str:
        return self.model_id

    @property
    def current_model(self) -> Any:
        return None

    def has_attempt_checkpoint(self, *_: Any) -> bool:
        return self.has_checkpoint

    def latest_attempt_messages(self, *_: Any) -> list[Any]:
        return []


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
        node_executor=executor,  # type: ignore[arg-type]
        hook_executor=HookExecutor(workspace=workspace),
    )
