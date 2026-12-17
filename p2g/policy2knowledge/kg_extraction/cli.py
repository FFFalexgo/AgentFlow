"""Extract atomic rules from a Markdown policy with a Bedrock model.

Run from service/ with PYTHONPATH=agentflow-agentcore-runtime:.. (for p2g and the shared AWS provider settings).
Also reachable as `python -m p2g.policy2knowledge extract|build-db`.
"""

import argparse
import math
from pathlib import Path
import sys

from .extract import run
from .source import index_source


def main(argv: list[str] | None = None, prog: str = "python -m p2g.policy2knowledge.kg_extraction") -> int:
    parser = argparse.ArgumentParser(prog=prog, description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("run", aliases=["extract"], help="Extract rules from POLICY into a new OUTPUT directory")
    command.add_argument("policy", type=Path, help="Markdown policy file")
    command.add_argument("output", type=Path, help="New output directory (never overwritten)")
    command.add_argument("--model", default="global.anthropic.claude-sonnet-5", help="Bedrock model ID")
    command.add_argument("--input-usd-per-mtok", type=float, help="Input price, USD per million tokens (for reported cost)")
    command.add_argument("--output-usd-per-mtok", type=float, help="Output price, USD per million tokens (for reported cost)")
    command.add_argument("--batch-size", type=int, default=40, help="Source lines per extraction call")
    command.add_argument("--max-tokens", type=int, default=32000, help="Max output tokens per call")
    command.add_argument("--reasoning-effort", choices=["low", "medium", "high"], default=None)
    build_db = commands.add_parser("build-db", help="Validate a RESULT directory and build a new LadybugDB file")
    build_db.add_argument("result", type=Path, help="Completed result directory (schema 2.3)")
    build_db.add_argument("database", type=Path, help="New database file (never overwritten)")
    args = parser.parse_args(argv)
    if args.command == "build-db":
        return _build_db(args.result, args.database)
    try:
        lines = index_source(args.policy).manifest.line_count
        batches = math.ceil(lines / args.batch_size)
        print(
            f"{args.policy}: {lines} lines -> {batches} extraction calls + 1 reconciliation "
            f"(+ up to {batches} repairs)",
            file=sys.stderr,
        )
        from .bedrock import BedrockSender

        sender = BedrockSender(
            model_id=args.model, max_tokens=args.max_tokens,
            input_usd_per_mtok=args.input_usd_per_mtok, output_usd_per_mtok=args.output_usd_per_mtok,
            reasoning_effort=args.reasoning_effort,
        )
        result = run(
            args.policy, args.output, sender, model=args.model, batch_size=args.batch_size,
            settings={
                "provider": "bedrock", "max_tokens": args.max_tokens,
                "reasoning_effort": args.reasoning_effort,
                "input_usd_per_mtok": args.input_usd_per_mtok,
                "output_usd_per_mtok": args.output_usd_per_mtok,
            },
        )
    except Exception as error:  # Reported once here; run-manifest.json has the details.
        print(f"rule extraction failed: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    print(
        f"Wrote {len(result.rules)} rules, {len(result.conditions)} conditions, "
        f"{len(result.information)} information items, {len(result.issues)} issues and "
        f"{len(result.relations)} relations to {args.output}"
    )
    return 0


def _build_db(result: Path, database: Path) -> int:
    from .graph_db import InvalidResult, build

    try:
        counts = build(result, database)
    except (InvalidResult, FileExistsError) as error:
        print(f"build-db failed: {error}", file=sys.stderr)
        return 1
    print(f"Built {database}: " + ", ".join(f"{n} {table}" for table, n in counts.items()))
    return 0
