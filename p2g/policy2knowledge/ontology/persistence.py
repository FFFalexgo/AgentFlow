"""Loading extraction results as inputs, and writing and reading ontology artifacts with version guards.

Inputs go through the extractor's extraction-only loader: a neighboring `ontology.json` is never opened.
Outputs always go to a new directory; an existing one is never touched.
"""

import json
from pathlib import Path
import re
import warnings

from pydantic import BaseModel

from ..kg_extraction.graph_db import load_extraction
from ..kg_extraction.persistence import ARTIFACT_FILES, MANIFEST_FILE, OPTIONAL_ARTIFACT_FILES
from ..schemas.ontology.build import (
    BuildManifest, DraftAlignmentsFile, DraftManifest, DraftReviewFile, ProfilesFile, ValidationFile,
)
from ..schemas.ontology.ontology import OntologyDraft
from ..schemas.ontology.alignment import (
    AlignManifest, AlignmentFile, DecisionsFile, ReviewFile, SeedFile, VocabularyFile,
)
from ..schemas.ontology.common import PROFILES_FORMAT, SEED_FORMAT
from ..schemas.ontology.patterns import GeneralizeManifest, PatternsFile
from ..schemas.ontology.probes import GateReport, ProbesFile
from ..schemas.ontology.release import (
    Changeset, OntologyRelease, ReleaseManifest, ReleaseMappingsFile, ReleaseReviewFile, ReviewDecisionsFile, UpdateManifest,
)
from ..storage import write_json_atomic

from .induction.profiling import InsufficientInput, LoadedInput

ARTIFACT_MODELS: dict[str, type[BaseModel]] = {
    m.model_fields["format_version"].default: m
    for m in (
        ProfilesFile, BuildManifest, SeedFile, DecisionsFile, VocabularyFile, AlignmentFile, ReviewFile, AlignManifest, PatternsFile,
        GeneralizeManifest, OntologyDraft, DraftAlignmentsFile, DraftReviewFile, ValidationFile, DraftManifest,
        ReviewDecisionsFile, OntologyRelease, ReleaseMappingsFile, ReleaseReviewFile, Changeset, UpdateManifest, ReleaseManifest,
        ProbesFile, GateReport,
    )
}
PROFILES_FILE = "profiles.json"
BUILD_MANIFEST_FILE = "build-manifest.json"
INPUT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def split_input(spec: str) -> tuple[str | None, Path]:
    """`ID=DIRECTORY` names the input; a bare `DIRECTORY` takes the identity its manifest declares."""
    name, separator, path = spec.partition("=")
    if separator and INPUT_ID.fullmatch(name) and not Path(spec).exists():
        return name, Path(path)
    return None, Path(spec)


def derive_id(path: Path, source: object) -> str:
    """The input identity from source metadata; fail when the metadata cannot give a unique one."""
    declared = getattr(source, "declared_policy_id", None)
    if declared:
        version = getattr(source, "declared_version", None)
        return re.sub(r"[^A-Za-z0-9._-]+", "_", f"{declared}-v{version}" if version else declared)[:64].lstrip("._-") or "input"
    if source is not None:
        return f"sha-{source.sha256[:12]}"  # type: ignore[attr-defined]
    raise InsufficientInput(f"{path}: the manifest has no source metadata; name the input with --input ID={path}")


def load_input(spec: str) -> LoadedInput:
    name, path = split_input(spec)
    if name is not None and not INPUT_ID.fullmatch(name):
        raise InsufficientInput(f"invalid input identity {name!r}")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # the profiler reports unresolved claims as findings
        result, manifest = load_extraction(path)
    files = [*ARTIFACT_FILES.values(), *(n for n in OPTIONAL_ARTIFACT_FILES if (path / n).exists()), MANIFEST_FILE]
    return LoadedInput(
        input_id=name or derive_id(path, manifest.source), path=str(path), result=result, manifest=manifest,
        files_read=files,
    )


def write_json(path: Path, value: BaseModel) -> None:
    """Omitted optional fields stay omitted rather than written as null."""
    write_json_atomic(path, value.model_dump(mode="json", exclude_none=True))


def write_outputs(out: Path, profiles: ProfilesFile, manifest: BuildManifest) -> None:
    """Create OUT (which must not exist) and write the artifacts; a failed write removes what it created."""
    write_new_directory(out, {PROFILES_FILE: profiles, BUILD_MANIFEST_FILE: manifest})


def write_new_directory(out: Path, files: dict[str, BaseModel]) -> None:
    """Create OUT (which must not exist) with FILES; a failed write removes what it created."""
    out.mkdir(parents=True)
    try:
        for name, model in files.items():
            write_json(out / name, model)
    except BaseException:
        for child in out.iterdir():
            child.unlink()
        out.rmdir()
        raise


def read_profiles(path: Path) -> ProfilesFile:
    """Load a profiles artifact, refusing any other format, including the legacy ontology.json."""
    document = json.loads(path.read_text(encoding="utf-8"))
    version = document.get("format_version") if isinstance(document, dict) else None
    if version != PROFILES_FORMAT:
        raise ValueError(f"{path}: format_version is {version!r}, expected {PROFILES_FORMAT!r}")
    return ProfilesFile.model_validate(document)


def read_seed(path: Path) -> SeedFile:
    """Load an explicitly supplied seed vocabulary, refusing any other format, including the legacy ontology.json."""
    document = json.loads(path.read_text(encoding="utf-8"))
    version = document.get("format_version") if isinstance(document, dict) else None
    if version != SEED_FORMAT:
        raise ValueError(f"{path}: format_version is {version!r}, expected {SEED_FORMAT!r}")
    return SeedFile.model_validate(document)


def read_artifact(path: Path) -> BaseModel:
    """Load any ontology artifact by its format_version; unknown formats (including legacy ontology.json) are refused."""
    document = json.loads(path.read_text(encoding="utf-8"))
    version = document.get("format_version") if isinstance(document, dict) else None
    model = ARTIFACT_MODELS.get(version)
    if model is None:
        raise ValueError(f"{path}: format_version is {version!r}, expected one of {sorted(ARTIFACT_MODELS)}")
    return model.model_validate(document)
