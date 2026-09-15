"""Reusable node-agent runtime shared across executor types."""

import importlib.util
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver

from executor.agent import AGENT_BUILDERS, DEFAULT_EXECUTOR_TYPE, ExecutorType
from executor.node import NodeExecutionSpec
from executor.prompt import assemble_node_instruction
from executor.request import request_document_tools
from executor.usage import Usage, UsageCallback
from executor.workspace import ExecutionWorkspace

NODE_RECURSION_LIMIT = 80

MAX_DOCUMENT_READS_PER_NODE = 1
MAX_DOCUMENT_READS_PER_SESSION = 10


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
        path = snapshot_root / Path(*path_text.split("/"))
        if not path.is_file():
            raise AgentConfigurationError(
                f"Tool source does not exist in the audit snapshot: {path_text}"
            )
        module_name = f"_executor_tool_{symbol}"
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            raise AgentConfigurationError(f"Cannot load tool module: {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        candidate = getattr(module, symbol, None)
        if not isinstance(candidate, BaseTool):
            raise AgentConfigurationError(
                f"Tool reference must name a BaseTool instance: {reference}"
            )
        tools.append(candidate)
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
        recursion_limit: int = NODE_RECURSION_LIMIT,
    ) -> None:
        """Configure a positive LangGraph step limit applied afresh to each node attempt."""
        if isinstance(recursion_limit, bool) or not isinstance(recursion_limit, int) or recursion_limit < 1:
            raise AgentConfigurationError("recursion_limit must be a positive integer.")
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

        self.workspace = workspace
        self.model = model
        self.model_id = model_id.strip() if model_id else type(model).__name__
        self.profile_key = profile_key.strip()
        self.checkpointer = checkpointer
        self.additional_tool_list = additional_tool_list
        self.default_executor_agent_type = default_executor_agent_type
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
        node_tools = load_node_tools(
            self.workspace.audit_directory, node.tool_references
        )
        agent = AGENT_BUILDERS[agent_type](
            workspace=self.workspace,
            model=self.model,
            profile_key=self.profile_key,
            checkpointer=self.checkpointer,
            builder_state=self.builder_state.setdefault(agent_type, {}),
            node=node,
            tools=[
                *request_document_tools(
                    all_documents,
                    session_reads=self._session_document_reads,
                    max_per_node=MAX_DOCUMENT_READS_PER_NODE,
                    max_per_session=MAX_DOCUMENT_READS_PER_SESSION,
                ),
                *node_tools,
                *self.additional_tool_list,
            ],
            system_prompt=system_prompt,
        )
        thread_id = f"{self.workspace.execution_id}:{node.node_id}:{attempt}"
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

        config = {
            "configurable": {
                "thread_id": (
                    f"{self.workspace.execution_id}:{node_id}:{attempt}"
                )
            }
        }
        return next(self.checkpointer.list(config, limit=1), None) is not None
