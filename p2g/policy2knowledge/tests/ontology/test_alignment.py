"""Offline tests for Stage 2: retrieval, semantic adjudication and reconciliation.

Profiles are small synthetic development data built here, or profiled from the committed Stage 1 fixtures.
Replies are scripted; nothing calls a model.
"""

import json
from pathlib import Path
import threading

import jsonschema
import pytest

from p2g.policy2knowledge.ontology.align import run_align
from p2g.policy2knowledge.ontology.cli import main
from p2g.policy2knowledge.ontology.persistence import read_artifact, read_seed, write_json
from p2g.policy2knowledge.ontology.pipeline import run_profile
from p2g.policy2knowledge.schemas.kg_extraction.protocol import Reply
from p2g.policy2knowledge.schemas.ontology.build import ProfilesFile

import fixture_builder as fb


GENERATED = Path(__file__).parents[2] / "schemas" / "generated" / "ontology"


def count(label: str, n: int = 1) -> dict:
    return {"label": label, "count": n}


def stats(promotable: bool = True) -> dict:
    return {"occurrences": 1, "promotable_occurrences": int(promotable), "documents": 1, "statements": 1, "repeated_statements": 0}


def observation(rec: str, line: int, label: str, promotable: bool = True, input_id: str = "d1") -> dict:
    ref = {"input_id": input_id, "record_id": rec}
    return {
        "at": ref, "context": {"owner": ref, "owner_kind": "entity"},
        "evidence": [{"line": line, "status": "exact", "mention": label, "line_text": f"the {label} text"}],
        "promotable": promotable, **({} if promotable else {"exclusion": "unresolved_claim"}),
    }


def term_ref(rec: str, label: str, kind: str = "type_reference", input_id: str = "d1") -> dict:
    return {"form": "entity", "entity": {"input_id": input_id, "record_id": rec}, "entity_kind": kind, "label": label}


def type_c(key: str, label: str, line: int = 2, aliases: tuple[str, ...] = (), promotable: bool = True, **extra: object) -> dict:
    rec = f"ENT_{key}"
    return {
        "kind": "type", "candidate_id": f"type:{key}", "key": key, "label": label, "surface_forms": [count(label)],
        "aliases": [count(a) for a in aliases], "stats": stats(promotable),
        "observations": [{**observation(rec, line, label, promotable), "via": "declaration", "entity": term_ref(rec, label)}], **extra,
    }


def role_c(key: str, label: str, qualifies: str, line: int = 3) -> dict:
    rec = f"ENT_{key}"
    return {
        "kind": "role", "candidate_id": f"role:{key}", "key": key, "label": label, "surface_forms": [count(label)], "stats": stats(),
        "qualifies": [count(qualifies)],
        "observations": [{**observation(rec, line, label), "via": "declaration", "role": term_ref(rec, label, "role")}],
    }


def property_c(owner: str, attribute: str, unit: str | None = None, line: int = 4) -> dict:
    rec = f"CL_{owner}_{attribute}"
    return {
        "kind": "property", "candidate_id": f"property:{owner}.{attribute}", "key": f"{owner}.{attribute}", "label": attribute,
        "surface_forms": [count(attribute)], "stats": stats(), "owner_type": owner, "attribute": attribute,
        "uses": [count("condition_read")], "units": [count(unit)] if unit else [],
        "observations": [{
            **observation(rec, line, attribute), "use": "condition_read",
            "attribute": {"form": "attribute", "entity": {"input_id": "d1", "record_id": rec}, "attribute": attribute},
        }],
    }


def write_profiles(path: Path, candidates: list[dict]) -> Path:
    artifact = ProfilesFile.model_validate({
        "inputs": [{
            "input_id": "d1", "schema_version": "2.5", "run": {"model": "m", "code_version": "development", "started_at": "2026-01-01T00:00:00Z"},
            "files_read": ["run-manifest.json"], "coverage": {}, "nodes": {}, "edges": {},
        }],
        "candidates": candidates, "findings": [],
    })
    path.mkdir(parents=True, exist_ok=True)
    write_json(path / "profiles.json", artifact)
    return path / "profiles.json"


def eid(key: str, line: int = 2) -> str:
    return f"d1:ENT_{key}:-:L{line}"


class Script:
    """Scripted replies keyed by pair_id; counts calls and is safe to call from threads."""

    def __init__(self, replies: dict[str, dict]):
        self.replies, self.calls, self.lock = replies, [], threading.Lock()

    def __call__(self, request) -> Reply:
        with self.lock:
            self.calls.append(request.pair_id)
        return Reply(text=json.dumps({"pair_id": request.pair_id, **self.replies[request.pair_id]}))


def align(tmp_path: Path, candidates: list[dict], name: str = "out", **options):
    profiles = write_profiles(tmp_path / f"{name}-in", candidates)
    return run_align(profiles, tmp_path / name, ["test"], **options)


