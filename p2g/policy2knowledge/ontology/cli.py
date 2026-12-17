"""Ontology induction commands.

Run from service/ with PYTHONPATH=agentflow-agentcore-runtime:.. (same as p2g.policy2knowledge.kg_extraction):
    python -m p2g.policy2knowledge profile --input RUN_A --input RUN_B --out NEW_DIR
    python -m p2g.policy2knowledge align --profiles NEW_DIR/profiles.json --out ALIGN_DIR [--seed SEED.json]
    python -m p2g.policy2knowledge generalize --input RUN_A --input RUN_B --profiles P/profiles.json --align-dir ALIGN_DIR --out PATTERNS_DIR
    python -m p2g.policy2knowledge build --input RUN_A --input RUN_B --out BUILD_DIR --offline [--seed SEED.json]
    python -m p2g.policy2knowledge update [--base RELEASES/V1] --input RUN_C [--retire ID] [--decisions D.json] --out CANDIDATE --offline
    python -m p2g.policy2knowledge check CANDIDATE --probes PROBES.json
    python -m p2g.policy2knowledge publish CANDIDATE --probes PROBES.json --releases RELEASES --release-id V2
    python -m p2g.policy2knowledge validate NEW_DIR/profiles.json   (or any other ontology artifact, a BUILD_DIR or a release directory)
"""

import argparse
from pathlib import Path
import sys

from ..kg_extraction.persistence import InvalidResult

from .induction.profiling import InsufficientInput


