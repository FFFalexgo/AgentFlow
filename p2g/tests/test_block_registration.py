"""Tests for standalone policy block registration."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

_MODULE_PATH = (
    Path(__file__).resolve().parent.parent
    / "policy2graph_enhanced"
    / "scripts"
    / "register_blocks.py"
)
_spec = importlib.util.spec_from_file_location("register_blocks", _MODULE_PATH)
assert _spec and _spec.loader
register_blocks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(register_blocks)


def _write_plan(path: Path, blocks: list[dict[str, object]]) -> Path:
    plan = {
        "policy_id": "TEST-1",
        "version": "1.0",
        "source_uri": "policy/test.md",
        "status": "ready",
        "review_reasons": [],
        "blocks": blocks,
    }
    path.write_text(json.dumps(plan), encoding="utf-8")
    return path


def test_register_preserves_policy_and_builds_exact_blocks(tmp_path: Path) -> None:
    source_bytes = b"# Test\r\n\r\n## Task\r\nDo the work.\r\n"
    policy = tmp_path / "source.md"
    policy.write_bytes(source_bytes)
    plan = _write_plan(
        tmp_path / "plan.json",
        [
            {
                "heading": "Test",
                "section_path": ["Test"],
                "start_line": 1,
                "end_line": 2,
                "classification": "info",
            },
            {
                "heading": "Task",
                "section_path": ["Test", "Task"],
                "start_line": 3,
                "end_line": 4,
            },
        ],
    )

    output_root = tmp_path / "output"
    registry = register_blocks.register(policy, plan, output_root)

    assert (output_root / "policy.md").read_bytes() == source_bytes
    assert registry["policy"]["content_hash"] == (
        "sha256:" + hashlib.sha256(source_bytes).hexdigest()
    )
    assert registry["blocks"][0]["classification"] == "info"
    assert "classification" not in registry["blocks"][1]
    assert registry["blocks"][1]["text"] == "## Task\r\nDo the work.\r\n"
    assert registry["coverage"]["complete"] is True
    assert (output_root / "registration-report.md").is_file()


@pytest.mark.parametrize(
    "blocks, message",
    [
        (
            [
                {
                    "heading": "First",
                    "section_path": ["First"],
                    "start_line": 1,
                    "end_line": 1,
                },
                {
                    "heading": "Second",
                    "section_path": ["Second"],
                    "start_line": 3,
                    "end_line": 3,
                },
            ],
            "expected line 2",
        ),
        (
            [
                {
                    "heading": "First",
                    "section_path": ["First"],
                    "start_line": 1,
                    "end_line": 2,
                },
                {
                    "heading": "Second",
                    "section_path": ["Second"],
                    "start_line": 2,
                    "end_line": 3,
                },
            ],
            "expected line 3",
        ),
    ],
)
def test_register_rejects_gaps_and_overlaps(
    tmp_path: Path, blocks: list[dict[str, object]], message: str
) -> None:
    policy = tmp_path / "source.md"
    policy.write_text("one\ntwo\nthree\n", encoding="utf-8")
    plan = _write_plan(tmp_path / "plan.json", blocks)

    with pytest.raises(register_blocks.RegistrationError, match=message):
        register_blocks.register(policy, plan, tmp_path / "output")


def test_needs_review_requires_a_reason(tmp_path: Path) -> None:
    policy = tmp_path / "source.md"
    policy.write_text("content\n", encoding="utf-8")
    plan_path = _write_plan(
        tmp_path / "plan.json",
        [
            {
                "heading": "Content",
                "section_path": ["Content"],
                "start_line": 1,
                "end_line": 1,
                "classification": "info",
            }
        ],
    )
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["status"] = "needs_review"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    with pytest.raises(register_blocks.RegistrationError, match="requires at least one"):
        register_blocks.register(policy, plan_path, tmp_path / "output")