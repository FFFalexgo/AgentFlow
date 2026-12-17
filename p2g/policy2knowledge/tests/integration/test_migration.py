"""Package-migration checks: legacy imports and commands, CLI help, schema drift, 2.5 loading and end-to-end profiling.

`golden/dev-policies.profiles.json` was produced by the pre-migration `python -m p2g.ontology profile` on the
development fixtures; only run metadata (build-manifest.json) may differ.
"""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

TESTS = Path(__file__).parents[1]
PACKAGE = TESTS.parent
ROOT = PACKAGE.parents[1]
FIXTURES = TESTS / "ontology" / "fixtures"
GOLDEN = Path(__file__).parent / "golden" / "dev-policies.profiles.json"
INPUTS = [str(FIXTURES / "dev-policy-a"), str(FIXTURES / "dev-policy-b")]


def module(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), os.environ.get("PYTHONPATH", "")])}
    return subprocess.run([sys.executable, "-m", *args], cwd=cwd, env=env, capture_output=True, text=True)


def test_legacy_imports_resolve_to_the_same_objects() -> None:
    from p2g.ontology.cli import main as old_ontology_main
    from p2g.ontology.schemas.build import ProfilesFile as old_profiles
    from p2g.policy2knowledge.ontology.cli import main as ontology_main
    from p2g.policy2knowledge.schemas.common.base import SCHEMA_VERSION
    from p2g.policy2knowledge.schemas.kg_extraction.result import Result
    from p2g.policy2knowledge.schemas.ontology.build import ProfilesFile
    from p2g.rule_extraction.src.extract import run
    from p2g.rule_extraction.src.graph_db import load_extraction
    from p2g.rule_extraction.src.models import Result as old_result
    from p2g.rule_extraction.src.schemas.base import SCHEMA_VERSION as old_version
    from p2g.rule_extraction.src.schemas.result import Result as old_schema_result
    from p2g.rule_extraction.src.validation.semantic import check
    from p2g.policy2knowledge.kg_extraction.extract import run as new_run
    from p2g.policy2knowledge.kg_extraction.graph_db import load_extraction as new_load
    from p2g.policy2knowledge.kg_extraction.validation.semantic import check as new_check

    assert old_ontology_main is ontology_main and old_profiles is ProfilesFile
    assert old_result is old_schema_result is Result and old_version == SCHEMA_VERSION
    assert run is new_run and load_extraction is new_load and check is new_check


@pytest.mark.parametrize("args", [
    ["p2g.policy2knowledge", "--help"],
    ["p2g.policy2knowledge", "extract", "--help"],
    ["p2g.policy2knowledge", "build-db", "--help"],
    ["p2g.policy2knowledge", "profile", "--help"],
    ["p2g.policy2knowledge", "export-schemas", "--help"],
    ["p2g.policy2knowledge.kg_extraction", "extract", "--help"],
    ["p2g.rule_extraction", "run", "--help"],
    ["p2g.ontology", "profile", "--help"],
])
def test_cli_help(args: list[str]) -> None:
    done = module(*args)
    assert done.returncode == 0, done.stderr
    assert "usage:" in done.stdout


def test_dispatcher_lists_every_command() -> None:
    done = module("p2g.policy2knowledge", "--help")
    for command in ("extract", "build-db", "profile", "validate", "export-schemas"):
        assert command in done.stdout
    assert module("p2g.policy2knowledge", "nope").returncode == 2


def test_generated_schemas_have_no_drift() -> None:
    done = module("p2g.policy2knowledge", "export-schemas", "--check")
    assert done.returncode == 0, done.stderr


def test_schema_2_5_fixture_loads_and_older_versions_stay_readable() -> None:
    from p2g.policy2knowledge.kg_extraction.graph_db import load_extraction
    from p2g.policy2knowledge.schemas.common.base import READABLE_SCHEMA_VERSIONS

    result, manifest = load_extraction(FIXTURES / "dev-policy-a")
    assert manifest.schema_version == "2.5" and result.entities and result.rules
    assert READABLE_SCHEMA_VERSIONS == ("2.3", "2.4", "2.5")


def test_end_to_end_profiling_matches_the_pre_migration_output(tmp_path: Path) -> None:
    out = tmp_path / "out"
    done = module("p2g.policy2knowledge", "profile", *[a for path in INPUTS for a in ("--input", path)], "--out", str(out))
    assert done.returncode == 0, done.stderr
    assert json.loads((out / "profiles.json").read_text()) == json.loads(GOLDEN.read_text())
    assert module("p2g.policy2knowledge", "validate", str(out / "profiles.json")).returncode == 0


def test_a_neighboring_ontology_json_is_never_a_profiling_seed(tmp_path: Path) -> None:
    import shutil

    copy = tmp_path / "run"
    shutil.copytree(FIXTURES / "dev-policy-a", copy)
    (copy / "ontology.json").write_text("{not json")
    out = tmp_path / "out"
    done = module("p2g.policy2knowledge", "profile", "--input", str(copy), "--out", str(out))
    assert done.returncode == 0, done.stderr
