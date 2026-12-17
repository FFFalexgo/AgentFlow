"""Stage 3: Stage 2 output + the extraction results it was built from -> typed structural patterns."""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..schemas.ontology.alignment import AlignmentFile, VocabularyFile
from ..schemas.ontology.patterns import GeneralizeManifest, PatternsFile
from .induction.antiunify import generalize
from .induction.profiling import InsufficientInput, require_enriched
from .induction.structures import Structure, StructureBuilder, build_lookup
from .align import ALIGNMENT_FILE, VOCABULARY_FILE
from .validation import check_patterns
from .persistence import load_input, read_artifact, read_profiles, write_new_directory

PATTERNS_FILE = "patterns.json"
GENERALIZE_MANIFEST_FILE = "generalize-manifest.json"


@dataclass
class GeneralizeResult:
    patterns: PatternsFile
    manifest: GeneralizeManifest


def _read(path: Path, model: type) -> object:
    artifact = read_artifact(path)
    if not isinstance(artifact, model):
        raise ValueError(f"{path}: expected {model.__name__}, found {type(artifact).__name__}")
    return artifact


def run_generalize(
    inputs: list[str], profiles: Path, align_dir: Path, out: Path, command: list[str], *, enabled: bool = True, workers: int = 1,
) -> GeneralizeResult:
    """Generalize the structures of INPUTS into a new directory OUT. One frozen snapshot: nothing is re-read mid-run.

    The inputs must be the extraction runs PROFILES was built from, under the same identities. Only extraction data and
    the Stage 2 output are read; a neighboring legacy ontology.json never is.
    """
    if out.exists():
        raise FileExistsError(f"{out} already exists; choose a new output directory")
    if workers < 1:
        raise ValueError("--workers must be at least 1")
    loaded = sorted((load_input(spec) for spec in inputs), key=lambda i: i.input_id)
    if duplicated := sorted(n for n, c in Counter(i.input_id for i in loaded).items() if c > 1):
        raise InsufficientInput(f"input identities are not unique: {duplicated}")
    profile = read_profiles(profiles)
    expected = {i.input_id: i for i in profile.inputs}
    if set(expected) != {i.input_id for i in loaded}:
        raise ValueError(f"inputs {sorted(i.input_id for i in loaded)} are not the inputs of {profiles}: {sorted(expected)}")
    for item in loaded:
        source = expected[item.input_id].source
        if source and item.manifest.source and source.sha256 != item.manifest.source.sha256:
            raise ValueError(f"{item.input_id}: the policy source changed since {profiles} was built")
        require_enriched(item)
    alignment = _read(align_dir / ALIGNMENT_FILE, AlignmentFile)
    vocabulary = _read(align_dir / VOCABULARY_FILE, VocabularyFile)
    lookup = build_lookup(alignment, vocabulary)  # type: ignore[arg-type]

    structures: list[Structure] = []
    abstentions = []
    for item in loaded:
        found, skipped = StructureBuilder(item, lookup).build()
        structures += found
        abstentions += skipped
    fresh = {(s.at.input_id, s.at.record_id): s for item in loaded for s in StructureBuilder(item, lookup).build()[0]}
    patterns, split = generalize(structures, lookup, fresh, enabled=enabled, workers=workers)
    abstentions = sorted([*abstentions, *split], key=lambda a: a.abstention_id)

    artifact = PatternsFile(
        mode="anti_unification" if enabled else "none", vocabulary_version=lookup.vocabulary_version,
        inputs=[i.input_id for i in loaded], patterns=patterns, abstentions=abstentions,
    )
    if problems := check_patterns(artifact):
        raise ValueError("generalization produced an inconsistent artifact: " + "; ".join(problems[:5]))
    counts: Counter[str] = Counter()
    counts["structures"] = len(structures)
    counts["patterns"] = len(patterns)
    counts["generalized_patterns"] = sum(p.generalized for p in patterns)
    counts["occurrences_in_generalized_patterns"] = sum(len(p.occurrences) for p in patterns if p.generalized)
    counts["variables"] = sum(len(p.variables) for p in patterns)
    counts["patterns_needing_review"] = sum(p.review == "needs_review" for p in patterns)
    counts["abstentions"] = len(abstentions)
    for a in abstentions:
        counts[f"abstentions:{a.code}"] += 1
    manifest = GeneralizeManifest(
        created_at=datetime.now(UTC).isoformat(timespec="seconds"), command=command, profiles=str(profiles), alignment=str(align_dir),
        mode=artifact.mode, inputs=artifact.inputs, outputs=[PATTERNS_FILE, GENERALIZE_MANIFEST_FILE], counts=dict(sorted(counts.items())),
    )
    write_new_directory(out, {PATTERNS_FILE: artifact, GENERALIZE_MANIFEST_FILE: manifest})
    return GeneralizeResult(artifact, manifest)
