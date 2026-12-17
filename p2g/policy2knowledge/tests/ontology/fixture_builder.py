"""Builds small synthetic schema-2.5 extraction results for the offline tests (development data, not a real policy).

`python p2g/policy2knowledge/tests/ontology/fixture_builder.py` rewrites the committed copies under fixtures/. The tests build their
own variants in a temporary directory with the same functions, so no test depends on those copies being unedited.
"""

import copy
import json
from pathlib import Path
import sys

FIXTURES = Path(__file__).parent / "fixtures"
POLICY_A = {
    1: "# Sample lending policy A (development data)",
    2: "Under Option 1 the primary document is a Paystub and the secondary document may be a Paystub or a Notice of Assessment (NOA).",
    3: "If income is from a single source, the agent must verify the Paystub.",
    4: "Unless the applicant is a student, the agent must not accept a Paystub older than 90 days.",
    5: "A fee may apply to gold accounts.",
    6: "Net income is gross income minus deductions.",
    7: "A Paystub is a Document.",
    8: "Background text with no structured meaning.",
    9: "Income includes income from wages and other income.",
    10: "If income is from a single source, the agent must verify the Paystub.",
}
POLICY_B = {
    1: "# Sample lending policy B (development data)",
    2: "Salaried applicants may provide a Paystub or a T4 as the secondary document.",
    3: "If income is from a single source, the agent must verify the Paystub.",
}


def ev(lines: dict[int, str], line: int, mention: str | None = None) -> dict:
    """Evidence as the extractor resolves it: a span when the mention occurs exactly once, otherwise unresolved."""
    if mention is None:
        return {"line": line}
    found = lines[line].casefold().count(mention.casefold())
    start = lines[line].casefold().find(mention.casefold())
    if found == 1:
        return {"line": line, "mention": mention, "span": [start, start + len(mention)], "unit_id": f"U{line}"}
    return {"line": line, "mention": mention, "unresolved": True, "unit_id": f"U{line}"}


def attr(entity: str, attribute: str) -> dict:
    return {"entity_id": entity, "attribute": attribute}


def entity(lines: dict[int, str], entity_id: str, label: str, line: int, kind: str = "type_reference", **extra: object) -> dict:
    return {"entity_id": entity_id, "label": label, "kind": kind, "evidence": [ev(lines, line, label)], **extra}


def doc(lines: dict[int, str], used: list[int]) -> dict[str, str]:
    return {str(n): lines[n] for n in used}


def manifest(policy_id: str, count: int, version: str = "2.5", revision: int = 1) -> dict:
    """`revision` stands for a re-extraction of an edited source: same policy identity, another run identity."""
    return {
        "schema_version": version, "status": "completed", "code_version": "development-fixture",
        "started_at": f"2026-01-{revision:02d}T00:00:00Z", "elapsed_seconds": 0.0,
        "source": {
            "path": f"{policy_id}.md", "sha256": f"{revision - 1:x}" * 64, "encoding": "utf-8", "line_count": count,
            "declared_policy_id": policy_id, "declared_version": "1",
        },
        "model": "development-fixture", "settings": {}, "counts": {}, "input_tokens": None, "output_tokens": None,
        "cost_usd": None, "calls": [], "discarded": [], "failures": [],
    }


