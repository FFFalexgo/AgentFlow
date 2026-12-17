"""Offline tests for the shared semantic IR (schema 2.5): entities, events, claims, bundles, scopes, evidence."""

import copy
import json
from pathlib import Path

import jsonschema
import pytest
from pydantic import ValidationError

from p2g.policy2knowledge.kg_extraction.cli import main
from p2g.policy2knowledge.kg_extraction.extract import run
from p2g.policy2knowledge.kg_extraction.graph_db import InvalidResult, build, load_result
from p2g.policy2knowledge.kg_extraction.models import Result
from p2g.policy2knowledge.kg_extraction.protocol import ProposedRule, Reply, Request
from p2g.policy2knowledge.schemas.kg_extraction.bundle import Bundle
from p2g.policy2knowledge.schemas.kg_extraction.entity import TypedValue
from p2g.policy2knowledge.kg_extraction.validation.graph import governing_context
from p2g.policy2knowledge.kg_extraction.validation.semantic import check, registry_of
from test_extraction import NO_CHANGE
from test_graph_db import write_result as write_legacy


ROOT = Path(__file__).parents[4]
SALARY = ROOT / "policy" / "salary_income_prepared_for_extraction.md"
PAYSTUB = ROOT / "examples" / "dlmlfraud_124_paystub_test_simple" / "package" / "policy.md"


def padded(path: Path, numbers: list[int]) -> str:
    """The real policy lines at their real numbers; every other line blank, so IDs keep their line numbers."""
    lines = path.read_text(encoding="utf-8").split("\n")
    out = [""] * max(numbers)
    for n in numbers:
        out[n - 1] = lines[n - 1]
    return "\n".join(out) + "\n"


def ev(line: int, mention: str | None = None) -> dict:
    return {"line": line, "mention": mention} if mention else {"line": line}


def entity(eid: str, label: str, evidence: list[dict], kind: str = "type_reference", **extra: object) -> dict:
    return {"entity_id": eid, "label": label, "kind": kind, "evidence": evidence, **extra}


def cond(cid: str, subject: str, operator: str, value: object, **extra: object) -> dict:
    return {"condition_id": cid, "subject": subject, "operator": operator, "value": value, **extra}


def rule(rid: str, tree: object, modality: str, do: str, lines: list[int], branch: str | None = None, **extra: object) -> dict:
    return {
        "rule_id": rid, "condition": tree, "branch": branch or (None if tree is None else "yes"), "lines": lines,
        "action": {"actor": "agent", "modality": modality, "do": do}, **extra,
    }


def event(predicate: str, *participants: dict, **extra: object) -> dict:
    return {"predicate": predicate, "participants": list(participants), **extra}


def part(role: str, target: object, evidence: dict | None = None, **extra: object) -> dict:
    return {"role": role, "target": target, **({"evidence": evidence} if evidence else {}), **extra}


def attr(entity_id: str, attribute: str) -> dict:
    return {"entity_id": entity_id, "attribute": attribute}


def claim(cid: str, subject: object, predicate: str, obj: object, evidence: list[dict], **extra: object) -> dict:
    status = "conditional" if extra.get("condition") else "unconditional"
    return {
        "claim_id": cid, "subject": subject, "predicate": predicate, "object": obj, "condition_status": status,
        "evidence": evidence, **extra,
    }


def scope(sid: str, kind: str, label: str, evidence: list[dict], **extra: object) -> dict:
    return {"scope_id": sid, "kind": kind, "label": label, "evidence": evidence, **extra}


def reply(**kinds: list) -> dict:
    keys = ("conditions", "rules", "information", "issues", "relations", "entities", "scopes", "bundles")
    return {key: kinds.get(key, []) for key in keys}


def execute(tmp_path: Path, source: str, replies: list, batch_size: int):
    policy = tmp_path / "policy.md"
    policy.write_text(source, encoding="utf-8")
    requests: list[Request] = []
    queue = iter(replies)

    def send(request: Request) -> Reply:
        requests.append(request)
        value = next(queue)
        jsonschema.Draft202012Validator(request.response_schema).validate(value)
        return Reply(text=json.dumps(value))

    output = tmp_path / "run"
    try:
        return run(policy, output, send, model="fake", settings={}, batch_size=batch_size), requests, output
    except Exception as error:
        return error, requests, output


# --- Salary Income sample: Option 1 / Option 2 documents and the NOA + PITR alternatives ----------------

