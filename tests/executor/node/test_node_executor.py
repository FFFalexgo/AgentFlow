"""NodeExecutor construction and attempt lifecycle (src/executor/node/node_executor.py).

Uses the default "deepagent" builder to observe behavior; deepagent-specific
construction details (harness profile, permissions, skills, backend) live in
test_deepagent_builder.py instead.
"""

import sqlite3
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain.agents.middleware.types import AgentState
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import START, StateGraph

import executor.agent.deepagent.builder as deepagent_module
import executor.node.node_executor as node_executor_module
import executor.tool.tool_cache as tool_cache_module
from executor.graph import PolicyGraph
from executor.middleware.document import DocumentMiddleware
from executor.node import (
    AgentConfigurationError,
    NodeExecutionSpec,
    NodeExecutionSpecError,
    NodeExecutor,
)
from executor.agent.deepagent.harness import harness_profile_key
from executor.request import RequestDocument, RunRequest
from executor.runtime import create_coordinator
from executor.settings import ExecutorConfigurationError, TrackingSettings
from executor.tool.tool_cache import ToolCache
from executor.tool.tool_utils import ToolConfig, tool_config_of
from executor.workspace import ExecutionWorkspace
from provider import ModelHandle, ModelMetadata
from tests.executor.runtime_helpers import create_workspace, node
from tests.session_helpers import model_session

NODE_ID = "process_a"
SECOND_NODE_ID = "process_b"
ATTEMPT_MESSAGES = [
    {
        "role": "user",
        "content": "Use the supplied case and transcript for this attempt.",
    }
]

TOOLS_MODULE = '''
from langchain_core.tools import tool


@tool("noop")
def noop() -> str:
    """Do nothing."""

    return "ok"
'''

MATH_TOOLS_MODULE = '''
from langchain_core.tools import tool


@tool("double")
def double(value: float) -> float:
    """Double a number."""

    return value * 2


@tool("shout")
def shout(text: str) -> str:
    """Uppercase some text."""

    return text.upper()
'''


def model_handle(model: Any = None) -> ModelHandle:
    """Wrap a fake chat model in a provider handle for run_attempt."""

    return ModelHandle(
        model or FakeMessagesListChatModel(responses=[]),
        ModelMetadata(alias=None, model_id="test-model", provider="bedrock", parameters={}, region=None),
    )


def initialized_workspace(
    tmp_path: Path,
    *,
    skill_names: Sequence[str] = (),
    skill_extra_files: dict[str, dict[str, str]] | None = None,
) -> ExecutionWorkspace:
    inputs = tmp_path / "source-inputs"
    inputs.mkdir()
    (inputs / "case.md").write_text("Case evidence.\n", encoding="utf-8")
    workspace, _ = create_workspace(
        tmp_path,
        entries=[NODE_ID],
        nodes={
            NODE_ID: node("process", next_nodes=[SECOND_NODE_ID]),
            SECOND_NODE_ID: node("process"),
        },
        skill_names=skill_names,
        skill_extra_files=skill_extra_files,
        request=RunRequest(
            text="Use the supplied case.",
            documents=(
                RequestDocument(
                    name="case.md",
                    media_type="text/markdown",
                    value=inputs / "case.md",
                ),
            ),
        ),
    )
    return workspace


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
    """Run one attempt and return the kwargs the deepagent builder received.

    Shared by this file and test_deepagent_builder.py, since NodeExecutor
    always dispatches through a builder module to construct its agent.
    """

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
    executor = NodeExecutor(workspace=workspace, checkpointer=InMemorySaver())
    spec = NodeExecutionSpec(workspace=workspace, node_id=node_id)
    result = executor.run_attempt(
        node=spec,
        attempt=attempt,
        handle=model_handle(),
        messages=ATTEMPT_MESSAGES,
    )
    return executor, spec, result, captured, registered[0]


def test_node_execution_spec_rejects_unknown_node(tmp_path: Path) -> None:
    workspace = initialized_workspace(tmp_path)
    with pytest.raises(NodeExecutionSpecError, match="does not exist"):
        NodeExecutionSpec(workspace=workspace, node_id="missing_node")


