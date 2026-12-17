"""Offline tests for rule extraction (schema 2.5); the model is a scripted fake."""

import hashlib
import json
from pathlib import Path

import jsonschema
import pytest
from pydantic import ValidationError

from p2g.policy2knowledge.kg_extraction.extract import run
from p2g.policy2knowledge.kg_extraction.models import Condition, InformationRelation, Rule
from p2g.policy2knowledge.kg_extraction.protocol import ProposedInformationRelation, ProposedRule, Reply, Request
from p2g.policy2knowledge.kg_extraction.source import index_source


SOURCE = (
    "# Policy\n"                                                     # 1
    "Agents must review requests.\n"                                 # 2
    "If the line is suspended:\n"                                    # 3
    "- Ask the user to reboot.\n"                                    # 4
    "- Record the status.\n"                                         # 5
    "\n"                                                             # 6
    "Roaming means using another network.\n"                         # 7
    "If the line is suspended and roaming is off, enable roaming.\n"  # 8
)


def condition(cid: str, subject: str, operator: str, value: object) -> dict:
    return {"condition_id": cid, "subject": subject, "operator": operator, "value": value}


def rule(rid: str, tree: object, do: str, lines: list[int], modality: str = "must", branch: str | None = None) -> dict:
    return {
        "rule_id": rid, "condition": tree, "branch": branch or (None if tree is None else "yes"), "lines": lines,
        "action": {"actor": "agent", "modality": modality, "do": do},
    }


def batch(conditions=(), rules=(), information=(), issues=(), relations=()) -> dict:
    return {
        "conditions": list(conditions), "rules": list(rules),
        "information": list(information), "issues": list(issues), "relations": list(relations),
    }


SUSPENDED = condition("C_0003_01", "line status", "equal", "suspended")
FIRST = batch([SUSPENDED], [
    rule("R_L0002_01", None, "review requests", [2]),
    rule("R_L0004_01", "C_0003_01", "ask the user to reboot", [4, 3]),
])
SECOND = batch(
    [
        # Same check registered again under another ID: merged in the output.
        condition("C_0008_01", "Line status", "equal", "Suspended"),
        condition("C_0008_02", "line roaming enabled", "equal", False),
    ],
    [
        rule("R_L0005_01", "C_0003_01", "record the status", [5, 3]),
        rule("R_L0008_01", {"all": ["C_0008_01", "C_0008_02"]}, "enable roaming", [8]),
    ],
    [{"information_id": "I_L0007_01", "kind": "definition", "text": "Roaming is use of another network", "lines": [7]}],
)
NO_CHANGE = {"upsert": batch(), "discard": []}


def relation(rid: str, kind: str, start: str, end: str, lines: list[int], **extra: object) -> dict:
    return {"relation_id": rid, "type": kind, "from": start, "to": end, "lines": lines, **extra}


SEQUENCE = relation("E_L0005_01", "sequential", "R_L0004_01", "R_L0005_01", [5, 4])
DEFINES = relation("E_L0007_01", "defines", "I_L0007_01", "R_L0008_01", [7, 8])
PARALLEL = {"relation_id": "E_L0008_01", "type": "parallel", "members": ["R_L0002_01", "R_L0005_01", "R_L0008_01"], "lines": [8]}
# C_0008_01 is merged into C_0003_01 at the end, so via_condition must be rewritten.
GATE = relation("E_L0008_02", "conditional", "R_L0004_01", "R_L0008_01", [8], via_condition="C_0008_01", branch="yes")
RELATED = {**SECOND, "relations": [SEQUENCE, DEFINES, PARALLEL, GATE]}


def execute(tmp_path: Path, replies: list, batch_size: int = 4, source: str = SOURCE):
    policy = tmp_path / "policy.md"
    policy.write_text(source, encoding="utf-8")
    requests: list[Request] = []
    queue = iter(replies)

    def send(request: Request) -> Reply:
        requests.append(request)
        value = next(queue)
        if isinstance(value, Reply):
            return value
        if isinstance(value, dict):
            jsonschema.Draft202012Validator(request.response_schema).validate(value)
            return Reply(text=json.dumps(value), input_tokens=100, output_tokens=10, cost_usd=0.01)
        return Reply(text=value)

    output = tmp_path / "run"
    try:
        result = run(policy, output, send, model="fake", settings={}, batch_size=batch_size)
    except Exception as error:
        return error, requests, output
    return result, requests, output