OPTION_1 = "ENT_L0070_01"
PAYSTUB_ENTITY = "ENT_L0070_04"
SALARY_REPLY = reply(
    entities=[
        entity(OPTION_1, "Option 1", [ev(70, "Option 1")], "instance"),
        entity("ENT_L0070_02", "Letter of Employment", [ev(70, "Letter of Employment")], type_hint="Document"),
        entity("ENT_L0068_01", "primary document", [ev(68, "primary document")], "role", type_hint="Document"),
        entity("ENT_L0068_02", "secondary document", [ev(68, "secondary documents")], "role", type_hint="Document"),
        entity(PAYSTUB_ENTITY, "Paystub or advice of pay", [ev(70, "Paystub or advice of pay"), ev(71, "**Paystub or advice of pay**")], type_hint="Document"),
        entity("ENT_L0070_05", "Notice of Assessment", [ev(70, "Notice of Assessment (NOA)")], aliases=["NOA"], type_hint="Document"),
        entity("ENT_L0070_06", "T4", [ev(70, "T4")], type_hint="Document"),
        entity("ENT_L0070_07", "income", [ev(70, "income is from a single source")], "instance"),
        entity("ENT_L0071_01", "Option 2", [ev(71, "Option 2")], "instance"),
        entity("ENT_L0169_01", "Notice of Assessment", [ev(169, "Notice Of Assessment (NOA)")], aliases=["NOA"], type_hint="Document"),
        entity("ENT_L0169_02", "Personal Income Tax Return", [ev(169, "Personal Income Tax Return (PITR)")], aliases=["PITR"], type_hint="Document"),
        entity("ENT_L0169_03", "another acceptable secondary document", [ev(169, "another acceptable secondary document")]),
        entity("ENT_L0169_04", "income", [ev(169, "income is from multiple sources")], "instance"),
    ],
    scopes=[
        scope("S_L0070_01", "alternative", "Option 1", [ev(70, "Option 1")], entity_id=None),
        scope("S_L0070_02", "jurisdiction", "Quebec residents", [ev(70, "RL-1 for Quebec residents")],
              value="Quebec residents", parent_id="S_L0070_01"),
        scope("S_L0071_01", "alternative", "Option 2", [ev(71, "Option 2")]),
    ],
    conditions=[
        cond("C_0070_01", "income source", "equal", "single source", subject_ref=attr("ENT_L0070_07", "sourceCount"),
             typed_value={"kind": "enumeration", "value": "single"}, evidence=[ev(70, "if income is from a single source")]),
        cond("C_0169_01", "borrower income source count", "equal", "multiple", subject_ref=attr("ENT_L0169_04", "sourceCount"),
             typed_value={"kind": "enumeration", "value": "multiple"}, evidence=[ev(169, "If income is from multiple sources")]),
    ],
    information=[{
        "information_id": "I_L0068_01", "kind": "definition", "lines": [68, 70],
        "text": "Under Option 1 the primary document is a Letter of Employment; any one of the listed secondary documents is acceptable.",
        "claims": [
            claim("CL_L0070_01", OPTION_1, "hasPrimaryDocument", "ENT_L0070_02", [ev(70, "Letter of Employment")], scope_id="S_L0070_01"),
            claim("CL_L0070_02", OPTION_1, "acceptsSecondaryDocument", PAYSTUB_ENTITY, [ev(70, "Paystub or advice of pay")], scope_id="S_L0070_01"),
            claim("CL_L0070_03", OPTION_1, "acceptsSecondaryDocument", "ENT_L0070_05", [ev(70, "Notice of Assessment (NOA)")],
                  scope_id="S_L0070_01", condition="C_0070_01", period="most recent year"),
            claim("CL_L0070_04", OPTION_1, "acceptsSecondaryDocument", "ENT_L0070_06", [ev(70, "T4")],
                  scope_id="S_L0070_02", period="most recent year"),
        ],
    }],
    rules=[
        rule("R_L0070_01", None, "may", "accept a paystub or advice of pay as a secondary document", [70, 68],
             scope_id="S_L0070_01", event=event(
                 "accept", part("object", PAYSTUB_ENTITY, ev(70, "Paystub or advice of pay")), part("document_role", "ENT_L0068_02"))),
        rule("R_L0071_01", None, "may", "accept a paystub or advice of pay as the primary document", [71, 68],
             scope_id="S_L0071_01", event=event(
                 "accept", part("object", PAYSTUB_ENTITY, ev(71, "**Paystub or advice of pay**")), part("document_role", "ENT_L0068_01"))),
        rule("R_L0169_01", "C_0169_01", "must", "ensure the NOA is accompanied by the corresponding PITR", [169],
             event=event("accompany", part("object", "ENT_L0169_01"), part("x_accompanied_by", "ENT_L0169_02", qualifiers=["corresponding"]))),
        rule("R_L0169_02", "C_0169_01", "may", "obtain another acceptable secondary document", [169],
             event=event("obtain", part("object", "ENT_L0169_03"))),
    ],
    bundles=[
        {"bundle_id": "B_L0070_01", "kind": "alternatives", "operator": "any", "scope_id": "S_L0070_01",
         "members": ["CL_L0070_02", "CL_L0070_03", "CL_L0070_04"], "evidence": [ev(68, "any ONE of the following")]},
        {"bundle_id": "B_L0169_01", "kind": "alternatives", "operator": "any", "members": ["R_L0169_01", "R_L0169_02"],
         "evidence": [ev(169, "or obtain another acceptable secondary document")]},
    ],
)


@pytest.fixture(scope="module")
def salary(tmp_path_factory: pytest.TempPathFactory) -> tuple[Result, Path]:
    result, _, output = execute(
        tmp_path_factory.mktemp("salary"), padded(SALARY, [68, 69, 70, 71, 169]), [SALARY_REPLY, NO_CHANGE], 169,
    )
    assert isinstance(result, Result), result
    return result, output


def claims_of(result: Result) -> dict:
    return {c.claim_id: c for i in result.information for c in i.claims}


def test_option_1_alternatives_keep_their_own_restrictions(salary: tuple[Result, Path]) -> None:
    result, _ = salary
    claims = claims_of(result)
    assert claims["CL_L0070_01"].predicate == "hasPrimaryDocument" and claims["CL_L0070_01"].object == "ENT_L0070_02"
    secondary = {c.object: c for c in claims.values() if c.predicate == "acceptsSecondaryDocument"}
    assert set(secondary) == {PAYSTUB_ENTITY, "ENT_L0070_05", "ENT_L0070_06"}
    assert secondary["ENT_L0070_05"].condition == "C_0070_01"
    assert secondary[PAYSTUB_ENTITY].condition is None and secondary[PAYSTUB_ENTITY].condition_status == "unconditional"
    assert secondary["ENT_L0070_06"].condition is None
    (group,) = [b for b in result.bundles if b.bundle_id == "B_L0070_01"]
    assert (group.kind, group.operator, group.members) == ("alternatives", "any", ["CL_L0070_02", "CL_L0070_03", "CL_L0070_04"])
    # Qualifiers survive: a period on the claim, a jurisdiction scope nested under the option scope.
    assert secondary["ENT_L0070_06"].period == "most recent year"
    scopes = {s.scope_id: s for s in result.scopes}
    assert scopes[secondary["ENT_L0070_06"].scope_id].kind == "jurisdiction"
    assert scopes["S_L0070_02"].parent_id == "S_L0070_01"


