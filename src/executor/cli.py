"""Command-line interface for validated policy graph executions."""

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from executor.graph import PolicyGraph
from executor.runtime import ExecutionCoordinator
from executor.workspace import ExecutionWorkspace


def build_parser() -> argparse.ArgumentParser:
    """Build the executor command-line parser."""

    parser = argparse.ArgumentParser(prog="python -m executor")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate_parser = subparsers.add_parser(
        "validate",
        help="Validate one policy graph package.",
    )
    validate_parser.add_argument("policy_package", type=Path)
    validate_parser.set_defaults(handler=_validate)

    for command, help_text, handler in (
        ("run", "Run one initialized execution workspace.", _run),
        ("resume", "Resume one initialized execution workspace.", _resume),
        ("inspect", "Print validated finalized history.", _inspect),
    ):
        command_parser = subparsers.add_parser(command, help=help_text)
        command_parser.add_argument("workspace", type=Path)
        command_parser.add_argument(
            "--policy-package",
            required=True,
            type=Path,
            help="Original policy graph package used for the workspace.",
        )
        command_parser.add_argument(
            "--skill-source",
            action="append",
            default=[],
            metavar="REF=PATH",
            help="Custom source root for one skill binding; repeat as needed.",
        )
        command_parser.set_defaults(handler=handler)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Execute one CLI command and return its process exit code."""

    parser = build_parser()
    arguments = parser.parse_args(argv)
    try:
        arguments.handler(arguments)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


def _validate(arguments: argparse.Namespace) -> None:
    graph = PolicyGraph.load(arguments.policy_package)
    _print_json(
        {
            "graph_hash": graph.graph_hash,
            "graph_id": graph.graph_id,
            "graph_version": graph.graph_version,
            "overlay": graph.has_overlay,
            "package": str(graph.package_root),
            "policy_id": graph.policy_id,
            "status": "valid",
        }
    )


def _run(arguments: argparse.Namespace) -> None:
    workspace = _load_workspace(arguments)
    status = ExecutionCoordinator(workspace=workspace).run()
    _print_status("run", workspace, status)


def _resume(arguments: argparse.Namespace) -> None:
    workspace = _load_workspace(arguments)
    status = ExecutionCoordinator(workspace=workspace).resume()
    _print_status("resume", workspace, status)


def _inspect(arguments: argparse.Namespace) -> None:
    workspace = _load_workspace(arguments)
    _print_json(workspace.history.document)


def _load_workspace(arguments: argparse.Namespace) -> ExecutionWorkspace:
    graph = PolicyGraph.load(arguments.policy_package)
    skill_directories = _parse_skill_sources(arguments.skill_source)
    workspace_root = arguments.workspace.resolve()
    return ExecutionWorkspace.load(
        workspace_root,
        execution_id=workspace_root.name,
        graph=graph,
        skill_directories=skill_directories,
    )


def _parse_skill_sources(values: Sequence[str]) -> dict[str, Path]:
    sources: dict[str, Path] = {}
    for value in values:
        ref, separator, path_text = value.partition("=")
        if not separator or not ref or not path_text:
            raise ValueError(
                "--skill-source must use REF=PATH with non-empty values."
            )
        if ref in sources:
            raise ValueError(f"Duplicate --skill-source binding: {ref}")
        sources[ref] = Path(path_text)
    return sources


def _print_status(
    command: str,
    workspace: ExecutionWorkspace,
    status: str,
) -> None:
    _print_json(
        {
            "command": command,
            "execution_id": workspace.execution_id,
            "status": status,
            "workspace": str(workspace.root),
        }
    )


def _print_json(document: Mapping[str, Any]) -> None:
    print(json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False))