def pid(a: str, b: str) -> str:
    return f"candidate:{a}|candidate:{b}"


def terms(result) -> dict:
    return {t.term_id: t for t in result.vocabulary.terms}


def stable(result) -> dict:
    manifest = result.manifest.model_dump(mode="json", exclude={"created_at", "command", "profiles"})
    return {
        "decisions": result.decisions.model_dump(mode="json"), "vocabulary": result.vocabulary.model_dump(mode="json"),
        "alignment": result.alignment.model_dump(mode="json"), "review": result.review.model_dump(mode="json"), "manifest": manifest,
    }


def test_paystub_plays_two_roles_without_duplicating_its_type(tmp_path: Path) -> None:
    runs = [fb.write_run(tmp_path / "a", fb.policy_a()), fb.write_run(tmp_path / "b", fb.policy_b())]
    run_profile([str(r) for r in runs], tmp_path / "profiles", ["test"])
    result = run_align(tmp_path / "profiles" / "profiles.json", tmp_path / "out", ["test"])
    v = terms(result)
    assert [t for t in v.values() if t.members == ["type:paystub"]] and sum("paystub" in t.term_id for t in v.values() if t.kind == "type") == 1
    roles = {m.candidate_id for m in result.alignment.mappings if m.kind == "role_use"}
    assert {"role:primary_document", "role:secondary_document"} <= roles
    proposals = {(p.relation, p.subject, p.object) for p in result.alignment.proposals}
    assert ("role_of", "term:role:primary_document", "term:type:document") in proposals
    decision = next(d for d in result.decisions.decisions if d.basis == "explicit_qualifier")
    assert decision.review_status == "accepted" and decision.evidence
    excluded = [m for m in result.alignment.mappings if m.review == "excluded"]
    assert all(not m.promotable and m.exclusion == "unresolved_claim" for m in excluded) and excluded


def test_stated_abbreviation_merges_and_keeps_both_names(tmp_path: Path) -> None:
    result = align(tmp_path, [type_c("notice_of_assessment", "Notice of Assessment", aliases=("NOA",)), type_c("noa", "NOA", line=5)])
    merged = terms(result)["term:type:noa"]
    assert merged.disposition == "merged" and merged.members == ["type:noa", "type:notice_of_assessment"]
    assert merged.aliases == ["Notice of Assessment"] and merged.review == "auto"
    d = result.decisions.decisions[0]
    assert d.basis == "explicit_alias" and d.review_status == "accepted" and len(d.evidence) == 2


def test_year_end_qualifier_is_never_merged_away(tmp_path: Path) -> None:
    pair = pid("type:income", "type:year_end_income")
    candidates = [type_c("income", "income"), type_c("year_end_income", "year-end income", line=5)]
    bad = Script({pair: {"relation": "equivalent", "evidence_ids": [eid("income")]}})
    rejected = align(tmp_path, candidates, "bad", send=bad)
    assert len(terms(rejected)) == 2 and rejected.decisions.decisions[0].basis == "model_rejected"
    assert rejected.decisions.pairs[0].only_b == ["end", "year"]
    good = Script({pair: {"relation": "broader", "evidence_ids": [eid("income"), eid("year_end_income", 5)]}})
    kept = align(tmp_path, candidates, "good", send=good)
    assert len(terms(kept)) == 2
    assert [(p.relation, p.subject, p.object) for p in kept.alignment.proposals] == [("narrower_than", "term:type:year_end_income", "term:type:income")]
    assert kept.decisions.decisions[0].review_status == "proposed" and kept.manifest.counts["model_calls"] == 1


def test_homonyms_with_different_definitions_stay_distinct(tmp_path: Path) -> None:
    candidates = [property_c("account", "balance", "usd"), property_c("fund", "balance", "units", line=6)]
    pair = pid("property:account.balance", "property:fund.balance")
    pending = align(tmp_path, candidates, "none")
    assert len(terms(pending)) == 2 and pending.decisions.decisions[0].basis == "no_model" and pending.manifest.counts["abstentions"] == 1
    script = Script({pair: {"relation": "distinct", "evidence_ids": [eid("x")]}})
    # the cited evidence uses record IDs of the property candidates
    script.replies[pair]["evidence_ids"] = ["d1:CL_account_balance:-:L4"]
    decided = align(tmp_path, candidates, "yes", send=script)
    assert len(terms(decided)) == 2 and all(t.disposition == "new_concept" for t in decided.vocabulary.terms) and not decided.alignment.proposals


def test_new_term_is_a_new_concept_and_unmatched_is_counted(tmp_path: Path) -> None:
    result = align(tmp_path, [type_c("paystub", "Paystub"), type_c("zebra", "Zebra", line=7)])
    assert {t.disposition for t in result.vocabulary.terms} == {"new_concept"} and result.manifest.counts["unmatched_candidates"] == 2
    assert all(m.review == "auto" for m in result.alignment.mappings)