def policy_a(age_days: int = 90, revision: int = 1) -> dict[str, dict]:
    """`age_days` revises the one threshold of line 4 (a pure threshold revision when `revision` > 1)."""
    t = {**POLICY_A, 4: POLICY_A[4].replace("90 days", f"{age_days} days")}
    action = lambda modality, do: {"actor": "agent", "modality": modality, "do": do}  # noqa: E731
    paystub = "ENT_L0002_02"
    participant = lambda role, target, **extra: {"role": role, "target": target, **extra}  # noqa: E731
    entities = [
        entity(t, "ENT_L0002_01", "Option 1", 2, "instance"),
        entity(t, paystub, "Paystub", 2, type_hint="Document"),
        entity(t, "ENT_L0002_03", "primary document", 2, "role", type_hint="Document"),
        entity(t, "ENT_L0002_04", "secondary document", 2, "role", type_hint="Document"),
        entity(t, "ENT_L0002_05", "Notice of Assessment", 2, aliases=["NOA"], type_hint="Document"),
        {"entity_id": "ENT_L0003_01", "label": "application", "kind": "instance", "type_hint": "Application",
         "evidence": [ev(t, 3, "income")]},
        {"entity_id": "ENT_L0003_02", "label": "co-applicant", "kind": "instance", "type_hint": "Applicant",
         "evidence": [ev(t, 3, "income")]},
        entity(t, "ENT_L0004_01", "applicant", 4, "instance", type_hint="Applicant"),
        entity(t, "ENT_L0005_01", "gold accounts", 5),
        entity(t, "ENT_L0007_01", "Document", 7),
        {"entity_id": "ENT_L0008_01", "label": "unnamed party", "kind": "instance", "evidence": [ev(t, 8)]},
    ]
    conditions = [
        {"condition_id": "C_0003_01", "subject": "income source", "operator": "equal", "value": "single",
         "subject_ref": attr("ENT_L0003_01", "sourceCount"), "typed_value": {"kind": "enumeration", "value": "single"},
         "evidence": [ev(t, 3, "income is from a single source"), ev(t, 10, "income is from a single source")]},
        {"condition_id": "C_0003_02", "subject": "income source", "operator": "equal", "value": "single",
         "subject_ref": attr("ENT_L0003_02", "sourceCount"), "typed_value": {"kind": "enumeration", "value": "single"},
         "evidence": [ev(t, 3, "income")]},
        {"condition_id": "C_0004_01", "subject": "applicant is a student", "operator": "equal", "value": True,
         "subject_ref": attr("ENT_L0004_01", "isStudent"), "typed_value": {"kind": "boolean", "value": True},
         "evidence": [ev(t, 4, "the applicant is a student")]},
        {"condition_id": "C_0004_02", "subject": "paystub age", "operator": "greater_than", "value": age_days,
         "subject_ref": attr(paystub, "ageDays"), "typed_value": {"kind": "quantity", "value": age_days, "unit": "days"},
         "evidence": [ev(t, 4, f"older than {age_days} days")]},
        {"condition_id": "C_0004_03", "subject": "manager approval", "operator": "exists", "value": None,
         "evidence": [ev(t, 4)]},
        {"condition_id": "C_0009_01", "subject": "gross income", "operator": "greater_than_or_equal", "value": 0,
         "subject_ref": attr("ENT_L0003_01", "grossIncome"), "typed_value": {"kind": "number", "value": 0},
         "evidence": [ev(t, 9, "income")]},
    ]
    rules = [
        {"rule_id": "R_L0002_01", "original_line": doc(t, [2]), "condition": None, "action": action("may", "accept a Paystub as the primary document"),
         "event": {"predicate": "accept", "participants": [
             participant("object", paystub), participant("document_role", "ENT_L0002_03")]}},
        {"rule_id": "R_L0002_02", "original_line": doc(t, [2]), "condition": None, "action": action("may", "accept a Paystub as a secondary document"),
         "event": {"predicate": "accept", "participants": [
             participant("object", paystub), participant("document_role", "ENT_L0002_04")]}},
        {"rule_id": "R_L0003_01", "original_line": doc(t, [3]), "condition": "C_0003_01", "branch": "yes",
         "action": action("must", "verify the Paystub"),
         "event": {"predicate": "verify", "participants": [
             participant("object", paystub, evidence=ev(t, 3, "Paystub")),
             participant("input", attr("ENT_L0003_01", "grossIncome"))]}},
        {"rule_id": "R_L0003_02", "original_line": doc(t, [3]), "condition": "C_0003_01", "branch": "no",
         "action": action("should", "request more documents"),
         "event": {"predicate": "request", "source_text": "ask for", "participants": [participant("object", paystub)]}},
        {"rule_id": "R_L0003_04", "original_line": doc(t, [3]), "condition": "C_0003_02", "branch": "yes",
         "action": action("should", "verify the co-applicant"),
         "event": {"predicate": "verify", "participants": [participant("object", "ENT_L0003_02")]}},
        {"rule_id": "R_L0003_03_inf", "original_line": doc(t, [3]), "condition": {"all": ["C_0003_01", "C_0003_02"]}, "branch": "no",
         "action": action("should", "do nothing")},
        {"rule_id": "R_L0004_01", "original_line": doc(t, [4]),
         "condition": {"all": [{"not": "C_0004_01"}, "C_0004_02"]}, "branch": "yes",
         "action": action("must_not", "accept the Paystub"),
         "event": {"predicate": "accept", "negated": True, "participants": [participant("object", paystub)]}},
        {"rule_id": "R_L0004_02", "original_line": doc(t, [4]), "condition": "C_0004_03", "branch": "yes",
         "action": action("may", "escalate")},
        {"rule_id": "R_L0006_01", "original_line": doc(t, [6]), "condition": None, "action": action("must", "compute net income"),
         "event": {"predicate": "compute", "participants": [
             participant("output", attr("ENT_L0003_01", "netIncome")),
             participant("input", {"kind": "number", "value": 12})]}},
    ]
    information = [
        {"information_id": "I_L0002_01", "kind": "definition", "text": t[2], "original_line": doc(t, [2]),
         "claims": [
             {"claim_id": "CL_L0002_01", "subject": "ENT_L0002_01", "predicate": "hasPrimaryDocument", "object": paystub,
              "condition_status": "unconditional", "evidence": [ev(t, 2, "Paystub")]},
             {"claim_id": "CL_L0002_02", "subject": "ENT_L0002_01", "predicate": "acceptsSecondaryDocument",
              "source_predicate": "may be", "object": "ENT_L0002_05", "condition_status": "conditional",
              "condition": "C_0003_01", "evidence": [ev(t, 2, "Gold card")], "period": "most recent year"},
         ]},
        {"information_id": "I_L0005_01", "kind": "context", "text": t[5], "original_line": doc(t, [5]),
         "claims": [{"claim_id": "CL_L0005_01", "subject": "ENT_L0005_01", "predicate": "mayHaveFee", "object": None,
                     "condition_status": "unresolved", "evidence": [ev(t, 5, "fee may apply")]}]},
        {"information_id": "I_L0006_01", "kind": "definition", "text": t[6], "original_line": doc(t, [6]),
         "calculations": [{
             "calculation_id": "CA_L0006_01", "output": attr("ENT_L0003_01", "netIncome"),
             "inputs": [attr("ENT_L0003_01", "grossIncome"), attr("ENT_L0003_01", "deductions")],
             "expression": {"operator": "subtract", "operands": [attr("ENT_L0003_01", "grossIncome"), attr("ENT_L0003_01", "deductions")]},
             "unit": "CAD", "rounding": "nearest dollar", "evidence": [ev(t, 6, "gross income minus deductions")]}]},
        {"information_id": "I_L0007_01", "kind": "definition", "text": t[7], "original_line": doc(t, [7]),
         "claims": [{"claim_id": "CL_L0007_01", "subject": paystub, "predicate": "isA", "object": "ENT_L0007_01",
                     "condition_status": "unconditional", "evidence": [ev(t, 7, "Paystub")]}]},
        {"information_id": "I_L0008_01", "kind": "context", "text": t[8], "original_line": doc(t, [8])},
        {"information_id": "I_L0009_01", "kind": "context", "text": t[9], "original_line": doc(t, [9]),
         "claims": [{"claim_id": "CL_L0009_01", "subject": attr("ENT_L0003_01", "grossIncome"), "predicate": "includes",
                     "object": {"kind": "string", "value": "wages"}, "condition_status": "unconditional",
                     "evidence": [ev(t, 9, "income")]}]},
    ]
    return {
        "atomic-rules": {"rules": rules}, "conditions": {"conditions": conditions}, "information": {"information": information},
        "issues": {"issues": [{
            "issue_id": "Q_L0005_01", "kind": "ambiguity", "description": "Which gold accounts carry the fee is not stated.",
            "item_ids": ["CL_L0005_01"], "original_line": doc(t, [5])}]},
        "relations": {"relations": [
            {"relation_id": "E_L0002_01", "type": "defines", "from": "I_L0002_01", "to": "R_L0002_01", "original_line": doc(t, [2])},
            {"relation_id": "E_L0003_01", "type": "conditional", "from": "R_L0003_01", "to": "R_L0004_01", "via_condition": "C_0004_02",
             "branch": "yes", "original_line": doc(t, [3, 4])},
        ]},
        "entities": {"entities": entities},
        "bundles": {"scopes": [{"scope_id": "S_L0002_01", "kind": "alternative", "label": "Option 1", "evidence": [ev(t, 2, "Option 1")]}],
                    "bundles": [{"bundle_id": "B_L0002_01", "kind": "alternatives", "operator": "any",
                                 "members": ["CL_L0002_01", "CL_L0002_02"], "scope_id": "S_L0002_01",
                                 "evidence": [ev(t, 2, "may be")]}]},
        "run-manifest": manifest("dev-policy-a", len(t), revision=revision),
    }


