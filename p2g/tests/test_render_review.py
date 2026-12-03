"""Tests for the policy2graph render-review command."""

import argparse
import copy
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

_HERE = Path(__file__).resolve().parent
_MODULE_PATH = _HERE.parent / "policy2graph" / "scripts" / "policy_graph.py"
_spec = importlib.util.spec_from_file_location("policy_graph", _MODULE_PATH)
assert _spec and _spec.loader
policy_graph = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(policy_graph)

_VALID_PLAN = _HERE / "fixtures" / "authoring_plan" / "valid.json"


def _compile_fixture(tmp_path: Path) -> Path:
    """Compile the valid fixture plan and return the package directory.

    Purpose: produce a validated package for review rendering.
    Inputs:
    - tmp_path (Path): temporary directory.
    Outputs:
    - Path: the compiled package directory.
    Typical response: <tmp>/out/package.
    """

    root = tmp_path / "out"
    policy = tmp_path / "policy.md"
    policy.write_text("# Sample Policy\n\nbody\n", encoding="utf-8")
    context: dict[str, Any] = {
        "paths": {
            "policy_source": str(policy),
            "output_root": str(root),
            "package_dir": str(root / "package"),
            "artifacts_dir": str(root / "artifacts"),
        }
    }
    (tmp_path / "ctx.json").write_text(json.dumps(context), encoding="utf-8")
    (tmp_path / "plan.json").write_text(_VALID_PLAN.read_text(encoding="utf-8"), encoding="utf-8")
    assert policy_graph.command_compile(argparse.Namespace(context=str(tmp_path / "ctx.json"), plan=str(tmp_path / "plan.json"))) == 0
    return root / "package"


@pytest.mark.requires_executor
def test_render_review_writes_document(tmp_path: Path) -> None:
    """render-review writes graph-review.md with the diagram and catalogs."""

    package = _compile_fixture(tmp_path)
    assert policy_graph.command_render_review(argparse.Namespace(package=str(package))) == 0
    review = (package.parent / "artifacts" / "graph-review.md").read_text(encoding="utf-8")
    assert "```mermaid" in review
    assert "check_document --> decide_eligibility" in review
    assert "`pass`" in review and "`reject`" in review
    assert "eligibility_threshold" in review


def test_render_review_missing_graph(tmp_path: Path) -> None:
    """render-review fails cleanly when graph.json is absent."""

    empty = tmp_path / "package"
    empty.mkdir()
    assert policy_graph.command_render_review(argparse.Namespace(package=str(empty))) == 1
