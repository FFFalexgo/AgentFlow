"""Per-node tool validation, audit snapshots, and executor integration."""

from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

import executor.node_executor as node_executor_module
from executor.graph import PolicyGraph
from executor.node import NodeExecutionSpec
from executor.node_executor import (
    AgentConfigurationError,
    NodeExecutor,
    load_node_tools,
)
from executor.request import RunRequest
from executor.workspace import ExecutionWorkspace
from tests.executor.runtime_helpers import node, write_package

TOOLS_MODULE = '''
from langchain_core.tools import tool

calls = 0


@tool
def add_values(left: int, right: int) -> int:
    """Add two values."""
    return left + right


@tool
def count_calls() -> int:
    """Count calls within this loaded module."""
    global calls
    calls += 1
    return calls
'''

ADD_REFERENCE = "tools/runtime_tools.py:add_values"
COUNT_REFERENCE = "tools/runtime_tools.py:count_calls"


@pytest.fixture
def package(tmp_path: Path) -> Path:
    """Write a package with shared tool sources and a node without tools."""
    return write_package(
        tmp_path,
        entries=["with_tools", "shared_tool", "plain"],
        nodes={
            name: node("process")
            for name in ("with_tools", "shared_tool", "plain")
        },
        node_tools={
            "with_tools": [ADD_REFERENCE, COUNT_REFERENCE],
            "shared_tool": [ADD_REFERENCE],
        },
        tools_module=TOOLS_MODULE,
    )


def test_graph_preserves_tool_order_and_deduplicates_sources(
    package: Path,
) -> None:
    graph = PolicyGraph.load(package)
    assert graph.node_tools("with_tools") == (ADD_REFERENCE, COUNT_REFERENCE)
    assert graph.node_tools("shared_tool") == (ADD_REFERENCE,)
    assert graph.node_tools("plain") == ()
    assert graph.tool_source_paths() == (package / "tools/runtime_tools.py",)


def test_graph_validation_does_not_execute_tool_sources(package: Path) -> None:
    (package / "tools/runtime_tools.py").write_text(
        'raise RuntimeError("Tools must not execute during graph loading.")',
        encoding="utf-8",
    )
    graph = PolicyGraph.load(package)
    assert graph.node_tools("shared_tool") == (ADD_REFERENCE,)


@pytest.mark.parametrize(
    ("references", "message"),
    [
        ([ADD_REFERENCE, ADD_REFERENCE], "schema_uniqueItems"),
        (["tools/runtime_tools.py"], "schema_pattern"),
        (["tools/runtime_tools.txt:add_values"], "schema_pattern"),
        (["/outside.py:add_values"], "schema_pattern"),
        (["tools/../runtime_tools.py:add_values"], "unsafe source path"),
        (["tools/missing.py:add_values"], "source does not exist"),
    ],
)
def test_graph_rejects_invalid_tool_references(
    tmp_path: Path, references: list[str], message: str,
) -> None:
    package = write_package(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        node_tools={"process": references},
        tools_module=TOOLS_MODULE,
    )
    with pytest.raises(ValueError, match=message):
        PolicyGraph.load(package)


def test_graph_rejects_tool_source_directory(package: Path) -> None:
    source = package / "tools/runtime_tools.py"
    source.unlink()
    source.mkdir()
    with pytest.raises(ValueError, match="regular file"):
        PolicyGraph.load(package)


@pytest.mark.parametrize("outside", [False, True])
def test_graph_rejects_tool_source_symlinks(
    package: Path, outside: bool,
) -> None:
    source = package / "tools/runtime_tools.py"
    target = (package.parent if outside else package) / "linked_tools.py"
    target.write_text(TOOLS_MODULE, encoding="utf-8")
    source.unlink()
    try:
        source.symlink_to(target)
    except OSError as error:
        if getattr(error, "winerror", None) != 1314:
            raise
        pytest.skip("Windows requires permission to create symbolic links.")
    message = "leaves the policy package|regular file"
    with pytest.raises(ValueError, match=message):
        PolicyGraph.load(package)