def policy_b() -> dict[str, dict]:
    """The same local IDs as policy A, meaning different things."""
    t = POLICY_B
    paystub = "ENT_L0002_01"
    entities = [
        entity(t, paystub, "Paystub", 2, type_hint="Document"),
        entity(t, "ENT_L0002_02", "T4", 2, type_hint="Document"),
        entity(t, "ENT_L0002_03", "secondary document", 2, "role", type_hint="Document"),
        {"entity_id": "ENT_L0003_01", "label": "co-borrower", "kind": "instance", "type_hint": "Borrower",
         "evidence": [ev(t, 3, "income")]},
    ]
    conditions = [{
        "condition_id": "C_0003_01", "subject": "income source", "operator": "equal", "value": "single",
        "subject_ref": attr("ENT_L0003_01", "sourceCount"), "typed_value": {"kind": "enumeration", "value": "single"},
        "evidence": [ev(t, 3, "income is from a single source")]}]
    action = lambda modality, do: {"actor": "agent", "modality": modality, "do": do}  # noqa: E731
    rules = [
        {"rule_id": "R_L0002_01", "original_line": doc(t, [2]), "condition": None, "action": action("may", "accept a Paystub as secondary"),
         "event": {"predicate": "accept", "participants": [
             {"role": "object", "target": paystub}, {"role": "document_role", "target": "ENT_L0002_03"}]}},
        {"rule_id": "R_L0003_01", "original_line": doc(t, [3]), "condition": "C_0003_01", "branch": "yes",
         "action": action("must", "verify the Paystub"),
         "event": {"predicate": "verify", "participants": [{"role": "object", "target": paystub}]}},
    ]
    return {
        "atomic-rules": {"rules": rules}, "conditions": {"conditions": conditions}, "information": {"information": []},
        "issues": {"issues": []}, "relations": {"relations": []}, "entities": {"entities": entities},
        "bundles": {"scopes": [], "bundles": []}, "run-manifest": manifest("dev-policy-b", len(t)),
    }