def manifest(output: Path) -> dict:
    return json.loads((output / "run-manifest.json").read_text())


def test_healthy_run_writes_only_result_files(tmp_path: Path) -> None:
    result, requests, output = execute(tmp_path, [FIRST, RELATED, NO_CHANGE])
    assert [r.phase for r in requests] == ["extract", "extract", "reconcile"]
    assert sorted(p.name for p in output.iterdir()) == [
        "atomic-rules.json", "bundles.json", "conditions.json", "entities.json", "information.json",
        "issues.json", "relations.json", "run-manifest.json",
    ]
    rules = {r["rule_id"]: r for r in json.loads((output / "atomic-rules.json").read_text())["rules"]}
    assert rules["R_L0004_01"] == {
        "rule_id": "R_L0004_01",
        "original_line": {"3": "If the line is suspended:", "4": "- Ask the user to reboot."},
        "condition": "C_0003_01",
        "branch": "yes",
        "action": {"actor": "agent", "modality": "must", "do": "ask the user to reboot"},
    }
    assert rules["R_L0002_01"]["condition"] is None and "branch" not in rules["R_L0002_01"]
    assert rules["R_L0008_01"]["condition"] == {"all": ["C_0003_01", "C_0008_02"]}
    conditions = json.loads((output / "conditions.json").read_text())
    assert conditions["schema_version"] == "2.5"
    assert [c["condition_id"] for c in conditions["conditions"]] == ["C_0003_01", "C_0008_02"]
    assert conditions["conditions"][1]["value"] is False
    info = json.loads((output / "information.json").read_text())["information"]
    assert info[0]["original_line"] == {"7": "Roaming means using another network."}
    record = manifest(output)
    assert record["status"] == "completed"
    assert record["counts"] == {
        "rules": 4, "conditions": 2, "information": 1, "issues": 0, "relations": 4,
        "entities": 0, "scopes": 0, "bundles": 0, "events": 0, "claims": 0, "calculations": 0,
    }
    assert [c["lines"] for c in record["calls"]] == ["1-4", "5-8", None]
    assert record["input_tokens"] == 300 and record["cost_usd"] == pytest.approx(0.03)
    assert record["source"]["sha256"] == hashlib.sha256(SOURCE.encode()).hexdigest()
    assert len(result.rules) == 4


def test_682_lines_need_18_extraction_calls_and_one_reconciliation(tmp_path: Path) -> None:
    source = "".join(f"Agents must do task {n}.\n" for n in range(1, 683))
    replies = [
        batch(rules=[rule(f"R_L{n:04d}_01", None, f"do task {n}", [n]) for n in range(first, min(first + 40, 683))])
        for first in range(1, 683, 40)
    ]
    result, requests, _ = execute(tmp_path, [*replies, NO_CHANGE], batch_size=40, source=source)
    assert len(requests) == 19
    assert len(result.rules) == 682


def test_bad_item_gets_one_targeted_repair_and_valid_items_are_kept(tmp_path: Path) -> None:
    bad = batch(FIRST["conditions"], [
        FIRST["rules"][0],
        rule("R_L0004_01", "C_0003_01", "ask the user to reboot", [4, 3], modality="ought"),
    ])
    repair = {"corrections": [{"kind": "replace", "problem_id": "P1", "item": FIRST["rules"][1]}], "additions": batch()}
    # Invalid replies are sent as raw text: they would not pass the advertised schema.
    result, requests, _ = execute(tmp_path, [json.dumps(bad), repair, SECOND, NO_CHANGE])
    assert [r.phase for r in requests] == ["extract", "repair", "extract", "reconcile"]
    assert [p.kind for p in requests[1].failed_items] == ["rules"]
    assert [r.rule_id for r in requests[1].known_items.rules] == ["R_L0002_01"]
    assert len(result.rules) == 4


