"""Offline checks of AgentFlow through the real executor and a scripted model."""

import asyncio
import builtins
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

import pytest
from langchain_core.messages import AIMessage

from evaluator import PolicyGraph
import executor.workspace.workspace as workspace_module
from evaluator.agentflow import AgentFlow
from evaluator.contracts import AgentRequest, Benchmark, BenchmarkResult, ConversationMessage, PreparedCase, RequestDocumentSpec
from evaluator.results import create_eval_run_dir, save_run_results
from evaluator.tools import EvaluatorTool
from provider import ModelProvider
from tests.evaluator.model_helpers import ScriptedModel
from tests.executor.runtime_helpers import control, create_workspace, node
from tests.session_helpers import model_session


@pytest.fixture
def policy_package(tmp_path: Path) -> Path:
    _, package = create_workspace(
        tmp_path,
        nodes={"check": node("process")},
        entries=["check"],
    )
    return package


def scripted_model() -> ScriptedModel:
    return ScriptedModel(responses=[
        AIMessage(content="", tool_calls=[{
            "name": "ask_customer", "args": {"message": "What is needed?"},
            "id": "ask", "type": "tool_call",
        }]),
        # Memory changes ride on the structured result rather than a tool call,
        # so recording a value costs no extra model turn.
        AIMessage(content="", tool_calls=[{
            "name": "Submit_Result_check",
            "args": {
                "summary": "Customer contacted.",
                "memory": {
                    "working_variables_overrides": {
                        "customer_contact_note": {
                            "definition": (
                                "Free-form note recorded during execution."
                            ),
                            "scope_kind": "Execution",
                            "value": "Customer contacted.",
                        },
                    },
                },
            },
            "id": "result", "type": "tool_call",
        }]),
    ])


