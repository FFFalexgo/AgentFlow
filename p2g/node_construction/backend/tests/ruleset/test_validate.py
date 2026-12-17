import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE_CONSTRUCTION = Path(__file__).resolve().parents[3]
VALIDATE_JS = NODE_CONSTRUCTION / "frontend" / "core" / "validate.js"
RULESETS = NODE_CONSTRUCTION / "data"
FILES = {
    "rules": "atomic-rules",
    "conditions": "conditions",
    "information": "information",
    "relations": "relations",
    "issues": "issues",
}

# validate.js is a classic browser script, so it is evaluated in a node vm with the ruleset folder as input.
RUNNER = """
const fs = require('fs'), vm = require('vm'), path = require('path');
const [script, folder] = process.argv.slice(1);
vm.runInThisContext(fs.readFileSync(script, 'utf8'));
const files = %s;
const dataset = {};
for (const [key, name] of Object.entries(files)) dataset[key] = JSON.parse(fs.readFileSync(path.join(folder, name + '.json'), 'utf8'));
console.log(JSON.stringify(validateDataset(dataset)));
""" % json.dumps(FILES)

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def validate(folder: str) -> list[dict]:
    result = subprocess.run(
        ["node", "-e", RUNNER, str(VALIDATE_JS), str(RULESETS / folder)], capture_output=True, text=True, check=True
    )
    return json.loads(result.stdout)


@pytest.mark.parametrize("folder", ["telecom_main_L1-139_relations", "demo_nested_condition"])
def test_valid_rulesets_have_no_errors(folder: str) -> None:
    assert [f for f in validate(folder) if f["level"] == "error"] == []


def test_invalid_condition_ruleset_is_blocked() -> None:
    errors = {f["code"]: f for f in validate("demo_invalid_condition") if f["level"] == "error"}

    assert set(errors) == {"rule-condition", "relation-condition"}
    assert errors["rule-condition"]["ids"] == ["R_L0002_01"]
    assert errors["relation-condition"]["ids"] == ["E_L0002_01"]


# ---- the backend validation must agree with validate.js on valid and broken rulesets ----
import copy  # noqa: E402

from ruleset.validate import validate_dataset  # noqa: E402

BATCH_RUNNER = """
const fs = require('fs'), vm = require('vm');
vm.runInThisContext(fs.readFileSync(process.argv[1], 'utf8'));
const cases = JSON.parse(fs.readFileSync(0, 'utf8'));
console.log(JSON.stringify(cases.map(c => validateDataset(c))));
"""


def load_dataset(folder: str) -> dict:
    return {key: json.loads((RULESETS / folder / f"{name}.json").read_text(encoding="utf-8")) for key, name in FILES.items()}


def _first_conditional(d: dict) -> dict:
    return next(r for r in d["relations"]["relations"] if r["type"] == "conditional")


def _rule_ids(d: dict) -> list[str]:
    return [r["rule_id"] for r in d["rules"]["rules"]]


def _set(d: dict, key: str, value) -> None:
    _first_conditional(d)[key] = value


MUTATIONS = {
    "ok": lambda _d: None,
    "relation to unknown rule": lambda d: d["relations"]["relations"].append({"relation_id": "X1", "type": "sequential", "from": _rule_ids(d)[0], "to": "R_L9999_01"}),
    "relation from unknown rule": lambda d: d["relations"]["relations"].append({"relation_id": "X1", "type": "sequential", "from": "R_L9999_01", "to": _rule_ids(d)[0]}),
    "via unknown condition": lambda d: _set(d, "via_condition", "C_9999_01"),
    "via malformed": lambda d: _set(d, "via_condition", {"foo": 1}),
    "via empty any": lambda d: _set(d, "via_condition", {"any": []}),
    "via missing": lambda d: _first_conditional(d).pop("via_condition"),
    "rule condition unknown": lambda d: d["rules"]["rules"][0].__setitem__("condition", "C_9999_01"),
    "rule condition malformed": lambda d: d["rules"]["rules"][0].__setitem__("condition", {"foo": 1}),
    "2-cycle": lambda d: d["relations"]["relations"].extend(
        [{"relation_id": "X1", "type": "sequential", "from": _rule_ids(d)[0], "to": _rule_ids(d)[1]}, {"relation_id": "X2", "type": "sequential", "from": _rule_ids(d)[1], "to": _rule_ids(d)[0]}]
    ),
    "self loop": lambda d: d["relations"]["relations"].append({"relation_id": "X1", "type": "sequential", "from": _rule_ids(d)[0], "to": _rule_ids(d)[0]}),
    "duplicate rule id": lambda d: d["rules"]["rules"].append(copy.deepcopy(d["rules"]["rules"][0])),
    "rule without id": lambda d: d["rules"]["rules"][0].pop("rule_id"),
    "rule without action": lambda d: d["rules"]["rules"][0].pop("action", None),
    "condition without id": lambda d: d["conditions"]["conditions"][0].pop("condition_id"),
    "empty rules": lambda d: d["rules"].__setitem__("rules", []),
    "rules not a list": lambda d: d["rules"].__setitem__("rules", {}),
    "relation without type": lambda d: d["relations"]["relations"][0].pop("type"),
    "relation unknown type": lambda d: d["relations"]["relations"][0].__setitem__("type", "weird"),
    "relation without from": lambda d: d["relations"]["relations"][0].pop("from"),
    "info link to unknown rule": lambda d: d["relations"]["relations"].append({"relation_id": "X1", "type": "context", "from": d["information"]["information"][0]["information_id"] if d["information"]["information"] else "I", "to": "R_L9999_01"}),
    "sequential fan-out": lambda d: d["relations"]["relations"].extend(
        [{"relation_id": "X1", "type": "sequential", "from": _rule_ids(d)[0], "to": _rule_ids(d)[1]}, {"relation_id": "X2", "type": "sequential", "from": _rule_ids(d)[0], "to": _rule_ids(d)[2]}]
    ),
    "id collision": lambda d: d["rules"]["rules"][0].__setitem__("rule_id", d["information"]["information"][0]["information_id"]) if d["information"]["information"] else None,
    "issue unknown item": lambda d: d["issues"]["issues"].append({"issue_id": "ISS", "item_ids": ["nope"]}),
}


def _cases() -> list[tuple[str, dict]]:
    cases = []
    for folder in ("telecom_main_L1-139_relations", "demo_nested_condition", "demo_invalid_condition"):
        for label, mutate in MUTATIONS.items():
            dataset = load_dataset(folder)
            try:
                mutate(dataset)
            except (IndexError, StopIteration):
                continue  # the small demo has too few rules for this mutation
            cases.append((f"{folder}: {label}", dataset))
    return cases


def test_python_validation_matches_validate_js() -> None:
    cases = _cases()
    result = subprocess.run(
        ["node", "-e", BATCH_RUNNER, str(VALIDATE_JS)], input=json.dumps([c for _, c in cases]), capture_output=True, text=True, check=True
    )
    expected = json.loads(result.stdout)
    for (label, dataset), want in zip(cases, expected, strict=True):
        assert validate_dataset(dataset) == want, label
