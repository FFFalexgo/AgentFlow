"""Reuse of earlier results: unit_graph.json / node.json / params.json are checked against the ruleset and the missing parts are computed."""

import copy
import json
from pathlib import Path

import pytest

from construction.run import result_of, run
from construction.unit_graph_file import build_document
from ruleset.folder import read_folder
from ruleset.resume import build_from_ruleset, compute_from_files
from ruleset.validate import ValidationFailed

HERE = Path(__file__).resolve().parent
RULESETS = HERE.parents[2] / "data"
GOLDEN = HERE.parent / "construction" / "golden"
FOLDERS = {"telecom": "telecom_main_L1-139_relations", "nested": "demo_nested_condition"}


def base_dataset(name: str) -> dict:
    return read_folder(RULESETS / FOLDERS[name])


def with_results(name: str, with_node: bool = True) -> dict:
    """The ruleset plus the result files that a finished run would have written."""

    golden = json.loads((GOLDEN / f"{name}.json").read_text(encoding="utf-8"))
    dataset = base_dataset(name)
    done = run(dataset, golden["fields"])
    dataset["unit_graph"] = json.loads(json.dumps(build_document(done.graph, done.fields, done.scorer.features)))
    if with_node:
        dataset["node_json"] = json.loads(json.dumps(result_of(done)["node_json"]))
    return dataset


def texts(outcome, level: str) -> list[str]:
    return [f["text"] for f in outcome.findings if f["level"] == level]


@pytest.mark.parametrize("name", ["telecom", "nested"])
def test_complete_results_are_reused(name):
    outcome = compute_from_files(with_results(name))

    assert outcome.level == 2
    assert [f for f in outcome.findings if f["level"] != "info"] == []
    assert outcome.result["partition_source"] == "node.json"


def test_unit_graph_only_computes_the_nodes():
    outcome = compute_from_files(with_results("nested", with_node=False))

    assert outcome.level == 1
    assert outcome.result["partition_source"] == "computed"
    assert outcome.result["node_json"]["nodes"]


def test_unit_graph_stores_a_features_dict_per_unit():
    unit = with_results("telecom")["unit_graph"]["units"][0]

    assert list(unit["features"]) == [
        "llm_required", "update_memory", "env_operand_count", "memory_operand_count", "condition_count", "branches", "nesting_depth", "speak_to_user", "tool_count",
    ]


def test_missing_unit_graph_needs_the_llm():
    dataset = base_dataset("nested")
    dataset.pop("unit_graph", None)
    dataset["node_json"] = {"schema_version": "1.0", "nodes": []}

    outcome = compute_from_files(dataset)

    assert outcome.level == 0 and outcome.result is None
    assert any("node.json is present but unit_graph.json is missing" in t for t in texts(outcome, "warn"))


def test_unit_graph_of_another_ruleset_is_rejected():
    dataset = with_results("nested")
    dataset["unit_graph"]["units"].pop()

    outcome = compute_from_files(dataset)

    assert outcome.level == 0 and outcome.result is None
    assert any("Units from the ruleset are missing" in t for t in texts(outcome, "error"))


def test_missing_unit_field_is_reported():
    dataset = with_results("nested")
    del next(u for u in dataset["unit_graph"]["units"] if "tools" in u)["tools"]

    outcome = compute_from_files(dataset)

    assert outcome.level == 0
    assert any("is missing tools" in t for t in texts(outcome, "error"))


def test_stale_features_are_recomputed_with_a_warning():
    dataset = with_results("nested", with_node=False)
    unit = next(u for u in dataset["unit_graph"]["units"] if u["category"] == "decide")
    unit["features"]["condition_count"] += 5

    outcome = compute_from_files(dataset)

    assert outcome.level == 1
    assert any("features in unit_graph.json are stale" in t for t in texts(outcome, "warn"))


def test_unit_graph_without_features_is_still_usable():
    dataset = with_results("nested", with_node=False)
    for unit in dataset["unit_graph"]["units"]:
        del unit["features"]

    outcome = compute_from_files(dataset)

    assert outcome.level == 1
    assert any("has no features" in t for t in texts(outcome, "info"))


def test_node_json_that_is_not_a_partition_falls_back_to_level_one():
    dataset = with_results("nested")
    dataset["node_json"]["nodes"].pop()

    outcome = compute_from_files(dataset)

    assert outcome.level == 1
    assert any("not a valid node partition" in t for t in texts(outcome, "warn"))


def test_p_node_mismatch_is_a_warning():
    dataset = with_results("nested")
    dataset["node_json"]["nodes"][0]["p_node"] = 0.1

    outcome = compute_from_files(dataset)

    assert outcome.level == 2
    assert any("p_node differs" in t for t in texts(outcome, "warn"))


def test_params_json_sets_the_parameters_and_bad_params_warn():
    dataset = with_results("nested", with_node=False)
    dataset["params"] = {"a_M": 6, "difficulty_scale": 4, "load_degradation": {"k": 5}, "tau": 0.7, "lambda": 0.2, "mu": 0.3}

    assert compute_from_files(dataset).result["params"]["tau"] == 0.7

    dataset["params"] = {"a_M": "x"}
    outcome = compute_from_files(dataset)
    assert any("params.json has an invalid format" in t for t in texts(outcome, "warn"))
    assert outcome.result["params"]["tau"] == 0.8


def test_edits_leave_the_saved_partition_and_recompute():
    dataset = with_results("telecom")
    unit = next(u for u in dataset["unit_graph"]["units"] if u["category"] == "process")

    outcome = compute_from_files(dataset, edits={unit["id"]: {"llm_required": not unit["llm_required"]}}, use_saved_partition=True)

    assert outcome.result["partition_source"] == "computed"


def test_validation_errors_block_everything():
    dataset = with_results("nested")
    dataset["rules"]["rules"][0]["condition"] = "C_9999_01"

    with pytest.raises(ValidationFailed) as caught:
        compute_from_files(dataset)

    assert {f["code"] for f in caught.value.findings if f["level"] == "error"} == {"rule-condition"}


def test_dataset_is_not_modified():
    dataset = with_results("nested")
    before = copy.deepcopy(dataset)

    compute_from_files(dataset, edits={"R_L0043_01": {"llm_required": True}})

    assert dataset == before


def test_features_extracted_defaults_to_true_when_absent():
    dataset = with_results("nested")
    del dataset["unit_graph"]["features_extracted"]  # simulate a file saved before this flag existed

    outcome = compute_from_files(dataset)

    assert outcome.features_extracted is True
    assert outcome.result["features_extracted"] is True


def test_features_extracted_false_is_surfaced():
    dataset = with_results("nested", with_node=False)
    dataset["unit_graph"]["features_extracted"] = False

    outcome = compute_from_files(dataset)

    assert outcome.features_extracted is False
    assert outcome.result["features_extracted"] is False


def test_build_from_ruleset_builds_a_stub_graph_with_no_llm():
    dataset = base_dataset("nested")

    done = build_from_ruleset(dataset)
    result = result_of(done)
    document = build_document(done.graph, done.fields, done.scorer.features, features_extracted=False)

    assert document["features_extracted"] is False
    assert {u["id"] for u in document["units"]} == set(done.graph.units)
    assert all(u["category"] == "observe" for u in document["units"] if done.graph.units[u["id"]]["kind"] != "decide")
    assert result["nodes"]  # steps 3-5 still ran, just on placeholder fields