def test_transitive_equivalence_with_a_distinct_pair_is_isolated(tmp_path: Path) -> None:
    candidates = [type_c("alpha", "alpha"), type_c("beta", "beta", line=3), type_c("gamma", "gamma", line=4)]
    script = Script({
        pid("type:alpha", "type:beta"): {"relation": "equivalent", "evidence_ids": [eid("alpha")]},
        pid("type:beta", "type:gamma"): {"relation": "equivalent", "evidence_ids": [eid("beta", 3)]},
        pid("type:alpha", "type:gamma"): {"relation": "distinct", "evidence_ids": [eid("alpha")]},
    })
    result = align(tmp_path, candidates, send=script, exhaustive=True)
    assert len(result.vocabulary.conflicts) == 1 and result.vocabulary.conflicts[0].code == "equivalence_contradiction"
    assert len(terms(result)) == 3 and {t.disposition for t in result.vocabulary.terms} == {"conflict"}
    assert all(m.review == "needs_review" for m in result.alignment.mappings)
    assert any(i.code == "conflict" for i in result.review.items)


def test_distant_explicit_reference_survives_top_k(tmp_path: Path) -> None:
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({
        "format_version": "ontology-seed/1.0", "seed_id": "dev-seed", "seed_version": "1",
        "terms": [{"term_id": "S_income_doc", "kind": "type", "label": "Income Verification Document", "explicit_ids": ["type:ivd"]}],
    }))
    candidates = [type_c("ivd", "IVD"), type_c("income_verification_documents", "income verification documents", line=5)]
    result = align(tmp_path, candidates, seed=seed, top_k=1, min_score=0.9)
    explicit = next(p for p in result.decisions.pairs if p.pair_id == "candidate:type:ivd|seed:S_income_doc")
    assert [c.channel for c in explicit.channels] == ["explicit"] and next(s for s in explicit.scores if s.channel == "lexical").score == 0
    assert terms(result)["S_income_doc"].members == ["type:ivd"] and terms(result)["S_income_doc"].disposition == "seed"
    assert result.vocabulary.vocabulary_version == "provisional:dev-seed@1"
    assert {m.target.vocabulary_version for m in result.alignment.mappings} == {"provisional:dev-seed@1"}


def test_reviewed_seed_identities_never_merge(tmp_path: Path) -> None:
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({
        "format_version": "ontology-seed/1.0", "seed_id": "dev-seed", "seed_version": "1",
        "terms": [
            {"term_id": "S_a", "kind": "type", "label": "Alpha", "explicit_ids": ["type:x"]},
            {"term_id": "S_b", "kind": "type", "label": "Beta", "explicit_ids": ["type:x"]},
        ],
    }))
    result = align(tmp_path, [type_c("x", "X")], seed=seed)
    assert [c.code for c in result.vocabulary.conflicts] == ["seed_identity_collision"]
    assert {"S_a", "S_b"} <= set(terms(result))


def test_malformed_and_unsupported_replies_are_rejected(tmp_path: Path) -> None:
    candidates = [type_c("alpha", "alpha"), role_c("beta_role", "beta role", "alpha", line=3)]
    pair = pid("role:beta_role", "type:alpha")
    cases = {
        "unknown id": {"relation": "role_of", "role": "a", "evidence_ids": ["nope"]},
        "equivalent across kinds": {"relation": "equivalent", "evidence_ids": [eid("alpha")]},
        "missing evidence": {"relation": "related", "evidence_ids": []},
        "wrong role": {"relation": "role_of", "role": "b", "evidence_ids": [eid("alpha")]},
    }
    # an explicit qualifier would decide this pair, so break it to reach the model path
    candidates[1]["qualifies"] = [count("elsewhere")]
    for name, reply in cases.items():
        result = align(tmp_path, candidates, name.replace(" ", "_"), send=Script({pair: reply}), exhaustive=True)
        decision = result.decisions.decisions[0]
        assert decision.basis == "model_rejected", name
        assert result.manifest.counts["model_rejected"] == 1
    bad_json = align(tmp_path, candidates, "json", exhaustive=True, send=lambda r: Reply(text="{not json"))
    assert bad_json.decisions.decisions[0].basis == "model_rejected"
    failing = align(tmp_path, candidates, "error", exhaustive=True, send=lambda r: Reply(text="", error="truncated"))
    assert failing.decisions.decisions[0].basis == "model_error"


def test_serial_and_concurrent_adjudication_reconcile_identically(tmp_path: Path) -> None:
    names = ["alpha", "alpine", "beta", "betas", "gamma", "gammas"]
    candidates = [type_c(n, n, line=2 + i) for i, n in enumerate(names)]
    replies = {
        pid("type:alpha", "type:alpine"): {"relation": "equivalent", "evidence_ids": [eid("alpha")]},
        pid("type:beta", "type:betas"): {"relation": "related", "evidence_ids": [eid("beta", 4)]},
        pid("type:gamma", "type:gammas"): {"relation": "narrower", "evidence_ids": [eid("gamma", 6)]},
    }
    serial = align(tmp_path, candidates, "serial", send=Script(replies), workers=1, max_calls=50)
    concurrent = align(tmp_path, candidates, "concurrent", send=Script(replies), workers=4, max_calls=50)
    assert stable(serial) == stable(concurrent)


def test_budget_leaves_later_pairs_pending(tmp_path: Path) -> None:
    candidates = [type_c("alpha", "alpha"), type_c("alpine", "alpine", line=3), type_c("beta", "beta", line=4), type_c("betas", "betas", line=5)]
    script = Script({pid("type:alpha", "type:alpine"): {"relation": "related", "evidence_ids": [eid("alpha")]}})
    result = align(tmp_path, candidates, send=script, max_calls=1, exhaustive=True)
    assert result.manifest.counts["model_calls"] == 1 and script.calls == [pid("type:alpha", "type:alpine")]
    assert {d.basis for d in result.decisions.decisions if d.relation == "unresolved"} == {"model_budget"}


def test_candidate_order_does_not_change_the_vocabulary(tmp_path: Path) -> None:
    candidates = [type_c("alpha", "alpha"), type_c("alpine", "alpha"), type_c("zeta", "zeta", line=4)]
    candidates[1]["label"] = "alpha"
    replies = {pid("type:alpha", "type:alpine"): {"relation": "equivalent", "evidence_ids": [eid("alpha")]}}
    forward = align(tmp_path, candidates, "f", send=Script(replies))
    backward = align(tmp_path, candidates[::-1], "b", send=Script(replies))
    assert stable(forward) == stable(backward)
    assert terms(forward)["term:type:alpha"].disposition == "merged" and terms(forward)["term:type:alpha"].review == "needs_review"


def test_replay_cli_validates_and_never_overwrites(tmp_path: Path) -> None:
    candidates = [type_c("alpha", "alpha"), type_c("alpine", "alpine", line=3)]
    profiles = write_profiles(tmp_path / "in", candidates)
    replies = tmp_path / "replies.json"
    replies.write_text(json.dumps({pid("type:alpha", "type:alpine"): {"pair_id": pid("type:alpha", "type:alpine"), "relation": "equivalent", "evidence_ids": [eid("alpha")]}}))
    out = tmp_path / "out"
    assert main(["align", "--profiles", str(profiles), "--out", str(out), "--replies", str(replies)]) == 0
    assert sorted(p.name for p in out.iterdir()) == [
        "align-manifest.json", "alignment.json", "candidate-decisions.json", "review.json", "vocabulary.json",
    ]
    for name, schema in {
        "candidate-decisions": "candidate-decisions", "vocabulary": "vocabulary", "alignment": "alignment", "review": "review",
        "align-manifest": "align-manifest",
    }.items():
        document = json.loads((out / f"{name}.json").read_text())
        jsonschema.Draft202012Validator(json.loads((GENERATED / f"{schema}.schema.json").read_text())).validate(document)
        assert main(["validate", str(out / f"{name}.json")]) == 0
        assert read_artifact(out / f"{name}.json").format_version == document["format_version"]
    assert json.loads((out / "align-manifest.json").read_text())["adjudication"] == "replay"
    assert main(["align", "--profiles", str(profiles), "--out", str(out)]) == 1


def test_seed_must_be_an_explicit_versioned_file(tmp_path: Path) -> None:
    legacy = tmp_path / "ontology.json"
    legacy.write_text(json.dumps({"format_version": "0.1", "entities": []}))
    with pytest.raises(ValueError, match="expected 'ontology-seed/1.0'"):
        read_seed(legacy)
    profiles = write_profiles(tmp_path / "in", [type_c("alpha", "alpha")])
    (profiles.parent / "ontology.json").write_text("{not json")
    result = run_align(profiles, tmp_path / "out", ["test"])
    assert result.manifest.seed is None and result.vocabulary.vocabulary_version == "provisional:cold-start"


def test_retrieval_channels_are_separately_observable(tmp_path: Path) -> None:
    result = align(tmp_path, [
        type_c("paystub", "Paystub", participant_roles=[count("secondary")]),
        type_c("t4", "T4", line=3, participant_roles=[count("secondary")]),
    ], min_score=0.2)
    pair = result.decisions.pairs[0]
    assert [c.channel for c in pair.channels] == ["role"]
    assert {s.channel: s.score for s in pair.scores}["lexical"] == 0 and {s.channel: s.score for s in pair.scores}["role"] > 0.2
