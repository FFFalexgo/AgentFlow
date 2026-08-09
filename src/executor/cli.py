"""Command-line interface for validated policy graph executions."""

import argparse
import json
import mimetypes
import sqlite3
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from botocore.exceptions import BotoCoreError
from langchain_aws import ChatBedrockConverse
from langgraph.checkpoint.sqlite import SqliteSaver

from aws import (
    AWSConfigurationError,
    create_bedrock_client,
    load_aws_settings,
    load_bedrock_model_ids,
)
from executor.agent.deepagent import NodeExecutor
from executor.graph import PolicyGraph
from executor.hooks import HookExecutor
from executor.request import (
    RequestDocument,
    RunRequest,
)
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

    init_parser = subparsers.add_parser(
        "init",
        help="Initialize one execution workspace.",
    )
    init_parser.add_argument("execution_id")
    init_parser.add_argument("--policy-package", required=True, type=Path)
    init_parser.add_argument("--request-text", default="")
    init_parser.add_argument(
        "--request-file",
        action="append",
        default=[],
        type=Path,
    )
    init_parser.add_argument(
        "--retain-documents",
        action="store_true",
        help="Copy request files into the execution workspace.",
    )
    init_parser.add_argument("--workspace-store-root", type=Path)
    init_parser.add_argument(
        "--skill-source",
        action="append",
        default=[],
        metavar="REF=PATH",
        help="Custom source root for one skill binding; repeat as needed.",
    )
    init_parser.set_defaults(handler=_init)

    aws_parser = subparsers.add_parser(
        "aws-check",
        help="Construct the Bedrock runtime client without a network claim.",
    )
    aws_parser.add_argument(
        "--live",
        action="store_true",
        help="Make a networked, potentially billable Converse request.",
    )
    aws_parser.set_defaults(handler=_aws_check)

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
    except (BotoCoreError, OSError, RuntimeError, ValueError) as error:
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
    status = _coordinator(workspace).run()
    _print_status("run", workspace, status)


def _resume(arguments: argparse.Namespace) -> None:
    workspace = _load_workspace(arguments)
    status = _coordinator(workspace).resume()
    _print_status("resume", workspace, status)


def _inspect(arguments: argparse.Namespace) -> None:
    workspace = _load_workspace(arguments)
    _print_json(workspace.history.document)


def _init(arguments: argparse.Namespace) -> None:
    _executor_model_id()
    if arguments.request_file and not arguments.retain_documents:
        raise ValueError(
            "CLI initialization requires --retain-documents for request files."
        )
    documents = tuple(
        RequestDocument(
            name=path.name,
            media_type=(
                mimetypes.guess_type(path.name)[0]
                or "application/octet-stream"
            ),
            value=path,
        )
        for path in arguments.request_file
    )
    workspace = ExecutionWorkspace.initialize(
        execution_id=arguments.execution_id,
        graph=PolicyGraph.load(arguments.policy_package),
        request=RunRequest(
            text=arguments.request_text,
            documents=documents,
            retain_documents=arguments.retain_documents,
        ),
        workspace_store_root=arguments.workspace_store_root,
        skill_directories=_parse_skill_sources(arguments.skill_source),
    )
    _print_json(
        {
            "command": "init",
            "execution_id": workspace.execution_id,
            "status": "initialized",
            "workspace": str(workspace.root),
        }
    )


def _aws_check(arguments: argparse.Namespace) -> None:
    settings = load_aws_settings()
    model_id = _configured_executor_model_id()
    client = create_bedrock_client(settings)
    result = {
        "agent": "executor",
        "aws": settings.sanitized_diagnostics(),
        "client_constructed": True,
        "connectivity": "not_checked",
        "inference_settings": {},
        "live": arguments.live,
        "model_id": model_id,
        "potentially_billable": arguments.live,
    }
    if arguments.live:
        if model_id is None:
            raise AWSConfigurationError(
                "Agent 'executor' requires a model_id for a live AWS check."
            )
        response = client.converse(
            modelId=model_id,
            messages=[
                {
                    "role": "user",
                    "content": [{"text": "Reply with OK."}],
                }
            ],
            inferenceConfig={"maxTokens": 1},
        )
        result["connectivity"] = "verified_by_converse"
        result["usage"] = _sanitized_usage(response)
    _print_json(result)


def _load_workspace(arguments: argparse.Namespace) -> ExecutionWorkspace:
    skill_directories = _parse_skill_sources(arguments.skill_source)
    workspace_root = arguments.workspace.resolve()
    return ExecutionWorkspace.load(
        workspace_root,
        execution_id=workspace_root.name,
        graph=PolicyGraph.load(arguments.policy_package),
        skill_directories=skill_directories,
    )


def _coordinator(workspace: ExecutionWorkspace) -> ExecutionCoordinator:
    model_id = _executor_model_id()
    hook_model_id = _hook_model_id(model_id)
    client = create_bedrock_client(load_aws_settings())
    model = ChatBedrockConverse(
        model=model_id,
        client=client,
        bedrock_client=client,
    )
    hook_model = (
        model
        if hook_model_id == model_id
        else ChatBedrockConverse(
            model=hook_model_id,
            client=client,
            bedrock_client=client,
        )
    )
    checkpointer = SqliteSaver(
        sqlite3.connect(
            workspace.raw_checkpoints_path,
            check_same_thread=False,
        )
    )
    executor = NodeExecutor(
        workspace=workspace,
        model=model,
        model_id=model_id,
        profile_key="amazon_bedrock",
        checkpointer=checkpointer,
    )
    hook = HookExecutor(
        workspace=workspace,
        model=hook_model,
        model_id=hook_model_id,
        profile_key="amazon_bedrock",
        checkpointer=checkpointer,
    )
    return ExecutionCoordinator(
        workspace=workspace,
        executor=executor,
        hook=hook,
    )


def _executor_model_id() -> str:
    model_id = _configured_executor_model_id()
    if model_id is None:
        raise AWSConfigurationError("Agent 'executor' requires a model_id.")
    return model_id


def _configured_executor_model_id() -> str | None:
    try:
        model_id = load_bedrock_model_ids()["executor"]
    except KeyError as error:
        raise AWSConfigurationError(
            "Bedrock model configuration requires [agents.executor]."
        ) from error
    if model_id is None:
        return None
    if not isinstance(model_id, str):
        raise AWSConfigurationError(
            "Agent 'executor' model_id must be a string."
        )
    return model_id.strip() or None


def _hook_model_id(executor_model_id: str) -> str:
    model_id = load_bedrock_model_ids().get("hook")
    if model_id is None:
        return executor_model_id
    if not isinstance(model_id, str):
        raise AWSConfigurationError(
            "Agent 'hook' model_id must be a string."
        )
    return model_id.strip() or executor_model_id


def _sanitized_usage(response: Any) -> dict[str, int]:
    if not isinstance(response, Mapping):
        return {}
    usage = response.get("usage")
    if not isinstance(usage, Mapping):
        return {}
    allowed = {"inputTokens", "outputTokens", "totalTokens"}
    return {
        key: value
        for key, value in usage.items()
        if key in allowed
        and isinstance(value, int)
        and not isinstance(value, bool)
    }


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
