"""Deep Agent construction details (src/executor/agent/deepagent/builder.py).

Harness profile, filesystem permissions/backend, and skills mounting are
build_deepagent()-specific; generic NodeExecutor behavior lives in
test_node_executor.py, which owns the shared attempt-capturing helpers.
"""

from pathlib import Path

import pytest
from deepagents.middleware.filesystem import FilesystemMiddleware
from langchain.agents.structured_output import ToolStrategy
from langgraph.prebuilt import ToolRuntime

from executor.agent.deepagent.harness import harness_profile_key
from executor.middleware.document import DocumentMiddleware
from executor.graph import PolicyGraph
from executor.middleware.memory import ExecutorMemoryMiddleware
from executor.middleware.tool_control import ToolControlMiddleware
from executor.node import ProcessResult
from tests.executor.node.test_node_executor import (
    ATTEMPT_MESSAGES,
    NODE_ID,
    capture_attempt,
    initialized_workspace,
)


@pytest.mark.parametrize("provider_name", [
    "amazon_bedrock", "sagemaker", "codex-app-server", "openrouter",
])
def test_harness_profile_key_matches_model_identity(provider_name):
    from executor.agent.deepagent.harness import harness_profile_key
    from tests.evaluator.model_helpers import ScriptedModel

    model = ScriptedModel(provider_name=provider_name, responses=[])
    assert harness_profile_key(model) == provider_name


def test_conflicting_harness_registration_is_rejected_without_overwrite():
    from deepagents import HarnessProfile
    from executor.agent.deepagent.harness import register_harness_profile
    from provider import ProviderConfigurationError

    profile = HarnessProfile(excluded_tools=frozenset({"write_file"}))
    register_harness_profile("fixed-selection-test", profile)
    with pytest.raises(ProviderConfigurationError, match="Incompatible caller harness"):
        register_harness_profile("fixed-selection-test", HarnessProfile(excluded_tools=frozenset()))
    register_harness_profile("fixed-selection-test", profile)


def runtime(
    tool_call_id: str = "tool-call",
) -> ToolRuntime:
    return ToolRuntime(
        state={},
        context=None,
        config={},
        stream_writer=lambda _: None,
        tool_call_id=tool_call_id,
        store=None,
    )


def test_agent_construction_uses_native_bounded_configuration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)
    runtime_executor, spec, result, captured, registered = capture_attempt(
        monkeypatch,
        workspace,
    )
    profile_key, profile = registered
    assert profile_key == harness_profile_key(captured["model"])
    # write_file/edit_file/read_file are temporarily excluded; we eventually
    # want to re-enable those native filesystem tools.
    assert profile.excluded_tools == frozenset(
        {"execute", "ls", "glob", "grep", "write_file", "edit_file", "read_file"}
    )
    assert profile.general_purpose_subagent.enabled is False
    assert captured["subagents"] == []
    # The generic `memory=[...]` file mount is superseded by
    # ExecutorMemoryMiddleware, which injects the memory document instead.
    assert "memory" not in captured
    middleware = captured["middleware"]
    memory_middleware = next(m for m in middleware if isinstance(m, ExecutorMemoryMiddleware))
    document_middleware = next(m for m in middleware if isinstance(m, DocumentMiddleware))
    tool_control_middleware = next(m for m in middleware if isinstance(m, ToolControlMiddleware))
    assert isinstance(memory_middleware, ExecutorMemoryMiddleware)
    assert memory_middleware.store.path == workspace.memory_path
    assert isinstance(document_middleware, DocumentMiddleware)
    assert [tool.name for tool in document_middleware.tools] == [
        "list_request_documents",
        "read_request_document",
    ]
    assert captured["skills"] is None
    assert isinstance(captured["response_format"], ToolStrategy)
    result_model = captured["response_format"].schema
    assert issubclass(result_model, ProcessResult)
    assert result_model.__name__ == f"Submit_Result_{NODE_ID}"
    assert result_model.__name__ in tool_control_middleware.nudge_text
    assert result_model.__doc__ == (
        "Submit the final result for this graph node. Call this tool exactly "
        "once when the node's work is complete. A successful call terminates "
        "the node."
    )
    assert captured["checkpointer"] is runtime_executor.checkpointer
    assert captured["system_prompt"].startswith(
        workspace.executor_prompt_path.read_text(encoding="utf-8").rstrip()
        + "\n\n"
    )
    assert "# Runtime Agent Instructions" in captured["system_prompt"]
    assert "# Graph Node Execution" in captured["system_prompt"]
    assert f"Node ID: {NODE_ID}" in captured["system_prompt"]
    assert "call the provided `Submit_Result_*` tool exactly once" in captured["system_prompt"]
    assert captured["backend"].cwd == workspace.root.resolve()
    assert captured["backend"].virtual_mode is True
    assert captured["config"]["configurable"] == {
        "thread_id": f"{workspace.execution_id}:{NODE_ID}:1"
    }
    # Usage telemetry rides on the model handle, not on the invocation config.
    assert captured["config"]["callbacks"].handlers == []
    assert runtime_executor.current_usage is None
    assert captured["input"] == {"messages": ATTEMPT_MESSAGES}
    assert result == {"messages": ATTEMPT_MESSAGES}
    assert ATTEMPT_MESSAGES[0]["content"] not in captured["system_prompt"]
    assert spec.node_id == NODE_ID
    assert spec.node["category"] == "process"
    assert spec.graph_guidance == workspace.graph.graph_guidance


