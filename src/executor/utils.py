"""Shared atomic file-writing utilities."""

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def atomic_write_json(path: Path, document: dict[str, Any]) -> None:
    """Atomically replace a JSON document."""

    content = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    _atomic_write_text(path, content)


def atomic_append_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    """Atomically append records to a JSON Lines file."""

    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    appended = "".join(
        json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        for record in records
    )
    _atomic_write_text(path, existing + appended)


def _atomic_write_text(path: Path, content: str) -> None:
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