def test_workspace_runs_original_tool_snapshot_after_source_changes(
    tmp_path: Path, package: Path,
) -> None:
    workspace = ExecutionWorkspace.initialize(
        graph=PolicyGraph.load(package),
        request=RunRequest(
            text="Run tools.", documents=(), retain_documents=False,
        ),
        workspace_store_root=tmp_path / "runtime",
    )
    source = package / "tools/runtime_tools.py"
    original = source.read_bytes()
    snapshot = workspace.audit_directory / "tools/runtime_tools.py"
    assert snapshot.read_bytes() == original
    spec = NodeExecutionSpec(workspace=workspace, node_id="with_tools")
    assert spec.tool_references == (
        ADD_REFERENCE, COUNT_REFERENCE,
    )
    source.write_text(
        TOOLS_MODULE.replace("left + right", "left - right"), encoding="utf-8",
    )
    reloaded = ExecutionWorkspace.load(
        workspace.root, graph=PolicyGraph.load(package),
    )
    loaded = load_node_tools(
        reloaded.audit_directory, reloaded.graph.node_tools("shared_tool"),
    )
    assert loaded[0].invoke({"left": 3, "right": 2}) == 5
    assert snapshot.read_bytes() == original


@pytest.mark.parametrize("symbol", ["missing", "calls"])
def test_loader_rejects_missing_or_non_tool_symbols(
    package: Path, symbol: str,
) -> None:
    with pytest.raises(AgentConfigurationError, match="BaseTool instance"):
        load_node_tools(package, [f"tools/runtime_tools.py:{symbol}"])


def test_loader_rejects_missing_audited_source(package: Path) -> None:
    with pytest.raises(AgentConfigurationError, match="audit snapshot"):
        load_node_tools(package, ["tools/missing.py:add_values"])


@pytest.mark.parametrize("agent_type", ["deepagent", "reactagent"])
def test_executor_combines_node_and_caller_tools_with_custom_recursion_limit(
    tmp_path: Path,
    package: Path,
    monkeypatch: pytest.MonkeyPatch,
    agent_type: str,
) -> None:
    workspace = ExecutionWorkspace.initialize(
        graph=PolicyGraph.load(package),
        request=RunRequest(
            text="Run tools.", documents=(), retain_documents=False,
        ),
        workspace_store_root=tmp_path / "runtime",
    )
    captured: list[dict[str, Any]] = []
    configs: list[dict[str, Any]] = []
    call_counts: list[int] = []

    @tool
    def external_tool() -> str:
        """Return a value from a caller-supplied tool."""
        return "external"

    def builder(**arguments: Any) -> RunnableLambda:
        captured.append(arguments)
        bound_tools = {bound.name: bound for bound in arguments["tools"]}

        def invoke(value: Any, config: dict[str, Any]) -> dict[str, Any]:
            configs.append(config)
            assert bound_tools["external_tool"].invoke({}) == "external"
            if "add_values" in bound_tools:
                arguments = {"left": 2, "right": 3}
                assert bound_tools["add_values"].invoke(arguments) == 5
                call_counts.append(bound_tools["count_calls"].invoke({}))
            return {"structured_response": {"summary": "Done."}}

        return RunnableLambda(invoke)

    monkeypatch.setitem(
        node_executor_module.AGENT_BUILDERS, agent_type, builder,
    )
    executor = NodeExecutor(
        workspace=workspace,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
        additional_tool_list=[external_tool],
        default_executor_agent_type=agent_type,
        recursion_limit=123,
    )
    attempts = [("with_tools", 1), ("with_tools", 2), ("plain", 1)]
    for node_id, attempt in attempts:
        executor.run_attempt(
            node=NodeExecutionSpec(workspace=workspace, node_id=node_id),
            attempt=attempt,
            messages=[{"role": "user", "content": "Run this node."}],
        )

    assert call_counts == [1, 1]
    names = [[bound.name for bound in call["tools"]] for call in captured]
    assert names[0] == names[1] == [
        "list_request_documents", "read_request_document",
        "add_values", "count_calls", "external_tool",
    ]
    assert names[2] == [
        "list_request_documents", "read_request_document", "external_tool",
    ]
    assert all(config["recursion_limit"] == 123 for config in configs)
    assert executor.recursion_limit == 123
    assert node_executor_module.NODE_RECURSION_LIMIT == 80


def test_package_without_overlay_remains_supported(tmp_path: Path) -> None:
    package = write_package(
        tmp_path, entries=["plain"], nodes={"plain": node("process")},
    )
    graph = PolicyGraph.load(package)
    assert graph.node_tools("plain") == ()
    assert graph.tool_source_paths() == ()
