"""Registry loading stays lazy and requires an Evaluator subclass."""

import pytest

from evaluator import Evaluator
from evaluator.registry import BenchmarkRegistration, load_registry


class RegisteredEvaluator(Evaluator):
    pass


def test_registry_loads_only_the_selected_class(tmp_path):
    path = tmp_path / "registry.toml"
    path.write_text(
        f'[example]\nevaluator="{__name__}:RegisteredEvaluator"\n'
        '[unavailable]\nevaluator="not_installed_here:Missing"\n',
        encoding="utf-8",
    )
    entries = load_registry(path)
    assert entries["example"].load() is RegisteredEvaluator


def test_registry_rejects_an_unrelated_class():
    with pytest.raises(ValueError, match="must name an Evaluator subclass"):
        BenchmarkRegistration(evaluator="json:JSONDecoder").load()