def test_tool_cache_resolves_from_package_without_copies(
    tmp_path: Path,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=[NODE_ID],
        nodes={NODE_ID: node("process")},
        node_local_tools={NODE_ID: ["tools/runtime_tools.py:noop"]},
        tools_module=TOOLS_MODULE,
        copy_graph_files=False,
    )

    assert not (workspace.audit_directory / "tools").exists()
    tools = ToolCache(workspace.source_root).local_tools(
        workspace.graph.node_local_tools(NODE_ID)
    )

    assert [tool.name for tool in tools] == ["noop"]


def test_node_tools_carry_their_overlay_config_without_leaking_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reference = "tools/runtime_tools.py:noop"
    workspace, _ = create_workspace(
        tmp_path,
        entries=[NODE_ID],
        nodes={NODE_ID: node("process")},
        node_local_tools={NODE_ID: [{"tool_reference": reference, "max_call_cnt": 2}]},
        tools_module=TOOLS_MODULE,
    )
    (plain,) = ToolCache(workspace.source_root).local_tools(workspace.graph.node_local_tools(NODE_ID))
    captured = capture_attempt(monkeypatch, workspace)[3]
    (configured,) = [t for t in captured["tools"] if t.name == "noop"]

    assert tool_config_of(configured) == ToolConfig(reference, max_call_cnt=2)
    assert tool_config_of(plain) is None


def test_model_backed_node_requires_a_handle(tmp_path: Path) -> None:
    workspace = initialized_workspace(tmp_path)
    executor = NodeExecutor(workspace=workspace, checkpointer=InMemorySaver())

    with pytest.raises(AgentConfigurationError, match="needs a model handle"):
        executor.run_attempt(
            node=NodeExecutionSpec(workspace=workspace, node_id=NODE_ID),
            attempt=1,
            handle=None,
            messages=ATTEMPT_MESSAGES,
        )
    assert executor.current_agent_record is None
    assert executor.current_usage is None


def test_unresolved_workspace_skill_fails_before_agent_creation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)
    monkeypatch.setattr(
        PolicyGraph,
        "skill_names",
        lambda *_: ["required"],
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

    with pytest.raises(NodeExecutionSpecError, match="unavailable: required"):
        NodeExecutionSpec(
            workspace=workspace,
            node_id=NODE_ID,
        )
    assert calls == 0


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
    executor = NodeExecutor(workspace=workspace, checkpointer=InMemorySaver())

    for node_id in [NODE_ID, SECOND_NODE_ID]:
        executor.run_attempt(
            node=NodeExecutionSpec(workspace=workspace, node_id=node_id),
            attempt=1,
            handle=model_handle(),
            messages=ATTEMPT_MESSAGES,
        )

    assert f"Node ID: {NODE_ID}" in prompts[0]
    assert f"Node ID: {SECOND_NODE_ID}" in prompts[1]
    assert f"Node ID: {NODE_ID}" not in prompts[1]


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
    executor = NodeExecutor(workspace=workspace, checkpointer=InMemorySaver())

    executor.run_attempt(
        node=NodeExecutionSpec(workspace=workspace, node_id=NODE_ID),
        attempt=1,
        handle=model_handle(model),
        messages=ATTEMPT_MESSAGES,
    )

    assert captured["model"] is model


@pytest.mark.parametrize("configured_model", [None, "alternate"])
def test_node_model_config_resolves_its_model_and_harness_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    configured_model: str | None,
) -> None:
    workspace = initialized_workspace(tmp_path)
    default_model = FakeMessagesListChatModel(responses=[])
    alternate_model = FakeMessagesListChatModel(responses=[])
    selected_model = alternate_model if configured_model else default_model
    captured: dict[str, Any] = {}
    registered_profiles: list[str] = []

    monkeypatch.setattr(
        PolicyGraph,
        "node_model_config",
        lambda *_: {"model": configured_model} if configured_model else None,
    )
    monkeypatch.setattr(
        deepagent_module,
        "register_harness_profile",
        lambda profile, _: registered_profiles.append(profile),
    )
    monkeypatch.setattr(
        deepagent_module,
        "create_deep_agent",
        lambda **kwargs: captured.update(kwargs)
        or RunnableLambda(lambda value: value),
    )
    with model_session(
        monkeypatch, default_model, models={"alternate": alternate_model}
    ) as session:
        execution = create_coordinator(
            workspace=workspace,
            provider_session=session,
            checkpointer=InMemorySaver(),
        )
        execution.step()

    assert captured["model"] is selected_model
    assert registered_profiles == [harness_profile_key(selected_model)]
    assert execution.node_executor.current_agent_record["model_id"] == (
        configured_model or "agent"
    )