@pytest.mark.parametrize("provider_name", ["amazon_bedrock", "codex"])
def test_other_providers_retry_normally_without_openrouter(
    tmp_path, monkeypatch, provider_name,
):
    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name.startswith(
            ("provider.openrouter_provider", "langchain_openrouter", "openrouter")
        ):
            raise AssertionError(f"Unrelated provider imported {name}")
        return original_import(name, *args, **kwargs)

    class RetryingModel(ScriptedModel):
        def node_scope(self, *args):
            raise AssertionError("Unrelated provider entered an OpenRouter node scope")

        def _generate(self, messages, **kwargs):
            if not self._contexts:
                self._contexts.append(list(messages))
                raise RuntimeError("Ordinary invocation failure.")
            return super()._generate(messages, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    _, package = create_workspace(
        tmp_path,
        entries=["check"],
        nodes={"check": node(
            "process",
            node_control=control(error="retry", max_attempts=2),
        )},
    )
    model = RetryingModel(
        provider_name=provider_name,
        responses=[AIMessage(
            content="",
            tool_calls=[{
                "name": "Submit_Result_check",
                "args": {"summary": "Done."},
                "id": "result",
            }],
        )],
    )
    with model_session(monkeypatch, model) as session:
        agent = AgentFlow(
            package,
            provider_session=session,
            workspace_store_root=tmp_path / "runs",
        )
        report = asyncio.run(agent.run(
            AgentRequest(task_id="task", execution_id="case", text="Check."),
            [],
        ))

    assert report.status == "completed"
    assert "retryable" not in report.diagnostics
    entries = json.loads(Path(report.artifacts["history"]).read_text())["entries"]
    assert [entry["attempt"] for entry in entries] == [1, 2]
    assert entries[0]["errors"][0]["code"] == "invocation_error"
    assert entries[0]["errors"][0]["retryable"] is True


@pytest.mark.parametrize("provider_name,preloaded", [
    ("aws", False),
    ("amazon_bedrock", False),
    ("codex", False),
    ("codex", True),
    ("openrouter", True),
])
def test_run_uses_real_tools_isolated_workspaces_and_artifacts(
    policy_package: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    provider_name: str, preloaded: bool,
) -> None:
    class FrozenClock:
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 9, 7, 12, 0, 0, tzinfo=timezone.utc)

    monkeypatch.setattr(workspace_module, "datetime", FrozenClock)
    model = scripted_model()
    model.provider_name = provider_name
    calls = []
    secret = "hidden-evaluator-answer-should-not-leak"

    class Case(PreparedCase):
        def __init__(self, case_id):
            self.gold_answer = secret
            self.case_id = case_id
            super().__init__(
                [EvaluatorTool(
                    name="ask_customer",
                    description="Ask the customer.",
                    func=self.ask,
                )],
                text="Contact the customer.",
            )

        def ask(self, message: str) -> str:
            calls.append((self.case_id, message))
            return "Please help with my request."

        def evaluate(self, report):
            raise AssertionError("This test calls only the AgentFlow boundary")

    cases = [Case("exec_fixture_0001"), Case("exec_fixture_0002")]
    graph = PolicyGraph.load(policy_package) if preloaded else policy_package

    async def execute():
        with model_session(monkeypatch, model) as session:
            async with AgentFlow(
                graph, provider_session=session, workspace_store_root=tmp_path / "runs",
            ) as agent:
                reports = [await agent.run(AgentRequest(task_id="task", execution_id=case.case_id, text=case.text), case.tools) for case in cases]
                assert model._closed == 0
                return reports

    reports = asyncio.run(execute())
    assert [report.status for report in reports] == ["completed", "completed"]
    expected_ids = [case.case_id for case in cases]
    assert [report.execution_id for report in reports] == expected_ids
    roots = [Path(report.artifacts["workspace"]) for report in reports]
    assert roots[0] != roots[1]
    assert roots[0].name == roots[1].name == "exec_20260907_120000"
    assert [case_id for case_id, _ in calls] == expected_ids
    assert "ask_customer" in model._tool_names
    assert not {"execute", "task", "ls", "glob", "grep"} & model._tool_names
    assert model._closed == 0
    for report, root in zip(reports, roots):
        assert root.parent.parent == tmp_path / "runs" / "task" / report.execution_id
        assert "Customer contacted." in report.read_output()
        assert Path(report.artifacts["memory"]).is_relative_to(root)
        history = json.loads(
            Path(report.artifacts["history"]).read_text(encoding="utf-8")
        )
        assert history["history_metadata"]["execution_id"] == root.name
        assert len(history["entries"]) == 1
        entry = history["entries"][0]
        assert entry["status"] == "completed"
        assert entry["result"]["summary"] == "Customer contacted."
        assert "ask_customer" in json.dumps(entry["trajectory"])
        assert secret not in report.model_dump_json()
        for path in root.rglob("*"):
            if path.is_file():
                assert secret.encode() not in path.read_bytes()
    assert secret not in str(model._contexts)
    assert any(message.content == "Contact the customer." for context in model._contexts for message in context)