def test_native_filesystem_permissions_allow_only_declared_access(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)
    (workspace.resources_directory / "limits.csv").write_text(
        "limit\n",
        encoding="utf-8",
    )
    _, _, _, captured, _ = capture_attempt(
        monkeypatch,
        workspace,
    )
    middleware = FilesystemMiddleware(
        backend=captured["backend"],
        _permissions=captured["permissions"],
    )
    tools = {tool.name: tool for tool in middleware.tools}
    tool_runtime = runtime()

    for path in [
        "/memory.md",
        "/resources/limits.csv",
        "/audit/source-graph.json",
        "/audit/source-memory-template.json",
        "/audit/langgraph-checkpoints.sqlite",
        "/.agents/executor.md",
        "/.complete",
        "/request/files/case.md",
        "/node-history.json",
    ]:
        message = tools["read_file"].func(
            file_path=path,
            runtime=tool_runtime,
        )
        assert message.status == "error"
        assert "permission denied" in message.content

    # Generic reads/writes of memory.md are closed: ExecutorMemoryMiddleware
    # injects it into the system prompt once, and NodeResult.memory
    # (exercised in test_memory.py and test_runtime.py) is the only way to
    # change it.
    message = tools["edit_file"].func(
        file_path="/memory.md",
        old_string="## Agent working memory",
        new_string="## Agent working memory\n\nUpdated memory.",
        runtime=tool_runtime,
    )
    assert message.status == "error"
    assert "permission denied" in message.content

    denied_writes = [
        "/memory.md",
        "/resources/limits.csv",
        "/request/files/case.md",
        "/node-history.json",
        "/audit/source-graph.json",
        "/audit/langgraph-checkpoints.sqlite",
        "/.agents/executor.md",
        "/.complete",
        "/new-file.md",
    ]
    for path in denied_writes:
        message = tools["write_file"].func(
            file_path=path,
            content="Denied.\n",
            runtime=tool_runtime,
        )
        assert message.status == "error"
        assert "permission denied" in message.content


def test_backend_rejects_paths_outside_workspace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)
    _, _, _, captured, _ = capture_attempt(
        monkeypatch,
        workspace,
    )
    response = captured["backend"].download_files(["/../outside.txt"])[0]
    assert response.content is None
    assert response.error == "invalid_path"


def test_skill_names_mount_in_order_before_agent_creation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(
        tmp_path, skill_names=["graph", "overlay"]
    )
    monkeypatch.setattr(
        PolicyGraph,
        "skill_names",
        lambda *_: ["graph", "overlay"],
    )
    _, _, _, captured, _ = capture_attempt(monkeypatch, workspace)
    assert captured["skills"] == ["/skills"]
    assert not (workspace.root / "skills").exists()
    assert tuple(workspace.skills) == ("graph", "overlay")


def test_skill_name_uses_workspace_skill_registry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path, skill_names=["required"])
    monkeypatch.setattr(
        PolicyGraph,
        "skill_names",
        lambda *_: ["required"],
    )
    _, _, _, captured, _ = capture_attempt(monkeypatch, workspace)
    assert captured["skills"] == ["/skills"]
    response = captured["backend"].download_files(
        ["/skills/required/SKILL.md"]
    )[0]
    assert response.error is None
    assert b"name: required" in response.content


def test_node_backend_exposes_only_selected_package_skills(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(
        tmp_path,
        skill_names=["required", "unbound"],
        skill_extra_files={"required": {"scripts/helper.py": "VALUE = 1\n"}},
    )
    monkeypatch.setattr(
        PolicyGraph,
        "skill_names",
        lambda *_: ["required"],
    )
    _, _, _, captured, _ = capture_attempt(monkeypatch, workspace)

    entries = captured["backend"].ls("/skills").entries
    assert [entry["path"] for entry in entries] == ["/skills/required/"]
    middleware = FilesystemMiddleware(
        backend=captured["backend"],
        _permissions=captured["permissions"],
    )
    tools = {tool.name: tool for tool in middleware.tools}
    message = tools["read_file"].func(
        file_path="/skills/unbound/SKILL.md",
        runtime=runtime(),
    )
    assert message.status == "error"
    assert "permission denied" in message.content
    message = tools["read_file"].func(
        file_path="/skills/required/scripts/helper.py",
        runtime=runtime(),
    )
    assert message.status == "success"
    assert "VALUE = 1" in message.content
