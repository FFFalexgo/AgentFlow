"""Atomic file writes and shared hook identity naming (src/executor/utils.py)."""

from pathlib import Path

import pytest

from executor.utils import atomic_write_text, format_hook_id


def test_format_hook_id_includes_node_id_when_present() -> None:
    assert format_hook_id("pre_node", "check_a") == "pre_node.check_a"


def test_format_hook_id_omits_node_id_for_graph_hooks() -> None:
    assert format_hook_id("pre_run", None) == "pre_run"


def test_atomic_write_text_creates_and_overwrites_file(tmp_path: Path) -> None:
    path = tmp_path / "memory.md"
    atomic_write_text(path, "first\n")
    assert path.read_text(encoding="utf-8") == "first\n"

    atomic_write_text(path, "second\n")
    assert path.read_text(encoding="utf-8") == "second\n"


def test_atomic_write_text_leaves_no_temp_file_behind(tmp_path: Path) -> None:
    path = tmp_path / "memory.md"
    atomic_write_text(path, "content\n")
    assert [item.name for item in tmp_path.iterdir()] == ["memory.md"]


def test_atomic_write_text_does_not_partially_write_on_failure(
    tmp_path: Path,
) -> None:
    missing_directory = tmp_path / "missing" / "memory.md"
    with pytest.raises(OSError):
        atomic_write_text(missing_directory, "content\n")
    assert not missing_directory.exists()
    assert list(tmp_path.iterdir()) == []
