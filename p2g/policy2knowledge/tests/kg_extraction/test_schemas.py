"""Schema layout tests: independent imports, generated JSON Schemas, artifact envelopes and compatibility."""

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

import jsonschema
import pytest

from p2g.policy2knowledge.kg_extraction import extract, models, protocol
from p2g.policy2knowledge.kg_extraction.extraction import pipeline
from p2g.policy2knowledge.kg_extraction.graph_db import load_result
from p2g.policy2knowledge import schema_export
from p2g.policy2knowledge.schemas.kg_extraction import protocol as protocol_schemas
from p2g.policy2knowledge.schemas.kg_extraction import result as result_schemas
from test_extraction import FIRST, NO_CHANGE, RELATED, execute
from test_graph_db import write_result as write_legacy


PACKAGE = Path(__file__).parents[2]
ROOT = PACKAGE.parents[1]
SCHEMA_DIR = PACKAGE / "schemas" / "kg_extraction"
GENERATED = PACKAGE / "schemas" / "generated" / "kg_extraction"
MODULES = sorted(
    f"{group}.{p.stem}" for group in ("common", "kg_extraction", "graph")
    for p in (PACKAGE / "schemas" / group).glob("*.py") if p.stem != "__init__"
)
# Everything a schema module must not pull in.
FORBIDDEN = ("boto3", "ladybug", *(
    f"p2g.policy2knowledge.kg_extraction.{name}"
    for name in ("extraction", "prompts", "validation", "persistence", "graph_db", "bedrock", "cli", "source")
), "p2g.policy2knowledge.ontology")
ARTIFACT_SCHEMAS = {
    "atomic-rules.json": "atomic-rules", "conditions.json": "conditions", "information.json": "information",
    "issues.json": "issues", "relations.json": "relations", "entities.json": "entities",
    "bundles.json": "bundles", "run-manifest.json": "run-manifest",
}


def schema(name: str) -> dict:
    return json.loads((GENERATED / f"{name}.schema.json").read_text(encoding="utf-8"))


def validate_directory(directory: Path) -> None:
    for path in directory.glob("*.json"):
        validator = jsonschema.Draft202012Validator(schema(ARTIFACT_SCHEMAS[path.name]))
        validator.validate(json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("module", MODULES)
def test_schema_module_imports_alone(module: str) -> None:
    code = (
        "import sys\n"
        f"import p2g.policy2knowledge.schemas.{module}\n"
        f"bad = [m for m in sys.modules if m.startswith({FORBIDDEN!r})]\n"
        "assert not bad, bad\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={"PYTHONPATH": str(ROOT)}, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_generated_schemas_match_the_models() -> None:
    assert schema_export.stale("kg_extraction") == []


def test_stale_generated_schema_is_detected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    copy = tmp_path / "generated"
    shutil.copytree(GENERATED.parent, copy)
    monkeypatch.setattr(schema_export, "GENERATED", copy)
    assert schema_export.stale("kg_extraction") == []
    (copy / "kg_extraction" / "issues.schema.json").write_text("{}\n", encoding="utf-8")
    (copy / "kg_extraction" / "extra.schema.json").write_text("{}\n", encoding="utf-8")
    problems = schema_export.stale("kg_extraction")
    assert sorted(problems) == [
        f"stale: {copy / 'kg_extraction' / 'issues.schema.json'}",
        f"unexpected: {copy / 'kg_extraction' / 'extra.schema.json'}",
    ]


def test_scripted_run_files_validate_against_the_generated_schemas(tmp_path: Path) -> None:
    result, _, output = execute(tmp_path, [FIRST, RELATED, NO_CHANGE])
    assert not isinstance(result, Exception), result
    validate_directory(output)
    # Aliases are the serialized names.
    relations = json.loads((output / "relations.json").read_text())["relations"]
    assert all("from" in r or r["type"] == "parallel" for r in relations)
    assert result_schemas.RelationsFile.model_validate_json((output / "relations.json").read_text())
    # Round trip keeps the semantic content.
    loaded, _, _ = load_result(output)
    assert loaded == result
    assert type(loaded).model_validate_json(loaded.model_dump_json(by_alias=True)) == loaded


@pytest.mark.parametrize("version", ["2.3", "2.4"])
def test_legacy_files_validate_against_the_generated_schemas(tmp_path: Path, version: str) -> None:
    validate_directory(write_legacy(tmp_path / "legacy", ontology=False, version=version))


@pytest.mark.parametrize("version", ["2.2", "3.0"])
def test_unknown_schema_version_is_rejected(version: str) -> None:
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(schema("issues")).validate({"schema_version": version, "issues": []})


def rules_file(condition: object) -> dict:
    rule = {"rule_id": "R_L0002_01", "original_line": {"2": "x"}, "condition": condition,
            "action": {"actor": "agent", "modality": "must", "do": "act"}}
    return {"schema_version": "2.5", "rules": [rule]}


def test_condition_trees_are_recursive_in_the_schema_and_the_model() -> None:
    validator = jsonschema.Draft202012Validator(schema("atomic-rules"))
    nested = {"all": ["C_0002_01", {"any": ["C_0002_02", {"not": "C_0002_03"}]}]}
    validator.validate(rules_file(nested))
    result_schemas.RulesFile.model_validate(rules_file(nested))
    for bad in ({"all": ["C_0002_01"]}, {"not": ["C_0002_01"]}, {"all": ["C_0002_01", "C_0002_02"], "any": []}, "X"):
        with pytest.raises(jsonschema.ValidationError):
            validator.validate(rules_file(bad))
        with pytest.raises(ValueError):
            result_schemas.RulesFile.model_validate(rules_file(bad))


def test_request_response_schema_is_the_exported_protocol_schema(tmp_path: Path) -> None:
    _, requests, _ = execute(tmp_path, [FIRST, RELATED, NO_CHANGE])
    expected = {phase: schema(f"protocol/{name}") for phase, name in (("extract", "batch"), ("reconcile", "patch"))}
    for request in requests:
        assert {k: v for k, v in expected[request.phase].items() if k != "$schema"} == request.response_schema


def test_code_version_covers_nested_packages_and_ignores_caches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "kg_extraction" / "schemas").mkdir(parents=True)
    (tmp_path / "kg_extraction" / "__pycache__").mkdir()
    (tmp_path / "kg_extraction" / "schemas" / "rule.py").write_text("A = 1\n")
    monkeypatch.setattr(pipeline, "PACKAGE", tmp_path)
    monkeypatch.setattr(pipeline, "IMPLEMENTATION", [tmp_path / "kg_extraction"])
    before = pipeline.code_version()
    (tmp_path / "kg_extraction" / "__pycache__" / "junk.py").write_text("ignored\n")
    assert pipeline.code_version() == before
    (tmp_path / "kg_extraction" / "schemas" / "rule.py").write_text("A = 2\n")
    assert pipeline.code_version() != before


def test_old_import_paths_are_re_exports() -> None:
    assert models.Result is result_schemas.Result
    assert protocol.Request is protocol_schemas.Request
    assert extract.run is pipeline.run
