"""Fast offline checks for public scope, build integrity and tool-call identities."""

import asyncio
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from evaluator.agentflow import AgentFlow
from evaluator.contracts import AgentRequest
from evaluator.registry import load_registry
from langchain_core.messages import AIMessage

from benchmark.integrations.controller import generate_controllers
from benchmark.integrations.exchange import Batch, EvidenceHit, Manifest, Result, Source
from benchmark.integrations.native_protocol import Channel
from benchmark.integrations.crm.provider import CrmCase
from tests.evaluator.model_helpers import ScriptedModel
from tests.session_helpers import model_session


def batch_path(root: Path) -> Path:
    """Freeze two tiny independent policy scopes and one structured mapping."""
    generate_controllers(root / "controllers", ("travel", "retail"), "search_policy")
    revision = "a" * 40
    scopes = {"travel": ["travel"], "retail": ["retail"]}
    records = {"policy-term": EvidenceHit(
        doc_id="travel", unit_ids=("travel",), text="mapped term", record_refs=("policy-term",),
    ).model_dump(mode="json")}
    sources = [
        Source(
            schema_version=1, corpus_id="crm", doc_id=key, unit_id=key, text=f"{key} policy",
            locator=f"{key}.md", source_revision=revision,
        ) for key in scopes
    ]
    (root / "records.json").write_text(json.dumps(records), "utf-8")
    (root / "replay.json").write_text(json.dumps({"ok": ["travel"], "bad": ["retail"], "none": []}), "utf-8")
    with (root / "sources.jsonl").open("w", encoding="utf-8") as stream:
        for source in sources:
            print(source.model_dump_json(), file=stream)
    artifacts = {
        file.relative_to(root).as_posix(): hashlib.sha256(file.read_bytes()).hexdigest()
        for file in root.rglob("*") if file.is_file()
    }
    manifest = dict(
        schema_version=1, dataset="crm", snapshot_id=revision, agentflow_revision=revision,
        run_id="fixture", method_id="fixture", build_id="test", controller_ref="controllers",
        roles=dict(actor="gpt-6.2-sol", simulator="gpt-6.1-terra", judge="gpt-6-luna"),
        role_config_id="fixture", max_turns=5, timeout=10, artifacts=artifacts, scopes=scopes,
        retrieval=dict(implementation="replay", max_units=1, max_tokens=512),
        episodes=[dict(execution_id="test", task_id="example", scope_id="travel", trial=1)],
    )
    path = root / "episode_manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_scoped_replay_and_integrity(tmp_path):
    path = batch_path(tmp_path)
    batch = Batch(path, None)
    assert batch.search("travel", "ok", 0)[1][0]["text"] == "travel policy"
    assert batch.search("travel", "none", 1) == ([], [])
    with pytest.raises(ValueError, match="scope"):
        batch.search("travel", "bad", 1)
    with pytest.raises(KeyError):
        batch.search("travel", "missing", 3)
    (tmp_path / "sources.jsonl").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="Artifact changed"):
        Batch(path, None)


def test_frozen_mapping_reaches_retrieval(monkeypatch, tmp_path):
    path = batch_path(tmp_path)
    manifest = json.loads(path.read_bytes())
    name = "supplied:search"
    manifest["retrieval"]["implementation"] = name
    path.write_text(json.dumps(manifest), "utf-8")
    with pytest.raises(ValueError, match="trusted"):
        Batch(path, None)
    hit = EvidenceHit(
        doc_id="travel", unit_ids=("travel",), text="mapped term", record_refs=("policy-term",),
    )
    seen = []

    def retrieve(request):
        seen.append(request)
        return [hit]

    monkeypatch.setattr("benchmark.integrations.exchange.import_module", lambda _: SimpleNamespace(search=retrieve))
    batch = Batch(path, name)
    assert batch.search("travel", "public", 2)[1][0]["text"] == "mapped term"
    assert (seen[0].scope_id, seen[0].turn, seen[0].build_id) == ("travel", 2, "test")
    assert delivered_text(batch, monkeypatch, tmp_path, "mapped") == "mapped term"
    hit = hit.model_copy(update={"text": "altered"})
    with pytest.raises(ValueError, match="altered"):
        batch.search("travel", "public", 3)
    manifest["retrieval"]["implementation"] = "full_document"
    path.write_text(json.dumps(manifest), "utf-8")
    assert delivered_text(Batch(path, None), monkeypatch, tmp_path, "original") == "travel policy"
    manifest["retrieval"]["max_tokens"] = 1
    path.write_text(json.dumps(manifest), "utf-8")
    assert Batch(path, None).search("travel", "q", 0) == (["travel"], [])


def delivered_text(batch: Batch, monkeypatch, root: Path, execution_id: str) -> str:
    """Read the actual tool observation received by the next AgentFlow model turn."""
    case = CrmCase(batch, batch.manifest.episodes[0], root, {})
    tool = case._bind(case._text_tool("search_policy", "query", "Look up policy"))
    model = ScriptedModel(responses=[
        AIMessage(content="", tool_calls=[{"name": "search_policy", "args": {"query": "public"}, "id": "q"}]),
        AIMessage(content="", tool_calls=[{"name": "Submit_Result_serve", "args": {"summary": "Done."}, "id": "end"}]),
    ])
    with model_session(monkeypatch, model) as session:
        agent = AgentFlow(batch.controllers / "travel/package", provider_session=session, workspace_store_root=root)
        request = AgentRequest(execution_id=execution_id, task_id="test", text="Look up travel policy")
        report = asyncio.run(agent.run(request, [tool]))
    assert report.status == "completed"
    return json.loads(model._contexts[1][-1].content)[0]["text"]


