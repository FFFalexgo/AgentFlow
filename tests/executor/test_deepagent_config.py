import sqlite3
import shutil
from pathlib import Path
from typing import Any

import pytest
from deepagents.middleware.filesystem import FilesystemMiddleware
from langchain.agents.middleware.tool_call_limit import (
    ToolCallLimitExceededError,
)
from langchain.agents.structured_output import ProviderStrategy
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolRuntime
from pydantic import BaseModel

import executor.agent.deepagent as deepagent_module
from executor.agent.deepagent import (
    DeepAgentConfigurationError,
    MAX_TOOL_CALLS_PER_NODE_ATTEMPT,
    MappedToolsOnlyMiddleware,
    NodeExecutor,
    _response_format,
)
from executor.graph import PolicyGraph
from executor.node import (
    NodeExecutionSpec,
    NodeExecutionSpecError,
    NodeResult,
    node_result_output_schema,
)
from executor.request import (
    RequestDocument,
    RunRequest,
)
from executor.workspace import ExecutionWorkspace

ROOT = Path(__file__).resolve().parents[2]
POLICY_PACKAGE = ROOT / "fixtures" / "paystub" / "package"
NODE_ID = "check_current_base_pay"
ATTEMPT_MESSAGES = [
    {
        "role": "user",
        "content": "Use the supplied case and transcript for this attempt.",
    }
]


def initialized_workspace(
    tmp_path: Path,
    policy_package: Path = POLICY_PACKAGE,
) -> ExecutionWorkspace:
    graph = PolicyGraph.load(policy_package)
    inputs = tmp_path / "source-inputs"
    inputs.mkdir()
    (inputs / "case.md").write_text("Case evidence.\n", encoding="utf-8")
    return ExecutionWorkspace.initialize(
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
    )


def create_skill(
    directory: Path,
    name: str,
) -> Path:
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {name} test skill.\n"
        "---\n",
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
    assert "memory" not in captured
    assert captured["skills"] is None
    assert captured["response_format"]["properties"]["state_updates"] == {
        "type": "object",
        "additionalProperties": True,
    }
    assert captured["checkpointer"] is runtime.checkpointer
    assert captured["system_prompt"].startswith(
        workspace.executor_prompt_path.read_text(encoding="utf-8").rstrip()
        + "\n\n"
    )
    assert "# Runtime Agent Instructions" in captured["system_prompt"]
    assert (
        "When an available tool represents a required backend check"
        in captured["system_prompt"]
    )
    assert (
        "action, call that tool at the applicable policy step"
        in captured["system_prompt"]
    )
    assert (
        "unless the corresponding tool call succeeded"
        in captured["system_prompt"]
    )
    assert "Call applicable tools first" in captured["system_prompt"]
    assert (
        "Do not ask the customer to replace a system query"
        in captured["system_prompt"]
    )
    assert (
        "correct explanation alone does not complete an"
        in captured["system_prompt"]
    )
    assert "Do not guess, invent, or use placeholder values" in captured["system_prompt"]
    assert "Never substitute `MISSING`, `UNKNOWN`, `N/A`" in captured["system_prompt"]
    assert "return `missing_input` and ask the customer" in captured["system_prompt"]
    assert "# Graph Node Execution" in captured["system_prompt"]
    assert "## Runtime state" in captured["system_prompt"]
    assert f"Node ID: {NODE_ID}" in captured["system_prompt"]
    assert captured["backend"].cwd == workspace.root.resolve()
    assert captured["backend"].virtual_mode is True
    assert captured["config"]["configurable"] == {
        "thread_id": f"{workspace.execution_id}:{NODE_ID}:1"
    }
    assert len(captured["config"]["callbacks"].handlers) == 1
    assert runtime.current_usage is None
    assert captured["input"] == {"messages": ATTEMPT_MESSAGES}
    assert result == {"messages": ATTEMPT_MESSAGES}
    assert ATTEMPT_MESSAGES[0]["content"] not in captured["system_prompt"]
    assert node.node_id == NODE_ID
    assert node.node["category"] == "process"
    assert node.graph_guidance == workspace.graph.graph_guidance


