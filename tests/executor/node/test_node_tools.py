"""Node-scoped tool loading, using a synthetic graph (no real policy fixture)."""

from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver

import executor.agent.deepagent.builder as deepagent_module
from executor.middleware.document import DocumentMiddleware
from executor.node import AgentConfigurationError, NodeExecutionSpec, NodeExecutor
from tests.executor.runtime_helpers import create_workspace, node

ATTEMPT_MESSAGES = [{"role": "user", "content": "Run this attempt."}]

TOOLS_MODULE = '''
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


def capture_tools(
    monkeypatch: pytest.MonkeyPatch,
    workspace: Any,
    node_id: str,
) -> dict[str, Any]:
    """Run one attempt and return the kwargs passed to create_deep_agent."""

    captured: dict[str, Any] = {}

    def factory(**kwargs: Any) -> RunnableLambda:
        captured.update(kwargs)
        return RunnableLambda(lambda value: value)

    monkeypatch.setattr(
        deepagent_module, "register_harness_profile", lambda *_: None
    )
    monkeypatch.setattr(deepagent_module, "create_deep_agent", factory)
    executor = NodeExecutor(
        workspace=workspace,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    )
    executor.run_attempt(
        node=NodeExecutionSpec(workspace=workspace, node_id=node_id),
        attempt=1,
        messages=ATTEMPT_MESSAGES,
    )
    return captured


def test_node_execution_spec_exposes_configured_tool_references(
    tmp_path: Path,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["with_tool"],
        nodes={
            "with_tool": node("process", next_nodes=["without_tool"]),
            "without_tool": node("process"),
        },
        node_tools={"with_tool": ["tools/runtime_tools.py:double"]},
        tools_module=TOOLS_MODULE,
    )
    with_tool = NodeExecutionSpec(workspace=workspace, node_id="with_tool")
    without_tool = NodeExecutionSpec(workspace=workspace, node_id="without_tool")
    assert with_tool.tool_references == ("tools/runtime_tools.py:double",)
    assert without_tool.tool_references == ()


def test_node_without_configured_tools_gets_none(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["plain"],
        nodes={"plain": node("process")},
    )
    captured = capture_tools(monkeypatch, workspace, "plain")
    # create_workspace's default resources/case.txt always yields these two
    # built-in request-document tools; a node with no configured tools gets
    # nothing beyond them.
    assert captured["tools"] == []
    document_middleware = captured["middleware"][-1]
    assert isinstance(document_middleware, DocumentMiddleware)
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
        node_tools={"with_tool": ["tools/runtime_tools.py:double"]},
        tools_module=TOOLS_MODULE,
    )
    captured = capture_tools(monkeypatch, workspace, "with_tool")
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
        node_tools={"with_tool": ["tools/runtime_tools.py:double"]},
        tools_module=TOOLS_MODULE,
    )
    captured = capture_tools(monkeypatch, workspace, "with_tool")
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
        node_tools={
            "with_tools": [
                "tools/runtime_tools.py:double",
                "tools/runtime_tools.py:shout",
            ]
        },
        tools_module=TOOLS_MODULE,
    )
    captured = capture_tools(monkeypatch, workspace, "with_tools")
    tools = {tool.name: tool for tool in captured["tools"]}
    assert {"double", "shout"} <= set(tools)
    assert tools["shout"].invoke({"text": "hi"}) == "HI"


def test_unresolvable_tool_symbol_is_rejected_at_load(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="must name a BaseTool"):
        create_workspace(
            tmp_path,
            entries=["with_tool"],
            nodes={"with_tool": node("process")},
            node_tools={"with_tool": ["tools/runtime_tools.py:missing_tool"]},
            tools_module=TOOLS_MODULE,
        )


def test_missing_tool_source_is_rejected_at_load(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="source does not exist"):
        create_workspace(
            tmp_path,
            entries=["with_tool"],
            nodes={"with_tool": node("process")},
            node_tools={"with_tool": ["tools/missing.py:some_tool"]},
            tools_module=TOOLS_MODULE,
        )


def test_tool_path_traversal_is_rejected_at_load(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unsafe source path"):
        create_workspace(
            tmp_path,
            entries=["with_tool"],
            nodes={"with_tool": node("process")},
            node_tools={"with_tool": ["tools/../runtime_tools.py:double"]},
            tools_module=TOOLS_MODULE,
        )