def test_evidence_is_resolved_deterministically_down_to_the_alternative(salary: tuple[Result, Path]) -> None:
    result, _ = salary
    noa = claims_of(result)["CL_L0070_03"].evidence[0]
    source = padded(SALARY, [70]).split("\n")[69]
    assert source[noa.span[0]:noa.span[1]] == "Notice of Assessment (NOA)"
    # Table row 3 of the options table, third column, fifth <br> item of the cell.
    assert (noa.line, noa.row, noa.column, noa.item, noa.unresolved) == (70, 3, 3, 5, False)
    paystub = claims_of(result)["CL_L0070_02"].evidence[0]
    assert paystub.item == 1 and noa.unit_id == paystub.unit_id


def test_ambiguous_mention_keeps_line_evidence_and_is_flagged(tmp_path: Path) -> None:
    source = "# Policy\nThe agent must review the file, then review the notes.\n"
    first = reply(
        entities=[entity("ENT_L0002_01", "review", [ev(2, "review"), ev(2, "no such words")])],
        rules=[rule("R_L0002_01", None, "must", "review the file", [2])],
    )
    result, _, _ = execute(tmp_path, source, [first, NO_CHANGE], 2)
    assert all(e.span is None and e.unresolved and e.line == 2 for e in result.entities[0].evidence)


def test_alternatives_are_reconstructable_and_pitr_is_not_universal(salary: tuple[Result, Path]) -> None:
    result, _ = salary
    rules = {r.rule_id: r for r in result.rules}
    (group,) = [b for b in result.bundles if b.bundle_id == "B_L0169_01"]
    paths = {
        member: sorted(p.target for p in rules[member].event.participants if p.role in ("object", "x_accompanied_by"))
        for member in group.members
    }
    assert paths == {"R_L0169_01": ["ENT_L0169_01", "ENT_L0169_02"], "R_L0169_02": ["ENT_L0169_03"]}
    assert rules["R_L0169_01"].action.modality == "must" and rules["R_L0169_02"].action.modality == "may"
    assert rules["R_L0169_01"].condition == rules["R_L0169_02"].condition == "C_0169_01"
    # PITR is a participant of one path only; no rule outside the alternatives requires it.
    assert [r for r in rules if any(p.target == "ENT_L0169_02" for p in rules[r].event.participants)] == ["R_L0169_01"]
    assert governing_context(result, "R_L0169_01")["bundles"] == [("B_L0169_01", "member")]


def test_one_document_type_plays_different_roles(salary: tuple[Result, Path]) -> None:
    result, _ = salary
    assert [e.label for e in result.entities].count("Paystub or advice of pay") == 1
    rules = {r.rule_id: r for r in result.rules}
    roles = {
        rid: {p.role: p.target for p in rules[rid].event.participants} for rid in ("R_L0070_01", "R_L0071_01")
    }
    assert roles["R_L0070_01"] == {"object": PAYSTUB_ENTITY, "document_role": "ENT_L0068_02"}
    assert roles["R_L0071_01"] == {"object": PAYSTUB_ENTITY, "document_role": "ENT_L0068_01"}
    entities = {e.entity_id: e for e in result.entities}
    assert (entities["ENT_L0068_01"].label, entities["ENT_L0068_02"].label) == ("primary document", "secondary document")
    assert entities[PAYSTUB_ENTITY].kind == "type_reference" and entities["ENT_L0068_01"].kind == "role"
    assert governing_context(result, "R_L0070_01")["scopes"] == ["S_L0070_01"]


# --- Conditions ---------------------------------------------------------------------------------------

BOTH = "# Policy\nBoth salaried full-time positions must have been maintained for a minimum of 2 years.\n"


def test_condition_binds_both_positions_and_a_typed_quantity(tmp_path: Path) -> None:
    first = reply(
        entities=[
            entity("ENT_L0002_01", "salaried full-time position 1", [ev(2, "salaried full-time positions")], "instance", type_hint="Employment position"),
            entity("ENT_L0002_02", "salaried full-time position 2", [ev(2, "Both")], "instance", type_hint="Employment position"),
            entity("ENT_L0002_03", "each salaried full-time position", [ev(2, "Both salaried full-time positions")], "variable",
                   type_hint="Employment position", ranges_over=["ENT_L0002_01", "ENT_L0002_02"]),
        ],
        conditions=[cond(
            "C_0002_01", "salaried full time position duration", "greater_than_or_equal", 2, quantifier="each",
            subject_ref=attr("ENT_L0002_03", "employmentDuration"), typed_value={"kind": "quantity", "value": 2, "unit": "year"},
            evidence=[ev(2, "minimum of 2 years")],
        )],
        rules=[
            rule("R_L0002_01", None, "must", "check whether each position was maintained for at least 2 years", [2]),
            rule("R_L0002_02", "C_0002_01", "must", "continue the verification", [2]),
        ],
        relations=[{"relation_id": "E_L0002_01", "type": "conditional", "from": "R_L0002_01", "to": "R_L0002_02",
                    "via_condition": "C_0002_01", "branch": "yes", "lines": [2]}],
    )
    result, _, output = execute(tmp_path, BOTH, [first, NO_CHANGE], 2)
    (condition,) = result.conditions
    assert condition.operator == "greater_than_or_equal" and condition.quantifier == "each"
    assert condition.typed_value.model_dump(exclude_none=True) == {"kind": "quantity", "value": 2, "unit": "year"}
    variable = next(e for e in result.entities if e.kind == "variable")
    assert condition.subject_ref.entity_id == variable.entity_id and condition.subject_ref.attribute == "employmentDuration"
    assert len(set(variable.ranges_over)) == 2
    # The wording stays on the condition for execution, and 2.4-shaped records omit absent semantic fields.
    stored = json.loads((output / "atomic-rules.json").read_text())["rules"][0]
    assert "event" not in stored and "scope_id" not in stored and "branch" not in stored