def test_no_llm_node_runs_without_a_handle(tmp_path: Path) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=[NODE_ID],
        nodes={NODE_ID: node("process")},
        node_agent_types={NODE_ID: "no_llm"},
    )
    executor = NodeExecutor(workspace=workspace, checkpointer=InMemorySaver())

    executor.run_attempt(
        node=NodeExecutionSpec(workspace=workspace, node_id=NODE_ID),
        attempt=1,
        handle=None,
        messages=ATTEMPT_MESSAGES,
    )

    assert executor.current_agent_record is None
    assert executor.current_usage is None


@pytest.mark.parametrize("tracking_enabled", [False, True])
def test_selected_model_survives_tool_and_output_retries(
    tmp_path, scripted_model_provider, tracking_enabled,
):
    provider, responses, models = scripted_model_provider
    workspace, _ = create_workspace(
        tmp_path, entries=["check"], nodes={"check": node("process")},
        node_local_tools={"check": ["tools/runtime_tools.py:noop"]},
        tools_module=TOOLS_MODULE,
    )
    responses["selected"] = [
        response.model_copy(update={"response_metadata": {"model_usage": {
            "input_tokens": 2, "output_tokens": 1,
        }}}) for response in [
            AIMessage(content="", tool_calls=[{"name": "noop", "args": {}, "id": "domain-call"}]),
            AIMessage("prose nudge"),
            AIMessage(content="", tool_calls=[{"name": "Submit_Result_check", "args": {"unexpected": "field"}, "id": "invalid"}]),
            AIMessage(content="", tool_calls=[{
                "name": "Submit_Result_check", "args": {}, "id": "valid",
            }]),
        ]
    ]
    with provider.open() as session:
        execution = create_coordinator(
            workspace=workspace, provider_session=session, checkpointer=InMemorySaver(),
            tracking=TrackingSettings(usage=tracking_enabled, trajectory=tracking_enabled),
        )
        assert execution.run() == "completed"
    entry = workspace.history.entries[0]
    assert entry["agent_record"]["model_id"] == "selected"
    model = models["selected"][0]
    assert len(model._contexts) == 4
    assert "domain-call" in str(model._contexts[-1])
    assert "invalid" in str(model._contexts[-1])
    if tracking_enabled:
        assert entry["usage"]["input_tokens"] == 8
        assert len(entry["trajectory"]["turns"]) == 4
    else:
        assert "trajectory" not in entry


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
        handle=model_handle(),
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


