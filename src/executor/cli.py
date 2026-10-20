"""Command-line interface for validated policy graph executions."""

import argparse
import json
import mimetypes
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from botocore.exceptions import BotoCoreError
from langgraph.checkpoint.sqlite import SqliteSaver

from provider.aws_service import (
    AWSConfigurationError,
    ModelResolver,
    create_bedrock_client,
    harness_profile_key,
    load_agent_models,
    load_aws_settings,
    load_bedrock_model_ids,
)
from executor.graph import PolicyGraph
from executor.request import (
    RequestDocument,
    RunRequest,
)
from executor.runtime import ExecutionCoordinator, create_coordinator
from executor.settings import DEFAULT_MEMORY_FORMAT, load_tracking_settings
from executor.workspace import ExecutionWorkspace


def build_parser() -> argparse.ArgumentParser:
    """Build the executor command-line parser."""

    parser = argparse.ArgumentParser(prog="python -m executor")
    subparsers = parser.add_subparsers(
        dest="command",
        required=True,
        title="commands",
    )
    _add_validate_parser(subparsers)
    _add_init_parser(subparsers)
    _add_direct_run_parser(subparsers)
    _add_aws_check_parser(subparsers)
    _add_workspace_action_parsers(subparsers)
    return parser


def _add_validate_parser(subparsers: Any) -> None:
    validate_parser = subparsers.add_parser(
        "validate",
        help="Validate one policy graph package.",
    )
    validate_parser.add_argument("policy_package", type=Path)
    validate_parser.set_defaults(handler=_validate)


def _add_init_parser(subparsers: Any) -> None:
    init_parser = subparsers.add_parser(
        "init",
        help="Initialize one execution workspace.",
    )
    _add_workspace_initialization_arguments(init_parser)
    init_parser.set_defaults(handler=_init)


def _add_direct_run_parser(subparsers: Any) -> None:
    direct_run_parser = subparsers.add_parser(
        "direct-run",
        help="Initialize and run one execution workspace.",
    )
    _add_workspace_initialization_arguments(direct_run_parser)
    direct_run_parser.set_defaults(handler=_direct_run)


def _add_aws_check_parser(subparsers: Any) -> None:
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


def _add_workspace_action_parsers(subparsers: Any) -> None:
    workspace_commands = (
        ("run", "Run one initialized execution workspace.", _run),
        ("resume", "Resume one initialized execution workspace.", _resume),
        ("inspect", "Print validated finalized history.", _inspect),
    )
    for command, help_text, handler in workspace_commands:
        command_parser = subparsers.add_parser(command, help=help_text)
        command_parser.add_argument("workspace", type=Path)
        command_parser.add_argument(
            "--policy-package",
            required=True,
            type=Path,
            help="Original policy graph package used for the workspace.",
        )
        command_parser.set_defaults(handler=handler)

def _add_workspace_initialization_arguments(
    command_parser: argparse.ArgumentParser,
) -> None:
    command_parser.add_argument("--policy-package", required=True, type=Path)
    command_parser.add_argument("--request-text", default="")
    command_parser.add_argument(
        "--request-file",
        action="append",
        default=[],
        type=Path,
    )
    command_parser.add_argument(
        "--copy_graph_files",
        action="store_true",
        default=False,
        help=(
            "Copy the policy package into the workspace. Without --copy-user-docs, "
            "request files must then be given by path, not bytes; "
            "--copy-user-docs still copies request files into "
            "request/files/ regardless of this flag."
        ),
    )
    command_parser.add_argument(
        "--copy-user-docs",
        action="store_true",
        default=False,
        help=(
            "Copy uploaded request files into the workspace's request/files/ "
            "directory so they survive a resumed or reloaded workspace. "
            "Off by default; works independently of --copy_graph_files."
        ),
    )
    command_parser.add_argument(
        "--memory-format",
        choices=["json", "md"],
        default=DEFAULT_MEMORY_FORMAT,
        help="Storage format for the workspace's execution memory.",
    )
    command_parser.add_argument("--workspace-store-root", type=Path)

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
    _run_workspace("run", workspace)


def _direct_run(arguments: argparse.Namespace) -> None:
    workspace = _initialize_workspace(arguments)
    _run_workspace("direct-run", workspace)


def _run_workspace(
    command: str,
    workspace: ExecutionWorkspace,
) -> None:
    conn_string = str(workspace.raw_checkpoints_path)
    with SqliteSaver.from_conn_string(conn_string) as checkpointer:
        status = _coordinator(workspace, checkpointer).run()
    _print_status(command, workspace, status)


def _resume(arguments: argparse.Namespace) -> None:
    workspace = _load_workspace(arguments)
    conn_string = str(workspace.raw_checkpoints_path)
    with SqliteSaver.from_conn_string(conn_string) as checkpointer:
        status = _coordinator(workspace, checkpointer).resume()
    _print_status("resume", workspace, status)


def _inspect(arguments: argparse.Namespace) -> None:
    workspace = _load_workspace(arguments)
    _print_json(workspace.history.document)


def _init(arguments: argparse.Namespace) -> None:
    _initialize_workspace(arguments)


def _initialize_workspace(arguments: argparse.Namespace) -> ExecutionWorkspace:
    _require_executor_model_configured()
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
        graph=PolicyGraph.load(arguments.policy_package),
        request=RunRequest(
            text=arguments.request_text,
            documents=documents,
            copy_user_docs=arguments.copy_user_docs,
        ),
        workspace_store_root=arguments.workspace_store_root,
        copy_graph_files=arguments.copy_graph_files,
        memory_format=arguments.memory_format,
    )
    _print_json(
        {
            "command": "init",
            "execution_id": workspace.execution_id,
            "status": "initialized",
            "workspace": str(workspace.root),
        }
    )
    return workspace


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
    workspace_root = arguments.workspace.resolve()
    return ExecutionWorkspace.load(
        workspace_root,
        graph=PolicyGraph.load(arguments.policy_package),
    )

def _coordinator(
    workspace: ExecutionWorkspace, checkpointer: SqliteSaver
) -> ExecutionCoordinator:
    tracking = load_tracking_settings()
    resolver = ModelResolver(load_agent_models(), load_aws_settings())
    model, model_id = resolver.resolve("executor")
    hook_model, hook_model_id = resolver.resolve("hook")

    return create_coordinator(
        workspace=workspace,
        model=model,
        checkpointer=checkpointer,
        model_id=model_id,
        hook_model=hook_model,
        hook_model_id=hook_model_id,
        profile_key=harness_profile_key(model),
        hook_profile_key=harness_profile_key(hook_model),
        model_resolver=resolver,
        tracking=tracking,
    )


def _require_executor_model_configured() -> None:
    """Fail fast if the executor agent has no provider/model configured.

    Validates via load_agent_models() so either bedrock (model_id) or
    sagemaker (endpoint_name) configurations pass.
    """

    try:
        load_agent_models()["executor"]
    except KeyError as error:
        raise AWSConfigurationError(
            "Agent model configuration requires [agents.executor]."
        ) from error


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
    print(
        json.dumps(
            document,
            indent=4,
            sort_keys=True,
            ensure_ascii=False,
        )
    )