def test_attribute_comparison_keeps_both_sides_period_and_does_not_gate_the_check(tmp_path: Path) -> None:
    source = (
        "# Policy\nEmployment income on the PITR must match or exceed the income declared on the application "
        "for the most recent tax year.\n"
    )
    first = reply(
        entities=[
            entity("ENT_L0002_01", "PITR", [ev(2, "PITR")]),
            entity("ENT_L0002_02", "application", [ev(2, "the application")]),
        ],
        conditions=[cond(
            "C_0002_01", "employment income on the PITR", "greater_than_or_equal", "income declared on the application",
            subject_ref=attr("ENT_L0002_01", "employmentIncome"), value_ref=attr("ENT_L0002_02", "declaredIncome"),
            period="most recent tax year", evidence=[ev(2, "must match or exceed")],
        )],
        rules=[
            rule("R_L0002_01", None, "must", "check whether employment income on the PITR matches or exceeds the declared income", [2],
                 event=event("compare", part("input", attr("ENT_L0002_01", "employmentIncome")),
                             part("input", attr("ENT_L0002_02", "declaredIncome")))),
            rule("R_L0002_02", "C_0002_01", "must", "accept the income", [2]),
        ],
        relations=[{"relation_id": "E_L0002_01", "type": "conditional", "from": "R_L0002_01", "to": "R_L0002_02",
                    "via_condition": "C_0002_01", "branch": "yes", "lines": [2]}],
    )
    result, _, _ = execute(tmp_path, source, [first, NO_CHANGE], 2)
    (condition,) = result.conditions
    assert (condition.subject_ref.attribute, condition.value_ref.attribute) == ("employmentIncome", "declaredIncome")
    assert condition.operator == "greater_than_or_equal" and condition.period == "most recent tax year"
    rules = {r.rule_id: r for r in result.rules}
    assert rules["R_L0002_01"].condition is None  # the check is not activated by its own comparison
    assert rules["R_L0002_02"].condition == "C_0002_01"


def test_deduplication_keeps_distinct_bindings_and_merges_occurrences(tmp_path: Path) -> None:
    source = "# Policy\nConfirm the paystub employer name matches.\nConfirm the letter employer name matches.\n"
    ref = lambda eid: dict(subject_ref=attr(eid, "employerName"), typed_value={"kind": "string", "value": "application employer name"})
    first = reply(
        entities=[entity("ENT_L0002_01", "paystub", [ev(2, "paystub")]), entity("ENT_L0003_01", "letter", [ev(3, "letter")])],
        scopes=[scope("S_L0002_01", "section", "Paystub checks", [ev(2)]), scope("S_L0003_01", "section", "Letter checks", [ev(3)])],
        conditions=[
            cond("C_0002_01", "employer name on document", "equal", "application employer name", **ref("ENT_L0002_01"), evidence=[ev(2)], scope_ids=["S_L0002_01"]),
            cond("C_0003_01", "employer name on document", "equal", "application employer name", **ref("ENT_L0003_01"), evidence=[ev(3)]),
            cond("C_0003_02", "Employer name on document", "equal", "Application employer name", **ref("ENT_L0002_01"), evidence=[ev(3)], scope_ids=["S_L0003_01"]),
        ],
        rules=[
            rule("R_L0002_01", "C_0002_01", "must", "accept the paystub", [2]),
            rule("R_L0003_01", {"all": ["C_0003_02", "C_0003_01"]}, "must", "accept the letter", [3]),
        ],
    )
    result, _, _ = execute(tmp_path, source, [first, NO_CHANGE], 3)
    assert [c.condition_id for c in result.conditions] == ["C_0002_01", "C_0003_01"]
    merged = result.conditions[0]
    assert sorted(e.line for e in merged.evidence) == [2, 3] and merged.scope_ids == ["S_L0002_01", "S_L0003_01"]
    assert result.conditions[1].subject_ref.entity_id == "ENT_L0003_01"  # same wording, another object: not merged
    assert {r.rule_id: r.condition for r in result.rules}["R_L0003_01"].model_dump(by_alias=True) == {"all": ["C_0002_01", "C_0003_01"]}


# --- Calculation and exception (paystub 1.1) -----------------------------------------------------------

