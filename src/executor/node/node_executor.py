"""Reusable node-agent runtime shared across executor types."""

from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver

from executor.middleware.document import DocumentMiddleware
from provider.aws_service import ModelResolver, harness_profile_key
from executor.agent import AGENT_BUILDERS
from executor.node.node import NodeExecutionSpec
from executor.prompt import assemble_node_instruction
from executor.settings import DEFAULT_EXECUTOR_TYPE, NODE_RECURSION_LIMIT
from executor.tool.tool import ToolLoadError, enable_recoverable_arguments, load_tool
from executor.telemetry.usage import Usage, UsageCallback
from executor.types import ExecutorType
from executor.workspace import ExecutionWorkspace

MAX_DOCUMENT_READS_PER_NODE = 1
MAX_DOCUMENT_READS_PER_SESSION = 10

# Model profile key used for nodes that do not set their own model_profile.
DEFAULT_MODEL_PROFILE = "executor"


class AgentConfigurationError(ValueError):
    """Raised when a node executor cannot be configured safely."""


def load_node_tools(
    snapshot_root: Path,
    references: Sequence[str],
) -> list[BaseTool]:
    """Load configured node tool objects from audited overlay source files."""

    tools: list[BaseTool] = []
    for reference in references:
        path_text, _, symbol = reference.rpartition(":")
        load_reference = f"{snapshot_root / path_text}:{symbol}"
        try:
            tools.append(load_tool(load_reference))
        except ToolLoadError as error:
            raise AgentConfigurationError(str(error)) from error
    return tools


