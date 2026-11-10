"""Report readers and shared result output tested without a benchmark integration."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from evaluator import AgentReport, BenchmarkResult, BenchmarkRun, save_run_results, save_summary
from evaluator.results import create_eval_run_dir
from provider import ModelMetadata


def test_scoring_response_uses_final_completed_summary_not_memory(tmp_path):
    history = tmp_path / "history.json"
    history.write_text(json.dumps({"entries": [
        {"status": "completed", "result": {"summary": "First answer."}},
        {"status": "completed", "result": {"summary": "Final answer."}},
        {"status": "failed", "result": {"summary": "Failed answer."}},
    ]}))
    memory = tmp_path / "memory.md"
    memory.write_text("Working memory.")
    report = AgentReport(execution_id="graph", status="completed", artifacts={"history": str(history), "memory": str(memory)})
    assert report.read_scoring_response() == "Final answer."
    assert report.output == "" and report.read_output() == memory.read_text()
    assert report.model_copy(update={"output": "Explicit answer."}).read_scoring_response() == "Explicit answer."
    assert report.model_copy(update={"status": "blocked"}).read_scoring_response() == "Final answer."
    assert report.model_copy(update={"artifacts": {"memory": str(memory)}}).read_scoring_response() == ""
    history.write_text('{"entries": []}')
    assert report.read_scoring_response() == ""
    history.write_text("{")
    with pytest.raises(json.JSONDecodeError):
        report.read_scoring_response()
    history.unlink()
    with pytest.raises(FileNotFoundError):
        report.read_scoring_response()


def test_tool_calls_require_history_and_preserve_invalid_arguments_and_repeats():
    with pytest.raises(ValueError, match="history is required"):
        AgentReport(execution_id="missing", status="completed").read_tool_calls()
    report = AgentReport(execution_id="invalid", status="completed", history=({
        "type": "ai", "data": {"invalid_tool_calls": [{"name": "send_secure_upload_link", "args": "{"}]},
    },))
    assert report.read_tool_calls() == [{"name": "send_secure_upload_link", "args": "{"}]
    assert report.model_copy(update={"history": report.history * 2}).read_tool_calls() == report.read_tool_calls() * 2
    assert report.model_copy(update={"history": ({"type": "ai", "content": "Done."},)}).read_tool_calls() == []


def test_concurrent_run_allocation_uses_utc_default_root_and_sequence(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    import evaluator.results as results_module

    class FrozenClock:
        @classmethod
        def now(cls, tz):
            return datetime(2026, 9, 9, 10, 30, 12, tzinfo=timezone(timedelta(hours=-4))).astimezone(tz)

    monkeypatch.setattr(results_module, "datetime", FrozenClock)
    monkeypatch.chdir(tmp_path)

    def allocate():
        return create_eval_run_dir("policy")

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(allocate) for _ in range(8)]
        outputs = [future.result() for future in futures]
    assert {output.name for output in outputs} == {
        f"eval_20260909_143012_{sequence:04d}" for sequence in range(1, 9)
    }
    for output in outputs:
        assert output.parent.samefile(tmp_path / "benchmark" / "results" / "policy")
        assert (output / "cases").is_dir()


def test_explicit_run_reservation_never_reuses_a_directory(tmp_path):
    output = create_eval_run_dir("policy", results_root=tmp_path, eval_run_id="external-id")
    assert output.name == "external-id"
    with pytest.raises(FileExistsError):
        create_eval_run_dir("policy", results_root=tmp_path, eval_run_id="external-id")
    assert list(output.iterdir()) == [output / "cases"]


@pytest.mark.parametrize("invalid", ["", ".", "..", "a/b", "a\\b", "/absolute", "C:drive", "NUL", "trailing.", "trailing ", "bad\x00name"])
@pytest.mark.parametrize("field", ["policy_id", "eval_run_id"])
def test_run_path_rejects_nonportable_names(tmp_path, field, invalid):
    arguments = {"policy_id": "policy", "eval_run_id": "fixed", field: invalid}
    with pytest.raises(ValueError, match=field):
        create_eval_run_dir(**arguments, results_root=tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("native_id_key", ["task_id", "example_id"])
@pytest.mark.parametrize("num_trials", [1, 2])
def test_results_preserve_native_identity_trials_and_failures(tmp_path, num_trials, native_id_key):
    identities = [
        {"index": index, native_id_key: task_id, "trial": trial}
        for index, task_id in [(2, "gamma"), (0, "alpha")]
        for trial in range(num_trials)
    ]
    run_ids = [f"sample:{item[native_id_key]}:trial{item['trial']}" for item in identities]
    run = BenchmarkRun(
        agent_reports=tuple(AgentReport(
            execution_id=execution_id,
            status="failed" if item["index"] == 0 else "completed",
            output="Answer",
            history=({"type": "ai", "data": {"content": "Answer"}},),
        ) for execution_id, item in zip(run_ids, identities)),
        benchmark_results=tuple(BenchmarkResult(
            execution_id=execution_id,
            native_ids=item,
            score=0.0,
            terminal_reason="agent_error" if item["index"] == 0 else "agent_stop",
        ) for execution_id, item in zip(run_ids, identities)),
    )
    output = tmp_path / "results"
    summary = save_run_results(run, output, {"benchmark": "policy"})
    assert json.loads((output / "summary.json").read_text()) == summary
    for execution_id, item, entry in zip(run_ids, identities, summary, strict=True):
        expected = output / f"task_{item['index']}"
        if num_trials > 1:
            expected /= f"trial_{item['trial']}"
        assert Path(entry["result"]) == expected / "result.json"
        result = json.loads(Path(entry["result"]).read_text())
        assert result["native_ids"] == item
        assert "task_id" not in result
        assert result["index"] == item["index"]
        assert result["trial"] == item["trial"]
        assert result["execution_id"] == execution_id
        assert result["history"][0]["data"]["content"] == "Answer"
        assert result["status"] == ("failed" if item["index"] == 0 else "completed")
        assert "history" not in entry
    assert not list(output.rglob("conversation.json"))
    original = (output / "summary.json").read_bytes()
    with pytest.raises(FileExistsError):
        save_run_results(run, output, {})
    assert (output / "summary.json").read_bytes() == original
    combined = save_summary(summary, tmp_path)
    assert json.loads(combined.read_text()) == summary


def test_results_include_artifact_history_and_default_trial(tmp_path):
    history = tmp_path / "node-history.json"
    history.write_text(json.dumps({"entries": [{"status": "completed"}]}))
    run = BenchmarkRun(
        agent_reports=(AgentReport(execution_id="native", status="completed", artifacts={"history": str(history)}),),
        benchmark_results=(BenchmarkResult(execution_id="native", native_ids={"index": 7}, score=1.0),),
    )
    summary = save_run_results(run, tmp_path / "results", {})
    result = json.loads(Path(summary[0]["result"]).read_text())
    assert result["history"] == {"entries": [{"status": "completed"}]}
    assert result["trial"] == 0
    assert result["agent_record"] is None and result["usage"] is None


def test_standalone_results_store_one_model_record_and_aggregate_usage(tmp_path):
    report = AgentReport(
        execution_id="standalone", status="completed",
        agent_record=ModelMetadata(
            profile="executor", model_id="chosen", provider="bedrock",
            parameters={"temperature": 0}, region=None,
        ),
        usage={
            "input_tokens": 4, "output_tokens": 2, "cache_read_tokens": 0,
            "cache_write_tokens": 0, "model_latency_ms": 10, "call_latency_ms": 12,
        },
        history=({"type": "ai", "data": {"content": "Done."}},),
    )
    run = BenchmarkRun(
        agent_reports=(report,),
        benchmark_results=(BenchmarkResult(execution_id="standalone", native_ids={"index": 0}, score=1.0),),
    )
    summary = save_run_results(run, tmp_path / "results", {})
    result = json.loads(Path(summary[0]["result"]).read_text())

    assert result["agent_record"] == report.agent_record.model_dump(mode="json", exclude_none=True)
    assert result["usage"] == report.usage
    assert result["history"] == list(report.history)
    assert summary[0]["agent_record"] == result["agent_record"]
    assert summary[0]["usage"] == result["usage"]


def test_results_encode_bytes_in_history_as_base64(tmp_path):
    run = BenchmarkRun(
        agent_reports=(AgentReport(execution_id="native", status="completed", history=({"signature": b"\x00\xff"},)),),
        benchmark_results=(BenchmarkResult(execution_id="native", native_ids={"index": 0}, score=1.0),),
    )
    summary = save_run_results(run, tmp_path / "results", {})
    result = json.loads(Path(summary[0]["result"]).read_text())
    assert result["history"] == [{"signature": "AP8="}]


@pytest.mark.parametrize("identity", ["native", "../outside", "C:\\escape", "NUL", "trailing.", "a/b", "a%2Fb"])
def test_results_without_source_index_preserve_identity_inside_output_directory(tmp_path, identity):
    from urllib.parse import unquote

    native_ids = {"example_id": identity, "labels": {"source": "original"}}
    run = BenchmarkRun(
        agent_reports=(AgentReport(execution_id=identity, status="failed"),),
        benchmark_results=(BenchmarkResult(execution_id=identity, native_ids=native_ids, score=0),),
    )
    summary = save_run_results(run, tmp_path, {})
    path = Path(summary[0]["result"])
    assert path.parent.parent == tmp_path
    assert unquote(path.parent.name.removeprefix("execution_")) == identity
    saved = json.loads(path.read_text())
    assert saved["native_ids"] == native_ids
    assert saved["index"] is None and saved["trial"] is None
    with pytest.raises(FileExistsError):
        save_run_results(run, tmp_path, {})


def test_writer_rejects_mismatched_report_and_result_before_writing(tmp_path):
    run = BenchmarkRun(
        agent_reports=(AgentReport(execution_id="left", status="completed"),),
        benchmark_results=(BenchmarkResult(execution_id="right", score=1),),
    )
    with pytest.raises(ValueError, match="IDs must match"):
        save_run_results(run, tmp_path / "results", {})
    assert not (tmp_path / "results").exists()
