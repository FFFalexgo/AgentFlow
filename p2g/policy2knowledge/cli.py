"""Command dispatcher for `python -m p2g.policy2knowledge`.

Run from service/ with PYTHONPATH=agentflow-agentcore-runtime:.. :
    extract (alias: run)  Extract rules from a Markdown policy with a Bedrock model
    build-db              Validate a result directory and build a new LadybugDB file
    profile               Profile completed schema-2.5 extraction results into ontology candidates
    align                 Retrieve, align and reconcile candidates into a provisional vocabulary
    generalize            Generalize event, claim and calculation structures into typed patterns
    build                 Build a validated cold-start draft ontology (profile -> align -> generalize -> draft)
    update                Generate a candidate from an explicit base release (or a cold start) and added/changed/retired sources
    check                 Validate a candidate: structure, support, change decisions, development probes
    publish               Re-validate a candidate and publish it as a new local version directory
    validate              Validate an ontology artifact
    export-schemas        Rewrite or check the generated JSON Schemas

Run `python -m p2g.policy2knowledge COMMAND --help` for the options of a command.
"""

import sys
from collections.abc import Callable

PROG = "python -m p2g.policy2knowledge"
COMMANDS = {
    "extract": "Extract rules from a Markdown policy with a Bedrock model",
    "run": "Alias of extract",
    "build-db": "Validate a result directory and build a new LadybugDB file",
    "profile": "Profile completed schema-2.5 extraction results into ontology candidates",
    "align": "Retrieve, align and reconcile candidates into a provisional vocabulary",
    "generalize": "Generalize event, claim and calculation structures into typed patterns",
    "build": "Build a validated cold-start draft ontology from extraction results (runs profile, align, generalize)",
    "update": "Generate a candidate from an explicit base release (or a cold start) and added/changed/retired sources",
    "check": "Validate a candidate: structure, support, change decisions, development probes (writes nothing)",
    "publish": "Re-validate a candidate and publish it as a new local version directory",
    "validate": "Validate an ontology artifact against its contract",
    "export-schemas": "Rewrite or check (--check) the generated JSON Schemas",
}


def _handler(command: str) -> Callable[[list[str]], int]:
    # Imported on demand so `--help` and `export-schemas` need neither Bedrock nor LadybugDB.
    if command in ("extract", "run", "build-db"):
        from .kg_extraction.cli import main

        return lambda args: main(["run" if command == "extract" else command, *args], prog=PROG)
    if command in ("profile", "align", "generalize", "build", "update", "check", "publish", "validate"):
        from .ontology.cli import main as ontology_main

        return lambda args: ontology_main([command, *args], prog=PROG)
    from .schema_export import main as export_main

    return lambda args: export_main(args)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(_usage())
        return 0 if args else 2
    command, rest = args[0], args[1:]
    if command not in COMMANDS:
        print(f"{PROG}: unknown command {command!r}\n\n{_usage()}", file=sys.stderr)
        return 2
    return _handler(command)(rest)


def _usage() -> str:
    width = max(map(len, COMMANDS))
    lines = "\n".join(f"  {name:<{width}}  {summary}" for name, summary in COMMANDS.items())
    return f"usage: {PROG} COMMAND [ARGS...]\n\n{__doc__.strip().splitlines()[0]}\n\ncommands:\n{lines}\n\nRun `{PROG} COMMAND --help` for the options of a command."
