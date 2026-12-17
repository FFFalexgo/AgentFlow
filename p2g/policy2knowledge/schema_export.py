"""Export the JSON Schema of every persisted artifact and model-facing response from the Pydantic contracts.

    python -m p2g.policy2knowledge export-schemas          # rewrite schemas/generated/
    python -m p2g.policy2knowledge export-schemas --check  # exit 1 when a generated file is stale, missing or broken

Never run as part of an extraction or a build. Generated files are not edited by hand.
"""

import argparse
import json
from pathlib import Path
import sys

from pydantic import BaseModel

from .schemas.kg_extraction.manifest import RunManifest
from .schemas.kg_extraction.protocol import Batch, Patch, Repair
from .schemas.kg_extraction.result import (
    BundlesFile, ConditionsFile, EntitiesFile, InformationFile, IssuesFile, RelationsFile, Result, RulesFile,
)
from .schemas.ontology.alignment import (
    AlignManifest, AlignmentFile, DecisionsFile, ReviewFile, SeedFile, VocabularyFile,
)
from .schemas.ontology.build import (
    BuildManifest, DraftAlignmentsFile, DraftManifest, DraftReviewFile, ProfilesFile, ValidationFile,
)
from .schemas.ontology.ontology import OntologyDraft
from .schemas.ontology.patterns import GeneralizeManifest, PatternsFile
from .schemas.ontology.probes import GateReport, ProbesFile
from .schemas.ontology.protocol import AdjudicationRequest, AdjudicationResponse
from .schemas.ontology.release import (
    Changeset, OntologyRelease, ReleaseManifest, ReleaseMappingsFile, ReleaseReviewFile, ReviewDecisionsFile, UpdateManifest,
)

PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parents[1]
GENERATED = PACKAGE / "schemas" / "generated"
DIALECT = "https://json-schema.org/draft/2020-12/schema"
# Persisted artifact files, one schema per file a run writes (plus the in-memory aggregate).
KG_EXTRACTION_ARTIFACTS: dict[str, type[BaseModel]] = {
    "atomic-rules": RulesFile, "conditions": ConditionsFile, "information": InformationFile,
    "issues": IssuesFile, "relations": RelationsFile, "entities": EntitiesFile, "bundles": BundlesFile,
    "run-manifest": RunManifest, "extraction-result": Result,
}
# What the model returns for each phase.
KG_EXTRACTION_PROTOCOL: dict[str, type[BaseModel]] = {"batch": Batch, "repair": Repair, "patch": Patch}
ONTOLOGY_ARTIFACTS: dict[str, type[BaseModel]] = {
    "profiles": ProfilesFile, "build-manifest": BuildManifest, "seed": SeedFile, "candidate-decisions": DecisionsFile,
    "vocabulary": VocabularyFile, "alignment": AlignmentFile, "review": ReviewFile, "align-manifest": AlignManifest,
    "patterns": PatternsFile, "generalize-manifest": GeneralizeManifest, "ontology-draft": OntologyDraft,
    "draft-alignments": DraftAlignmentsFile, "draft-review": DraftReviewFile, "validation": ValidationFile,
    "draft-manifest": DraftManifest, "review-decisions": ReviewDecisionsFile, "release": OntologyRelease,
    "release-mappings": ReleaseMappingsFile, "release-review": ReleaseReviewFile, "changeset": Changeset,
    "update-manifest": UpdateManifest, "release-manifest": ReleaseManifest, "probes": ProbesFile, "release-validation": GateReport,
}
ONTOLOGY_PROTOCOL: dict[str, type[BaseModel]] = {"adjudication-request": AdjudicationRequest, "adjudication-response": AdjudicationResponse}
# Output directory -> (artifact schemas, protocol schemas written under protocol/).
GROUPS: dict[str, tuple[dict[str, type[BaseModel]], dict[str, type[BaseModel]]]] = {
    "kg_extraction": (KG_EXTRACTION_ARTIFACTS, KG_EXTRACTION_PROTOCOL),
    "ontology": (ONTOLOGY_ARTIFACTS, ONTOLOGY_PROTOCOL),
}


def render(model: type[BaseModel]) -> str:
    schema = {"$schema": DIALECT, **model.model_json_schema()}
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def expected(group: str) -> dict[Path, str]:
    artifacts, protocol = GROUPS[group]
    output = GENERATED / group
    return {
        **{output / f"{name}.schema.json": render(model) for name, model in artifacts.items()},
        **{output / "protocol" / f"{name}.schema.json": render(model) for name, model in protocol.items()},
    }


def references(node: object) -> list[str]:
    if isinstance(node, dict):
        return [v for k, v in node.items() if k == "$ref" and isinstance(v, str)] + [r for v in node.values() for r in references(v)]
    if isinstance(node, list):
        return [r for v in node for r in references(v)]
    return []


def broken(path: Path) -> list[str]:
    """Local $refs that do not resolve inside the schema document."""
    schema = json.loads(path.read_text(encoding="utf-8"))
    missing = []
    for ref in set(references(schema)):
        target: object = schema
        for part in ref.removeprefix("#/").split("/"):
            target = target.get(part) if isinstance(target, dict) else None
        if not ref.startswith("#/") or target is None:
            missing.append(ref)
    return sorted(missing)


def stale(group: str) -> list[str]:
    """Generated files of GROUP that are missing, differ from the contracts, no longer belong, or have broken references."""
    wanted = expected(group)
    problems = [
        f"stale: {path}" for path, text in wanted.items() if not path.exists() or path.read_text(encoding="utf-8") != text
    ]
    problems += [f"unexpected: {path}" for path in sorted(set((GENERATED / group).rglob("*.schema.json")) - set(wanted))]
    problems += [f"broken reference in {path}: {ref}" for path in wanted if path.exists() for ref in broken(path)]
    return problems


def write(group: str) -> int:
    wanted = expected(group)
    for path in set((GENERATED / group).rglob("*.schema.json")) - set(wanted):
        path.unlink()
    for path, text in wanted.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    print(f"wrote {len(wanted)} schemas to {(GENERATED / group).relative_to(ROOT)}")
    return len(wanted)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="export-schemas", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="Report stale files instead of writing")
    parser.add_argument("--only", choices=sorted(GROUPS), action="append", help="Limit to one schema group (repeatable)")
    arguments = parser.parse_args(argv)
    groups = arguments.only or sorted(GROUPS)
    if arguments.check:
        problems = [problem for group in groups for problem in stale(group)]
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1 if problems else 0
    for group in groups:
        write(group)
    return 0
