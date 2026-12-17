"""Storage primitives shared by knowledge-graph extraction and ontology induction."""

import json
from pathlib import Path

from pydantic import JsonValue


def write_json_atomic(path: Path, payload: JsonValue) -> None:
    """Write JSON through a same-directory atomic replacement."""
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)