def test_calculation_exception_blank_result_and_unresolved_precedence(tmp_path: Path) -> None:
    pay = "ENT_L0032_01"
    attrs = {name: attr(pay, name) for name in ("rate", "hours", "currentBasePay")}
    first = reply(
        entities=[entity(pay, "paystub", [ev(32, "rate × hours")], "type_reference")],
        conditions=[
            cond("C_0038_01", "hours value", "not_exists", None, subject_ref=attrs["hours"], evidence=[ev(38, "hours or rate values are missing")]),
            cond("C_0038_02", "rate value", "not_exists", None, subject_ref=attrs["rate"], evidence=[ev(38, "hours or rate values are missing")]),
            cond("C_0039_01", "rate", "equal", "current base pay", subject_ref=attrs["rate"], value_ref=attrs["currentBasePay"],
                 evidence=[ev(39, "rate already equals the current base pay")]),
            cond("C_0036_01", "current base pay check passes", "equal", True, subject_ref=attr(pay, "currentBasePayCheck"),
                 typed_value={"kind": "boolean", "value": True}),
        ],
        information=[{
            "information_id": "I_L0032_01", "kind": "definition", "lines": [32, 34, 37, 38, 39],
            "text": "Current base pay is rate times hours, with blank and rate-only cases.",
            "calculations": [
                {"calculation_id": "CA_L0037_01", "output": attrs["currentBasePay"], "inputs": [attrs["rate"], attrs["hours"]],
                 "expression": {"operator": "multiply", "operands": [attrs["rate"], attrs["hours"]]}, "evidence": [ev(37, "rate × hours")]},
                {"calculation_id": "CA_L0038_01", "output": attrs["currentBasePay"], "outcome": "blank",
                 "condition": {"any": ["C_0038_01", "C_0038_02"]}, "evidence": [ev(38, "leave the formula blank")]},
                {"calculation_id": "CA_L0039_01", "output": attrs["currentBasePay"], "inputs": [attrs["rate"]],
                 "expression": {"operator": "identity", "operands": [attrs["rate"]]}, "condition": "C_0039_01",
                 "evidence": [ev(39, "ignore hours and use the rate")]},
            ],
        }],
        rules=[
            rule("R_L0036_01", None, "must", "check the current base pay calculation", [36]),
            rule("R_L0041_01", "C_0036_01", "must", "report the check result as Invalid", [41], branch="no",
                 event=event("report", part("output", {"kind": "string", "value": "Invalid"}, ev(41, "Invalid")))),
        ],
        issues=[{"issue_id": "Q_L0038_01", "kind": "ambiguity", "item_ids": ["CA_L0038_01", "CA_L0039_01"], "lines": [38, 39],
                 "description": "The source does not say which calculation wins when the blank and rate-only conditions both hold."}],
        relations=[{"relation_id": "E_L0041_01", "type": "conditional", "from": "R_L0036_01", "to": "R_L0041_01",
                    "via_condition": "C_0036_01", "branch": "no", "lines": [41]}],
    )
    result, _, output = execute(tmp_path, padded(PAYSTUB, list(range(30, 42))), [first, NO_CHANGE], 41)
    assert isinstance(result, Result), result
    calcs = {c.calculation_id: c for i in result.information for c in i.calculations}
    assert calcs["CA_L0037_01"].expression.operator == "multiply" and calcs["CA_L0037_01"].outcome == "computed"
    assert calcs["CA_L0038_01"].outcome == "blank" and calcs["CA_L0038_01"].expression is None
    assert [i.model_dump() for i in calcs["CA_L0039_01"].inputs] == [attrs["rate"]]  # hours are ignored in this case
    assert calcs["CA_L0039_01"].condition == "C_0039_01"
    invalid = next(r for r in result.rules if r.rule_id == "R_L0041_01")
    assert invalid.branch == "no" and invalid.event.participants[0].target == TypedValue(kind="string", value="Invalid")
    (issue,) = result.issues
    assert issue.kind == "ambiguity" and issue.item_ids == ["CA_L0038_01", "CA_L0039_01"]
    assert json.loads((output / "run-manifest.json").read_text())["counts"]["calculations"] == 3


def test_calculation_inputs_must_match_the_expression() -> None:
    pay = "ENT_L0032_01"
    bad = {
        "calculation_id": "CA_L0037_01", "output": attr(pay, "total"), "inputs": [attr(pay, "rate")],
        "expression": {"operator": "multiply", "operands": [attr(pay, "rate"), attr(pay, "hours")]}, "evidence": [ev(37)],
    }
    from p2g.policy2knowledge.kg_extraction.models import Calculation

    with pytest.raises(ValidationError, match="inputs must list exactly"):
        Calculation.model_validate(bad)


# --- Validation -----------------------------------------------------------------------------------------

def base_result() -> dict:
    line = {"1": "Agents must review each position."}
    return {
        "rules": [{"rule_id": "R_L0001_01", "original_line": line, "condition": "C_0001_01", "branch": "yes",
                   "action": {"actor": "agent", "modality": "must", "do": "review"},
                   "event": event("review", part("object", "ENT_L0001_02"))}],
        "conditions": [{"condition_id": "C_0001_01", "subject": "status", "operator": "equal", "value": "open"}],
        "information": [{"information_id": "I_L0001_01", "kind": "definition", "text": "t", "original_line": line,
                         "claims": [claim("CL_L0001_01", "ENT_L0001_01", "has", "ENT_L0001_02", [ev(1)])]}],
        "issues": [], "relations": [],
        "entities": [
            entity("ENT_L0001_01", "Applicant", [ev(1)], "instance"),
            entity("ENT_L0001_02", "Position", [ev(1)], "variable", ranges_over=["ENT_L0001_01"]),
        ],
        "scopes": [scope("S_L0001_01", "section", "Doc", [ev(1)])],
        "bundles": [{"bundle_id": "B_L0001_01", "kind": "requirements", "operator": "all",
                     "members": ["R_L0001_01", "CL_L0001_01"], "evidence": [ev(1)]}],
    }


