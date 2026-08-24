"""Command-line interface for validated policy graph executions."""

import argparse
import json
import mimetypes
import sqlite3
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, cast

from botocore.exceptions import BotoCoreError
from langchain_aws import ChatBedrockConverse
from langgraph.checkpoint.sqlite import SqliteSaver
from langchain_core.tools import BaseTool
from openai_codex import Codex, CodexError

from aws import (
    AWSConfigurationError,
    create_bedrock_client,
    load_aws_settings,
)
from codex import CodexAppServerChatModel
from executor.agent.deepagent import NodeExecutor
from executor.graph import PolicyGraph
from executor.hooks import HookExecutor
from executor.request import (
    RequestDocument,
    RunRequest,
)
from executor.runtime import ExecutionCoordinator
from executor.settings import (
    AgentConfigurationError,
    AgentModelSettings,
    ModelProvider,
    SUPPORTED_MODEL_PROVIDERS,
    load_agent_model_settings,
)
from executor.workspace import ExecutionWorkspace
from openrouter_client import create_openrouter_model

MODEL_PROVIDERS = tuple(sorted(SUPPORTED_MODEL_PROVIDERS))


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
        "--provider",
        choices=MODEL_PROVIDERS,
        default=None,
        help="Override the provider selected in config/agents.toml.",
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

    codex_check_parser = subparsers.add_parser(
        "codex-check",
        help="Check app-server authentication without running a model turn.",
    )
    codex_check_parser.set_defaults(handler=_codex_check)

    codex_login_parser = subparsers.add_parser(
        "codex-login",
        help="Authenticate app-server through ChatGPT device login.",
    )
    codex_login_parser.set_defaults(handler=_codex_login)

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
        if command in {"run", "resume"}:
            command_parser.add_argument(
                "--provider",
                choices=MODEL_PROVIDERS,
                default=None,
                help="Override the provider selected in config/agents.toml.",
            )
            command_parser.add_argument(
                "--record-model-calls",
                action="store_true",
                help=(
                    "Append minimal per-call usage to model-calls.jsonl."
                ),
            )
        command_parser.set_defaults(handler=handler)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Execute one CLI command and return its process exit code."""

    parser = build_parser()
    arguments = parser.parse_args(argv)
    try:
        arguments.handler(arguments)
    except (
        BotoCoreError,
        AgentConfigurationError,
        CodexError,
        OSError,
        RuntimeError,
        ValueError,
    ) as error:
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
    coordinator = _coordinator(
        workspace,
        arguments.provider,
        record_model_calls=arguments.record_model_calls,
    )
    try:
        status = coordinator.run()
    finally:
        _close_provider_models(coordinator)
    _print_status("run", workspace, status)


def _resume(arguments: argparse.Namespace) -> None:
    workspace = _load_workspace(arguments)
    coordinator = _coordinator(
        workspace,
        arguments.provider,
        record_model_calls=arguments.record_model_calls,
    )
    try:
        status = coordinator.resume()
    finally:
        _close_provider_models(coordinator)
    _print_status("resume", workspace, status)


def _inspect(arguments: argparse.Namespace) -> None:
    workspace = _load_workspace(arguments)
    _print_json(workspace.history.document)


def _init(arguments: argparse.Namespace) -> None:
    configuration = load_agent_model_settings()
    provider = arguments.provider or configuration.provider
    if provider == "aws":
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
        graph=PolicyGraph.load(arguments.policy_package),
        request=RunRequest(
            text=arguments.request_text,
            documents=documents,
            retain_documents=arguments.retain_documents,
        ),
        workspace_store_root=arguments.workspace_store_root,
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


def _codex_check(_: argparse.Namespace) -> None:
    with Codex() as client:
        account = client.account()
    _print_json(
        {
            "authenticated": account.account is not None,
            "provider": "codex-app-server",
            "requires_openai_auth": account.requires_openai_auth,
        }
    )


def _codex_login(_: argparse.Namespace) -> None:
    with Codex() as client:
        login = client.login_chatgpt_device_code()
        print(f"Open: {login.verification_url}")
        print(f"Code: {login.user_code}")
        print("Waiting for ChatGPT sign-in...", flush=True)
        login.wait()
        account = client.account(refresh_token=True)
    if account.account is None:
        raise RuntimeError("ChatGPT sign-in completed without an account.")
    _print_json(
        {
            "authenticated": True,
            "provider": "codex-app-server",
        }
    )


def _load_workspace(arguments: argparse.Namespace) -> ExecutionWorkspace:
    workspace_root = arguments.workspace.resolve()
    return ExecutionWorkspace.load(
        workspace_root,
        graph=PolicyGraph.load(arguments.policy_package),
    )


def _coordinator(
    workspace: ExecutionWorkspace,
    provider: str | None = None,
    *,
    record_model_calls: bool = False,
    tools: Sequence[BaseTool] = (),
    tool_names_by_node: Mapping[str, Sequence[str]] | None = None,
    executor_model: str | None = None,
    executor_reasoning_effort: str | None = None,
    full_policy: str | None = None,
) -> ExecutionCoordinator:
    if provider is not None and provider not in SUPPORTED_MODEL_PROVIDERS:
        raise ValueError(f"Unsupported model provider: {provider!r}.")
    configuration = load_agent_model_settings()
    try:
        executor_settings = configuration.agents["executor"]
    except KeyError as error:
        raise AgentConfigurationError(
            "Agent model configuration requires [agents.executor]."
        ) from error
    hook_settings = configuration.agents.get("hook", executor_settings)
    selected_provider = cast(
        ModelProvider,
        provider or configuration.provider,
    )

    bedrock_client: Any | None = None
    models: dict[tuple[str, str, str | None], Any] = {}

    def build_model(
        agent_settings: AgentModelSettings,
        model_override: str | None = None,
        reasoning_override: str | None = None,
    ) -> tuple[Any, str, str]:
        nonlocal bedrock_client
        model_name = model_override or agent_settings.model_for(selected_provider)
        if model_name is None:
            raise AgentConfigurationError(
                f"Selected provider {selected_provider!r} requires a model "
                "for every configured agent."
            )
        reasoning_effort = (
            reasoning_override
            if reasoning_override is not None
            else agent_settings.reasoning_for(selected_provider)
        )
        if selected_provider == "codex" and reasoning_effort is None:
            raise AgentConfigurationError(
                "Selected Codex provider requires a reasoning level for "
                "every configured agent."
            )
        key = (selected_provider, model_name, reasoning_effort)
        if key in models:
            model = models[key]
        elif selected_provider == "codex":
            model = CodexAppServerChatModel(
                model=model_name,
                reasoning_effort=reasoning_effort,
            )
            models[key] = model
        elif selected_provider in {"openrouter", "openrouter-haiku"}:
            model = create_openrouter_model(
                model_name,
                reasoning_effort,
                strict_tools=selected_provider != "openrouter-haiku",
            )
            models[key] = model
        else:
            if bedrock_client is None:
                bedrock_client = create_bedrock_client(load_aws_settings())
            model = ChatBedrockConverse(
                model=model_name,
                client=bedrock_client,
                bedrock_client=bedrock_client,
            )
            models[key] = model
        model_id = model_name
        if selected_provider == "codex":
            profile_key = "codex-app-server"
        elif selected_provider == "openrouter":
            profile_key = "openrouter"
        elif selected_provider == "openrouter-haiku":
            profile_key = "openrouter-haiku"
        else:
            profile_key = "amazon_bedrock"
        return model, model_id, profile_key

    model, model_id, profile_key = build_model(
        executor_settings,
        executor_model,
        executor_reasoning_effort,
    )
    hook_model, hook_model_id, hook_profile_key = build_model(hook_settings)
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
        profile_key=profile_key,
        checkpointer=checkpointer,
        reasoning_effort=executor_settings.reasoning_for(selected_provider),
        record_model_calls=record_model_calls,
        full_policy=full_policy,
        tools=tools,
        tool_names_by_node=tool_names_by_node,
    )
    hook = HookExecutor(
        workspace=workspace,
        model=hook_model,
        model_id=hook_model_id,
        profile_key=hook_profile_key,
        checkpointer=checkpointer,
        reasoning_effort=hook_settings.reasoning_for(selected_provider),
        record_model_calls=record_model_calls,
    )
    return ExecutionCoordinator(
        workspace=workspace,
        executor=executor,
        hook=hook,
    )


def _close_provider_models(coordinator: ExecutionCoordinator) -> None:
    models = {
        id(coordinator.executor.model): coordinator.executor.model,
        id(coordinator.hook.model): coordinator.hook.model,
    }
    for model in models.values():
        close = getattr(model, "close", None)
        if callable(close):
            close()


def _executor_model_id() -> str:
    model_id = _configured_executor_model_id()
    if model_id is None:
        raise AWSConfigurationError("Agent 'executor' requires a model_id.")
    return model_id


def _configured_executor_model_id() -> str | None:
    try:
        model_id = load_agent_model_settings().agents[
            "executor"
        ].model_for("aws")
    except KeyError as error:
        raise AgentConfigurationError(
            "Agent model configuration requires [agents.executor]."
        ) from error
    return model_id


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
    print(json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False))
