"""The Python computation of steps 1-5 must reproduce the numbers captured from the earlier front-end implementation (tests/construction/golden)."""

import json
import math
from pathlib import Path

import pytest

from construction.run import result_of, run

HERE = Path(__file__).resolve().parent
RULESETS = HERE.parents[2] / "data"
FOLDERS = {"telecom": "telecom_main_L1-139_relations", "nested": "demo_nested_condition"}


def load_dataset(folder: str) -> dict:
    read = lambda name: json.loads((RULESETS / folder / name).read_text(encoding="utf-8"))  # noqa: E731
    return {"rules": read("atomic-rules.json"), "conditions": read("conditions.json"), "information": read("information.json"), "relations": read("relations.json")}


def close(a, b) -> bool:
    if isinstance(a, list):
        return len(a) == len(b) and all(close(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(close(a[k], b[k]) for k in a)
    if isinstance(a, float) or isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)
    return a == b


CASES = [
    (name, sc["name"])
    for name in FOLDERS
    for sc in json.loads((HERE / "golden" / f"{name}.json").read_text(encoding="utf-8"))["scenarios"]
]


@pytest.mark.parametrize(("name", "scenario"), CASES)
def test_matches_golden(name, scenario):
    golden = json.loads((HERE / "golden" / f"{name}.json").read_text(encoding="utf-8"))
    want = next(s for s in golden["scenarios"] if s["name"] == scenario)
    done = run(load_dataset(FOLDERS[name]), golden["fields"], want["params"], want["edits"])
    got = result_of(done)

    assert got["errors"] == want["errors"]
    assert got["chains"] == want["chains"]
    assert got["groups"] == want["groups"]
    assert got["globals"] == want["globals"]
    assert [{"from": e["from"], "to": e["to"], "label": e["label"]} for e in got["edges"]] == want["edges"]
    assert got["valid"] == want["valid"]

    assert [u["id"] for u in got["units"]] == [u["id"] for u in want["units"]]
    for unit, golden_unit in zip(got["units"], want["units"], strict=True):
        for key, value in golden_unit.items():
            assert close(unit[key], value) if key != "via_text" else unit["via_text"] == value, (unit["id"], key)

    assert close(got["phi"], want["phi"])
    assert close(got["b"], want["b"])
    assert close(got["ctx"], want["ctx"])

    assert [(n["nid"], n["ids"], n["next"], n["group"], n["line"]) for n in got["nodes"]] == [(n["nid"], n["ids"], n["next"], n["group"], n["line"]) for n in want["nodes"]]
    for node, golden_node in zip(got["nodes"], want["nodes"], strict=True):
        assert close({k: v for k, v in node["ev"].items() if k != "text"}, {k: v for k, v in golden_node["ev"].items() if k != "text"}), node["nid"]
        assert node["ev"]["text"] == golden_node["ev"]["text"], node["nid"]
    assert got["node_json"] == want["node_json"]
    for unit_id, golden_ev in want["alone"].items():
        alone = done.scorer.evaluate([done.graph.units[unit_id]])
        assert close(alone, golden_ev), unit_id
