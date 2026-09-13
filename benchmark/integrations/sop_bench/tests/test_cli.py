"""SOP selection uses the shared CLI and only constructs its required agent role."""

import json

import pytest

from evaluator import cli
from evaluator import ModelProvider


@pytest.mark.parametrize("selector,indices,expected", [
    ([], ["--set", "task_indices=[3, 1]"], ["3", "1"]),
    (["--benchmark=sop_bench"], ["--set", "task_indices=[3]"], ["3"]),
])
def test_config_and_flags_resolve_sop_without_clients(monkeypatch, tmp_path, capsys, selector, indices, expected):
    def forbidden(*args, **kwargs):
        raise AssertionError("Dry run must not open model clients")

    monkeypatch.setattr(ModelProvider, "open", forbidden)
    output = tmp_path / "output"
    assert cli.main([
        "--config", "benchmark/configs/sop_bench.toml", *selector,
        *indices, "--set", f"output_dir='{output}'", "--dry-run",
    ]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["benchmark"] == "sop_bench"
    assert settings["tasks"] == {"referral_abuse_detection_v2": expected}
    assert set(settings["models"]) == {"agent"} and not output.exists()
