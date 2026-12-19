"""Reusable node-agent runtime shared across executor types."""

from collections.abc import Mapping, Sequence
from typing import Any, cast

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver

from executor.middleware.document import DocumentMiddleware
from provider import ModelHandle
from executor.agent import AGENT_BUILDERS
from executor.agent.deepagent.harness import harness_profile_key
from executor.node.node import NodeExecutionSpec
from executor.prompt import assemble_node_instruction
from executor.settings import (
    DEFAULT_EXECUTOR_TYPE,
    DEFAULT_MCP_CONFIG,
    NODE_RECURSION_LIMIT,
    ExecutorConfigurationError,
)
from executor.tool.tool_cache import ToolCache
from executor.tool.tool_utils import (
    ToolLoadError,
    attach_tool_config,
    enable_recoverable_arguments,
)
from provider.telemetry import UsageTotals
from executor.types import ExecutorType
from executor.workspace import ExecutionWorkspace

MAX_DOCUMENT_READS_PER_NODE = 1
MAX_DOCUMENT_READS_PER_SESSION = 10


class AgentConfigurationError(ValueError):
    """Raised when a node executor cannot be configured safely."""


class NodeExecutor:
    """Reuse stable executor resources across fresh node-agent attempts."""

    def __init__(
        self,
        *,
        workspace: ExecutionWorkspace,
        checkpointer: BaseCheckpointSaver[Any],
        additional_tool_list: list[BaseTool] = [],
        default_executor_agent_type: ExecutorType = DEFAULT_EXECUTOR_TYPE,
        recursion_limit: int = NODE_RECURSION_LIMIT,
    ) -> None:
        if default_executor_agent_type not in AGENT_BUILDERS:
            raise AgentConfigurationError(
                f"default_executor_agent_type must be one of {', '.join(AGENT_BUILDERS)}."
            )
        if isinstance(recursion_limit, bool) or not isinstance(recursion_limit, int) or recursion_limit < 1:
            raise AgentConfigurationError("recursion_limit must be a positive integer.")

        self.workspace = workspace
        self.checkpointer = checkpointer
        self.additional_tool_list = additional_tool_list
        self.default_executor_agent_type = default_executor_agent_type
        # Set by the coordinator before each resolution so a failed resolution
        # never reports the previous attempt's model.
        self.current_handle: ModelHandle | None = None
        self.recursion_limit = recursion_limit
        self.executor_prompt = workspace.executor_prompt_path.read_text(
            encoding="utf-8"
        )
        # Scratch space for each executor_type's build function to cache
        # whatever per-executor resources it needs (e.g. backends), keyed by
        # executor_type so nodes using different types never share state.
        self.builder_state: dict[str, dict[str, Any]] = {}
        # Shared across all node attempts in this session so the per-session
        # document-read cap spans the whole graph run.
        self._session_document_reads: dict[str, int] = {}
        # Shared by every node of the case, so each tool reference loads once.
        self._tool_cache = ToolCache(
            snapshot_root=workspace.source_root,
            mcp_config=DEFAULT_MCP_CONFIG
        )

    def _node_tools(self, node: NodeExecutionSpec) -> tuple[list[BaseTool], list[BaseTool]]:
        """Return the node's local and MCP tools, each carrying this node's config."""

        try:
            local_tools = self._tool_cache.local_tools(node.local_tool_references)
            mcp_tools = self._tool_cache.mcp_tools(node.mcp_tool_references)
        except (ToolLoadError, ExecutorConfigurationError) as error:
            raise AgentConfigurationError(str(error)) from error
        return (
            [
                attach_tool_config(tool, node.local_tool_configs[reference])
                for tool, reference in zip(local_tools, node.local_tool_references, strict=True)
            ],
            [
                attach_tool_config(tool, node.mcp_tool_configs[reference])
                for tool, reference in zip(mcp_tools, node.mcp_tool_references, strict=True)
            ],
        )

    @property
    def current_usage(self) -> UsageTotals | None:
        """Return usage collected for the current or latest attempt."""

        return self.current_handle.usage if self.current_handle is not None else None

    @property
    def current_agent_record(self) -> dict[str, Any] | None:
        """Return the resolved model attribution for the current or latest attempt."""

        if self.current_handle is None:
            return None
        return self.current_handle.metadata.model_dump(mode="json", exclude_none=True)

    def run_attempt(
        self,
        *,
        node: NodeExecutionSpec,
        attempt: int,
        handle: ModelHandle | None,
        messages: Sequence[Mapping[str, Any]],
    ) -> Any:
        """Create and invoke one fresh agent for a prepared node.

        `handle` stays fixed for every model turn and retry of this attempt. It
        may be None only for the model-free `no_llm` executor type.
        """

        if attempt < 1:
            raise AgentConfigurationError("attempt must be at least 1")
        agent_type = node.agent_type or self.default_executor_agent_type
        if agent_type not in AGENT_BUILDERS:
            raise AgentConfigurationError(
                f"Node {node.node_id!r} has unsupported agent_type "
                f"{agent_type!r}; must be one of {', '.join(AGENT_BUILDERS)}."
            )
        if handle is None and agent_type != ExecutorType.no_llm:
            raise AgentConfigurationError(
                f"Node {node.node_id!r} uses agent_type {agent_type!r} and needs a model handle."
            )
        self.current_handle = handle
        model = handle.model if handle is not None else None
        node_profile_key = harness_profile_key(model) if model is not None else None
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
        document_middleware = DocumentMiddleware(
            all_documents,
            session_reads=self._session_document_reads,
            max_per_node=MAX_DOCUMENT_READS_PER_NODE,
            max_per_session=MAX_DOCUMENT_READS_PER_SESSION,
        )
        local_tool_list, mcp_tool_list = self._node_tools(node)
        agent = AGENT_BUILDERS[agent_type](
            workspace=self.workspace,
            model=model,
            profile_key=node_profile_key,
            checkpointer=self.checkpointer,
            builder_state=self.builder_state.setdefault(agent_type, {}),
            node=node,
            tools=enable_recoverable_arguments([
                *local_tool_list,
                *mcp_tool_list,
                *self.additional_tool_list,
            ]),
            middleware=[document_middleware],
            system_prompt=system_prompt,
        )
        thread_id = f"{self.workspace.execution_id}:{node.node_id}:{attempt}"
        return agent.invoke(
            {"messages": [dict(message) for message in messages]},
            config={
                "recursion_limit": self.recursion_limit,
                "configurable": {"thread_id": thread_id},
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
