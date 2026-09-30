"""Tests for the policy2graph deterministic prepare command."""

import argparse
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

_MODULE_PATH = Path(__file__).resolve().parent.parent / "policy2graph" / "scripts" / "policy_graph.py"
_spec = importlib.util.spec_from_file_location("policy_graph", _MODULE_PATH)
assert _spec and _spec.loader
policy_graph = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(policy_graph)


def _write_policy(directory: Path, name: str, text: str) -> Path:
    """Write a policy file for a test.

    Purpose: create a UTF-8 Markdown policy fixture on disk.
    Inputs:
    - directory (Path): destination directory.
    - name (str): file name.
    - text (str): policy content.
    Outputs:
    - Path: the written policy path.
    Typical response: <tmp>/policy.md.
    """

    path = directory / name
    path.write_text(text, encoding="utf-8")
    return path


def test_normalize_identifier_variants() -> None:
    """Identifier normalization handles titles, digits, and empty input."""

    assert policy_graph.normalize_identifier("Dispute Notification (CCE0001)") == "dispute_notification_cce0001"
    assert policy_graph.normalize_identifier("123 Policy") == "p_123_policy"
    with pytest.raises(policy_graph.PreparationError):
        policy_graph.normalize_identifier("   ")


def test_extract_title_prefers_h1() -> None:
    """The first H1 heading is used as the title when present."""

    assert policy_graph.extract_title("# Payroll Policy\n\nbody") == "Payroll Policy"
    assert policy_graph.extract_title("no heading here") is None


def test_identity_derived_from_title(tmp_path: Path) -> None:
    """Policy id derives from the H1 title when no id is supplied."""

    policy = _write_policy(tmp_path, "src.md", "# Payroll Policy\n\n## Step 1\ndo work\n")
    context = policy_graph.build_prepare_context(policy=str(policy), output_root=str(tmp_path / "out"), policy_id=None)
    assert context["metadata"]["policy_id"] == "payroll_policy"
    assert context["metadata"]["graph_id"] == "payroll_policy"
    assert context["metadata"]["identity_source"] == "title"
    assert context["defaults"]["control"] == policy_graph.DEFAULT_CONTROL


def test_identity_falls_back_to_filename(tmp_path: Path) -> None:
    """Policy id derives from the file name when no title or id exists."""

    policy = _write_policy(tmp_path, "claims_sop.md", "body text without headings\n")
    context = policy_graph.build_prepare_context(policy=str(policy), output_root=str(tmp_path / "out"), policy_id=None)
    assert context["metadata"]["policy_id"] == "claims_sop"
    assert context["metadata"]["identity_source"] == "filename"


def test_repeated_headings_are_line_disambiguated(tmp_path: Path) -> None:
    """Repeated headings stay distinct by line and are reported as a diagnostic."""

    policy = _write_policy(tmp_path, "src.md", "# T\n\n## Step 1\na\n\n## Step 1\nb\n")
    context = policy_graph.build_prepare_context(policy=str(policy), output_root=str(tmp_path / "out"), policy_id=None)
    step_lines = [entry["line"] for entry in context["outline"] if entry["title"] == "Step 1"]
    assert len(step_lines) == 2 and step_lines[0] != step_lines[1]
    assert context["diagnostics"]["repeated_headings"] == ["Step 1"]


def test_rejects_output_over_source(tmp_path: Path) -> None:
    """Preparation refuses to write outputs over the source policy."""

    package = tmp_path / "out" / "package"
    package.mkdir(parents=True)
    policy = _write_policy(package, "policy.md", "# T\n\nbody\n")
    with pytest.raises(policy_graph.PreparationError):
        policy_graph.build_prepare_context(policy=str(policy), output_root=str(tmp_path / "out"), policy_id=None)


def test_rejects_empty_policy(tmp_path: Path) -> None:
    """An empty policy file is rejected."""

    policy = _write_policy(tmp_path, "empty.md", "   \n")
    with pytest.raises(policy_graph.PreparationError):
        policy_graph.build_prepare_context(policy=str(policy), output_root=str(tmp_path / "out"), policy_id=None)


def test_command_prepare_writes_context(tmp_path: Path) -> None:
    """The prepare command writes prepare-context.json and returns 0."""

    policy = _write_policy(tmp_path, "src.md", "# Payroll Policy\n\n## Step 1\ndo work\n")
    args = argparse.Namespace(policy=str(policy), output_root=str(tmp_path / "out"), policy_id=None)
    assert policy_graph.command_prepare(args) == 0
    written = tmp_path / "out" / "artifacts" / "prepare-context.json"
    assert written.is_file()
    context: dict[str, Any] = json.loads(written.read_text(encoding="utf-8"))
    assert context["metadata"]["policy_id"] == "payroll_policy"