POLICY_C = {
    1: "# Sample income documents policy C (development data)",
    2: "Under Option 1, provide a Notice of Assessment (NOA) alone if income is from a single source, or a Paystub; either is the primary document.",
    3: "With multiple income sources, provide the NOA as the primary document plus a supporting document: the corresponding PITR or a Paystub.",
    4: "A Notice of Assessment is an Income Document.",
    5: "A PITR is an Income Document.",
    6: "A Paystub is an Income Document.",
}
POLICY_D = {
    1: "# Sample proof-of-income policy D (development data)",
    2: "Provide a T4 or a Paystub as proof of income; either document must cover the most recent 12 months.",
}
POLICY_E = {
    1: "# Sample policy E (development data)",
    2: "The applicant may submit a Bank Statement.",
    3: "The applicant may submit the NOA.",
}


def _provide(t: dict[int, str], rule_id: str, line: int, modality: str, condition: str | None, scope: str | None, *participants: dict) -> dict:
    return {
        "rule_id": rule_id, "original_line": doc(t, [line]), "condition": condition, **({"branch": "yes"} if condition else {}),
        "action": {"actor": "agent", "modality": modality, "do": "provide the document"},
        "event": {"predicate": "provide", "participants": list(participants)}, **({"scope_id": scope} if scope else {}),
    }


