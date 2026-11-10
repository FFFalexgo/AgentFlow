"""Offline checks for the paystub evaluator's baseline wiring."""

import json
from pathlib import Path

from benchmark.integrations.paystub.evaluator import PaystubEvaluator, PaystubEvaluatorConfig, load_baseline_prompt


def _dataset(tmp_path: Path) -> Path:
    folder = tmp_path / "case"
    folder.mkdir()
    (folder / "page_1_masked.jpg").write_bytes(b"\xff\xd8masked")
    (folder / "page_1.masked.tsv").write_text("a\tb\n1\t2\n", encoding="utf-8")
    (folder / "page_1_ground_truth.json").write_text(json.dumps({}), encoding="utf-8")
    dataset = tmp_path / "paystub.json"
    dataset.write_text(json.dumps({"1": {
        "application_id": "app-1",
        "masked_jpg": str(folder / "page_1_masked.jpg"),
        "masked_tsv": str(folder / "page_1.masked.tsv"),
        "ground_truth": str(folder / "page_1_ground_truth.json"),
    }}), encoding="utf-8")
    return dataset


def test_load_baseline_prompt_pairs_contract_with_policy():
    graph_root = Path("benchmark/graph")
    prompt = load_baseline_prompt(graph_root)
    # The JSON output contract names all 11 scored checks and is paired with the same
    # policy text the graph nodes themselves use.
    assert "Current_Base_Pay" in prompt
    assert "Shared output fields" in prompt


def test_prepare_sets_baseline_prompt_only_when_baseline_is_selected(tmp_path):
    dataset = _dataset(tmp_path)

    with_baseline = PaystubEvaluator(PaystubEvaluatorConfig(dataset_path=dataset, agents=("baseline",)))
    group = with_baseline.prepare()["paystub"]
    assert group.baseline_prompt
    assert "Current_Base_Pay" in group.baseline_prompt

    without_baseline = PaystubEvaluator(PaystubEvaluatorConfig(dataset_path=dataset, agents=("agentflow",)))
    group = without_baseline.prepare()["paystub"]
    assert group.baseline_prompt == ""
