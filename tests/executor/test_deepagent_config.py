import sqlite3
import shutil
from pathlib import Path
from typing import Any

import pytest
from deepagents.middleware.filesystem import FilesystemMiddleware
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolRuntime

import executor.agent.deepagent as deepagent_module
from executor.agent.deepagent import (
    DeepAgentConfigurationError,
    NodeExecutor,
)
from executor.graph import PolicyGraph
from executor.node import (
    NodeExecutionSpec,
    NodeExecutionSpecError,
    NodeResult,
)
from executor.request import (
    RequestDocument,
    RunRequest,
)
from executor.workspace import ExecutionWorkspace

ROOT = Path(__file__).resolve().parents[2]
POLICY_PACKAGE = ROOT / "fixtures" / "paystub"
NODE_ID = "check_1_1_side_by_side_template"
ATTEMPT_MESSAGES = [
    {
        "role": "user",
        "content": "Use the supplied case and transcript for this attempt.",
    }
]


def initialized_workspace(
    tmp_path: Path,
    policy_package: Path = POLICY_PACKAGE,
    skill_directories: dict[str, Path] | None = None,
) -> ExecutionWorkspace:
    graph = PolicyGraph.load(policy_package)
    inputs = tmp_path / "source-inputs"
    inputs.mkdir()
    (inputs / "case.md").write_text("Case evidence.\n", encoding="utf-8")
    return ExecutionWorkspace.initialize(
        execution_id="execution_001",
        workspace_store_root=tmp_path / "runtime",
        graph=graph,
        request=RunRequest(
            text="Use the supplied case.",
            documents=(
                RequestDocument(
                    name="case.md",
                    media_type="text/markdown",
                    value=inputs / "case.md",
                ),
            ),
            retain_documents=True,
        ),
        skill_directories=skill_directories,
    )


def create_skill(
    directory: Path,
    name: str,
    *,
    version: str | None = None,
) -> Path:
    directory.mkdir(parents=True)
    metadata = "" if version is None else f'metadata:\n  version: "{version}"\n'
    (directory / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {name} test skill.\n"
        f"{metadata}---\n",
        encoding="utf-8",
    )
    return directory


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


def capture_attempt(
    monkeypatch: pytest.MonkeyPatch,
    workspace: ExecutionWorkspace,
    *,
    node_id: str = NODE_ID,
    attempt: int = 1,
) -> tuple[
    NodeExecutor,
    NodeExecutionSpec,
    Any,
    dict[str, Any],
    tuple[str, Any],
]:
    captured: dict[str, Any] = {}
    registered: list[tuple[str, Any]] = []

    def factory(**kwargs: Any) -> RunnableLambda:
        captured.update(kwargs)

        def invoke(value: Any, config: dict[str, Any]) -> Any:
            captured["input"] = value
            captured["config"] = config
            return value

        return RunnableLambda(invoke)

    monkeypatch.setattr(
        deepagent_module,
        "register_harness_profile",
        lambda key, profile: registered.append((key, profile)),
    )
    monkeypatch.setattr(deepagent_module, "create_deep_agent", factory)
    runtime = NodeExecutor(
        workspace=workspace,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    )
    node = NodeExecutionSpec(workspace=workspace, node_id=node_id)
    result = runtime.run_attempt(
        node=node,
        attempt=attempt,
        messages=ATTEMPT_MESSAGES,
    )
    return runtime, node, result, captured, registered[0]