def test_unknown_reference_is_repaired_and_unused_conditions_are_dropped(tmp_path: Path) -> None:
    bad = batch(
        [SUSPENDED, condition("C_0002_01", "request type", "equal", "new")],
        [FIRST["rules"][0], rule("R_L0004_01", "C_0009_01", "ask the user to reboot", [4, 3])],
    )
    repair = {"corrections": [{"kind": "replace", "problem_id": "P1", "item": FIRST["rules"][1]}], "additions": batch()}
    result, requests, _ = execute(tmp_path, [bad, repair, SECOND, NO_CHANGE])
    [problem] = requests[1].failed_items
    assert "unknown condition IDs ['C_0009_01']" in problem.error
    assert [c.condition_id for c in result.conditions] == ["C_0003_01", "C_0008_02"]


def test_repair_discard_is_recorded(tmp_path: Path) -> None:
    bad = batch(FIRST["conditions"], [*FIRST["rules"], rule("R_L0004_02", "C_0003_01", "reboot again", [4], modality="ought")])
    repair = {"corrections": [{"kind": "discard", "problem_id": "P1", "reason": "Duplicate of R_L0004_01"}], "additions": batch()}
    _, _, output = execute(tmp_path, [json.dumps(bad), repair, SECOND, NO_CHANGE])
    assert manifest(output)["discarded"] == [{"item_id": "R_L0004_02", "phase": "repair", "reason": "Duplicate of R_L0004_01"}]


def test_uncovered_line_requests_only_the_missing_item(tmp_path: Path) -> None:
    partial = batch(FIRST["conditions"], FIRST["rules"][1:])
    repair = {"corrections": [], "additions": batch(rules=[FIRST["rules"][0]])}
    result, requests, _ = execute(tmp_path, [partial, repair, SECOND, NO_CHANGE])
    assert requests[1].uncovered_lines == [2]
    assert requests[1].failed_items == []
    assert len(result.rules) == 4


def test_line_still_uncovered_after_repair_becomes_a_review_issue(tmp_path: Path) -> None:
    partial = batch(FIRST["conditions"], FIRST["rules"][1:])
    result, requests, _ = execute(tmp_path, [partial, {"corrections": [], "additions": batch()}, SECOND, NO_CHANGE])
    assert [r.phase for r in requests] == ["extract", "repair", "extract", "reconcile"]
    [issue] = result.issues
    assert issue.issue_id == "Q_L0002_00" and issue.kind == "uncovered"
    assert issue.original_line == {"2": "Agents must review requests."}


def test_repair_output_still_invalid_is_discarded_and_its_lines_flagged(tmp_path: Path) -> None:
    bad = batch(FIRST["conditions"], [
        rule("R_L0002_01", None, "review requests", [2], modality="ought"),
        rule("R_L0004_01", "C_0009_01", "ask the user to reboot", [4, 3]),
    ])
    still_bad = {
        "corrections": [
            # The rule's fields where the replacement item belongs.
            {"kind": "replace", "problem_id": "P1", **rule("R_L0002_01", None, "review requests", [2])},
            {"kind": "replace", "problem_id": "P2", "item": rule("R_L0004_01", "C_0009_02", "ask", [4])},
        ],
        "additions": batch(
            rules=[rule("R_L0004_02", {"all": ["C_0003_01", {"not": "I_L0007_01"}]}, "reboot", [4])],
            relations=[relation("E_L0005_01", "sequential", "R_L0002_01", "R_L0004_02", [5])],
        ),
    }
    result, requests, output = execute(tmp_path, [json.dumps(bad), json.dumps(still_bad), SECOND, NO_CHANGE])
    assert [r.phase for r in requests] == ["extract", "repair", "extract", "reconcile"]
    record = manifest(output)
    assert record["status"] == "completed"
    reasons = {d["item_id"]: d["reason"] for d in record["discarded"]}
    assert reasons["R_L0002_01"].startswith("Repair returned an invalid correction")
    assert "unknown condition IDs ['C_0009_02']" in reasons["R_L0004_01"]
    assert reasons["R_L0004_02"].startswith("Invalid addition")
    assert reasons["E_L0005_01"] == "E_L0005_01 first line 5 must lie within 1-4"
    assert {i.issue_id for i in result.issues} >= {"Q_L0002_00", "Q_L0004_00"}


