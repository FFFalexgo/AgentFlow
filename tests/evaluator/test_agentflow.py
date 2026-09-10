"""Offline checks of AgentFlow through the real executor and a scripted model."""

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

import pytest
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)
from langchain_core.messages import AIMessage
from pydantic import PrivateAttr

import executor.workspace as workspace_module
from evaluator.agentflow import AgentFlow
from evaluator.contracts import AgentRequest, Benchmark, BenchmarkResult, PreparedCase, RequestDocumentSpec
from evaluator.results import create_eval_run_dir, save_run_results
from evaluator.tools import EvaluatorTool
from tests.executor.runtime_helpers import create_workspace, node


class ScriptedChatModel(FakeMessagesListChatModel):
    provider_name: str = "aws"
    _closed: int = PrivateAttr(default=0)
    _tool_names: set[str] = PrivateAttr(default_factory=set)
    _seen_messages: list = PrivateAttr(default_factory=list)

    def _get_ls_params(self, stop=None, **kwargs):
        return {**super()._get_ls_params(stop=stop, **kwargs), "ls_provider": self.provider_name}

    def bind_tools(self, tools, **kwargs):
        self._tool_names.update(tool.name for tool in tools)
        return self

    def _generate(self, messages, **kwargs):
        self._seen_messages.extend(messages)
        return super()._generate(messages, **kwargs)

    def close(self):
        self._closed += 1


@pytest.fixture
def policy_package(tmp_path: Path) -> Path:
    _, package = create_workspace(
        tmp_path,
        nodes={"check": node("process")},
        entries=["check"],
    )
    return package


def scripted_model() -> ScriptedChatModel:
    return ScriptedChatModel(responses=[
        AIMessage(content="", tool_calls=[{
            "name": "ask_customer", "args": {"message": "What is needed?"},
            "id": "ask", "type": "tool_call",
        }]),
        AIMessage(content="", tool_calls=[{
            "name": "edit_file",
            "args": {
                "file_path": "/memory.md",
                "old_string": "Execution ID:",
                "new_string": "Customer contacted. Execution ID:",
            },
            "id": "memory", "type": "tool_call",
        }]),
        AIMessage(content="", tool_calls=[{
            "name": "ProcessResult", "args": {"summary": "Customer contacted."},
            "id": "result", "type": "tool_call",
        }]),
    ])


@pytest.mark.parametrize("profile_options,provider_name", [
    ({}, "aws"),
    ({"profile_key": "codex"}, "codex"),
    ({"profile_key": None}, "codex"),
])
def test_run_uses_real_tools_isolated_workspaces_and_artifacts(
    policy_package: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    profile_options: dict, provider_name: str,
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

    async def execute():
        async with AgentFlow(
            policy_package, model=model, workspace_store_root=tmp_path / "runs",
            **profile_options,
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
    assert model._closed == 1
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
    assert secret not in str(model._seen_messages)


@pytest.mark.parametrize("task_id", ["simple-case", "../escape", "a\\b", "NUL", "name.", "a%3Ab"])
def test_case_directory_is_reversible_and_repeated_runs_are_isolated(policy_package, tmp_path, task_id):
    store = tmp_path / "runs"

    async def execute():
        async with AgentFlow(policy_package, model=scripted_model(), workspace_store_root=store) as agent:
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

    asyncio.run(execute())


def test_real_agentflow_evaluation_persists_in_one_run_directory(policy_package, tmp_path):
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

    async def execute():
        async with AgentFlow(policy_package, model=scripted_model(), workspace_store_root=output / "cases") as agent:
            return await FixtureBenchmark().evaluate(agent)

    run = asyncio.run(execute())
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


@pytest.mark.parametrize("separate_hook_model", [False, True])
def test_run_failure_closes_models_after_context(
    policy_package: Path, tmp_path: Path, separate_hook_model: bool,
) -> None:
    class FailingModel(ScriptedChatModel):
        def _generate(self, messages, **kwargs):
            raise RuntimeError("scripted model failure")

    model = FailingModel(responses=[])
    hook_model = ScriptedChatModel(responses=[]) if separate_hook_model else model

    async def execute():
        async with AgentFlow(
            policy_package, model=model, hook_model=hook_model,
            workspace_store_root=tmp_path / "runs",
        ) as agent:
            report = await agent.run(AgentRequest(task_id="task", execution_id="failed", text="Run."), [])
            assert model._closed == 0
            return report

    report = asyncio.run(execute())
    assert report.status == "failed"
    history = Path(report.artifacts["history"]).read_text(encoding="utf-8")
    assert "scripted model failure" in history
    assert model._closed == 1
    assert hook_model._closed == 1


def test_raised_setup_error_closes_model(
    policy_package: Path, tmp_path: Path,
) -> None:
    model = scripted_model()
    duplicate = EvaluatorTool(
        name="duplicate", description="Duplicate", func=lambda: "ok",
    )

    async def execute():
        async with AgentFlow(
            policy_package, model=model, workspace_store_root=tmp_path / "runs",
        ) as agent:
            await agent.run(
                AgentRequest(task_id="task", execution_id="setup-error", text="Run."),
                [duplicate, duplicate],
            )

    with pytest.raises(ValueError, match="Duplicate case-scoped tool"):
        asyncio.run(execute())
    assert model._closed == 1


def test_to_run_request_converts_text_and_documents():
    request = AgentRequest(
        task_id="task",
        execution_id="r0",
        text="review paystub",
        documents=(
            RequestDocumentSpec(
                name="paystub.pdf",
                media_type="application/pdf",
                content=b"%PDF-1.4 fake",
            ),
        ),
    )
    run_request = AgentFlow._to_run_request(request)
    assert run_request.text == "review paystub"
    assert run_request.retain_documents is True
    assert len(run_request.documents) == 1
    document = run_request.documents[0]
    assert document.name == "paystub.pdf"
    assert document.media_type == "application/pdf"


def test_to_run_request_without_documents():
    request = AgentRequest(task_id="task", execution_id="r0", text="just text")
    run_request = AgentFlow._to_run_request(request)
    assert run_request.documents == ()
    assert run_request.retain_documents is False
