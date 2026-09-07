"""Reusable Deep Agents runtime for isolated node attempts."""

from collections.abc import Mapping, Sequence
from typing import Any

from deepagents import (
    FilesystemPermission,
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    create_deep_agent,
    register_harness_profile,
)
from deepagents.backends import CompositeBackend
from deepagents.backends.filesystem import FilesystemBackend
from deepagents.backends.protocol import BackendProtocol, FileInfo, LsResult
from langchain.agents.structured_output import ToolStrategy
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langchain_core.language_models import BaseChatModel

from executor.agent.permissions import (
    DEFAULT_SKILLS_PATH,
    filesystem_permissions,
)
from executor.node import NodeExecutionSpec
from executor.prompt import assemble_node_instruction
from executor.request import request_document_tools
from executor.usage import Usage, UsageCallback
from executor.workspace import ExecutionWorkspace


NODE_RECURSION_LIMIT = 50
EXCLUDED_NODE_TOOLS = frozenset({"execute", "ls", "glob", "grep"})

MAX_DOCUMENT_READS_PER_NODE = 1
MAX_DOCUMENT_READS_PER_SESSION = 10


class DeepAgentConfigurationError(ValueError):
    """Raised when a bounded node agent cannot be configured safely."""


class SkillsIndex(BackendProtocol):
    """Expose only selected skill directory names."""

    def __init__(self, names: Sequence[str]) -> None:
        self.names = tuple(names)

    def ls(self, path: str) -> LsResult:
        if path not in {"", "/"}:
            return LsResult(error=f"Unselected skill path: {path}")
        entries = [
            FileInfo(
                path=f"/{name}/",
                is_dir=True,
                size=0,
                modified_at="",
            )
            for name in self.names
        ]
        return LsResult(entries=entries)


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
    ) -> None:
        if not isinstance(model, BaseChatModel):
            raise DeepAgentConfigurationError(
                "model must be a BaseChatModel."
            )
        if not isinstance(profile_key, str) or not profile_key.strip():
            raise DeepAgentConfigurationError(
                "profile_key must be a non-empty string."
            )
        profile_key = profile_key.strip()
        register_harness_profile(
            profile_key,
            HarnessProfile(
                excluded_tools=EXCLUDED_NODE_TOOLS,
                general_purpose_subagent=GeneralPurposeSubagentProfile(
                    enabled=False
                ),
            ),
        )

        self.workspace = workspace
        self.model = model
        self.model_id = model_id.strip() if model_id else type(model).__name__
        self.checkpointer = checkpointer
        self.additional_tool_list = additional_tool_list
        self.executor_prompt = workspace.executor_prompt_path.read_text(
            encoding="utf-8"
        )
        self.workspace_backend = FilesystemBackend(
            root_dir=workspace.root,
            virtual_mode=True,
        )
        self.memory_sources = [
            "/" + workspace.memory_path.relative_to(workspace.root).as_posix()
        ]
        self._node_resources: dict[
            str,
            tuple[
                BackendProtocol,
                list[FilesystemPermission],
                list[str] | None,
            ],
        ] = {}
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
        """Create and invoke one fresh Deep Agent for a prepared node."""

        if attempt < 1:
            raise DeepAgentConfigurationError("attempt must be at least 1")
        self.workspace.require_request_documents()
        request_paths = [
            item["path"] for item in self.workspace.list_request_documents()
        ]
        resource_paths = [
            item["path"] for item in self.workspace.list_resources()
        ]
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
        backend, permissions, skills = self._resources_for(node)
        self._usage_callback = UsageCallback()
        agent = create_deep_agent(
            model=self.model,
            tools=[
                *request_document_tools(
                    self.workspace.request_documents,
                    session_reads=self._session_document_reads,
                    max_per_node=MAX_DOCUMENT_READS_PER_NODE,
                    max_per_session=MAX_DOCUMENT_READS_PER_SESSION,
                ),
                *self.additional_tool_list,
            ],
            subagents=[],
            system_prompt=system_prompt,
            memory=self.memory_sources,
            backend=backend,
            permissions=permissions,
            skills=skills,
            # Force tool-calling structured output; Bedrock's native
            # outputConfig is rejected by some models (e.g. Claude Sonnet).
            response_format=ToolStrategy(node.result_model),
            checkpointer=self.checkpointer,
        )
        thread_id = f"{self.workspace.execution_id}:{node.node_id}:{attempt}"
        return agent.invoke(
            {"messages": [dict(message) for message in messages]},
            config={
                "recursion_limit": NODE_RECURSION_LIMIT,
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

    def _resources_for(
        self,
        node: NodeExecutionSpec,
    ) -> tuple[
        BackendProtocol,
        list[FilesystemPermission],
        list[str] | None,
    ]:
        if node.node_id in self._node_resources:
            return self._node_resources[node.node_id]

        selected_skills = {name: self.workspace.skills[name] for name in node.skill_names}

        if not selected_skills:
            resources = (
                self.workspace_backend,
                filesystem_permissions(self.workspace),
                None,
            )
            self._node_resources[node.node_id] = resources
            return resources

        routes: dict[str, BackendProtocol] = {
            f"{DEFAULT_SKILLS_PATH}/": SkillsIndex(
                tuple(selected_skills)
            )
        }
        for name, directory in selected_skills.items():
            routes[f"{DEFAULT_SKILLS_PATH}/{name}/"] = FilesystemBackend(
                root_dir=directory,
                virtual_mode=True,
            )
        resources = (
            CompositeBackend(default=self.workspace_backend, routes=routes),
            filesystem_permissions(
                self.workspace,
                skill_names=tuple(selected_skills),
            ),
            [DEFAULT_SKILLS_PATH],
        )
        self._node_resources[node.node_id] = resources
        return resources