def test_reject_repeated_call_before_any_native_write(monkeypatch):
    channel = Channel("episode")
    payload = dict(execution_id="episode", seq=1, call_id="write", name="pay", arguments={})
    monkeypatch.setattr("builtins.input", lambda: json.dumps(payload))
    assert channel.receive().name == "pay"
    payload["seq"] = 2
    with pytest.raises(ValueError, match="identity"):
        channel.receive()


@pytest.mark.skipif("EPISODE_REPLAYS" not in os.environ, reason="Shared wire fixture lives in Policy2Graph")
def test_shared_wire_fixture():
    path = Path(os.environ["EPISODE_REPLAYS"]) / "tests/benchmark/fixtures/episodes/exchange.json"
    fixture = json.loads(path.read_bytes())
    manifest = Manifest.model_validate(fixture["manifest"])
    result = Result.model_validate(fixture["result"])
    assert result.execution_id == manifest.episodes[0].execution_id
    assert result.roles == manifest.roles


def test_retry_requires_contiguous_errors_and_never_repeats_a_completed_case(tmp_path):
    path = batch_path(tmp_path)
    data = json.loads(path.read_bytes())
    data["infra_retries"] = 2
    data["episodes"] += [
        dict(data["episodes"][0], execution_id=f"trial{n}", trial=n)
        for n in range(2, 7)
    ]
    path.write_text(json.dumps(data), "utf-8")
    batch = Batch(path, None)
    history = tmp_path / "prior.jsonl"
    next_attempt = tmp_path / "second.jsonl"
    reason = "Worker disconnected and the saved trace cannot be regraded"
    with pytest.raises(ValueError, match="cap"):
        batch.select(4, [], reason)
    with pytest.raises(ValueError, match="reason"):
        batch.select(2, [history], None)
    first = []
    outcomes = [
        (1, None), (0, None), (None, "controller_failed"), (None, "invalid_output"),
        (None, "judge_error"), (None, "infra_error"),
    ]
    for episode, (score, error) in zip(data["episodes"], outcomes, strict=True):
        first.append(Result(
            schema_version=1, manifest_hash=batch.digest, build_id=data["build_id"],
            execution_id=episode["execution_id"], task_id=episode["task_id"], trial=episode["trial"],
            attempt=1, role_config_id=data["role_config_id"], roles=batch.manifest.roles,
            termination="test", native_score=score, checks={}, error_kind=error,
            trace_ref="restricted/test", usage=[], scorer_version=data["snapshot_id"],
        ))
    with history.open("w", encoding="utf-8") as file:
        for row in reversed(first):
            print(row.model_dump_json(), file=file)
    assert [e.trial for e in batch.select(2, [history], reason)] == [5, 6]
    second = first[-1].model_copy(update={"attempt": 2})
    next_attempt.write_text(second.model_dump_json(), encoding="utf-8")
    assert [e.trial for e in batch.select(3, [history, next_attempt], reason)] == [6]
    for invalid in (
        first[0].model_copy(update={"attempt": 2}),
        second.model_copy(update={"manifest_hash": "b" * 64}),
        first[-1],
    ):
        next_attempt.write_text(invalid.model_dump_json(), encoding="utf-8")
        with pytest.raises(ValueError, match="identity"):
            batch.select(3, [history, next_attempt], reason)
    history.write_text(first[0].model_dump_json(), encoding="utf-8")
    with pytest.raises(ValueError, match="No unresolved"):
        batch.select(2, [history], reason)


@pytest.mark.parametrize(("name", "other", "expected"), [
    ("crm", "tau_banking", "CrmEvaluator"),
    ("tau_banking", "crm", "BankingEvaluator"),
])
def test_independent_registration(name, other, expected, tmp_path):
    cls = load_registry()[name].load()
    assert cls.__name__ == expected
    assert cls.__module__ == f"benchmark.integrations.{name}.evaluator"
    cfg = dict(manifest=batch_path(tmp_path), dataset_root=tmp_path, output_dir=tmp_path / "out")
    with pytest.raises(ValueError, match="benchmark"):
        cls({**cfg, "benchmark": other})
    with pytest.raises(ValueError, match="registered native snapshot"):
        cls(cfg).validate()
    with pytest.raises(ValueError, match="task_ids"):
        cls({**cfg, "task_ids": ["foreign"]})


def test_native_score_unavailable_is_not_a_zero(tmp_path):
    cls = load_registry()["crm"].load()
    runner = cls(dict(manifest=batch_path(tmp_path), dataset_root=tmp_path, output_dir=tmp_path / "out"))
    runner.batch = Batch(runner.config.manifest, None)
    runner.selected = runner.batch.manifest.episodes
    outcome = dict(termination="stopped", error_kind="judge_error", native_score=None, checks={}, usage=[])
    row = dict(
        status="completed", score=0.0, native_ids={"schedule_id": "test"},
        diagnostics={"evaluation": {"native": outcome}},
    )
    result, = runner.export_results([row])
    assert result.native_score is None and result.error_kind == "judge_error"
    with pytest.raises(ValueError, match="duplicate"):
        runner.export_results([row, row])