def problems(change) -> list[str]:
    data = copy.deepcopy(base_result())
    change(data)
    return [f"{owner}: {message}" for owner, message in check(registry_of(Result.model_validate(data)))]


def test_baseline_semantics_are_valid() -> None:
    assert problems(lambda d: None) == []


@pytest.mark.parametrize(("change", "expected"), [
    (lambda d: d["information"][0]["claims"][0].update(subject="ENT_L0009_09"), "unknown entity ENT_L0009_09"),
    (lambda d: d["bundles"][0]["members"].append("CL_L0009_09"), "member CL_L0009_09 is unknown"),
    (lambda d: d["rules"][0].update(scope_id="S_L0009_09"), "unknown scope S_L0009_09"),
    (lambda d: d["information"][0]["claims"][0]["evidence"][0].update(line=2), "not one of the item's lines"),
    (lambda d: d["information"][0]["claims"][0].update(condition="C_0009_09", condition_status="conditional"), "unknown condition IDs"),
    (lambda d: d["entities"][1].update(ranges_over=[]), "no scope declares"),
    (lambda d: d["scopes"][0].update(parent_id="S_L0001_01"), "scope parents form a cycle"),
    (lambda d: d["rules"][0]["event"]["participants"][0].update(role="agent", target={"kind": "string", "value": "x"}),
     "needs an entity or attribute"),
    (lambda d: d["information"].append({**d["information"][0], "information_id": "I_L0001_02"}), "Duplicate ID CL_L0001_01"),
    (lambda d: d["conditions"][0].update(quantifier="each", subject_ref="ENT_L0001_01"), "needs subject_ref to be a variable"),
    (lambda d: d["bundles"].append({"bundle_id": "B_L0001_02", "kind": "exception", "operator": "all",
                                    "members": ["R_L0001_01"], "targets": ["R_L0009_09"], "evidence": [ev(1)]}),
     "target R_L0009_09 is unknown"),
    (lambda d: d["bundles"].append({"bundle_id": "B_L0001_02", "kind": "exception", "operator": "all",
                                    "members": ["R_L0001_01"], "targets": ["C_0001_01"], "evidence": [ev(1)]}),
     "target C_0001_01 is a condition"),
    (lambda d: d["bundles"].append({"bundle_id": "B_L0001_02", "kind": "alternatives", "operator": "any",
                                    "members": ["R_L0001_01", "C_0001_01"], "evidence": [ev(1)]}),
     "member C_0001_01 is a condition"),
    (lambda d: (d["rules"].append({"rule_id": "R_L0001_01_inf", "original_line": {"1": "x"}, "condition": "C_0001_01", "branch": "no",
                                   "action": {"actor": "agent", "modality": "should", "do": "do nothing"}}),
                d["bundles"].append({"bundle_id": "B_L0001_02", "kind": "alternatives", "operator": "any",
                                     "members": ["R_L0001_01", "R_L0001_01_inf"], "evidence": [ev(1)]})),
     "inferred rule"),
    (lambda d: (d["bundles"][0].update(members=["R_L0001_01", "B_L0001_02"]),
                d["bundles"].append({"bundle_id": "B_L0001_02", "kind": "requirements", "operator": "all",
                                     "members": ["B_L0001_01", "CL_L0001_01"], "evidence": [ev(1)]})),
     "bundle members form a cycle"),
])
def test_semantic_problems_are_found(change, expected: str) -> None:
    assert any(expected in p for p in problems(change)), problems(change)


@pytest.mark.parametrize("make", [
    lambda: TypedValue(kind="quantity", value=2),
    lambda: TypedValue(kind="quantity", value=True, unit="year"),
    lambda: TypedValue(kind="number", value="2"),
    lambda: TypedValue(kind="enumeration"),
    lambda: Bundle.model_validate({"bundle_id": "B_L0001_01", "kind": "alternatives", "operator": "all",
                                   "members": ["R_L0001_01", "R_L0001_02"], "evidence": [ev(1)]}),
    lambda: Bundle.model_validate({"bundle_id": "B_L0001_01", "kind": "requirements", "operator": "at_least",
                                   "members": ["R_L0001_01", "R_L0001_02"], "evidence": [ev(1)]}),
    lambda: Bundle.model_validate({"bundle_id": "B_L0001_01", "kind": "exception", "operator": "all",
                                   "members": ["R_L0001_01"], "evidence": [ev(1)]}),
    lambda: claim_without_evidence(),
    lambda: ProposedRule.model_validate(rule("R_L0001_01_inf", "C_0001_01", "should", "do nothing", [1], branch="no",
                                             event=event("noop", part("object", "ENT_L0001_01")))),
])
def test_invalid_shapes_are_rejected(make) -> None:
    with pytest.raises(ValidationError):
        make()


def claim_without_evidence():
    from p2g.policy2knowledge.kg_extraction.models import Claim

    return Claim.model_validate({**claim("CL_L0001_01", "ENT_L0001_01", "has", None, [ev(1)]), "evidence": []})


def test_unknown_entity_in_a_rule_is_repaired_then_discarded(tmp_path: Path) -> None:
    source = "# Policy\nAgents must review the file.\n"
    bad = reply(rules=[rule("R_L0002_01", None, "must", "review the file", [2],
                            event=event("review", part("object", "ENT_L0009_09")))])
    repair = {"corrections": [{"kind": "discard", "problem_id": "P1", "reason": "no such entity"}], "additions": reply()}
    result, requests, output = execute(tmp_path, source, [bad, repair, NO_CHANGE], 2)
    assert [r.phase for r in requests] == ["extract", "repair", "reconcile"]
    assert "unknown entity ENT_L0009_09" in requests[1].failed_items[0].error
    assert [i.kind for i in result.issues] == ["uncovered"]
    assert json.loads((output / "run-manifest.json").read_text())["discarded"][0]["item_id"] == "R_L0002_01"