def test_agent_construction_uses_native_bounded_configuration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)
    runtime, node, result, captured, registered = capture_attempt(
        monkeypatch,
        workspace,
    )
    profile_key, profile = registered
    assert profile_key == "test-provider:test-model"
    assert profile.excluded_tools == frozenset({"execute"})
    assert profile.general_purpose_subagent.enabled is False
    assert [tool.name for tool in captured["tools"]] == [
        "list_request_documents",
        "read_request_document",
    ]
    assert captured["subagents"] == []
    assert captured["memory"] == ["/memory.md"]
    assert captured["skills"] is None
    assert captured["response_format"] is NodeResult
    assert captured["checkpointer"] is runtime.checkpointer
    assert captured["system_prompt"].startswith(
        workspace.executor_prompt_path.read_text(encoding="utf-8").rstrip()
        + "\n\n"
    )
    assert "# Runtime Agent Instructions" in captured["system_prompt"]
    assert "# Graph Node Execution" in captured["system_prompt"]
    assert f"Node ID: {NODE_ID}" in captured["system_prompt"]
    assert captured["backend"].cwd == workspace.root.resolve()
    assert captured["backend"].virtual_mode is True
    assert captured["config"]["configurable"] == {
        "thread_id": f"execution_001:{NODE_ID}:1"
    }
    assert len(captured["config"]["callbacks"].handlers) == 1
    assert runtime.current_usage is None
    assert captured["input"] == {"messages": ATTEMPT_MESSAGES}
    assert result == {"messages": ATTEMPT_MESSAGES}
    assert ATTEMPT_MESSAGES[0]["content"] not in captured["system_prompt"]
    assert node.node_id == NODE_ID
    assert node.node["category"] == "process"
    assert node.graph_guidance == workspace.graph.graph_guidance


def test_sequential_nodes_receive_their_own_instruction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)
    prompts: list[str] = []

    def factory(**kwargs: Any) -> RunnableLambda:
        prompts.append(kwargs["system_prompt"])
        return RunnableLambda(lambda value: value)

    monkeypatch.setattr(
        deepagent_module,
        "register_harness_profile",
        lambda *_: None,
    )
    monkeypatch.setattr(deepagent_module, "create_deep_agent", factory)
    monkeypatch.setattr(deepagent_module, "id", lambda _: 1, raising=False)
    executor = NodeExecutor(
        workspace=workspace,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    )
    first_node_id = NODE_ID
    second_node_id = workspace.graph.node(first_node_id)["next"][0]

    for node_id in [first_node_id, second_node_id]:
        executor.run_attempt(
            node=NodeExecutionSpec(workspace=workspace, node_id=node_id),
            attempt=1,
            messages=ATTEMPT_MESSAGES,
        )

    assert f"Node ID: {first_node_id}" in prompts[0]
    assert f"Node ID: {second_node_id}" in prompts[1]
    assert f"Node ID: {first_node_id}" not in prompts[1]


def test_node_execution_spec_rejects_unknown_node(tmp_path: Path) -> None:
    workspace = initialized_workspace(tmp_path)
    with pytest.raises(NodeExecutionSpecError, match="does not exist"):
        NodeExecutionSpec(workspace=workspace, node_id="missing_node")


@pytest.mark.parametrize("model", [None, object(), "model-id"])
def test_model_must_be_chat_model(
    tmp_path: Path,
    model: Any,
) -> None:
    workspace = initialized_workspace(tmp_path)
    with pytest.raises(DeepAgentConfigurationError, match="model must"):
        NodeExecutor(
            workspace=workspace,
            model=model,
            profile_key="test-provider:test-model",
            checkpointer=InMemorySaver(),
        )


