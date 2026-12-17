"""The `update`, `check` and `publish` commands, and `validate` of a release directory."""

import argparse
from pathlib import Path
import sys

from pydantic import ValidationError

from ..kg_extraction.persistence import InvalidResult
from .induction.profiling import InsufficientInput

FAILURES = (InvalidResult, InsufficientInput, OSError, ValueError, ValidationError)


def run(args: argparse.Namespace, command: list[str]) -> int:
    return {"update": _update, "check": _check, "publish": _publish}[args.command](args, command)


def _update(args: argparse.Namespace, command: list[str]) -> int:
    from .update import run_update

    if args.replies and not args.offline:
        print("update failed: --replies is an offline replay; use it with --offline", file=sys.stderr)
        return 1
    send = None
    if args.model:
        from ..kg_extraction.bedrock import BedrockSender

        send = BedrockSender(model_id=args.model, max_tokens=args.max_tokens)
    try:
        result = run_update(
            args.input, args.out, command, base=args.base, retire=args.retire, decisions=args.decisions, seed=args.seed,
            send=send, replay=args.replies, workers=args.workers, max_calls=args.max_calls,
        )
    except FAILURES as error:
        print(f"update failed: {error}", file=sys.stderr)
        return 1
    o, c = result.candidate.ontology, result.changeset
    print(
        f"Wrote candidate {o.revision} (base {o.base_release or 'none'}) to {args.out}: {len(o.concepts)} concepts, "
        f"{len(o.properties)} properties, {len(o.predicates)} predicates, {len(o.hierarchy)} edges, {len(o.enumerations)} "
        f"enumerations, {len(o.constraints)} constraints published"
    )
    held: dict[str, int] = {}
    for entry in result.candidate.review.entries:
        if not entry.published:
            for reason in entry.reasons:
                held[reason] = held.get(reason, 0) + 1
    print("  held back: " + (", ".join(f"{r}={n}" for r, n in sorted(held.items())) or "nothing"))
    print("  sources: " + ", ".join(f"{s.input_id} {s.change}" for s in o.sources))
    unresolved = [x for x in c.changes if not x.resolved]
    print(f"  changes: {len(c.changes)} ({len(unresolved)} need a decision); behaviour revalidation: "
          + next(r.scope for r in c.requirements if r.check == "behavior"))
    for change in unresolved:
        print(f"  needs decision: {change.change_id}", file=sys.stderr)
    failed = [k for k in result.build.validation.checks if k.status == "fail"]
    print(f"draft validation: {result.build.validation.status}; next: check {args.out} --probes PROBES.json (a candidate, not a release)")
    return 1 if failed else 0


def _report(report: object) -> None:
    for check in report.checks:  # type: ignore[attr-defined]
        if check.status != "pass":
            for problem in check.problems:
                print(f"  {check.status}: {check.name}: {problem}", file=sys.stderr)
    for result in report.probes:  # type: ignore[attr-defined]
        counts = {s: sum(c.status == s for c in result.cases) for s in ("pass", "fail", "unresolved", "untested")}
        print(f"  probe {result.probe_id}: {result.status} ({result.mode}; " + ", ".join(f"{k}={v}" for k, v in counts.items() if v) + ")")
        if result.counterexample:
            x = result.counterexample
            print(f"    counterexample: {x.message}; sources {[r.record_id for r in x.sources]}; changes {x.changes}")
    print(f"behaviour: {report.behavior_scope} ({report.behavior_reason})")  # type: ignore[attr-defined]


def _check(args: argparse.Namespace, command: list[str]) -> int:
    from .gate import check, read_candidate
    from .persistence import write_json
    from .update import read_typed
    from ..schemas.ontology.probes import ProbesFile

    try:
        probes = read_typed(args.probes, ProbesFile) if args.probes else None
        report = check(read_candidate(args.candidate), probes, full=args.full)
        if args.report:
            if args.report.exists():
                raise FileExistsError(f"{args.report} already exists")
            write_json(args.report, report)
    except FAILURES as error:
        print(f"check failed: {error}", file=sys.stderr)
        return 1
    _report(report)
    print(f"{args.candidate}: {report.status}")
    return 0 if report.status == "publishable" else 1


def _publish(args: argparse.Namespace, command: list[str]) -> int:
    from .gate import PublishRefused, publish

    try:
        done = publish(args.candidate, args.probes, args.releases, args.release_id, command)
    except PublishRefused as refused:
        if refused.report is not None:
            _report(refused.report)
        print(f"publish refused: {refused}", file=sys.stderr)
        return 1
    except FAILURES as error:
        print(f"publish failed: {error}; nothing was written", file=sys.stderr)
        return 1
    _report(done.report)
    print(f"Published release {done.manifest.release_id} (base {done.manifest.base_release or 'none'}) to {done.path}")
    return 0


def validate_release(path: Path) -> int:
    """Structural checks of a published version directory (its build is not part of a release)."""
    from .update import read_release
    from .validation import check_release

    try:
        release = read_release(path)
    except FAILURES as error:
        print(f"validate failed: {error}", file=sys.stderr)
        return 1
    failed = [c for c in check_release(release.ontology, release.mappings) if c.status == "fail"]
    for check in failed:
        for problem in check.problems:
            print(f"validate failed: {check.name}: {problem}", file=sys.stderr)
    print(f"{path}: {'invalid' if failed else 'valid'} release {release.ontology.release_id} ({release.ontology.revision})")
    return 1 if failed else 0