def test_latest_attempt_messages_recovers_after_invocation_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An exception raised mid-invocation (e.g. a recursion-limit failure)
    still leaves the last checkpointed messages recoverable."""

    workspace = initialized_workspace(tmp_path)

    def echo(state: dict[str, Any]) -> dict[str, Any]:
        return {
            "messages": [
                {"role": "assistant", "content": "recorded before failure"}
            ]
        }

    def boom(state: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("simulated invocation failure")

    def factory(*, checkpointer: Any, **_: Any) -> Any:
        graph = StateGraph(AgentState)
        graph.add_node("echo", echo)
        graph.add_node("boom", boom)
        graph.add_edge(START, "echo")
        graph.add_edge("echo", "boom")
        return graph.compile(checkpointer=checkpointer)

    monkeypatch.setattr(deepagent_module, "create_deep_agent", factory)
    monkeypatch.setattr(
        deepagent_module,
        "register_harness_profile",
        lambda *_: None,
    )
    executor = NodeExecutor(
        workspace=workspace,
        checkpointer=SqliteSaver(
            sqlite3.connect(
                workspace.raw_checkpoints_path,
                check_same_thread=False,
            )
        ),
    )

    with pytest.raises(RuntimeError, match="simulated invocation failure"):
        executor.run_attempt(
            node=NodeExecutionSpec(workspace=workspace, node_id=NODE_ID),
            attempt=1,
            handle=model_handle(),
            messages=ATTEMPT_MESSAGES,
        )

    recovered = executor.latest_attempt_messages(NODE_ID, 1)
    assert recovered
    assert recovered[-1].content == "recorded before failure"
    assert executor.latest_attempt_messages(NODE_ID, 2) == []


def test_latest_attempt_messages_recovers_historical_message_writes(
    tmp_path: Path,
) -> None:
    workspace = initialized_workspace(tmp_path)
    checkpoints = [
        SimpleNamespace(
            checkpoint={"channel_values": {}},
            pending_writes=[
                (
                    "newer-task",
                    "messages",
                    [AIMessage(content="latest response")],
                )
            ],
        ),
        SimpleNamespace(
            checkpoint={"channel_values": {}},
            pending_writes=[
                (
                    "older-task",
                    "messages",
                    [HumanMessage(content="initial request")],
                )
            ],
        ),
    ]

    class PendingWriteCheckpointer:
        def list(self, *_: Any, **__: Any) -> Any:
            return iter(checkpoints)

    executor = NodeExecutor(
        workspace=workspace,
        checkpointer=PendingWriteCheckpointer(),  # type: ignore[arg-type]
    )

    recovered = executor.latest_attempt_messages(NODE_ID, 1)

    assert [message.content for message in recovered] == [
        "initial request",
        "latest response",
    ]


def test_retry_builds_fresh_agent_and_reloads_current_memory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)
    created_agents: list[RunnableLambda] = []
    loaded_memory: list[str] = []
    invocation_configs: list[dict[str, Any]] = []

    def factory(**kwargs: Any) -> RunnableLambda:
        memory_middleware = kwargs["middleware"][0]
        loaded_memory.append(memory_middleware.store.read().serialize("md"))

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
    executor = NodeExecutor(workspace=workspace, checkpointer=InMemorySaver())
    spec = NodeExecutionSpec(workspace=workspace, node_id=NODE_ID)
    handle = model_handle()

    def invoke_attempt(attempt: int) -> Any:
        return executor.run_attempt(
            node=spec,
            attempt=attempt,
            handle=handle,
            messages=ATTEMPT_MESSAGES,
        )

    first = invoke_attempt(1)
    # Update memory through the same store the agent will read, mirroring a
    # memory delta applied for a prior attempt.
    store = workspace.memory_store
    store.write(
        store.read().model_copy(update={"notes": "Current retry memory."})
    )
    second = invoke_attempt(2)
    assert created_agents[0] is not created_agents[1]
    assert "Current retry memory." not in loaded_memory[0]
    assert "Current retry memory." in loaded_memory[1]
    assert first == second == {"messages": ATTEMPT_MESSAGES}
    assert invocation_configs[0] != invocation_configs[1]
    assert set(registered) == {harness_profile_key(handle.model)}


def test_node_without_configured_tools_gets_none(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["plain"],
        nodes={"plain": node("process")},
    )
    captured = capture_attempt(monkeypatch, workspace, node_id="plain")[3]
    # create_workspace's default resources/case.txt always yields these two
    # built-in request-document tools; a node with no configured tools gets
    # nothing beyond them.
    assert captured["tools"] == []
    document_middleware = next(
        middleware
        for middleware in captured["middleware"]
        if isinstance(middleware, DocumentMiddleware)
    )
    assert [tool.name for tool in document_middleware.tools] == [
        "list_request_documents",
        "read_request_document",
    ]


def test_node_configured_tool_is_loaded_and_invocable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["with_tool"],
        nodes={"with_tool": node("process")},
        node_local_tools={"with_tool": ["tools/runtime_tools.py:double"]},
        tools_module=MATH_TOOLS_MODULE,
    )
    captured = capture_attempt(monkeypatch, workspace, node_id="with_tool")[3]
    tools = {tool.name: tool for tool in captured["tools"]}
    assert "double" in tools
    assert tools["double"].invoke({"value": 21}) == 42


def test_node_tools_return_malformed_arguments_as_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["with_tool"],
        nodes={"with_tool": node("process")},
        node_local_tools={"with_tool": ["tools/runtime_tools.py:double"]},
        tools_module=MATH_TOOLS_MODULE,
    )
    captured = capture_attempt(monkeypatch, workspace, node_id="with_tool")[3]
    # Every tool handed to the builder, built-ins included, must report a bad
    # call as a tool result instead of raising out of agent.invoke().
    assert captured["tools"]
    for tool in captured["tools"]:
        assert callable(tool.handle_validation_error), tool.name
    double = {tool.name: tool for tool in captured["tools"]}["double"]
    assert double.invoke({}).startswith("ERROR: ")


def test_node_with_multiple_configured_tools_gets_all_of_them(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["with_tools"],
        nodes={"with_tools": node("process")},
        node_local_tools={
            "with_tools": [
                "tools/runtime_tools.py:double",
                "tools/runtime_tools.py:shout",
            ]
        },
        tools_module=MATH_TOOLS_MODULE,
    )
    captured = capture_attempt(monkeypatch, workspace, node_id="with_tools")[3]
    tools = {tool.name: tool for tool in captured["tools"]}
    assert {"double", "shout"} <= set(tools)
    assert tools["shout"].invoke({"text": "hi"}) == "HI"


def test_node_configured_mcp_tool_reaches_the_agent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["with_tool"],
        nodes={"with_tool": node("process")},
        node_mcp_tools={"with_tool": ["paystub:compute_net_pay"]},
    )
    loaded: list[tuple[tuple[str, ...], dict[str, str]]] = []

    @tool("compute_net_pay")
    def compute_net_pay() -> str:
        """Stand-in for the server-side tool."""

        return "ok"

    def fake_load_mcp_tools(references: tuple[str, ...], servers: dict[str, str]) -> Any:
        loaded.append((references, servers))
        return [compute_net_pay]

    monkeypatch.setattr(tool_cache_module, "load_mcp_tools", fake_load_mcp_tools)
    monkeypatch.setattr(
        tool_cache_module, "load_mcp_servers", lambda _: {"paystub": "http://127.0.0.1:1/mcp"}
    )
    captured = capture_attempt(monkeypatch, workspace, node_id="with_tool")[3]
    assert [tool.name for tool in captured["tools"]] == ["compute_net_pay"]
    assert loaded == [(("paystub:compute_net_pay",), {"paystub": "http://127.0.0.1:1/mcp"})]


def test_node_tools_are_loaded_once_per_executor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["with_tool"],
        nodes={"with_tool": node("process")},
        node_mcp_tools={"with_tool": ["paystub:compute_net_pay"]},
    )
    loads: list[tuple[str, ...]] = []

    @tool("compute_net_pay")
    def compute_net_pay() -> str:
        """Stand-in for the server-side tool."""

        return "ok"

    def fake_load_mcp_tools(references: tuple[str, ...], servers: dict[str, str]) -> Any:
        loads.append(references)
        return [compute_net_pay]

    monkeypatch.setattr(tool_cache_module, "load_mcp_tools", fake_load_mcp_tools)
    monkeypatch.setattr(
        tool_cache_module, "load_mcp_servers", lambda _: {"paystub": "http://127.0.0.1:1/mcp"}
    )
    executor, spec, *_ = capture_attempt(monkeypatch, workspace, node_id="with_tool")
    executor.run_attempt(node=spec, attempt=2, handle=model_handle(), messages=ATTEMPT_MESSAGES)
    assert loads == [("paystub:compute_net_pay",)]


def test_mcp_tool_with_unknown_server_is_a_configuration_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["with_tool"],
        nodes={"with_tool": node("process")},
        node_mcp_tools={"with_tool": ["paystub:compute_net_pay"]},
    )
    monkeypatch.setattr(
        tool_cache_module, "load_mcp_servers", lambda _: {"calc": "http://127.0.0.1:1/mcp"}
    )
    with pytest.raises(AgentConfigurationError, match="Unknown MCP server 'paystub'"):
        capture_attempt(monkeypatch, workspace, node_id="with_tool")


def test_mcp_tool_without_server_config_fails_to_load(tmp_path: Path) -> None:
    cache = ToolCache(tmp_path, mcp_config=tmp_path / "missing.toml")
    with pytest.raises(ExecutorConfigurationError, match="Cannot read MCP server config"):
        cache.mcp_tools(["paystub:compute_net_pay"])