def test_items_outside_the_batch_are_dropped_without_a_repair(tmp_path: Path) -> None:
    early = batch(FIRST["conditions"], [*FIRST["rules"], rule("R_L0005_01", "C_0003_01", "record the status", [5, 3])])
    result, requests, output = execute(tmp_path, [early, SECOND, NO_CHANGE])
    assert [r.phase for r in requests] == ["extract", "extract", "reconcile"]
    assert len(result.rules) == 4
    assert manifest(output)["discarded"] == [
        {"item_id": "R_L0005_01", "phase": "extract", "reason": "First line 5 is outside batch 1-4"},
    ]


def test_incomplete_reply_fails_without_retry(tmp_path: Path) -> None:
    reply = Reply(text="", input_tokens=5, output_tokens=7, error="Model stopped with 'max_tokens'")
    error, requests, output = execute(tmp_path, [reply])
    assert error is not None and len(requests) == 1
    record = manifest(output)
    assert record["status"] == "failed" and len(record["calls"]) == 1


@pytest.mark.parametrize("reply", ["not json", json.dumps({"$PARAMETER_VALUE": "{"}), json.dumps({"rules": []})])
def test_reply_without_the_contract_fields_is_sent_once_more(tmp_path: Path, reply: str) -> None:
    error, requests, output = execute(tmp_path, [reply, reply])
    assert error is not None and len(requests) == 2
    record = manifest(output)
    assert record["status"] == "failed" and len(record["calls"]) == 2
    (tmp_path / "retry").mkdir()
    result, requests, _ = execute(tmp_path / "retry", [reply, FIRST, SECOND, NO_CHANGE])
    assert [r.phase for r in requests] == ["extract", "extract", "extract", "reconcile"]
    assert len(result.rules) == 4


def test_reconciliation_discard_prunes_orphan_conditions(tmp_path: Path) -> None:
    patch = {
        "upsert": batch(issues=[{
            "issue_id": "Q_L0008_01", "kind": "ambiguity", "description": "Which network counts as home?",
            "item_ids": ["R_L0002_01"], "lines": [8],
        }]),
        "discard": [{"item_id": "R_L0008_01", "reason": "Covered by the issue"}],
    }
    result, _, output = execute(tmp_path, [FIRST, SECOND, patch])
    assert [c.condition_id for c in result.conditions] == ["C_0003_01"]
    assert result.issues[0].original_line == {"8": SOURCE.splitlines()[7]}
    assert manifest(output)["discarded"][0]["phase"] == "reconcile"


def test_relations_are_written_with_evidence_and_renamed_conditions(tmp_path: Path) -> None:
    _, _, output = execute(tmp_path, [FIRST, RELATED, NO_CHANGE])
    document = json.loads((output / "relations.json").read_text())
    assert document["schema_version"] == "2.5"
    relations = {r["relation_id"]: r for r in document["relations"]}
    assert list(relations) == ["E_L0005_01", "E_L0007_01", "E_L0008_01", "E_L0008_02"]
    assert relations["E_L0005_01"] == {
        "relation_id": "E_L0005_01", "type": "sequential", "from": "R_L0004_01", "to": "R_L0005_01",
        "original_line": {"4": "- Ask the user to reboot.", "5": "- Record the status."},
    }
    assert relations["E_L0008_01"]["members"] == ["R_L0002_01", "R_L0005_01", "R_L0008_01"]
    assert relations["E_L0008_02"]["via_condition"] == "C_0003_01" and relations["E_L0008_02"]["branch"] == "yes"
    assert relations["E_L0007_01"]["type"] == "defines"