def test_openrouter_uses_one_native_provider_schema(
) -> None:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "summary",
            "evidence_refs",
            "reason_codes",
            "state_updates",
            "outcome",
        ],
        "properties": {
            "summary": {"type": "string"},
            "evidence_refs": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
            },
            "reason_codes": {
                "type": "array",
                "items": {"type": "string"},
            },
            "state_updates": {
                "type": "object",
                "properties": {
                    "transaction_id": {"type": "string"},
                },
                "required": ["transaction_id"],
            },
            "outcome": {"type": "string", "enum": ["continue"]},
        },
        "allOf": [{"required": ["state_updates"]}],
    }

    response_format = _response_format("openrouter", schema)

    assert isinstance(response_format, ProviderStrategy)
    node_result = response_format.schema
    assert issubclass(node_result, BaseModel)
    assert response_format.schema_spec.name == "NodeResult"
    assert response_format.schema_spec.strict is True
    exposed_schema = node_result.model_json_schema()
    assert "allOf" not in exposed_schema
    transaction_id_schema = exposed_schema["properties"]["state_updates"][
        "properties"
    ]["transaction_id"]
    assert transaction_id_schema["type"] == "string"
    exposed_outcome = exposed_schema["properties"]["outcome"]
    outcome_variants = exposed_outcome.get("anyOf", [exposed_outcome])
    assert any(
        item.get("const") == "continue"
        or item.get("enum") == ["continue"]
        for item in outcome_variants
    )
    assert any(item.get("type") == "null" for item in outcome_variants)
    assert "outcome" in exposed_schema["required"]
    assert "allOf" in schema

    with pytest.raises(ValueError, match="evidence_refs.*required"):
        node_result.model_validate(
            {
                "summary": (
                    "Continue.</summary><parameter "
                    'name="evidence_refs">["node_result.step_3"]'
                ),
                "reason_codes": ["continue"],
                "state_updates": {},
                "outcome": "continue",
            }
        )

    result = node_result.model_validate(
        {
            "summary": "Continue.",
            "evidence_refs": ["node_result.step_3"],
            "reason_codes": ["continue"],
            "state_updates": {"transaction_id": "txn-1"},
            "outcome": "continue",
        }
    )
    assert result.evidence_refs == ["node_result.step_3"]


def test_native_response_schema_preserves_missing_input_exception() -> None:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["summary", "evidence_refs", "reason_codes", "state_updates", "outcome"],
        "properties": {
            "summary": {"type": "string"},
            "evidence_refs": {"type": "array", "minItems": 1},
            "reason_codes": {"type": "array"},
            "state_updates": {"type": "object"},
            "outcome": {"type": "string", "enum": ["continue"]},
        },
    }

    response_format = _response_format("openrouter", schema)
    assert isinstance(response_format, ProviderStrategy)
    result = response_format.schema.model_validate(
        {
            "summary": "Which transaction do you mean?",
            "evidence_refs": [],
            "reason_codes": ["missing_input"],
            "state_updates": {},
            "outcome": None,
        }
    )

    assert result.evidence_refs == []
    assert result.outcome is None


def test_native_process_schema_omits_decision_outcome() -> None:
    schema = node_result_output_schema(
        {"category": "process", "next": []},
        {"type": "object", "properties": {"claim_reference": {"type": "string"}}},
    )

    response_format = _response_format("openrouter", schema)
    assert isinstance(response_format, ProviderStrategy)
    exposed_schema = response_format.schema.model_json_schema()
    assert "outcome" not in exposed_schema["properties"]
    response_format.schema.model_validate(
        {
            "summary": "Claim completed.",
            "evidence_refs": ["complete_smart_dispute_writeoff result"],
            "reason_codes": ["writeoff_completed"],
            "state_updates": {"claim_reference": "SD-123"},
        }
    )


def test_agent_exposes_only_tools_mapped_to_current_node(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)
    captured: dict[str, Any] = {}

    def factory(**kwargs: Any) -> RunnableLambda:
        captured.update(kwargs)
        return RunnableLambda(lambda value, config: value)

    def allowed_tool() -> str:
        """Return an allowed marker."""

        return "allowed"

    def hidden_tool() -> str:
        """Return a hidden marker."""

        return "hidden"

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
        checkpointer=InMemorySaver(),
        tools=[
            StructuredTool.from_function(allowed_tool),
            StructuredTool.from_function(hidden_tool),
        ],
        tool_names_by_node={NODE_ID: ("allowed_tool",)},
    )

    executor.run_attempt(
        node=NodeExecutionSpec(workspace=workspace, node_id=NODE_ID),
        attempt=1,
        messages=ATTEMPT_MESSAGES,
    )

    assert [tool.name for tool in captured["tools"]] == [
        "list_request_documents",
        "read_request_document",
        "allowed_tool",
    ]
    assert len(captured["middleware"]) == 2
    assert isinstance(captured["middleware"][0], MappedToolsOnlyMiddleware)
    limiter = captured["middleware"][1]
    assert limiter.tool_name == "allowed_tool"
    assert limiter.run_limit == MAX_TOOL_CALLS_PER_NODE_ATTEMPT == 3
    assert limiter.thread_limit is None
    assert limiter.exit_behavior == "error"