@pytest.mark.parametrize("mode", ["full", "latest"])
@pytest.mark.parametrize("text", ["Help the customer using the supplied tools.", ""])
def test_live_dialogue_reaches_nodes_and_retries_without_pruning_tool_exchanges(tmp_path, monkeypatch, mode, text):
    _, package = create_workspace(tmp_path, nodes={
        "collect": node("process", next_nodes=["finish"]),
        "finish": node("process", node_control=control(error="retry")),
    }, entries=["collect"])
    dialogue = [
        ConversationMessage(role="assistant", content="Welcome to support."),
        ConversationMessage(role="user", content="Please cancel my order."),
    ]
    question, reply = "Which order?", "Order 42."

    class Case(PreparedCase):
        closed = False

        def __init__(self):
            super().__init__([EvaluatorTool("ask_customer", "Ask the customer.", self.ask)], text=text)

        def conversation(self):
            assert not self.closed
            return tuple(dialogue)

        def ask(self, message: str) -> str:
            dialogue.extend([
                ConversationMessage(role="assistant", content=message),
                ConversationMessage(role="user", content=reply),
            ])
            return reply

        def evaluate(self, report):
            assert len(dialogue) == 4 and not self.closed
            return BenchmarkResult(execution_id=report.execution_id, score=1)

        def close(self):
            self.closed = True

    case = Case()

    class ConversationBenchmark(Benchmark):
        def cases(self):
            return ["conversation"]

        def task_id(self, case):
            return case

        def prepare_case(self, source):
            return case

    class RetryingModel(ScriptedModel):
        def _generate(self, messages, **kwargs):
            if len(self._contexts) == 2:
                self._contexts.append(list(messages))
                raise RuntimeError("Retry the second node once.")
            return super()._generate(messages, **kwargs)

    model = RetryingModel(responses=[
        AIMessage(content="", tool_calls=[{"name": "ask_customer", "args": {"message": question}, "id": "ask"}]),
        AIMessage(content="", tool_calls=[{"name": "Submit_Result_collect", "args": {"summary": "Collected."}, "id": "collect"}]),
        AIMessage(content="", tool_calls=[{"name": "Submit_Result_finish", "args": {"summary": "Finished."}, "id": "finish"}]),
    ])
    with model_session(monkeypatch, model) as session:
        agent = AgentFlow(package, provider_session=session, workspace_store_root=tmp_path / "runs", conversation_mode=mode)
        run = asyncio.run(ConversationBenchmark().evaluate(agent))
    report = run.agent_reports[0]
    assert report.status == "completed" and run.benchmark_results[0].score == 1 and case.closed
    assert report.diagnostics["conversation_mode"] == mode
    assert len(model._contexts) == 4
    first, continuing, second, retry = model._contexts
    assert any(message.content == dialogue[1].content for message in first)
    assert any(message.content == dialogue[0].content for message in first) is (mode == "full")
    assert any(message.type == "tool" and message.content == reply for message in continuing)
    expected = [("ai" if message.role == "assistant" else "human", message.content) for message in dialogue]
    for context in (second, retry):
        actual = [(message.type, message.content) for message in context if isinstance(message.content, str) and message.content in {entry.content for entry in dialogue}]
        assert actual == (expected if mode == "full" else expected[-1:])
    if text:
        assert all(any(message.content == text for message in context) for context in model._contexts)


@pytest.mark.parametrize("task_id", ["simple-case", "../escape", "a\\b", "NUL", "name.", "a%3Ab"])
def test_case_directory_is_reversible_and_repeated_runs_are_isolated(policy_package, tmp_path, monkeypatch, task_id):
    store = tmp_path / "runs"

    async def execute(session):
        async with AgentFlow(policy_package, provider_session=session, workspace_store_root=store) as agent:
            request = AgentRequest(task_id=task_id, execution_id="exec_fixture_0001", text="Run.")
            report = await agent.run(request, [])
            root = Path(report.artifacts["workspace"])
            original = Path(report.artifacts["memory"]).read_bytes()
            with pytest.raises(FileExistsError):
                await agent.run(request, [])
            second_request = AgentRequest(task_id=task_id, execution_id="exec_fixture_0002", text="Run.")
            second = await agent.run(second_request, [])
            assert second.execution_id != report.execution_id
            assert Path(second.artifacts["workspace"]).parents[2] == root.parents[2]
            assert Path(report.artifacts["memory"]).read_bytes() == original
            assert root.parents[3] == store
            assert unquote(root.parents[2].name) == task_id
            assert report.execution_id == request.execution_id

    with model_session(monkeypatch, scripted_model()) as session:
        asyncio.run(execute(session))


