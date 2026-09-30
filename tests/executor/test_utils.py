"""Atomic file writes (src/executor/utils.py)."""

from pathlib import Path

import pytest

from executor.utils import atomic_write_text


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