def test_preconfigured_chat_model_is_passed_to_deep_agents(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)
    model = FakeMessagesListChatModel(responses=[])
    captured: dict[str, Any] = {}

    monkeypatch.setattr(
        deepagent_module,
        "register_harness_profile",
        lambda *_: None,
    )
    monkeypatch.setattr(
        deepagent_module,
        "create_deep_agent",
        lambda **kwargs: captured.update(kwargs)
        or RunnableLambda(lambda value: value),
    )
    executor = NodeExecutor(
        workspace=workspace,
        model=model,
        profile_key="test-provider",
        checkpointer=InMemorySaver(),
    )

    executor.run_attempt(
        node=NodeExecutionSpec(workspace=workspace, node_id=NODE_ID),
        attempt=1,
        messages=ATTEMPT_MESSAGES,
    )

    assert captured["model"] is model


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

    for path in ["/resources/limits.csv", "/memory.md", "/node-history.json"]:
        message = tools["read_file"].func(
            file_path=path,
            runtime=tool_runtime,
        )
        assert message.status == "success"

    for path in [
        "/audit/source-graph.json",
        "/audit/source-memory-template.md",
        "/audit/langgraph-checkpoints.sqlite",
        "/.agents/executor.md",
        "/.complete",
        "/request/files/case.md",
    ]:
        message = tools["read_file"].func(
            file_path=path,
            runtime=tool_runtime,
        )
        assert message.status == "error"
        assert "permission denied" in message.content

    message = tools["edit_file"].func(
        file_path="/memory.md",
        old_string="## Agent working memory",
        new_string="## Agent working memory\n\nUpdated memory.",
        runtime=tool_runtime,
    )
    assert message.status == "success"
    assert "Updated memory." in workspace.memory_path.read_text(
        encoding="utf-8"
    )

    denied_writes = [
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


def test_skill_bindings_merge_in_order_before_agent_creation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph_source = tmp_path / "graph-source"
    overlay_source = tmp_path / "overlay-source"
    create_skill(graph_source / "graph", "graph")
    create_skill(overlay_source / "overlay", "overlay")
    workspace = initialized_workspace(
        tmp_path,
        skill_directories={
            "skill://graph@1": graph_source,
            "skill://overlay@1": overlay_source,
        },
    )
    monkeypatch.setattr(
        PolicyGraph,
        "skill_bindings",
        lambda *_: [
            {"ref": "skill://graph@1"},
            {"ref": "skill://overlay@1"},
        ],
    )
    _, _, _, captured, _ = capture_attempt(monkeypatch, workspace)
    assert captured["skills"] == ["/skills"]
    assert not (workspace.root / "skills").exists()
    assert (graph_source / "graph" / "SKILL.md").is_file()
    assert (overlay_source / "overlay" / "SKILL.md").is_file()


def test_skill_binding_uses_policy_package_skills_by_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package = shutil.copytree(POLICY_PACKAGE, tmp_path / "policy-package")
    create_skill(package / "skills" / "required", "required")
    workspace = initialized_workspace(tmp_path, package)
    monkeypatch.setattr(
        PolicyGraph,
        "skill_bindings",
        lambda *_: [{"ref": "skill://required@1"}],
    )
    _, _, _, captured, _ = capture_attempt(monkeypatch, workspace)
    assert captured["skills"] == ["/skills"]
    response = captured["backend"].download_files(
        ["/skills/required/SKILL.md"]
    )[0]
    assert response.error is None
    assert b"name: required" in response.content


def test_node_backend_exposes_only_bound_package_skills(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package = shutil.copytree(POLICY_PACKAGE, tmp_path / "policy-package")
    required = create_skill(package / "skills" / "required", "required")
    scripts = required / "scripts"
    scripts.mkdir()
    (scripts / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    create_skill(package / "skills" / "unbound", "unbound")
    workspace = initialized_workspace(tmp_path, package)
    monkeypatch.setattr(
        PolicyGraph,
        "skill_bindings",
        lambda *_: [{"ref": "skill://required@1"}],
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


def test_skill_version_is_checked_only_when_declared(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package = shutil.copytree(POLICY_PACKAGE, tmp_path / "policy-package")
    create_skill(
        package / "skills" / "versioned",
        "versioned",
        version="1.2.0",
    )
    workspace = initialized_workspace(tmp_path, package)
    monkeypatch.setattr(
        PolicyGraph,
        "skill_bindings",
        lambda *_: [{"ref": "skill://versioned@1.2.0"}],
    )
    NodeExecutionSpec(workspace=workspace, node_id=NODE_ID)

    monkeypatch.setattr(
        PolicyGraph,
        "skill_bindings",
        lambda *_: [{"ref": "skill://versioned@2.0.0"}],
    )
    with pytest.raises(NodeExecutionSpecError, match="version mismatch"):
        NodeExecutionSpec(workspace=workspace, node_id=NODE_ID)


def test_configured_sqlite_checkpointer_persists_raw_attempt_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)

    def factory(*, checkpointer: Any, **_: Any) -> Any:
        graph = StateGraph(dict)
        graph.add_node("echo", lambda state: state)
        graph.add_edge(START, "echo")
        return graph.compile(checkpointer=checkpointer)

    monkeypatch.setattr(deepagent_module, "create_deep_agent", factory)
    monkeypatch.setattr(
        deepagent_module,
        "register_harness_profile",
        lambda *_: None,
    )
    executor = NodeExecutor(
        workspace=workspace,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=SqliteSaver(
            sqlite3.connect(
                workspace.raw_checkpoints_path,
                check_same_thread=False,
            )
        ),
    )
    executor.run_attempt(
        node=NodeExecutionSpec(workspace=workspace, node_id=NODE_ID),
        attempt=1,
        messages=ATTEMPT_MESSAGES,
    )

    assert workspace.raw_checkpoints_path.is_file()
    assert executor.has_attempt_checkpoint(NODE_ID, 1)
    thread_config = {
        "configurable": {
            "thread_id": f"{workspace.execution_id}:{NODE_ID}:1"
        }
    }
    with SqliteSaver.from_conn_string(
        str(workspace.raw_checkpoints_path)
    ) as checkpointer:
        assert list(checkpointer.list(thread_config))


def test_unresolved_workspace_skill_fails_before_agent_creation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)
    monkeypatch.setattr(
        PolicyGraph,
        "skill_bindings",
        lambda *_: [{"ref": "skill://required@1"}],
    )
    calls = 0

    def factory(**_: Any) -> RunnableLambda:
        nonlocal calls
        calls += 1
        return RunnableLambda(lambda value: value)

    monkeypatch.setattr(
        deepagent_module,
        "register_harness_profile",
        lambda *_: None,
    )
    monkeypatch.setattr(deepagent_module, "create_deep_agent", factory)

    with pytest.raises(NodeExecutionSpecError, match="Configured skill"):
        NodeExecutionSpec(
            workspace=workspace,
            node_id=NODE_ID,
        )
    assert calls == 0


def test_retry_builds_fresh_agent_and_reloads_current_memory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)
    created_agents: list[RunnableLambda] = []
    loaded_memory: list[str] = []
    invocation_configs: list[dict[str, Any]] = []

    def factory(**kwargs: Any) -> RunnableLambda:
        response = kwargs["backend"].download_files(kwargs["memory"])[0]
        loaded_memory.append(response.content.decode("utf-8"))

        def invoke(value: Any, config: dict[str, Any]) -> Any:
            invocation_configs.append(config)
            return value

        agent = RunnableLambda(invoke)
        created_agents.append(agent)
        return agent

    registered: list[str] = []
    monkeypatch.setattr(
        deepagent_module,
        "register_harness_profile",
        lambda key, _: registered.append(key),
    )
    monkeypatch.setattr(deepagent_module, "create_deep_agent", factory)
    runtime = NodeExecutor(
        workspace=workspace,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    )
    node = NodeExecutionSpec(workspace=workspace, node_id=NODE_ID)

    def invoke_attempt(attempt: int) -> Any:
        return runtime.run_attempt(
            node=node,
            attempt=attempt,
            messages=ATTEMPT_MESSAGES,
        )

    first = invoke_attempt(1)
    workspace.memory_path.write_text("Current retry memory.\n", encoding="utf-8")
    second = invoke_attempt(2)
    assert created_agents[0] is not created_agents[1]
    assert "Current retry memory." not in loaded_memory[0]
    assert loaded_memory[1].splitlines() == ["Current retry memory."]
    assert first == second == {"messages": ATTEMPT_MESSAGES}
    assert invocation_configs[0] != invocation_configs[1]
    assert registered == ["test-provider:test-model"]


def test_executor_prompt_contains_stable_contract() -> None:
    text = (
        ROOT / "src" / "executor" / "guidance" / "executor.md"
    ).read_text(encoding="utf-8")
    required = [
        "Execute only the current graph node",
        "Do not inspect the original policy",
        "Do not continue to another graph node",
        "Do not retry autonomously",
        "Do not invent missing evidence",
        'reason_codes: ["missing_input"]',
        "Match variables by meaning and scope",
        "Do not copy node history into `memory.md`",
        "Do not read files under `/audit`",
        "For Decide nodes, return exactly one allowed outcome",
        "Never return a next-node ID",
    ]
    assert all(rule in text for rule in required)
