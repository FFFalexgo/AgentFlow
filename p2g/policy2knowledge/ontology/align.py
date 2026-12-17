"""Stage 2: profiles (and an optional seed) -> retrieved pairs, decisions, provisional vocabulary, mappings, review."""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
import json
from pathlib import Path

from ..schemas.kg_extraction.protocol import Reply
from ..schemas.ontology.alignment import (
    AlignManifest, AlignmentFile, Decision, DecisionsFile, RetrievalSettings, ReviewFile, SeedFile, SeedInfo, VocabularyFile,
)
from .induction.adjudication import Sender, adjudicate, explicit_decision
from .induction.reconcile import reconcile
from .induction.retrieval import build_units, explicit_links, ref_key, retrieve
from .persistence import read_profiles, read_seed, write_new_directory

DECISIONS_FILE = "candidate-decisions.json"
VOCABULARY_FILE = "vocabulary.json"
ALIGNMENT_FILE = "alignment.json"
REVIEW_FILE = "review.json"
ALIGN_MANIFEST_FILE = "align-manifest.json"


@dataclass
class AlignResult:
    decisions: DecisionsFile
    vocabulary: VocabularyFile
    alignment: AlignmentFile
    review: ReviewFile
    manifest: AlignManifest


def replay_sender(path: Path) -> tuple[Sender, set[str]]:
    """A sender that returns recorded replies, keyed by pair_id. Pairs without a reply are not asked."""
    recorded: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    return (lambda request: Reply(text=json.dumps(recorded[request.pair_id]))), set(recorded)


def run_align(
    profiles: Path, out: Path, command: list[str], *, seed: Path | None = None, send: Sender | None = None,
    replay: Path | None = None, top_k: int = 5, min_score: float = 0.2, exhaustive: bool = False,
    max_calls: int = 100, workers: int = 1,
) -> AlignResult:
    """Align the candidates of PROFILES into a new directory OUT. One frozen snapshot: nothing is re-read mid-run."""
    if out.exists():
        raise FileExistsError(f"{out} already exists; choose a new output directory")
    if send is not None and replay is not None:
        raise ValueError("use either a model sender or a replay file, not both")
    artifact = read_profiles(profiles)
    seed_file: SeedFile | None = read_seed(seed) if seed else None
    askable: set[str] | None = None
    if replay is not None:
        send, askable = replay_sender(replay)
    candidates = artifact.candidates
    units = build_units(candidates, seed_file)
    by_ref = {ref_key(u.ref): u for u in units}
    links = explicit_links(units)
    pairs = retrieve(units, links, top_k=top_k, min_score=min_score, exhaustive=exhaustive)

    decisions: list[Decision] = []
    open_pairs = []
    for pair in pairs:
        if pair.pair_id in links:
            decisions.append(explicit_decision(links[pair.pair_id], pair))
        else:
            open_pairs.append((pair, by_ref[ref_key(pair.a)], by_ref[ref_key(pair.b)]))
    asked = [p for p in open_pairs if askable is None or p[0].pair_id in askable]
    unasked = [p for p in open_pairs if p not in asked]
    model_decisions, calls = adjudicate(asked, send, max_calls=max_calls, workers=workers)
    decisions += model_decisions + adjudicate(unasked, None, max_calls=0)[0]
    decisions.sort(key=lambda d: d.decision_id)

    vocabulary, alignment, review = reconcile(units, decisions, seed_file)
    info = SeedInfo(seed_id=seed_file.seed_id, seed_version=seed_file.seed_version, terms=len(seed_file.terms)) if seed_file else None
    decisions_file = DecisionsFile(
        seed=info, retrieval=RetrievalSettings(top_k=top_k, min_score=min_score, exhaustive=exhaustive), pairs=pairs, decisions=decisions,
    )
    counts: Counter[str] = Counter()
    counts["candidates"] = sum(1 for u in units if u.candidate)
    counts["skipped_value_candidates"] = sum(1 for c in candidates if c.kind == "value")
    counts["seed_terms"] = len(seed_file.terms) if seed_file else 0
    counts["pairs_retrieved"] = len(pairs)
    for pair in pairs:
        for channel in pair.channels:
            counts[f"pairs_by_channel:{channel.channel}"] += 1
    for d in decisions:
        counts[f"decisions:{d.relation}"] += 1
        if d.basis == "model":
            counts["decisions_model"] += 1
        elif d.relation != "unresolved":
            counts["decisions_explicit"] += 1
    counts["abstentions"] = sum(d.relation == "unresolved" for d in decisions)
    counts["model_calls"] = calls
    counts["model_rejected"] = sum(d.basis in ("model_rejected", "model_error") for d in decisions)
    for term in vocabulary.terms:
        counts[f"terms:{term.disposition}"] += 1
    counts["unmatched_candidates"] = counts["terms:new_concept"]
    counts.update({"conflicts": len(vocabulary.conflicts), "mappings": len(alignment.mappings), "proposals": len(alignment.proposals), "review_items": len(review.items)})
    manifest = AlignManifest(
        created_at=datetime.now(UTC).isoformat(timespec="seconds"), command=command, profiles=str(profiles), seed=info,
        adjudication="none" if send is None else "replay" if replay is not None else "model",
        outputs=[DECISIONS_FILE, VOCABULARY_FILE, ALIGNMENT_FILE, REVIEW_FILE, ALIGN_MANIFEST_FILE], counts=dict(sorted(counts.items())),
    )
    write_new_directory(out, {
        DECISIONS_FILE: decisions_file, VOCABULARY_FILE: vocabulary, ALIGNMENT_FILE: alignment, REVIEW_FILE: review,
        ALIGN_MANIFEST_FILE: manifest,
    })
    return AlignResult(decisions_file, vocabulary, alignment, review, manifest)