def main(argv: list[str] | None = None, prog: str = "python -m p2g.policy2knowledge.ontology") -> int:
    parser = argparse.ArgumentParser(
        prog=prog, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    profile = commands.add_parser("profile", help="Profile completed schema-2.5 extraction results into candidates")
    profile.add_argument(
        "--input", action="append", required=True, metavar="[ID=]RESULT_DIR",
        help="A completed extraction result directory; repeat per document. ID names the input when its manifest cannot.",
    )
    profile.add_argument("--out", type=Path, required=True, help="New output directory (never overwritten)")
    align = commands.add_parser("align", help="Retrieve, align and reconcile candidates into a provisional vocabulary")
    align.add_argument("--profiles", type=Path, required=True, help="profiles.json of the profile stage")
    align.add_argument("--out", type=Path, required=True, help="New output directory (never overwritten)")
    align.add_argument("--seed", type=Path, help="A frozen, versioned seed vocabulary (ontology-seed/1.0); none means cold start")
    align.add_argument("--top-k", type=int, default=5, help="Neighbours kept per unit and channel (default 5)")
    align.add_argument("--min-score", type=float, default=0.2, help="Weighted Jaccard floor of a retrieved pair (default 0.2)")
    align.add_argument("--exhaustive", action="store_true", help="Enumerate every compatible pair (small-fixture evaluation only)")
    align.add_argument("--workers", type=int, default=1, help="Concurrent adjudication calls (1 = serial)")
    align.add_argument("--max-calls", type=int, default=100, help="Model-call budget; further pairs stay pending")
    adjudication = align.add_mutually_exclusive_group()
    adjudication.add_argument("--replies", type=Path, help="Recorded adjudication replies, JSON keyed by pair_id (offline)")
    adjudication.add_argument("--model", help="Bedrock model ID for live adjudication (billed); omit to leave pairs pending")
    align.add_argument("--max-tokens", type=int, default=4096)
    generalize = commands.add_parser("generalize", help="Generalize event, claim and calculation structures into typed patterns")
    generalize.add_argument(
        "--input", action="append", required=True, metavar="[ID=]RESULT_DIR",
        help="The extraction result directories the profiles were built from, with the same identities",
    )
    generalize.add_argument("--profiles", type=Path, required=True, help="profiles.json of the profile stage")
    generalize.add_argument("--align-dir", type=Path, required=True, help="Directory of the align stage (alignment.json, vocabulary.json)")
    generalize.add_argument("--out", type=Path, required=True, help="New output directory (never overwritten)")
    generalize.add_argument("--no-generalize", action="store_true", help="Bypass anti-unification: every structure becomes its own pattern (ablation)")
    generalize.add_argument("--workers", type=int, default=1, help="Concurrent blocks (1 = serial); results are identical")
    build = commands.add_parser("build", help="Build a validated cold-start draft ontology from extraction results")
    build.add_argument("--input", action="append", required=True, metavar="[ID=]RESULT_DIR", help="A completed 2.5 extraction result; repeat per document")
    build.add_argument("--out", type=Path, required=True, help="New build directory (never overwritten; removed again on failure)")
    build.add_argument("--seed", type=Path, help="A reviewed, versioned seed vocabulary (ontology-seed/1.0); none means cold start")
    mode = build.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", action="store_true", help="No model: explicit evidence decides, everything else stays visible for review")
    mode.add_argument("--model", help="Bedrock model ID for Stage 2 adjudication (billed)")
    build.add_argument("--replies", type=Path, help="With --offline: recorded Stage 2 adjudication replies keyed by pair_id")
    build.add_argument("--workers", type=int, default=1, help="Concurrent adjudication calls and generalization blocks (1 = serial)")
    build.add_argument("--max-calls", type=int, default=100, help="Stage 2 model-call budget")
    build.add_argument("--max-tokens", type=int, default=4096)
    build.add_argument("--no-generalize", action="store_true", help="Bypass Stage 3 anti-unification (ablation)")
    validate = commands.add_parser("validate", help="Validate an ontology artifact against its contract, or a whole build directory")
    validate.add_argument("profiles", type=Path, metavar="ARTIFACT_OR_BUILD_DIR")
    update = commands.add_parser("update", help="Generate a candidate from an explicit base release (or a cold start) and sources")
    update.add_argument("--base", type=Path, help="The released version directory to extend; omit for a cold-start candidate")
    update.add_argument("--input", action="append", default=[], metavar="[ID=]RESULT_DIR",
                        help="An added or changed 2.5 result (repeat). Base sources not named are carried forward, never deleted")
    update.add_argument("--retire", action="append", default=[], metavar="INPUT_ID", help="Retire a base source: removes its support only")
    update.add_argument("--decisions", type=Path, help="Reviewer decisions (ontology-review-decisions/1.0)")
    update.add_argument("--seed", type=Path, help="Cold start only: a reviewed, versioned seed (ontology-seed/1.0)")
    update.add_argument("--out", type=Path, required=True, help="New candidate directory (never overwritten; removed again on failure)")
    update_mode = update.add_mutually_exclusive_group(required=True)
    update_mode.add_argument("--offline", action="store_true", help="No model: explicit evidence decides")
    update_mode.add_argument("--model", help="Bedrock model ID for Stage 2 adjudication (billed)")
    update.add_argument("--replies", type=Path, help="With --offline: recorded Stage 2 adjudication replies keyed by pair_id")
    update.add_argument("--workers", type=int, default=1, help="Concurrent adjudication calls and generalization blocks (1 = serial)")
    update.add_argument("--max-calls", type=int, default=100)
    update.add_argument("--max-tokens", type=int, default=4096)
    check = commands.add_parser("check", help="Validate a candidate: structure, support, change decisions and probes (writes nothing)")
    check.add_argument("candidate", type=Path, metavar="CANDIDATE_DIR")
    check.add_argument("--probes", type=Path, help="Development probes (ontology-probes/1.0); required to be publishable")
    check.add_argument("--full", action="store_true", help="Rerun every probe instead of only the affected ones")
    check.add_argument("--report", type=Path, help="Also write the report to this new file")
    publish = commands.add_parser("publish", help="Validate a candidate again and publish it as a new local version directory")
    publish.add_argument("candidate", type=Path, metavar="CANDIDATE_DIR")
    publish.add_argument("--probes", type=Path, required=True, help="Development probes (ontology-probes/1.0)")
    publish.add_argument("--releases", type=Path, required=True, help="Root directory of the local release history")
    publish.add_argument("--release-id", required=True, help="Name of the new version, e.g. v2; never overwritten")
    args = parser.parse_args(argv)
    if args.command == "validate":
        return _validate(args.profiles)
    if args.command in ("update", "check", "publish"):
        from .release_cli import run

        return run(args, sys.argv[1:] if argv is None else argv)
    if args.command == "build":
        return _build(args, sys.argv[1:] if argv is None else argv)
    if args.command == "align":
        return _align(args, sys.argv[1:] if argv is None else argv)
    if args.command == "generalize":
        return _generalize(args, sys.argv[1:] if argv is None else argv)
    from .pipeline import run_profile

    try:
        artifact = run_profile(args.input, args.out, sys.argv[1:] if argv is None else argv)
    except (InvalidResult, InsufficientInput, FileExistsError) as error:
        print(f"profile failed: {error}", file=sys.stderr)
        return 1
    errors = sum(f.severity == "error" for f in artifact.findings)
    print(
        f"Wrote {len(artifact.candidates)} candidates from {len(artifact.inputs)} input(s) and "
        f"{len(artifact.findings)} findings ({errors} errors) to {args.out}"
    )
    return 0


def _align(args: argparse.Namespace, command: list[str]) -> int:
    from pydantic import ValidationError

    from .align import run_align

    send = None
    if args.model:
        from ..kg_extraction.bedrock import BedrockSender

        send = BedrockSender(model_id=args.model, max_tokens=args.max_tokens)
    try:
        result = run_align(
            args.profiles, args.out, command, seed=args.seed, send=send, replay=args.replies, top_k=args.top_k,
            min_score=args.min_score, exhaustive=args.exhaustive, max_calls=args.max_calls, workers=args.workers,
        )
    except (OSError, ValueError, ValidationError) as error:
        print(f"align failed: {error}", file=sys.stderr)
        return 1
    counts = result.manifest.counts
    print(
        f"Wrote {len(result.vocabulary.terms)} terms, {counts['mappings']} mappings from {counts['pairs_retrieved']} retrieved pairs "
        f"({counts['abstentions']} pending, {counts['conflicts']} conflicts, {counts['model_calls']} model calls) to {args.out}"
    )
    return 0


def _generalize(args: argparse.Namespace, command: list[str]) -> int:
    from pydantic import ValidationError

    from .generalize import run_generalize

    try:
        result = run_generalize(
            args.input, args.profiles, args.align_dir, args.out, command, enabled=not args.no_generalize, workers=args.workers,
        )
    except (InvalidResult, InsufficientInput, OSError, ValueError, ValidationError) as error:
        print(f"generalize failed: {error}", file=sys.stderr)
        return 1
    counts = result.manifest.counts
    print(
        f"Wrote {counts['patterns']} patterns ({counts['generalized_patterns']} generalized) from {counts['structures']} structures "
        f"and {counts['abstentions']} abstentions to {args.out}"
    )
    return 0


def _build(args: argparse.Namespace, command: list[str]) -> int:
    from pydantic import ValidationError

    from .draft import outcome_summary, run_build

    if args.replies and not args.offline:
        print("build failed: --replies is an offline replay; use it with --offline", file=sys.stderr)
        return 1
    send = None
    if args.model:
        from ..kg_extraction.bedrock import BedrockSender

        send = BedrockSender(model_id=args.model, max_tokens=args.max_tokens)
    try:
        result = run_build(
            args.input, args.out, command, seed=args.seed, send=send, replay=args.replies, workers=args.workers,
            max_calls=args.max_calls, generalize=not args.no_generalize,
        )
    except (InvalidResult, InsufficientInput, OSError, ValueError, ValidationError) as error:
        print(f"build failed: {error}", file=sys.stderr)
        return 1
    draft = result.draft
    print(
        f"Wrote draft {draft.revision} to {args.out}: {len(draft.concepts)} concepts, {len(draft.properties)} properties, "
        f"{len(draft.predicates)} predicates, {len(draft.hierarchy)} hierarchy edges, {len(draft.enumerations)} enumeration "
        f"candidates, {len(draft.constraints)} constraints"
    )
    for outcome, (entries, reasons) in outcome_summary(result.review).items():
        print(f"  {outcome}: {entries}  reasons: " + ", ".join(f"{r}={n}" for r, n in reasons.items()))
    for check in result.validation.checks:
        if check.status != "pass":
            print(f"  {check.status}: {check.name}: " + "; ".join(check.problems[:3]), file=sys.stderr)
    print(f"validation: {result.validation.status} (a draft, not a release)")
    return 0 if result.validation.status == "valid" else 1


def _validate_build(directory: Path) -> int:
    from pydantic import ValidationError

    from ..schemas.ontology.build import DraftAlignmentsFile, DraftReviewFile, ProfilesFile
    from ..schemas.ontology.ontology import OntologyDraft
    from ..schemas.ontology.patterns import PatternsFile
    from .draft import ALIGNMENTS_FILE, DRAFT_FILE, REVIEW_FILE, STAGES
    from .generalize import PATTERNS_FILE
    from .persistence import PROFILES_FILE, read_artifact
    from .validation import check_draft

    paths = {
        OntologyDraft: directory / DRAFT_FILE, DraftAlignmentsFile: directory / ALIGNMENTS_FILE, DraftReviewFile: directory / REVIEW_FILE,
        ProfilesFile: directory / STAGES["profile"] / PROFILES_FILE, PatternsFile: directory / STAGES["generalize"] / PATTERNS_FILE,
    }
    try:
        loaded = {model: read_artifact(path) for model, path in paths.items()}
    except (OSError, ValueError, ValidationError) as error:
        print(f"validate failed: {error}", file=sys.stderr)
        return 1
    if wrong := [str(paths[m]) for m, a in loaded.items() if not isinstance(a, m)]:
        print(f"validate failed: unexpected artifact type in {wrong}", file=sys.stderr)
        return 1
    report = check_draft(*(loaded[m] for m in (OntologyDraft, DraftAlignmentsFile, DraftReviewFile, ProfilesFile, PatternsFile)))  # type: ignore[arg-type]
    for check in report.checks:
        if check.status != "pass":
            for problem in check.problems:
                print(f"validate {check.status}: {check.name}: {problem}", file=sys.stderr)
    print(f"{directory}: {report.status} draft {report.revision}")
    return 0 if report.status == "valid" else 1


def _validate(path: Path) -> int:
    from pydantic import ValidationError

    from .persistence import read_artifact

    if path.is_dir():
        from .update import RELEASE_FILE

        if (path / RELEASE_FILE).exists():
            from .release_cli import validate_release

            return validate_release(path)
        return _validate_build(path)
    try:
        artifact = read_artifact(path)
    except (OSError, ValueError, ValidationError) as error:
        print(f"validate failed: {error}", file=sys.stderr)
        return 1
    from ..schemas.ontology.patterns import PatternsFile
    from .validation import check_patterns

    if isinstance(artifact, PatternsFile) and (problems := check_patterns(artifact)):
        for problem in problems:
            print(f"validate failed: {problem}", file=sys.stderr)
        return 1
    from ..schemas.ontology.ontology import OntologyDraft
    from .validation import check_draft

    if isinstance(artifact, OntologyDraft):
        failed = [c for c in check_draft(artifact).checks if c.status == "fail"]
        for check in failed:
            for problem in check.problems:
                print(f"validate failed: {check.name}: {problem}", file=sys.stderr)
        if failed:
            return 1
    print(f"{path}: valid {artifact.format_version}")  # type: ignore[attr-defined]
    return 0