def test_real_agentflow_evaluation_persists_in_one_run_directory(policy_package, tmp_path, monkeypatch):
    output = create_eval_run_dir("policy", results_root=tmp_path, eval_run_id="fixed")

    class Case(PreparedCase):
        def __init__(self, index):
            super().__init__([], text="Run.")
            self.index = index

        def evaluate(self, report):
            return BenchmarkResult(
                execution_id=report.execution_id,
                native_ids={"index": self.index},
                score=1.0, terminal_reason="agent_stop",
            )

    class FixtureBenchmark(Benchmark):
        def cases(self):
            return [0, 1]

        def task_id(self, case):
            return "native-task"

        def prepare_case(self, case):
            return Case(case)

    async def execute(session):
        async with AgentFlow(policy_package, provider_session=session, workspace_store_root=output / "cases") as agent:
            return await FixtureBenchmark().evaluate(agent)

    with model_session(monkeypatch, scripted_model()) as session:
        run = asyncio.run(execute(session))
    assert all(report.status == "completed" for report in run.agent_reports)
    assert not (output / "summary.json").exists()
    summary = save_run_results(
        run, output,
        provenance={"benchmark_config": "fixture:all", "agent_name": "AgentFlow", "model_id": "scripted", "policy_graph_package": str(policy_package)},
    )
    assert json.loads((output / "summary.json").read_text()) == summary
    assert not (output / "manifest.json").exists()
    assert not (output / "results.json").exists()
    assert len({report.execution_id for report in run.agent_reports}) == 2
    for report, result, entry in zip(run.agent_reports, run.benchmark_results, summary, strict=True):
        record = json.loads(Path(entry["result"]).read_text())
        assert record["execution_id"] == report.execution_id == result.execution_id
        assert record["score"] == result.score
        assert record["artifacts"] == dict(report.artifacts)
        assert record["output"] == report.read_output()
        assert record["history"] == json.loads(Path(report.artifacts["history"]).read_text())
        assert "task_id" not in report.model_dump()
        assert result.native_ids["task_id"] == "native-task"
        case_root = output / "cases" / result.native_ids["task_id"]
        assert Path(report.artifacts["workspace"]).parent.parent == case_root / report.execution_id
        for artifact in report.artifacts.values():
            assert Path(artifact).exists()
            assert Path(artifact).is_relative_to(case_root)


@pytest.mark.parametrize("failure,separate_hook_model", [
    ("model", False), ("model", True), ("setup", False),
])
def test_failures_leave_caller_models_open_after_context(policy_package, tmp_path, monkeypatch, failure, separate_hook_model):
    class FailingModel(ScriptedModel):
        def _generate(self, messages, **kwargs):
            raise RuntimeError("scripted model failure")

    model = FailingModel(responses=[])
    hook_model = ScriptedModel(responses=[]) if separate_hook_model else model
    duplicate = EvaluatorTool(name="duplicate", description="Duplicate", func=lambda: "ok")
    tools = [duplicate, duplicate] if failure == "setup" else []

    async def execute(session):
        async with AgentFlow(
            policy_package, provider_session=session,
            workspace_store_root=tmp_path / "runs",
        ) as agent:
            report = await agent.run(AgentRequest(task_id="task", execution_id="failed", text="Run."), tools)
            assert model._closed == 0
            return report

    with model_session(monkeypatch, model, hook_model=hook_model) as session:
        if failure == "setup":
            with pytest.raises(ValueError, match="Duplicate case-scoped tool"):
                asyncio.run(execute(session))
        else:
            report = asyncio.run(execute(session))
            assert report.status == "failed"
            assert "scripted model failure" in Path(report.artifacts["history"]).read_text(encoding="utf-8")
    assert model._closed == hook_model._closed == 0