BAD_RELATIONS = [
    (relation("E_L0007_02", "exemplifies", "I_L0007_01", "R_L0008_01", [7]),
     "exemplifies must start at example information; I_L0007_01 is definition"),
    (relation("E_L0005_02", "conditional", "R_L0005_01", "R_L0008_01", [5], via_condition="C_0003_01", branch="yes"),
     "via_condition C_0003_01 is not in the condition of R_L0008_01"),
    (relation("E_L0005_02", "conditional", "R_L0002_01", "R_L0005_01", [5], via_condition="C_0003_01", branch="no"),
     "branch no does not match the branch yes of R_L0005_01"),
    (relation("E_L0005_02", "conditional", "R_L0002_01", "R_L0005_01", [5], via_condition="C_0003_01"),
     "needs via_condition and branch"),
    (relation("E_L0005_02", "sequential", "R_L0004_01", "R_L0005_01", [5]), "Repeats relation E_L0005_01"),
    (relation("E_L0005_02", "conditional", "R_L0004_01", "R_L0005_01", [5], via_condition="C_0003_01", branch="yes"),
     "both sequential and conditional"),
    (relation("E_L0005_02", "sequential", "R_L0005_01", "R_L0006_01", [5]), "unknown item IDs ['R_L0006_01']"),
    (relation("E_L0005_02", "sequential", "R_L0005_01", "R_L0005_01", [5]), "cannot link an item to itself"),
    (relation("E_L0005_02", "sequential", "R_L0004_01", "R_L0008_01", [5], via_condition="C_0008_01"),
     "only allowed on conditional"),
    (relation("E_L0005_02", "sequential", "R_L0005_01", "I_L0007_01", [5]), "String should match pattern"),
    (relation("E_L0005_02", "sequential", "R_L0002_01", "R_L0008_01", [5]), "orders members of parallel group E_L0008_01"),
    (relation("E_L0007_02", "context", "I_L0007_01", "I_L0008_01", [7]), "context must end at a rule it informs"),
]


@pytest.mark.parametrize("modality", ["will", "ought"])
def test_rule_rejects_unknown_modality(modality: str) -> None:
    with pytest.raises(ValidationError, match="modality"):
        Rule.model_validate({
            "rule_id": "R_L0002_01", "original_line": {"2": "x"}, "condition": None,
            "action": {"actor": "system", "modality": modality, "do": "update the status"},
        })


def test_results_from_must_end_at_a_rule() -> None:
    data = {"relation_id": "E_L0007_01", "type": "results_from", "from": "I_L0007_01", "to": "I_L0008_01"}
    for contract, extra in ((InformationRelation, {"original_line": {"7": "x"}}), (ProposedInformationRelation, {"lines": [7]})):
        with pytest.raises(ValidationError, match="results_from must end at the rule that causes the outcome"):
            contract.model_validate({**data, **extra})


def test_outcome_information_links_to_the_rule_that_causes_it(tmp_path: Path) -> None:
    outcome = {
        "information_id": "I_L0007_01", "kind": "context",
        "text": "When the status is recorded, the line will be flagged.", "lines": [7],
    }
    cause = relation("E_L0007_01", "results_from", "I_L0007_01", "R_L0005_01", [7, 5])
    result, requests, _ = execute(tmp_path, [FIRST, {**SECOND, "information": [outcome], "relations": [cause]}, NO_CHANGE])
    assert [r.phase for r in requests] == ["extract", "extract", "reconcile"]
    [written] = result.relations
    assert (written.type, written.from_, written.to) == ("results_from", "I_L0007_01", "R_L0005_01")
    assert "results_from" in requests[0].instructions


# Line 3 is a check with both branches: reboot when suspended, an inferred "do nothing" otherwise.
CHECK = rule("R_L0003_01", None, "check whether the line is suspended", [3])
DO_NOTHING = rule("R_L0003_02_inf", "C_0003_01", "do nothing", [3], modality="should", branch="no")
BRANCHED = batch([SUSPENDED], [*FIRST["rules"], CHECK, DO_NOTHING], relations=[
    relation("E_L0003_01", "conditional", "R_L0003_01", "R_L0004_01", [3, 4], via_condition="C_0003_01", branch="yes"),
    relation("E_L0003_02", "conditional", "R_L0003_01", "R_L0003_02_inf", [3], via_condition="C_0003_01", branch="no"),
])


