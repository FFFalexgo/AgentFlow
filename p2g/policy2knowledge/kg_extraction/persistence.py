"""Reading and writing extraction artifacts: filenames, envelopes, atomic writes and backward-compatible loading."""

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, JsonValue, ValidationError

from ..schemas.common.base import READABLE_SCHEMA_VERSIONS, SCHEMA_VERSION
from ..storage import write_json_atomic
from ..schemas.kg_extraction.manifest import RunManifest
from ..schemas.kg_extraction.result import Result


MANIFEST_FILE = "run-manifest.json"
ONTOLOGY_FILE = "ontology.json"
# Result field -> file; every run writes these.
ARTIFACT_FILES = {
    "rules": "atomic-rules.json", "conditions": "conditions.json", "information": "information.json",
    "issues": "issues.json", "relations": "relations.json",
}
# Written from schema 2.5 on; older results have neither file and load without semantic records.
OPTIONAL_ARTIFACT_FILES = {"entities.json": ("entities",), "bundles.json": ("scopes", "bundles")}
# Optional output fields are left out of a file when absent, so 2.3/2.4-shaped records stay unchanged.
OPTIONAL_FIELDS = {
    "rules": ("branch", "event", "scope_id"),
    "conditions": ("subject_ref", "typed_value", "value_ref", "quantifier", "period", "scope_ids", "evidence"),
    "information": ("claims", "calculations"),
}


class InvalidResult(ValueError):
    """The result directory breaks the 2.3/2.4/2.5 contract; `errors` lists every problem found."""

    def __init__(self, errors: list[str]):
        super().__init__(f"{len(errors)} validation error(s):\n" + "\n".join(errors))
        self.errors = errors


def dump(item: BaseModel) -> JsonValue:
    return item.model_dump(mode="json", by_alias=True)


def write_json(path: Path, value: object) -> None:
    """Write JSON through a same-directory atomic replacement."""
    payload = value.model_dump(mode="json", by_alias=True) if isinstance(value, BaseModel) else value
    write_json_atomic(path, payload)


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def dump_record(item: BaseModel, field: str) -> JsonValue:
    """A record as written to file: optional fields that are absent are omitted rather than written as null."""
    data = dump(item)
    for name in OPTIONAL_FIELDS.get(field, ()):
        if data.get(name) in (None, []):
            del data[name]
    return data


def write_result(output: Path, result: Result) -> None:
    for name, field in (
        ("atomic-rules", "rules"), ("conditions", "conditions"),
        ("information", "information"), ("issues", "issues"), ("entities", "entities"),
    ):
        write_json(output / f"{name}.json", {
            "schema_version": SCHEMA_VERSION,
            field: [dump_record(item, field) for item in getattr(result, field)],
        })
    write_json(output / "bundles.json", {
        "schema_version": SCHEMA_VERSION, "scopes": [dump(s) for s in result.scopes],
        "bundles": [dump(b) for b in result.bundles],
    })
    # Omit an absent via_condition rather than writing null.
    write_json(output / "relations.json", {
        "schema_version": SCHEMA_VERSION,
        "relations": [r.model_dump(mode="json", by_alias=True, exclude_none=True) for r in result.relations],
    })


def write_manifest(output: Path, manifest: RunManifest) -> None:
    write_json(output / MANIFEST_FILE, manifest)


def read_result(result_dir: Path) -> tuple[Result, RunManifest, list[str]]:
    """Read every artifact file of a result directory.

    Raises InvalidResult when a file is missing or does not parse; the returned list holds the
    file-level problems (versions, status) that do not stop the result from being read.
    """
    errors: list[str] = []
    data: dict[str, list] = {}
    versions: set[str] = set()
    for field, name in ARTIFACT_FILES.items():
        path = result_dir / name
        if not path.exists():
            errors.append(f"{name}: missing")
            continue
        content = read_json(path)
        version = content.get("schema_version")
        if version not in READABLE_SCHEMA_VERSIONS:
            errors.append(f"{name}: schema_version is {version!r}, expected one of {list(READABLE_SCHEMA_VERSIONS)}")
        versions.add(version)
        data[field] = content.get(field, [])
    absent: list[str] = []
    for name, fields in OPTIONAL_ARTIFACT_FILES.items():
        path = result_dir / name
        if not path.exists():
            absent.append(name)
            continue
        content = read_json(path)
        version = content.get("schema_version")
        if version not in READABLE_SCHEMA_VERSIONS:
            errors.append(f"{name}: schema_version is {version!r}, expected one of {list(READABLE_SCHEMA_VERSIONS)}")
        versions.add(version)
        data.update({field: content.get(field, []) for field in fields})
    manifest_path = result_dir / MANIFEST_FILE
    if not manifest_path.exists():
        errors.append(f"{MANIFEST_FILE}: missing")
    if errors:
        raise InvalidResult(errors)
    try:
        result = Result.model_validate(data)
        manifest = RunManifest.model_validate(read_json(manifest_path))
    except ValidationError as error:
        raise InvalidResult([str(error)]) from error
    if versions != {manifest.schema_version}:
        errors.append(f"{MANIFEST_FILE}: schema_version is {manifest.schema_version!r}, result files are {sorted(map(str, versions))}")
    if manifest.schema_version == "2.5":
        errors += [f"{name}: missing" for name in absent]
    if manifest.status != "completed":
        errors.append(f"{MANIFEST_FILE}: status is {manifest.status!r}, expected 'completed'")
    return result, manifest, errors