def policy_c(revision: int = 1, definition: str | None = None) -> dict[str, dict]:
    """Document alternatives: NOA alone needs a single income source, the sibling Paystub does not; with multiple
    sources the NOA needs a supporting document, the corresponding PITR or a Paystub (no PITR on the Paystub path).
    `definition` revises the defining sentence of the NOA (line 4)."""
    t = {**POLICY_C, 4: definition or POLICY_C[4]}
    noa, pay, pitr, income_doc = "ENT_L0002_01", "ENT_L0002_02", "ENT_L0003_01", "ENT_L0004_01"
    app, primary, supporting = "ENT_L0002_03", "ENT_L0002_04", "ENT_L0003_02"
    obj = lambda target, *q: {"role": "object", "target": target, **({"qualifiers": list(q)} if q else {})}  # noqa: E731
    role = lambda target: {"role": "document_role", "target": target}  # noqa: E731
    entities = [
        entity(t, noa, "Notice of Assessment", 2, aliases=["NOA"]),
        entity(t, pay, "Paystub", 2),
        {"entity_id": app, "label": "application", "kind": "instance", "type_hint": "Application", "evidence": [ev(t, 2)]},
        entity(t, primary, "primary document", 2, "role", type_hint="Income Document"),
        entity(t, pitr, "PITR", 3),
        entity(t, supporting, "supporting document", 3, "role", type_hint="Income Document"),
        entity(t, income_doc, "Income Document", 4),
    ]
    conditions = [
        {"condition_id": "C_0002_01", "subject": "income source", "operator": "equal", "value": "single",
         "subject_ref": attr(app, "sourceCount"), "typed_value": {"kind": "enumeration", "value": "single"},
         "evidence": [ev(t, 2, "income is from a single source")]},
        {"condition_id": "C_0003_01", "subject": "income source", "operator": "equal", "value": "multiple",
         "subject_ref": attr(app, "sourceCount"), "typed_value": {"kind": "enumeration", "value": "multiple"},
         "evidence": [ev(t, 3, "multiple income sources")]},
    ]
    rules = [
        _provide(t, "R_L0002_01", 2, "may", "C_0002_01", "S_L0002_01", obj(noa, "alone"), role(primary)),
        _provide(t, "R_L0002_02", 2, "may", None, "S_L0002_01", obj(pay), role(primary)),
        _provide(t, "R_L0003_01", 3, "must", "C_0003_01", "S_L0003_01", obj(noa), role(primary)),
        _provide(t, "R_L0003_02", 3, "may", "C_0003_01", "S_L0003_01", obj(pitr, "corresponding"), role(supporting)),
        _provide(t, "R_L0003_03", 3, "may", "C_0003_01", "S_L0003_01", obj(pay), role(supporting)),
    ]
    is_a = lambda line, subject, label: {  # noqa: E731
        "information_id": f"I_L{line:04d}_01", "kind": "definition", "text": t[line], "original_line": doc(t, [line]),
        "claims": [{"claim_id": f"CL_L{line:04d}_01", "subject": subject, "predicate": "isA", "object": income_doc,
                    "condition_status": "unconditional", "evidence": [ev(t, line, label)]}],
    }
    return {
        "atomic-rules": {"rules": rules}, "conditions": {"conditions": conditions},
        "information": {"information": [is_a(4, noa, "Notice of Assessment"), is_a(5, pitr, "PITR"), is_a(6, pay, "Paystub")]},
        "issues": {"issues": []}, "relations": {"relations": []}, "entities": {"entities": entities},
        "bundles": {
            "scopes": [
                {"scope_id": "S_L0002_01", "kind": "alternative", "label": "Option 1", "evidence": [ev(t, 2, "Option 1")]},
                {"scope_id": "S_L0003_01", "kind": "alternative", "label": "Multiple income sources", "evidence": [ev(t, 3, "multiple income sources")]},
            ],
            "bundles": [
                {"bundle_id": "B_L0002_01", "kind": "alternatives", "operator": "any", "members": ["R_L0002_01", "R_L0002_02"],
                 "scope_id": "S_L0002_01", "evidence": [ev(t, 2)]},
                {"bundle_id": "B_L0003_01", "kind": "requirements", "operator": "all", "members": ["R_L0003_01", "R_L0003_02"], "evidence": [ev(t, 3)]},
                {"bundle_id": "B_L0003_02", "kind": "requirements", "operator": "all", "members": ["R_L0003_01", "R_L0003_03"], "evidence": [ev(t, 3)]},
                {"bundle_id": "B_L0003_03", "kind": "alternatives", "operator": "any", "members": ["B_L0003_01", "B_L0003_02"],
                 "scope_id": "S_L0003_01", "evidence": [ev(t, 3)]},
            ],
        },
        "run-manifest": manifest("dev-policy-c", len(t), revision=revision),
    }