def test_nodes_and_hooks_use_their_caller_supplied_models(tmp_path, monkeypatch):
    _, package = create_workspace(
        tmp_path, entries=["check"], nodes={"check": node("process")},
        hook_classes={"pre_run": "hooks/runtime_hooks.py:Before"},
        hook_module=(
            "from executor.hook import GraphHook\n"
            "class Before(GraphHook):\n"
            "    def attempt(self):\n"
            "        return self.invoke_agent('Prepare.')\n"
        ),
    )
    model = ScriptedModel(responses=[AIMessage("", tool_calls=[{
        "name": "Submit_Result_check", "args": {"summary": "Node completed."}, "id": "node-result",
    }])])
    hook_model = ScriptedModel(responses=[AIMessage("", tool_calls=[{
        "name": "HookResult", "args": {"summary": "Hook prepared."}, "id": "hook-result",
    }])])
    with model_session(monkeypatch, model, hook_model=hook_model) as session:
        agent = AgentFlow(
            package, provider_session=session,
            workspace_store_root=tmp_path / "runs",
        )
        report = asyncio.run(agent.run(
            AgentRequest(task_id="task", execution_id="fixed-models", text="Run."), [],
        ))

    assert report.status == "completed", report.diagnostics
    history = json.loads(Path(report.artifacts["history"]).read_text())
    assert history["entries"][0]["result"]["summary"] == "Node completed."
    assert history["hook_entries"][0]["result"]["summary"] == "Hook prepared."
    assert model._contexts and hook_model._contexts


@pytest.mark.parametrize("unknown_profile", [False, True])
@pytest.mark.parametrize("hook_model", ["hook-selected", "hook-default"])
def test_session_defaults_and_node_profiles_reach_execution_history(
    tmp_path, monkeypatch, scripted_model_provider, unknown_profile, hook_model,
):
    _, responses, models = scripted_model_provider
    provider = ModelProvider(
        tmp_path / "models.toml", model_params_defaults={"executor": "selected", "hook": hook_model},
    )
    _, package = create_workspace(
        tmp_path, entries=["first"],
        nodes={"first": node("process", next_nodes=["second"]), "second": node("process")},
        hook_classes={"pre_run": "hooks/runtime_hooks.py:Before"},
        hook_module=(
            "from executor.hook import GraphHook\n"
            "class Before(GraphHook):\n"
            "    def attempt(self):\n"
            "        return self.invoke_agent('Prepare.')\n"
        ),
    )
    monkeypatch.setattr(PolicyGraph, "node_model_profile", lambda self, identity: (
        ("missing" if unknown_profile else "alternate") if identity == "second" else None
    ))
    for profile, tool_name in (
        ("executor", "Submit_Result_first"), ("alternate", "Submit_Result_second"), ("hook", "HookResult"),
    ):
        responses[profile] = [AIMessage(
            content="", tool_calls=[{
                "name": tool_name, "args": {"summary": "Done."}, "id": tool_name,
            }],
            response_metadata={"model_usage": {"input_tokens": 2, "output_tokens": 1}},
        )]
    with provider.open() as session:
        agent = AgentFlow(
            package, provider_session=session, workspace_store_root=tmp_path / "runs",
        )
        report = asyncio.run(agent.run(
            AgentRequest(task_id="case", execution_id="run", text="Complete."), [],
        ))
        asyncio.run(agent.aclose())
        assert all(model._closed == 0 for values in models.values() for model in values)
        session_usage = session.usage
    history = json.loads(Path(report.artifacts["history"]).read_text())
    assert history["entries"][0]["agent_record"]["model_id"] == "selected"
    assert history["entries"][0]["agent_record"]["provider"] == "sagemaker"
    assert history["hook_entries"][0]["agent_record"]["model_id"] == hook_model
    assert history["hook_entries"][0]["agent_record"]["profile"] == "hook"
    entries = history["entries"] + history["hook_entries"]
    for entry in entries:
        if entry["agent_record"] is None:
            continue
        assert entry["usage"]["input_tokens"] == 2
        assert entry["trajectory"]["turns"][0]["usage"]["input_tokens"] == 2
    assert session_usage["input_tokens"] == sum(
        entry["usage"]["input_tokens"] for entry in entries if entry["agent_record"] is not None
    ) == (4 if unknown_profile else 6)
    assert {entry["agent_record"]["provider"] for entry in entries if entry["agent_record"]} == (
        {"sagemaker", "codex"} if hook_model == "hook-default" else {"sagemaker"}
    )
    if unknown_profile:
        assert report.status == "failed"
        assert history["entries"][1]["errors"][0]["code"] == "provider_failure"
        assert history["entries"][1]["agent_record"] is None
    else:
        assert report.status == "completed", report.diagnostics
        assert history["entries"][1]["agent_record"]["model_id"] == "endpoint"