def test_check_branches_and_inferred_rule_are_written(tmp_path: Path) -> None:
    informs = relation("E_L0007_01", "context", "I_L0007_01", "R_L0008_01", [7, 8])
    _, _, output = execute(tmp_path, [BRANCHED, {**SECOND, "relations": [informs]}, NO_CHANGE])
    rules = {r["rule_id"]: r for r in json.loads((output / "atomic-rules.json").read_text())["rules"]}
    assert rules["R_L0003_02_inf"]["condition"] == "C_0003_01" and rules["R_L0003_02_inf"]["branch"] == "no"
    assert "branch" not in rules["R_L0003_01"]
    relations = json.loads((output / "relations.json").read_text())["relations"]
    assert [(r["to"], r.get("branch")) for r in relations] == [
        ("R_L0004_01", "yes"), ("R_L0003_02_inf", "no"), ("R_L0008_01", None),
    ]
    assert relations[2]["type"] == "context"


@pytest.mark.parametrize(("changes", "error"), [
    ({"action": {"actor": "agent", "modality": "should", "do": "ask again"}}, "must be agent / should / 'do nothing'"),
    ({"condition": None, "branch": None}, "needs the condition and branch it fills"),
    ({"rule_id": "R_L0003_02", "branch": None}, "needs branch yes or no"),
    ({"rule_id": "R_L0003_02", "condition": None}, "branch is only allowed on a rule with a condition"),
])
def test_rule_branch_and_inferred_shape(changes: dict, error: str) -> None:
    with pytest.raises(ValidationError, match=error):
        ProposedRule.model_validate({**DO_NOTHING, **changes})


def test_no_relation_may_leave_an_inferred_rule(tmp_path: Path) -> None:
    onward = relation("E_L0003_03", "sequential", "R_L0003_02_inf", "R_L0004_01", [3])
    repair = {"corrections": [{"kind": "discard", "problem_id": "P1", "reason": "Not stated"}], "additions": batch()}
    _, requests, _ = execute(tmp_path, [{**BRANCHED, "relations": [*BRANCHED["relations"], onward]}, repair, SECOND, NO_CHANGE])
    [problem] = requests[1].failed_items
    assert "R_L0003_02_inf is an inferred rule" in problem.error


def test_inferred_rule_left_without_its_check_is_pruned(tmp_path: Path) -> None:
    patch = {"upsert": batch(), "discard": [{"item_id": "R_L0003_01", "reason": "Not a separate check"}]}
    result, _, output = execute(tmp_path, [BRANCHED, SECOND, patch])
    assert "R_L0003_02_inf" not in {r.rule_id for r in result.rules}
    assert {d["item_id"]: d["reason"] for d in manifest(output)["discarded"]}["R_L0003_02_inf"] == (
        "No conditional relation leads to this inferred rule"
    )


@pytest.mark.parametrize(("bad", "error"), BAD_RELATIONS)
def test_invalid_relation_is_sent_to_repair(tmp_path: Path, bad: dict, error: str) -> None:
    reply = {**RELATED, "relations": [*RELATED["relations"], bad]}
    repair = {"corrections": [{"kind": "discard", "problem_id": "P1", "reason": "Not stated"}], "additions": batch()}
    # Sent as raw text: some of these would not pass the advertised schema.
    result, requests, _ = execute(tmp_path, [FIRST, json.dumps(reply), repair, NO_CHANGE])
    assert [r.phase for r in requests] == ["extract", "extract", "repair", "reconcile"]
    [problem] = requests[2].failed_items
    assert problem.kind == "relations" and error in problem.error
    assert len(result.relations) == 4