def policy_d(drop_shared_guard: bool = False, revision: int = 1, months: int = 12) -> dict[str, dict]:
    """Two alternatives that must both satisfy one coverage period. `drop_shared_guard` is a revised extraction that
    lost the guard on the Paystub branch (the defect a probe must catch); `months` is a pure threshold revision."""
    t = {**POLICY_D, 2: POLICY_D[2].replace("12 months", f"{months} months")}
    t4, pay, app = "ENT_L0002_01", "ENT_L0002_02", "ENT_L0002_03"
    rules = [
        _provide(t, "R_L0002_01", 2, "may", "C_0002_01", None, {"role": "object", "target": t4}),
        _provide(t, "R_L0002_02", 2, "may", None if drop_shared_guard else "C_0002_01", None, {"role": "object", "target": pay}),
    ]
    return {
        "atomic-rules": {"rules": rules},
        "conditions": {"conditions": [{
            "condition_id": "C_0002_01", "subject": "coverage period", "operator": "greater_than_or_equal", "value": months,
            "subject_ref": attr(app, "coverageMonths"), "typed_value": {"kind": "quantity", "value": months, "unit": "months"},
            "evidence": [ev(t, 2, f"cover the most recent {months} months")]}]},
        "information": {"information": []}, "issues": {"issues": []}, "relations": {"relations": []},
        "entities": {"entities": [
            entity(t, t4, "T4", 2), entity(t, pay, "Paystub", 2),
            {"entity_id": app, "label": "application", "kind": "instance", "type_hint": "Application", "evidence": [ev(t, 2, "proof of income")]},
        ]},
        "bundles": {"scopes": [], "bundles": [
            {"bundle_id": "B_L0002_01", "kind": "alternatives", "operator": "any", "members": ["R_L0002_01", "R_L0002_02"], "evidence": [ev(t, 2)]},
        ]},
        "run-manifest": manifest("dev-policy-d", len(t), revision=revision),
    }


