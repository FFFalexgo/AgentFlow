"""Write the result files (unit_graph.json, node.json, params.json) into a ruleset folder under one root directory."""

from __future__ import annotations

from http import HTTPStatus
from pathlib import Path
from typing import Any

from construction.nodes import node_json
from construction.run import ParamsError, clean_params
from construction.unit_graph_file import build_document
from ruleset.folder import RULES_FILE, StorageError, params_document, read_folder, ruleset_dir, write_json
from ruleset.resume import prepare
from ruleset.validate import ValidationFailed


def _rule_ids(rules_document: Any) -> set[str]:
    try:
        return {rule["rule_id"] for rule in rules_document["rules"]}
    except (KeyError, TypeError) as error:
        raise StorageError(f"{RULES_FILE} cannot be read.", HTTPStatus.CONFLICT) from error


def _disk_dataset(target: Path, sent_ids: Any) -> dict[str, Any]:
    """The folder as it is on disk, after checking that it is the ruleset the page loaded."""

    if not isinstance(sent_ids, list) or not all(isinstance(i, str) for i in sent_ids):
        raise StorageError("rule_ids must be a list of strings.", HTTPStatus.BAD_REQUEST)
    try:
        dataset = read_folder(target)
    except (OSError, ValueError) as error:
        raise StorageError("The ruleset files on disk cannot be read.", HTTPStatus.CONFLICT) from error
    if set(sent_ids) != _rule_ids(dataset.get("rules")):
        raise StorageError("The folder on disk does not match the loaded ruleset; reload it before saving.", HTTPStatus.CONFLICT)
    return dataset


def save_unit_graph(root: Path, folder: str, rule_ids: list[str], document: dict[str, Any]) -> list[str]:
    """Writes the unit_graph.json of a finished extraction (the previous file is kept as .bak); returns the written file names."""

    target = ruleset_dir(root, folder)
    _disk_dataset(target, rule_ids)
    return [write_json(target, "unit_graph.json", document)[0]]


def save_result(root: Path, folder: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Recompute from the files on disk plus the page's parameters / edits, then replace the three result files (old ones kept as .bak).

    The page's numbers are not trusted: the backend recomputes, so the files always agree with each other.
    """

    target = ruleset_dir(root, folder)
    dataset = _disk_dataset(target, payload.get("rule_ids"))
    edits = payload.get("edits")
    if edits is None:
        edits = {}
    if not isinstance(edits, dict):
        raise StorageError("edits must be an object.", HTTPStatus.BAD_REQUEST)
    try:
        use = clean_params(payload.get("params"))
        _, _, done = prepare(dataset, use, edits, use_saved_partition=bool(payload.get("use_saved_partition")))
    except ParamsError as error:
        raise StorageError(str(error), HTTPStatus.BAD_REQUEST) from error
    except ValidationFailed as error:
        raise StorageError("The ruleset on disk has validation errors.", HTTPStatus.CONFLICT) from error
    if done is None:
        raise StorageError("unit_graph.json is missing or does not match the ruleset; run the extraction first.", HTTPStatus.CONFLICT)
    if done.valid:
        raise StorageError("The node partition is invalid: " + "; ".join(done.valid[:2]), HTTPStatus.CONFLICT)

    documents = {
        "unit_graph.json": build_document(done.graph, done.fields, done.scorer.features, dataset["unit_graph"].get("generator")),
        "node.json": node_json(done.nodes),
        "params.json": params_document(done.params),
    }
    saved: list[str] = []
    backed_up: list[str] = []
    for name, document in documents.items():
        _, had_backup = write_json(target, name, document)
        saved.append(name)
        if had_backup:
            backed_up.append(f"{name}.bak")
    # the page adopts the written documents as its new baseline
    return {"saved": saved, "backed_up": backed_up, "unit_graph": documents["unit_graph.json"], "node_json": documents["node.json"], "params": documents["params.json"]}