def test_context_information_cannot_start_defines(tmp_path: Path) -> None:
    background = {"information_id": "I_L0007_01", "kind": "context", "text": "Roaming background", "lines": [7]}
    reply = {**RELATED, "information": [background]}
    repair = {"corrections": [{"kind": "discard", "problem_id": "P1", "reason": "Background only"}], "additions": batch()}
    result, requests, _ = execute(tmp_path, [FIRST, reply, repair, NO_CHANGE])
    [problem] = requests[2].failed_items
    assert problem.error == "defines must start at definition information; I_L0007_01 is context"
    assert [r.relation_id for r in result.relations] == ["E_L0005_01", "E_L0008_01", "E_L0008_02"]


def test_cycle_left_by_repair_is_discarded(tmp_path: Path) -> None:
    back = relation("E_L0005_02", "sequential", "R_L0005_01", "R_L0004_01", [5])
    reply = {**RELATED, "relations": [*RELATED["relations"], back]}
    keep = {"corrections": [
        {"kind": "replace", "problem_id": "P1", "item": SEQUENCE},
        {"kind": "replace", "problem_id": "P2", "item": back},
    ], "additions": batch()}
    result, requests, output = execute(tmp_path, [FIRST, reply, keep, NO_CHANGE])
    assert [p.original["relation_id"] for p in requests[2].failed_items] == ["E_L0005_01", "E_L0005_02"]
    assert all("form a cycle" in p.error for p in requests[2].failed_items)
    discarded = {d["item_id"]: d["reason"] for d in manifest(output)["discarded"]}
    assert "form a cycle" in discarded["E_L0005_01"] and "form a cycle" in discarded["E_L0005_02"]
    assert "E_L0005_02" not in {r.relation_id for r in result.relations}


def test_relation_to_a_later_item_is_discarded_without_repair(tmp_path: Path) -> None:
    early = relation("E_L0004_01", "sequential", "R_L0004_01", "R_L0008_01", [4])
    result, requests, output = execute(tmp_path, [{**FIRST, "relations": [early]}, RELATED, NO_CHANGE])
    assert [r.phase for r in requests] == ["extract", "extract", "reconcile"]
    assert manifest(output)["discarded"] == [{
        "item_id": "E_L0004_01", "phase": "extract",
        "reason": "Links item(s) ['R_L0008_01'] after line 4; a later call may add it",
    }]
    assert len(result.relations) == 4


def test_relations_to_discarded_items_are_dropped_and_groups_shrink(tmp_path: Path) -> None:
    patch = {"upsert": batch(), "discard": [{"item_id": "R_L0008_01", "reason": "Duplicate"}]}
    result, _, output = execute(tmp_path, [FIRST, RELATED, patch])
    assert [r.relation_id for r in result.relations] == ["E_L0005_01", "E_L0008_01"]
    assert result.relations[1].members == ["R_L0002_01", "R_L0005_01"]
    assert [(d["item_id"], d["reason"]) for d in manifest(output)["discarded"][1:]] == [
        ("E_L0007_01", "Links discarded item(s) ['R_L0008_01']"),
        ("E_L0008_02", "Links discarded item(s) ['R_L0008_01']"),
    ]


def test_relations_do_not_cover_lines(tmp_path: Path) -> None:
    # Line 3 is cited only by a relation, so it is still uncovered.
    first = {**FIRST, "rules": [FIRST["rules"][0], rule("R_L0004_01", "C_0003_01", "ask the user to reboot", [4])],
             "relations": [relation("E_L0003_01", "sequential", "R_L0002_01", "R_L0004_01", [3])]}
    result, requests, _ = execute(tmp_path, [first, {"corrections": [], "additions": batch()}, SECOND, NO_CHANGE])
    assert requests[1].uncovered_lines == [3]
    assert [i.issue_id for i in result.issues] == ["Q_L0003_00"]
    assert [r.relation_id for r in result.relations] == ["E_L0003_01"]


def test_existing_output_directory_is_not_touched(tmp_path: Path) -> None:
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "keep.txt").write_text("x")
    error, requests, output = execute(tmp_path, [])
    assert isinstance(error, FileExistsError) and requests == []
    assert [p.name for p in output.iterdir()] == ["keep.txt"]