def policy_e() -> dict[str, dict]:
    """A later document: "NOA" is a new spelling of a released concept (an alias), Bank Statement a new concept."""
    t = POLICY_E
    rules = [
        {"rule_id": f"R_L000{n}_01", "original_line": doc(t, [n]), "condition": None,
         "action": {"actor": "agent", "modality": "may", "do": "accept the submission"},
         "event": {"predicate": "submit", "participants": [{"role": "object", "target": target}]}}
        for n, target in ((2, "ENT_L0002_01"), (3, "ENT_L0003_01"))
    ]
    return {
        "atomic-rules": {"rules": rules}, "conditions": {"conditions": []}, "information": {"information": []},
        "issues": {"issues": []}, "relations": {"relations": []},
        "entities": {"entities": [entity(t, "ENT_L0002_01", "Bank Statement", 2), entity(t, "ENT_L0003_01", "NOA", 3)]},
        "bundles": {"scopes": [], "bundles": []}, "run-manifest": manifest("dev-policy-e", len(t)),
    }


# --- Stage 5 development probes and review decisions (reviewed by reading policies C and D above) -------------------

NOA, PAY, PITR, T4 = "term:type:notice_of_assessment", "term:type:paystub", "term:type:pitr", "term:type:t4"
PRIMARY, SUPPORTING, INCOME_DOC = "term:role:primary_document", "term:role:supporting_document", "term:type:income_document"
SOURCES, COVERAGE, PROVIDE = "term:property:application.sourcecount", "term:property:application.coveragemonths", "term:event_type:provide"


def _path(scope: str | None, status: str, requires: list[tuple], guards: list[tuple]) -> dict:
    return {
        **({"scope": scope} if scope else {}), "status": status,
        "requires": [{"concept": c, **({"role": r} if r else {}), "qualifiers": list(q)} for c, r, *q in requires],
        "guards": [{"property": p, "operator": op, "value": v, "outcome": o} for p, op, v, o in guards],
    }


def _status(outcome: str) -> str:
    return {"true": "eligible", "false": "ineligible", "unknown": "unknown"}[outcome]


def probes() -> dict:
    """Paired cases: the varied property is true-, false- and unknown-making for the guards it feeds."""
    enum = lambda v: {"kind": "enumeration", "value": v}  # noqa: E731
    months = lambda n: {"kind": "quantity", "value": n, "unit": "months"}  # noqa: E731

    def option_1(single: str) -> dict:
        return {"paths": [
            _path("Option 1", _status(single), [(NOA, PRIMARY, "alone")], [(SOURCES, "equal", "single", single)]),
            _path("Option 1", "eligible", [(PAY, PRIMARY)], []),  # the sibling alternative carries no restriction
        ]}

    def multiple(holds: str) -> dict:
        guard = [(SOURCES, "equal", "multiple", holds)]
        return {"paths": [
            _path("Multiple income sources", _status(holds), [(NOA, PRIMARY), (PITR, SUPPORTING, "corresponding")], guard),
            _path("Multiple income sources", _status(holds), [(NOA, PRIMARY), (PAY, SUPPORTING)], guard),  # no PITR here
        ]}

    def coverage(holds: str) -> dict:
        guard = [(COVERAGE, "greater_than_or_equal", "12 months", holds)]
        return {"paths": [_path(None, _status(holds), [(PAY, None)], guard), _path(None, _status(holds), [(T4, None)], guard)]}

    question = {"predicate": PROVIDE, "argument": "object", "role_argument": "document_role"}
    return {
        "artifact": "ontology-probes", "format_version": "ontology-probes/1.0", "probe_set_id": "dev-probes", "probe_set_version": "1",
        "probes": [
            {"probe_id": "option-1-noa-alone", "input_id": "dev-policy-c-v1",
             "description": "Option 1: the NOA alone needs a single income source; the sibling Paystub alternative has no such restriction.",
             "question": {**question, "scope": "Option 1"},
             "vary": {"property_id": SOURCES, "cases": [
                 {"case_id": "single", "value": enum("single"), "expected": option_1("true")},
                 {"case_id": "multiple", "value": enum("multiple"), "expected": option_1("false")},
                 {"case_id": "unknown", "value": None, "expected": option_1("unknown")}]}},
            {"probe_id": "multiple-sources-paths", "input_id": "dev-policy-c-v1",
             "description": "Multiple sources: NOA with the corresponding PITR, or NOA with a Paystub; PITR is not required on the Paystub path.",
             "question": {**question, "scope": "Multiple income sources", "within": INCOME_DOC},
             "vary": {"property_id": SOURCES, "cases": [
                 {"case_id": "multiple", "value": enum("multiple"), "expected": multiple("true")},
                 {"case_id": "single", "value": enum("single"), "expected": multiple("false")},
                 {"case_id": "unknown", "value": None, "expected": multiple("unknown")}]}},
            {"probe_id": "shared-coverage-period", "input_id": "dev-policy-d-v1",
             "description": "Both alternatives (T4, Paystub) must cover the most recent 12 months.",
             "question": {"predicate": PROVIDE, "argument": "object"},
             "vary": {"property_id": COVERAGE, "cases": [
                 {"case_id": "covered", "value": months(12), "expected": coverage("true")},
                 {"case_id": "short", "value": months(6), "expected": coverage("false")},
                 {"case_id": "unknown", "value": None, "expected": coverage("unknown")}]}},
        ],
    }