def test_reconciliation_keeps_conditions_used_only_by_claims(tmp_path: Path) -> None:
    source = "# Policy\nA fee applies to gold accounts.\n"
    first = reply(
        entities=[entity("ENT_L0002_01", "account", [ev(2, "gold accounts")], "instance")],
        conditions=[cond("C_0002_01", "account tier", "equal", "gold", subject_ref=attr("ENT_L0002_01", "tier"),
                         typed_value={"kind": "string", "value": "gold"})],
        information=[{"information_id": "I_L0002_01", "kind": "definition", "text": "A fee applies to gold accounts.", "lines": [2],
                      "claims": [claim("CL_L0002_01", "ENT_L0002_01", "hasFee", {"kind": "boolean", "value": True}, [ev(2)],
                                       condition="C_0002_01")]}],
    )
    result, _, _ = execute(tmp_path, source, [first, NO_CHANGE], 2)
    assert [c.condition_id for c in result.conditions] == ["C_0002_01"]


# --- Unresolved claims ---------------------------------------------------------------------------------

FEE = "# Policy\nA fee may apply to gold accounts.\n"
FEE_ENTITY = entity("ENT_L0002_01", "account", [ev(2, "gold accounts")], "instance")


def fee_reply(*issues: dict, status: str = "unresolved", mention: str = "fee may apply") -> dict:
    return reply(
        entities=[FEE_ENTITY],
        information=[{"information_id": "I_L0002_01", "kind": "definition", "text": "A fee may apply.", "lines": [2],
                      "claims": [claim("CL_L0002_01", "ENT_L0002_01", "hasFee", None, [ev(2, mention)], condition_status=status)]}],
        issues=list(issues),
    )


def issue(item_ids: list[str], kind: str = "ambiguity") -> dict:
    return {"issue_id": "Q_L0002_01", "kind": kind, "item_ids": item_ids, "lines": [2],
            "description": "The source does not say when the fee applies."}


def unresolved(result: object) -> list[str]:
    return [c.claim_id for i in result.information for c in i.claims if c.condition_status == "unresolved"]


def test_unresolved_claim_with_its_issue_is_kept_with_a_warning(tmp_path: Path) -> None:
    with pytest.warns(UserWarning, match="CL_L0002_01: condition is unresolved"):
        result, _, output = execute(tmp_path, FEE, [fee_reply(issue(["CL_L0002_01"])), NO_CHANGE], 2)
    assert unresolved(result) == ["CL_L0002_01"] and result.issues[0].item_ids == ["CL_L0002_01"]
    with pytest.warns(UserWarning):
        load_result(output)


@pytest.mark.parametrize("issues", [
    [],
    [issue(["R_L0002_01"])],  # unrelated: cites another item, not the claim
    [issue(["I_L0002_01"])],
    [issue(["CL_L0002_01"], kind="uncovered")],
])
def test_unresolved_claim_without_a_matching_issue_is_an_error(tmp_path: Path, issues: list[dict]) -> None:
    extra = [rule("R_L0002_01", None, "must", "review the fee", [2])] if issues and "R_L0002_01" in issues[0]["item_ids"] else []
    first = {**fee_reply(*issues), "rules": extra}
    error, _, output = execute(tmp_path, FEE, [first, NO_CHANGE], 2)
    assert isinstance(error, ValueError) and "CL_L0002_01: condition is unresolved but no issue lists it" in str(error)
    assert json.loads((output / "run-manifest.json").read_text())["status"] == "failed"


def test_unresolved_span_is_not_semantic_uncertainty(tmp_path: Path) -> None:
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        result, _, _ = execute(tmp_path, FEE, [fee_reply(status="unconditional", mention="no such words"), NO_CHANGE], 2)
    claim_evidence = result.information[0].claims[0].evidence[0]
    assert claim_evidence.unresolved and claim_evidence.line == 2 and unresolved(result) == []


def test_unresolved_claim_is_allowed_until_reconciliation_adds_its_issue(tmp_path: Path) -> None:
    patch = {"upsert": reply(issues=[issue(["CL_L0002_01"])]), "discard": []}
    with pytest.warns(UserWarning):
        result, requests, _ = execute(tmp_path, FEE, [fee_reply(), patch], 2)
    assert [r.phase for r in requests] == ["extract", "reconcile"] and unresolved(result) == ["CL_L0002_01"]


def test_reconciliation_that_drops_the_issue_fails_the_run(tmp_path: Path) -> None:
    drop = {"upsert": reply(), "discard": [{"item_id": "Q_L0002_01", "reason": "not needed"}]}
    error, _, _ = execute(tmp_path, FEE, [fee_reply(issue(["CL_L0002_01"])), drop], 2)
    assert isinstance(error, ValueError) and "no issue lists it" in str(error)