@pytest.mark.parametrize(("operator", "value", "valid"), [
    ("equal", True, True), ("equal", "x", True), ("equal", None, False), ("not_equal", ["x"], False),
    ("greater_than", 5, True), ("less_than_or_equal", "current date", True), ("greater_than", True, False),
    ("one_of", ["a", "b"], True), ("not_one_of", [], False), ("one_of", "a", False),
    ("exists", None, True), ("not_exists", "x", False), ("is", "x", False),
])
def test_operator_value_compatibility(operator: str, value: object, valid: bool) -> None:
    data = condition("C_0001_01", "status", operator, value)
    if valid:
        assert Condition.model_validate(data).value == value
    else:
        with pytest.raises(ValidationError):
            Condition.model_validate(data)


@pytest.mark.parametrize("tree", [
    {"all": ["C_0001_01"]}, {"all": ["C_0001_01", "C_0001_02"], "any": ["C_0001_01", "C_0001_02"]},
    {"not": ["C_0001_01"]}, "R_L0001_01", {"and": ["C_0001_01", "C_0001_02"]},
])
def test_malformed_condition_trees_are_rejected(tree: object) -> None:
    data = {"rule_id": "R_L0001_01", "original_line": {}, "condition": tree,
            "action": {"actor": "agent", "modality": "may", "do": "x"}}
    with pytest.raises(ValidationError):
        Rule.model_validate(data)


@pytest.mark.parametrize(
    ("data", "texts", "endings"),
    [
        (b"a\r\nb\r\n", ["a", "b"], ["\r\n", "\r\n"]),
        (b"a\rb\n\n", ["a", "b", ""], ["\r", "\n", "\n"]),
        ("a\u2028b\nc".encode(), ["a\u2028b", "c"], ["\n", ""]),
        (b"\xef\xbb\xbf# Title\n", ["# Title"], ["\n"]),
    ],
)
def test_physical_lines_are_lossless(data: bytes, texts: list[str], endings: list[str]) -> None:
    index = index_source(Path("policy.md"), data)
    assert [line.text for line in index.lines] == texts
    assert [line.newline for line in index.lines] == endings
    assert index.manifest.sha256 == hashlib.sha256(data).hexdigest()
    text = data.decode(index.manifest.encoding)
    for line in index.lines:
        assert text[line.char_start:line.char_end] == line.text


def test_markdown_context_metadata_and_structural_lines() -> None:
    data = (
        "---\npolicy_id: TEST\nversion: '2'\n---\n"
        "Title\n=====\nIf A:\n  - First\n    continuation\n  - Second\n"
        "\n## Repeat\n## Repeat\n```text\n# Not a heading\n\nmust do X\n```\n"
        "| Amount | Action |\n| --- | --- |\n| 1 | X |\n[^n]: definition\n"
    ).encode()
    index = index_source(Path("policy.md"), data)
    assert index.manifest.declared_policy_id == "TEST"
    assert index.manifest.declared_version == "2"
    assert [h.text for h in index.outline] == ["Title", "Repeat", "Repeat"]
    assert {unit.kind for unit in index.units} >= {"front_matter", "heading", "list", "code", "table", "footnote"}
    texts = [line.text for line in index.lines]
    assert index.is_structural(texts.index("## Repeat") + 1)
    assert index.is_structural(texts.index("| --- | --- |") + 1)
    assert not index.is_structural(texts.index("must do X") + 1)
    assert not index.is_structural(texts.index("  - First") + 1)


@pytest.mark.parametrize("data", [b"", b" \n", b"\xff"])
def test_invalid_source_fails(data: bytes) -> None:
    with pytest.raises((ValueError, UnicodeDecodeError)):
        index_source(Path("policy.md"), data)


def test_ambiguous_metadata_is_not_guessed() -> None:
    index = index_source(Path("policy.md"), b"---\nversion: one\nversion: two\npolicy_id: |\n---\nMust do X.\n")
    assert index.manifest.declared_version is None
    assert index.manifest.declared_policy_id is None