def test_framework_cancellation_propagates_without_closing_the_raw_model(policy_package, tmp_path, monkeypatch):
    class CancelledModel(ScriptedModel):
        def _generate(self, *args, **kwargs):
            raise asyncio.CancelledError()

    model = CancelledModel(responses=[])
    with model_session(monkeypatch, model) as session:
        agent = AgentFlow(
            policy_package, provider_session=session, workspace_store_root=tmp_path / "runs",
        )
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(agent.run(
                AgentRequest(task_id="case", execution_id="run", text="Complete."), [],
            ))
    assert model._closed == 0


@pytest.mark.parametrize("with_document", [False, True])
def test_to_run_request_preserves_visible_inputs(with_document):
    documents = (RequestDocumentSpec(
        name="paystub.pdf", media_type="application/pdf", content=b"%PDF-1.4 fake",
    ),) if with_document else ()
    request = AgentRequest(task_id="task", execution_id="r0", text="Review.", documents=documents)
    converted = AgentFlow._to_run_request(request)
    assert converted.text == request.text
    assert len(converted.documents) == len(documents)
    for actual, expected in zip(converted.documents, documents):
        assert actual.name == expected.name
        assert actual.media_type == expected.media_type


def test_to_run_request_supports_path_valued_documents(tmp_path):
    source = tmp_path / "page.jpg"
    source.write_bytes(b"\xff\xd8data")
    request = AgentRequest(
        task_id="task", execution_id="r0", text="{}",
        documents=(RequestDocumentSpec(name="page.jpg", media_type="image/jpeg", source_path=source),),
    )
    converted = AgentFlow._to_run_request(request)
    document = converted.documents[0]
    assert document.value == source
    assert document.metadata()["source_path"] == str(source)


def test_run_references_path_valued_documents_without_copying(
    policy_package, tmp_path, monkeypatch,
):
    source = tmp_path / "page.tsv"
    source.write_bytes(b"ocr")
    monkeypatch.setattr(
        "evaluator.agentflow.ExecutionCoordinator.run", lambda self: "completed",
    )
    with model_session(monkeypatch, ScriptedModel(responses=[])) as session:
        agent = AgentFlow(
            policy_package,
            provider_session=session,
            workspace_store_root=tmp_path / "runs",
        )
        report = asyncio.run(agent.run(
            AgentRequest(
                task_id="task",
                execution_id="r0",
                text="{}",
                documents=(RequestDocumentSpec(
                    name="page.tsv",
                    media_type="text/tab-separated-values",
                    source_path=source,
                ),),
            ),
            [],
        ))

    root = Path(report.artifacts["workspace"])
    manifest = json.loads((root / "file-manifest.json").read_text(encoding="utf-8"))
    assert manifest["copy_graph_files"] is False
    assert manifest["request"]["copy_user_docs"] is False
    assert manifest["request"]["documents"][0]["source_path"] == str(source)
    assert not (root / "request").exists()


def test_request_document_spec_requires_exactly_one_source(tmp_path):
    with pytest.raises(ValueError, match="exactly one"):
        RequestDocumentSpec(name="d", media_type="image/jpeg")
    with pytest.raises(ValueError, match="exactly one"):
        RequestDocumentSpec(name="d", media_type="image/jpeg", content=b"x", source_path=tmp_path / "d")
