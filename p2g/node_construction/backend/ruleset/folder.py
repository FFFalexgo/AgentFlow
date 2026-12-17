"""File-level IO for one ruleset folder: file names, reading/writing JSON documents, and locating folders under the rulesets root."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from http import HTTPStatus
from pathlib import Path
from typing import Any

RULESET_FILES = {"rules": "atomic-rules", "conditions": "conditions", "information": "information", "relations": "relations", "issues": "issues", "ontology": "ontology"}
RESULT_FILES = {"unit_graph": "unit_graph.json", "node_json": "node.json", "params": "params.json"}
RULES_FILE = "atomic-rules.json"
FOLDER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class StorageError(ValueError):
    def __init__(self, message: str, status: HTTPStatus) -> None:
        super().__init__(message)
        self.status = status


def params_document(params: dict[str, float]) -> dict[str, Any]:
    """params.json: the slider values; the key names shared with the spec's params.json follow it."""

    return {
        "schema_version": "1.0",
        "source": "rule2node UI",
        "a_M": params["aM"],
        "difficulty_scale": params["c"],
        "load_degradation": {"type": "linear", "k": params["k"]},
        "tau": params["tau"],
        "lambda": params["lam"],
        "mu": params["mu"],
    }


def write_json(target: Path, name: str, document: Any) -> tuple[str, bool]:
    """Atomic write; the previous file is kept as <name>.bak. Returns (name, had_backup)."""

    handle, temp_name = tempfile.mkstemp(dir=target, prefix=f".{name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        destination = target / name
        backed_up = destination.exists()
        if backed_up:
            shutil.copy2(destination, target / f"{name}.bak")
        os.replace(temp_name, destination)
    finally:
        Path(temp_name).unlink(missing_ok=True)
    return name, backed_up


def read_folder(target: Path) -> dict[str, Any]:
    """The dataset of a ruleset folder on disk (ruleset files plus the optional result files). Unreadable optional files are left out."""

    dataset: dict[str, Any] = {}
    for key, name in RULESET_FILES.items():
        path = target / f"{name}.json"
        if path.is_file():
            dataset[key] = json.loads(path.read_text(encoding="utf-8"))
    for key, name in RESULT_FILES.items():
        path = target / name
        if path.is_file():
            try:
                dataset[key] = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                dataset[key] = None
    return dataset


def list_rulesets(root: Path) -> list[str]:
    if not root.is_dir():
        return []
    return sorted(child.name for child in root.iterdir() if child.is_dir() and (child / RULES_FILE).is_file())


def ruleset_dir(root: Path, folder: str) -> Path:
    if not FOLDER_NAME.match(folder):
        raise StorageError("Ruleset folder name is invalid.", HTTPStatus.BAD_REQUEST)
    target = (root / folder).resolve()
    if target.parent != root.resolve() or not (target / RULES_FILE).is_file():
        raise StorageError(f"Ruleset folder '{folder}' was not found under the rulesets root.", HTTPStatus.NOT_FOUND)
    return target