def test_tool_call_limit_becomes_retryable_model_output_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)

    def factory(**kwargs: Any) -> RunnableLambda:
        def invoke(value: Any, config: dict[str, Any]) -> Any:
            raise ToolCallLimitExceededError(
                thread_count=3,
                run_count=4,
                thread_limit=None,
                run_limit=3,
                tool_name="allowed_tool",
            )

        return RunnableLambda(invoke)

    def allowed_tool() -> str:
        """Return an allowed marker."""

        return "allowed"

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
        checkpointer=InMemorySaver(),
        tools=[StructuredTool.from_function(allowed_tool)],
        tool_names_by_node={NODE_ID: ("allowed_tool",)},
    )

    with pytest.raises(
        deepagent_module.ModelToolCallLimitError,
        match="allowed_tool.*4/3 calls",
    ):
        executor.run_attempt(
            node=NodeExecutionSpec(workspace=workspace, node_id=NODE_ID),
            attempt=1,
            messages=ATTEMPT_MESSAGES,
        )


@pytest.mark.parametrize("status", ["success", "error"])
def test_mapped_tool_must_succeed_before_node_result_is_accepted(
    status: str,
) -> None:
    def required_action() -> str:
        """Perform the required action."""

        return "done"

    tool = StructuredTool.from_function(required_action)
    raw = {
        "messages": [
            ToolMessage(
                content="result",
                name="required_action",
                tool_call_id="call-1",
                status=status,
            )
        ],
        "structured_response": {
            "summary": "Completed.",
            "reason_codes": [],
        },
    }

    if status == "error":
        with pytest.raises(
            deepagent_module.ModelToolExecutionIncompleteError,
            match="required_action",
        ):
            NodeExecutor._require_mapped_tool_successes(raw, [tool])
    else:
        NodeExecutor._require_mapped_tool_successes(raw, [tool])


def test_missing_input_does_not_require_mapped_tool_success() -> None:
    def required_action() -> str:
        """Perform the required action."""

        return "done"

    raw = {
        "messages": [],
        "structured_response": {
            "summary": "Please provide the required value.",
            "reason_codes": ["missing_input"],
        },
    }

    NodeExecutor._require_mapped_tool_successes(
        raw,
        [StructuredTool.from_function(required_action)],
    )


@pytest.mark.parametrize(
    "content",
    [
        '{"summary":"Done","evidence_refs":[],"reason_codes":[],"state_updates":{}}',
        '```json\n{"summary":"Done","evidence_refs":[],"reason_codes":[],"state_updates":{}}\n```',
        '```json\n{"summary":"Done","evidence_refs":[],"reason_codes":[],"state_updates":{}}\n```\n\nExtra explanation.',
    ],
)
def test_gemma_accepts_final_json_text(content: str) -> None:
    raw = {
        "messages": [AIMessage(content=content)],
        "structured_response": None,
    }

    accepted = NodeExecutor._accept_gemma_text_json(raw)

    assert accepted["structured_response"] == {
        "summary": "Done",
        "evidence_refs": [],
        "reason_codes": [],
        "state_updates": {},
    }
    assert raw["structured_response"] is None


@pytest.mark.parametrize(
    "content",
    [
        '```json\n{"summary":"Done"}\n``` extra text',
        '{"summary":',
        '[{"summary":"Done"}]',
    ],
)
def test_gemma_does_not_accept_non_object_or_extra_text(content: str) -> None:
    raw = {"messages": [AIMessage(content=content)]}

    assert NodeExecutor._accept_gemma_text_json(raw) is raw