def decisions_v1() -> dict:
    """Offline Stage 2 leaves these identities pending; a reviewer approves them for the first release."""
    approve = [PRIMARY, SUPPORTING, NOA, PAY, PITR, T4, SOURCES, COVERAGE]
    return {
        "artifact": "ontology-review-decisions", "format_version": "ontology-review-decisions/1.0",
        "decisions_id": "dev-review", "decisions_version": "1",
        "decisions": [{"decision_id": f"approve-{i:02d}", "action": "approve", "element_id": e,
                       "rationale": "development review: a distinct document, role or property in policies C and D"}
                      for i, e in enumerate(approve, 1)],
    }


def write_run(path: Path, files: dict[str, dict]) -> Path:
    path.mkdir(parents=True)
    version = files["run-manifest"]["schema_version"]
    for name, content in files.items():
        document = content if name == "run-manifest" else {"schema_version": version, **content}
        (path / f"{name}.json").write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def legacy(files: dict[str, dict], version: str = "2.4") -> dict[str, dict]:
    """The same run as an older extraction: no entities, bundles, claims, events or typed conditions."""
    old = copy.deepcopy(files)
    old.pop("entities"), old.pop("bundles")
    old["run-manifest"]["schema_version"] = version
    for rule in old["atomic-rules"]["rules"]:
        rule.pop("event", None)
    for condition in old["conditions"]["conditions"]:
        for name in ("subject_ref", "typed_value", "value_ref", "quantifier", "period", "scope_ids", "evidence"):
            condition.pop(name, None)
    for info in old["information"]["information"]:
        info.pop("claims", None), info.pop("calculations", None)
    old["issues"]["issues"] = []
    return old


if __name__ == "__main__":
    import shutil

    for name, build in (("dev-policy-a", policy_a), ("dev-policy-b", policy_b), ("dev-policy-c", policy_c), ("dev-policy-d", policy_d)):
        shutil.rmtree(FIXTURES / name, ignore_errors=True)
        write_run(FIXTURES / name, build())
        print(f"wrote {FIXTURES / name}", file=sys.stderr)
    (FIXTURES / "stage5").mkdir(exist_ok=True)
    for name, content in (("probes.json", probes()), ("decisions-v1.json", decisions_v1())):
        (FIXTURES / "stage5" / name).write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {FIXTURES / 'stage5' / name}", file=sys.stderr)