def test_loader_rejects_dangling_and_missing_claim_issues(tmp_path: Path) -> None:
    with pytest.warns(UserWarning):
        _, _, output = execute(tmp_path, FEE, [fee_reply(issue(["CL_L0002_01"])), NO_CHANGE], 2)
    path = output / "issues.json"
    original = json.loads(path.read_text())

    def write(item_ids: list[str]) -> None:
        document = copy.deepcopy(original)
        document["issues"][0]["item_ids"] = item_ids
        path.write_text(json.dumps(document))

    write(["CL_L0002_09"])
    with pytest.raises(InvalidResult) as caught:
        load_result(output)
    assert "Q_L0002_01: unknown items ['CL_L0002_09']" in caught.value.errors
    assert "CL_L0002_01: condition is unresolved but no issue lists it in item_ids" in caught.value.errors
    write(["I_L0002_01"])
    with pytest.raises(InvalidResult, match="no issue lists it"):
        load_result(output)


# --- Compatibility ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("version", ["2.3", "2.4"])
def test_legacy_results_load_without_semantic_records(tmp_path: Path, version: str) -> None:
    result, manifest, _ = load_result(write_legacy(tmp_path / "run", version=version))
    assert manifest.schema_version == version
    assert (result.entities, result.scopes, result.bundles) == ([], [], [])
    assert all(i.claims == [] and i.calculations == [] for i in result.information)
    assert all(r.event is None and r.scope_id is None for r in result.rules)


def test_schema_25_requires_the_semantic_files_and_valid_references(salary: tuple[Result, Path], tmp_path: Path) -> None:
    _, output = salary
    result, manifest, _ = load_result(output)
    assert manifest.schema_version == "2.5" and len(result.entities) == 13

    copy_dir = tmp_path / "copy"
    copy_dir.mkdir()
    for path in output.iterdir():
        (copy_dir / path.name).write_text(path.read_text())
    (copy_dir / "entities.json").unlink()
    with pytest.raises(InvalidResult, match="entities.json: missing"):
        load_result(copy_dir)

    (copy_dir / "entities.json").write_text(json.dumps({"schema_version": "2.5", "entities": []}))
    with pytest.raises(InvalidResult, match="unknown entity"):
        load_result(copy_dir)


# --- Graph projection --------------------------------------------------------------------------------------

def query(database: Path, text: str) -> list[list]:
    lb = pytest.importorskip("ladybug")
    db = lb.Database(str(database), read_only=True)
    connection = lb.Connection(db)
    try:
        return [list(row) for row in connection.execute(text).get_all()]
    finally:
        connection.close()
        db.close()


def test_graph_recovers_documents_conditions_evidence_and_alternatives(salary: tuple[Result, Path], tmp_path: Path) -> None:
    pytest.importorskip("ladybug")
    result, output = salary
    database = tmp_path / "graph.lbdb"
    counts = build(output, database)
    assert counts["Claim"] == 4 and counts["Entity"] == len(result.entities) and counts["SemanticBundle"] == 2
    assert counts["Event"] == 4 and counts["Scope"] == 3

    documents = query(database, (
        "MATCH (c:Claim)-[:HAS_SUBJECT]->(:Entity {entity_id: 'ENT_L0070_01'}), (c)-[:HAS_OBJECT]->(d:Entity) "
        "WHERE c.predicate = 'acceptsSecondaryDocument' RETURN d.label ORDER BY d.label"
    ))
    assert documents == [["Notice of Assessment"], ["Paystub or advice of pay"], ["T4"]]

    gated = query(database, "MATCH (:Claim {claim_id: 'CL_L0070_03'})-[:HAS_CONDITION]->(k:Condition) RETURN k.condition_id")
    assert gated == [["C_0070_01"]]
    assert query(database, "MATCH (:Claim {claim_id: 'CL_L0070_02'})-[:HAS_CONDITION]->(k:Condition) RETURN k.condition_id") == []

    read = query(database, (
        "MATCH (:Rule {rule_id: 'R_L0169_01'})-[:USES_CONDITION]->(:Condition)-[r:CONDITION_REFERS]->(e:Entity) "
        "RETURN e.entity_id, r.attribute, r.side"
    ))
    assert read == [["ENT_L0169_04", "sourceCount", "subject"]]

    lines = query(database, (
        "MATCH (:Claim {claim_id: 'CL_L0070_03'})-[:EVIDENCED_BY]->(v:Evidence) RETURN v.line, v.span_start, v.table_column, v.list_item"
    ))
    assert [lines[0][0], lines[0][2], lines[0][3]] == [70, 3, 5] and lines[0][1] is not None

    siblings = query(database, (
        "MATCH (b:SemanticBundle)-[:HAS_ALTERNATIVE]->(:Claim {claim_id: 'CL_L0070_03'}), (b)-[:HAS_ALTERNATIVE]->(o:Claim) "
        "RETURN o.claim_id ORDER BY o.claim_id"
    ))
    assert siblings == [["CL_L0070_02"], ["CL_L0070_03"], ["CL_L0070_04"]]

    roles = query(database, (
        "MATCH (:Rule {rule_id: 'R_L0071_01'})-[:HAS_EVENT]->(:Event)-[p:HAS_PARTICIPANT]->(e:Entity) "
        "RETURN p.role, e.label ORDER BY p.role"
    ))
    assert roles == [["document_role", "primary document"], ["object", "Paystub or advice of pay"]]
    qualifiers = query(database, "MATCH (:Event)-[p:HAS_PARTICIPANT {role: 'x_accompanied_by'}]->(:Entity) RETURN p.qualifiers")
    assert qualifiers == [[["corresponding"]]]


def test_cli_build_db_reports_semantic_counts(salary: tuple[Result, Path], tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    pytest.importorskip("ladybug")
    _, output = salary
    assert main(["build-db", str(output), str(tmp_path / "cli.lbdb")]) == 0
    assert "4 Claim" in capsys.readouterr().out