class NodeExecutor:
    """Reuse stable executor resources across fresh node-agent attempts."""

    def __init__(
        self,
        *,
        workspace: ExecutionWorkspace,
        model: BaseChatModel,
        model_id: str | None = None,
        profile_key: str,
        checkpointer: BaseCheckpointSaver[Any],
        additional_tool_list: list[BaseTool] = [],
        default_executor_agent_type: ExecutorType = DEFAULT_EXECUTOR_TYPE,
        model_resolver: ModelResolver | None = None,
        recursion_limit: int = NODE_RECURSION_LIMIT,
    ) -> None:
        if not isinstance(model, BaseChatModel):
            raise AgentConfigurationError(
                "model must be a BaseChatModel."
            )
        if not isinstance(profile_key, str) or not profile_key.strip():
            raise AgentConfigurationError(
                "profile_key must be a non-empty string."
            )
        if default_executor_agent_type not in AGENT_BUILDERS:
            raise AgentConfigurationError(
                f"default_executor_agent_type must be one of {tuple(AGENT_BUILDERS)}."
            )
        if isinstance(recursion_limit, bool) or not isinstance(recursion_limit, int) or recursion_limit < 1:
            raise AgentConfigurationError("recursion_limit must be a positive integer.")

        self.workspace = workspace
        self.model = model
        self.model_id = model_id.strip() if model_id else type(model).__name__
        self.profile_key = profile_key.strip()
        self.checkpointer = checkpointer
        self.additional_tool_list = additional_tool_list
        self.default_executor_agent_type = default_executor_agent_type
        self.model_resolver = model_resolver
        self._current_model_id = self.model_id
        self._current_model: BaseChatModel = self.model
        self.recursion_limit = recursion_limit
        self.executor_prompt = workspace.executor_prompt_path.read_text(
            encoding="utf-8"
        )
        # Scratch space for each executor_type's build function to cache
        # whatever per-executor resources it needs (e.g. backends), keyed by
        # executor_type so nodes using different types never share state.
        self.builder_state: dict[str, dict[str, Any]] = {}
        self._usage_callback: UsageCallback | None = None
        # Shared across all node attempts in this session so the per-session
        # document-read cap spans the whole graph run.
        self._session_document_reads: dict[str, int] = {}

    @property
    def current_usage(self) -> Usage | None:
        """Return usage collected for the current or latest attempt."""

        if self._usage_callback is None:
            return None
        return self._usage_callback.snapshot()

    @property
    def current_model_id(self) -> str:
        """Return the model identifier used by the current or latest attempt."""

        return self._current_model_id

    @property
    def current_model(self) -> BaseChatModel:
        """Return the model instance used by the current or latest attempt."""

        return self._current_model

    def _resolve_model(
        self, node: NodeExecutionSpec
    ) -> tuple[BaseChatModel, str, str]:
        """Select the model and matching harness profile key for one node.

        Using the resolver when configured. The harness profile key is
        derived from the resolved model's own provider so a node's
        `HarnessProfile` registration always matches whichever model (Bedrock
        or SageMaker) actually ran the node.
        """

        if self.model_resolver is not None:
            model, model_id = self.model_resolver.resolve(
                node.model_profile or DEFAULT_MODEL_PROFILE
            )
            return model, model_id, harness_profile_key(model)
        if node.model_profile is not None:
            raise AgentConfigurationError(
                f"Node {node.node_id!r} sets model_profile {node.model_profile!r} "
                "but no model_resolver is configured."
            )
        return self.model, self.model_id, self.profile_key

    def run_attempt(
        self,
        *,
        node: NodeExecutionSpec,
        attempt: int,
        messages: Sequence[Mapping[str, Any]],
    ) -> Any:
        """Create and invoke one fresh agent for a prepared node."""

        if attempt < 1:
            raise AgentConfigurationError("attempt must be at least 1")
        agent_type = node.agent_type or self.default_executor_agent_type
        if agent_type not in AGENT_BUILDERS:
            raise AgentConfigurationError(
                f"Node {node.node_id!r} has unsupported agent_type "
                f"{agent_type!r}; must be one of {tuple(AGENT_BUILDERS)}."
            )
        model, self._current_model_id, node_profile_key = self._resolve_model(node)
        self._current_model = model
        self.workspace.require_request_documents()
        resource_documents = self.workspace.resource_documents()
        all_documents = (*self.workspace.request_documents, *resource_documents)
        request_paths = [document.reference for document in self.workspace.request_documents]
        resource_paths = [document.reference for document in resource_documents]
        node_instruction = assemble_node_instruction(
            node_id=node.node_id,
            attempt=attempt,
            node=node.node,
            graph_guidance=node.graph_guidance,
            node_guidance=node.node_guidance,
            request_documents=request_paths,
            resources=resource_paths,
            output_schema=node.output_schema,
        )
        system_prompt = (
            f"{self.executor_prompt.rstrip()}\n\n"
            f"{node_instruction.lstrip()}"
        )
        self._usage_callback = UsageCallback()
        document_middleware = DocumentMiddleware(
            all_documents,
            session_reads=self._session_document_reads,
            max_per_node=MAX_DOCUMENT_READS_PER_NODE,
            max_per_session=MAX_DOCUMENT_READS_PER_SESSION,
        )
        node_tool_list = load_node_tools(
            self.workspace.source_root, node.tool_references
        )
        agent = AGENT_BUILDERS[agent_type](
            workspace=self.workspace,
            model=model,
            profile_key=node_profile_key,
            checkpointer=self.checkpointer,
            builder_state=self.builder_state.setdefault(agent_type, {}),
            node=node,
            tools=enable_recoverable_arguments([
                *node_tool_list,
                *self.additional_tool_list,
            ]),
            middleware=[document_middleware],
            system_prompt=system_prompt,
        )
        thread_id = f"{self.workspace.execution_id}:{node.node_id}:{attempt}"
        request_scope = nullcontext()
        if node_profile_key == "openrouter":
            from provider.openrouter_provider import BenchmarkChatOpenRouter

            if isinstance(model, BenchmarkChatOpenRouter):
                request_scope = model.node_scope(f"{self.workspace.root}:{node.node_id}")
        with request_scope:
            return agent.invoke(
                {"messages": [dict(message) for message in messages]},
                config={
                    "recursion_limit": self.recursion_limit,
                    "configurable": {"thread_id": thread_id},
                    "callbacks": [self._usage_callback],
                },
            )

    def has_attempt_checkpoint(self, node_id: str, attempt: int) -> bool:
        """Return whether one Deep Agent attempt persisted a checkpoint."""

        config: RunnableConfig = {
            "configurable": {
                "thread_id": (
                    f"{self.workspace.execution_id}:{node_id}:{attempt}"
                )
            }
        }
        return next(self.checkpointer.list(config, limit=1), None) is not None

    def latest_attempt_messages(self, node_id: str, attempt: int) -> list[Any]:
        """Return the last checkpointed messages for one node attempt.

        Recovers in-progress message history from the checkpointer (e.g.
        after a raised exception such as a recursion-limit failure, where
        the agent invocation never returns its own message history).
        """

        config: RunnableConfig = {
            "configurable": {
                "thread_id": (
                    f"{self.workspace.execution_id}:{node_id}:{attempt}"
                )
            }
        }
        checkpoints = list(self.checkpointer.list(config))
        if not checkpoints:
            return []
        messages = checkpoints[0].checkpoint.get(
            "channel_values", {}
        ).get("messages")
        if messages:
            return list(messages)

        recovered: list[Any] = []
        for checkpoint_tuple in reversed(checkpoints):
            for _, channel, value in checkpoint_tuple.pending_writes or ():
                if channel != "messages":
                    continue
                if isinstance(value, list):
                    recovered.extend(cast(list[Any], value))
                else:
                    recovered.append(value)
        return recovered
