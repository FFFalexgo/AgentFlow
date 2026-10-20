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
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import START, StateGraph

import executor.agent.deepagent.builder as deepagent_module
from executor.graph import PolicyGraph
from executor.node import (
    AgentConfigurationError,
    NodeExecutionSpec,
    NodeExecutionSpecError,
    NodeExecutor,
    load_node_tools,
)
from executor.request import RequestDocument, RunRequest
from executor.workspace import ExecutionWorkspace
from tests.executor.runtime_helpers import create_workspace, node

ROOT = Path(__file__).resolve().parents[3]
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
    executor = NodeExecutor(
        workspace=workspace,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    )
    spec = NodeExecutionSpec(workspace=workspace, node_id=node_id)
    result = executor.run_attempt(
        node=spec,
        attempt=attempt,
        messages=ATTEMPT_MESSAGES,
    )
    return executor, spec, result, captured, registered[0]


def test_node_execution_spec_rejects_unknown_node(tmp_path: Path) -> None:
    workspace = initialized_workspace(tmp_path)
    with pytest.raises(NodeExecutionSpecError, match="does not exist"):
        NodeExecutionSpec(workspace=workspace, node_id="missing_node")


def test_load_node_tools_resolves_from_package_without_copies(
    tmp_path: Path,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=[NODE_ID],
        nodes={NODE_ID: node("process")},
        node_tools={NODE_ID: ["tools/runtime_tools.py:noop"]},
        tools_module=TOOLS_MODULE,
        copy_graph_files=False,
    )

    assert not (workspace.audit_directory / "tools").exists()
    tools = load_node_tools(
        workspace.source_root, workspace.graph.node_tools(NODE_ID)
    )

    assert [tool.name for tool in tools] == ["noop"]


@pytest.mark.parametrize("model", [None, object(), "model-id"])
def test_model_must_be_chat_model(
    tmp_path: Path,
    model: Any,
) -> None:
    workspace = initialized_workspace(tmp_path)
    with pytest.raises(AgentConfigurationError, match="model must"):
        NodeExecutor(
            workspace=workspace,
            model=model,
            profile_key="test-provider:test-model",
            checkpointer=InMemorySaver(),
        )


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
    executor = NodeExecutor(
        workspace=workspace,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    )

    for node_id in [NODE_ID, SECOND_NODE_ID]:
        executor.run_attempt(
            node=NodeExecutionSpec(workspace=workspace, node_id=node_id),
            attempt=1,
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
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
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
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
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
    executor = NodeExecutor(
        workspace=workspace,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    )
    spec = NodeExecutionSpec(workspace=workspace, node_id=NODE_ID)

    def invoke_attempt(attempt: int) -> Any:
        return executor.run_attempt(
            node=spec,
            attempt=attempt,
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
    assert registered == ["test-provider:test-model"]


def test_executor_prompt_contains_stable_contract() -> None:
    text = (
        ROOT / "src" / "executor" / "prompt" / "executor.md"
    ).read_text(encoding="utf-8")
    required = [
        "Treat the supplied node prompt, result requirement, category, and allowed outcomes as authoritative",
        "Apply supplied graph-wide and node-specific human guidance additively",
        "Use a todo or planning tool only for multiple distinct sub-findings",
        "Do not invent missing evidence",
        'reason_codes: ["missing_input"]',
        "Match variables by meaning and scope",
        "Memory is injected context, not a filesystem path",
        "Use `list_request_documents` to discover available references",
        "Observe and Decide nodes must cite the inspected memory variable or document location",
        "For Decide nodes, return exactly one allowed outcome",
        "Never return a next-node ID",
    ]
    assert all(rule in text for rule in required)