@pytest.mark.parametrize("model_id", ["google/gemma-4-31b-it", "other/model"])
def test_only_gemma_31b_uses_text_json_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    model_id: str,
) -> None:
    workspace = initialized_workspace(tmp_path)
    raw = {
        "messages": [
            ToolMessage(
                content="done",
                name="required_action",
                tool_call_id="call-1",
            ),
            AIMessage(content='```json\n{"summary":"Done","evidence_refs":[],"reason_codes":[],"state_updates":{}}\n```'),
        ],
        "structured_response": None,
    }

    def required_action() -> str:
        """Perform the required action."""

        return "done"

    monkeypatch.setattr(
        deepagent_module,
        "create_deep_agent",
        lambda **_: RunnableLambda(lambda _: raw),
    )
    monkeypatch.setattr(
        deepagent_module,
        "register_harness_profile",
        lambda *_: None,
    )
    executor = NodeExecutor(
        workspace=workspace,
        model=FakeMessagesListChatModel(responses=[]),
        model_id=model_id,
        profile_key="openrouter-haiku",
        checkpointer=InMemorySaver(),
        tools=[StructuredTool.from_function(required_action)],
        tool_names_by_node={NODE_ID: ("required_action",)},
    )

    result = executor.run_attempt(
        node=NodeExecutionSpec(workspace=workspace, node_id=NODE_ID),
        attempt=1,
        messages=ATTEMPT_MESSAGES,
    )

    assert (result["structured_response"] is not None) == (
        model_id == "google/gemma-4-31b-it"
    )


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

    for path in ["/resources/limits.csv", "/node-history.json"]:
        message = tools["read_file"].func(
            file_path=path,
            runtime=tool_runtime,
        )
        assert message.status == "success"

    for path in [
        "/audit/source-graph.json",
        "/audit/langgraph-checkpoints.sqlite",
        "/runtime-state.json",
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

    denied_writes = [
        "/runtime-state.json",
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
    package = shutil.copytree(POLICY_PACKAGE, tmp_path / "policy-package")
    create_skill(package / "skills" / "graph", "graph")
    create_skill(package / "skills" / "overlay", "overlay")
    workspace = initialized_workspace(tmp_path, package)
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
    package = shutil.copytree(POLICY_PACKAGE, tmp_path / "policy-package")
    create_skill(package / "skills" / "required", "required")
    workspace = initialized_workspace(tmp_path, package)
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
    package = shutil.copytree(POLICY_PACKAGE, tmp_path / "policy-package")
    required = create_skill(package / "skills" / "required", "required")
    scripts = required / "scripts"
    scripts.mkdir()
    (scripts / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    create_skill(package / "skills" / "unbound", "unbound")
    workspace = initialized_workspace(tmp_path, package)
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


def test_retry_builds_fresh_agent_and_reloads_current_runtime_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = initialized_workspace(tmp_path)
    created_agents: list[RunnableLambda] = []
    prompts: list[str] = []
    invocation_configs: list[dict[str, Any]] = []

    def factory(**kwargs: Any) -> RunnableLambda:
        prompts.append(kwargs["system_prompt"])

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
    workspace.update_runtime_state({"retry_value": "current"})
    second = invoke_attempt(2)
    assert created_agents[0] is not created_agents[1]
    assert '"retry_value": "current"' not in prompts[0]
    assert '"retry_value": "current"' in prompts[1]
    assert first == second == {"messages": ATTEMPT_MESSAGES}
    assert invocation_configs[0] != invocation_configs[1]
    assert registered == ["test-provider:test-model"]


@pytest.mark.parametrize(
    ("error_code", "output_repair"),
    [("invalid_output", True), ("tool_call_limit", False)],
)
def test_only_invalid_output_retry_reuses_checkpoint_without_tools(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error_code: str,
    output_repair: bool,
) -> None:
    workspace = initialized_workspace(tmp_path)
    captured: dict[str, Any] = {}

    def allowed_tool() -> str:
        """Perform one business action."""

        return "done"

    def factory(**kwargs: Any) -> RunnableLambda:
        captured.update(kwargs)

        def invoke(value: Any, config: dict[str, Any]) -> Any:
            captured["input"] = value
            captured["config"] = config
            return value

        return RunnableLambda(invoke)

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
        checkpointer=InMemorySaver(),
        tools=[StructuredTool.from_function(allowed_tool)],
        tool_names_by_node={NODE_ID: ("allowed_tool",)},
    )
    workspace.history.append(
        {
            "node_id": NODE_ID,
            "attempt": 1,
            "category": "process",
            "status": "failed",
            "started_at": "2026-01-01T00:00:00+00:00",
            "completed_at": "2026-01-01T00:00:01+00:00",
            "result": None,
            "next_nodes": [],
            "agent_record": None,
            "usage": None,
            "errors": [
                {
                    "code": error_code,
                    "message": "The preceding attempt needs correction.",
                    "at": "2026-01-01T00:00:01+00:00",
                    "retryable": True,
                }
            ],
        }
    )
    monkeypatch.setattr(
        executor,
        "has_attempt_checkpoint",
        lambda node_id, attempt: (node_id, attempt) == (NODE_ID, 1),
    )

    executor.run_attempt(
        node=NodeExecutionSpec(workspace=workspace, node_id=NODE_ID),
        attempt=2,
        messages=ATTEMPT_MESSAGES,
    )

    thread_id = captured["config"]["configurable"]["thread_id"]
    if output_repair:
        assert captured["tools"] == []
        assert thread_id.endswith(f":{NODE_ID}:1")
        repair_message = captured["input"]["messages"][0]["content"]
        assert "Repair only the final NodeResult" in repair_message
        assert "Do not repeat any tool or business action" in repair_message
    else:
        assert [tool.name for tool in captured["tools"]] == [
            "list_request_documents",
            "read_request_document",
            "allowed_tool",
        ]
        assert thread_id.endswith(f":{NODE_ID}:2")
        assert captured["input"] == {"messages": ATTEMPT_MESSAGES}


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
        "Keys are dynamic",
        "Do not copy node history into state",
        "Do not read files under `/audit`",
        "For Decide nodes, return exactly one allowed outcome",
        "Never return a next-node ID",
    ]
    assert all(rule in text for rule in required)
