"""Shared executor utility functions."""

import os
import tempfile
from pathlib import Path


def format_hook_id(phase: str, node_id: str | None) -> str:
    """Return the execution-unique identity of one hook slot."""

    return phase if node_id is None else f"{phase}.{node_id}"


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically replace one file's content with fsynced temp-file swap."""

    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_path, path)
    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise
