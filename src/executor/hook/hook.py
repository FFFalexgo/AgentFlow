"""Human-authored lifecycle hook contracts and execution helpers."""

import base64
import mimetypes
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Annotated, Any, Optional

from deepagents import (
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    create_deep_agent,
    register_harness_profile,
)
from deepagents.backends import CompositeBackend
from deepagents.backends.filesystem import FilesystemBackend
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langchain.agents.middleware.types import AgentMiddleware
from langgraph.checkpoint.base import BaseCheckpointSaver
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from executor.middleware.document import DocumentMiddleware
from executor.middleware.memory import ExecutorMemoryMiddleware, MemoryDocumentUpdate
from executor.agent.deepagent.permissions import filesystem_permissions
from executor.agent.deepagent.skills_index import SkillsIndex

from executor.settings import DEFAULT_SKILLS_PATH, EXCLUDED_HARNESS_TOOLS
from executor.tool.tool import enable_recoverable_arguments
from executor.telemetry.usage import Usage, UsageCallback
from executor.types import HookPhase
from executor.utils import format_hook_id
from executor.validation import validate_relative_path
from executor.workspace import ExecutionWorkspace, SAFE_PATH_SEGMENT

MAX_HOOK_ATTACHMENTS = 10
MAX_HOOK_ATTACHMENT_BYTES = 20 * 1024 * 1024


SummaryText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=10_000,
    ),
]


class HookError(RuntimeError):
    """Raised when a lifecycle hook cannot be loaded or executed safely."""


class HookResult(BaseModel):
    """Validated result returned by one lifecycle hook attempt."""

    model_config = ConfigDict(extra="forbid")

    summary: SummaryText = Field(
        description="Prose account of what this hook attempt did."
    )
    memory: Optional[MemoryDocumentUpdate] = Field(
        default=None,
        description=(
            "Execution-memory changes this hook wants persisted, or null to "
            "leave memory unchanged. Record captured values against the "
            "predefined variables the graph declares; this is the only way "
            "to change memory."
        ),
    )


class Hook(ABC):
    """Shared base for graph-level and node-level lifecycle hooks."""

    def __init__(
        self,
        *,
        phase: HookPhase,
        workspace: ExecutionWorkspace,
        attempt: int,
        model: BaseChatModel | None = None,
        model_id: str | None = None,
        profile_key: str | None = None,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
    ) -> None:
        self.phase = phase
        self.workspace = workspace
        self.hook_attempt = attempt
        self.model = model
        self.model_id = (
            model_id.strip()
            if model_id
            else (type(model).__name__ if model is not None else None)
        )
        self.profile_key = profile_key.strip() if profile_key else None
        self.checkpointer = checkpointer
        self._agent_invoked = False
        self._usage_callback: UsageCallback | None = None
        self._raw_messages: list[Any] = []

    @property
    def hook_id(self) -> str:
        """Return the identity of this hook slot within the execution."""

        return format_hook_id(self.phase, None)

    @property
    def agent_invoked(self) -> bool:
        """Return whether this attempt invoked its optional Deep Agent."""

        return self._agent_invoked

    @property
    def current_usage(self) -> Usage | None:
        """Return usage collected by this hook's agent invocation."""

        if self._usage_callback is None:
            return None
        return self._usage_callback.snapshot()

    @property
    def raw_messages(self) -> list[Any]:
        """Return raw messages from agent invocation for trajectory building."""

        return self._raw_messages

    @abstractmethod
    def attempt(self) -> HookResult:
        """Execute one hook attempt and return requested state changes."""

    def invoke_agent(
        self,
        instruction: str,
        *,
        resource_paths: Sequence[str] = (),
        include_request: bool = False,
        tools: Sequence[BaseTool] = (),
        skills: Sequence[str] = (),
    ) -> HookResult:
        """Invoke one bounded Deep Agent for this hook attempt."""

        if self._agent_invoked:
            raise HookError("A hook attempt may invoke its agent only once.")
        if (
            self.model is None
            or self.profile_key is None
            or self.checkpointer is None
        ):
            raise HookError("Hook agent resources are not configured.")
        if not instruction.strip():
            raise HookError("Hook agent instruction must be non-empty.")
        if isinstance(tools, (str, bytes)):
            raise HookError("tools must be a sequence of tool objects")
        if any(not isinstance(tool, BaseTool) for tool in tools):
            raise HookError("Hook tools must be BaseTool instances")
        if isinstance(skills, str):
            raise HookError("skills must be a sequence of skill names")
        if not isinstance(include_request, bool):
            raise HookError("include_request must be a boolean")
        if include_request:
            self.workspace.require_request_documents()

        selected_skills: dict[str, Path] = {}
        for name in skills:
            if not isinstance(name, str) or not SAFE_PATH_SEGMENT.fullmatch(name):
                raise HookError(f"Invalid hook skill name: {name!r}")
            if name in selected_skills:
                continue
            directory = self.workspace.skills.get(name)
            if directory is None:
                raise HookError(f"Hook skill does not exist: {name!r}")
            selected_skills[name] = directory

        register_harness_profile(
            self.profile_key,
            HarnessProfile(
                excluded_tools=EXCLUDED_HARNESS_TOOLS,
                general_purpose_subagent=GeneralPurposeSubagentProfile(
                    enabled=False
                ),
            ),
        )
        content: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": "Execute the configured lifecycle hook.",
            },
            *self._resource_blocks(resource_paths),
        ]
        system_prompt = (
            "# Lifecycle Hook Execution\n\n"
            "Execute only this lifecycle hook. Read workspace evidence as "
            "needed, do not write workspace files directly, and return any "
            "memory changes through the memory field of the structured "
            "HookResult. Record captured values against the predefined "
            "variables the graph declares; you cannot add, rename, or remove "
            "a predefined variable.\n\n"
            f"## Hook instruction\n\n{instruction.strip()}\n"
        )
        self._usage_callback = UsageCallback()
        workspace_backend = FilesystemBackend(
            root_dir=self.workspace.root,
            virtual_mode=True,
        )
        backend = workspace_backend
        agent_skills: list[str] | None = None
        if selected_skills:
            routes = {
                f"{DEFAULT_SKILLS_PATH}/": SkillsIndex(tuple(selected_skills)),
                **{
                    f"{DEFAULT_SKILLS_PATH}/{name}/": FilesystemBackend(
                        root_dir=directory,
                        virtual_mode=True,
                    )
                    for name, directory in selected_skills.items()
                },
            }
            backend = CompositeBackend(
                default=workspace_backend,
                routes=routes,
            )
            agent_skills = [DEFAULT_SKILLS_PATH]

        # Use ExecutorMemoryMiddleware rather than `memory = [memory.md]`
        middleware: list[AgentMiddleware] = [ExecutorMemoryMiddleware(self.workspace.memory_store)]
        if include_request:
            document_middleware = DocumentMiddleware(
                self.workspace.request_documents,
                max_per_node=None,
                max_per_session=None,
            )
            middleware.append(document_middleware)

        agent = create_deep_agent(
            model=self.model,
            tools=enable_recoverable_arguments(list(tools)),
            subagents=[],
            system_prompt=system_prompt,
            middleware=middleware,
            backend=backend,
            permissions=filesystem_permissions(
                self.workspace,
                skill_names=tuple(selected_skills),
            ),
            skills=agent_skills,
            response_format=ToolStrategy(HookResult),
            checkpointer=self.checkpointer,
        )
        self._agent_invoked = True
        thread_id = (
            f"{self.workspace.execution_id}:{self.hook_id}:{self.hook_attempt}"
        )
        try:
            raw = agent.invoke(
                {
                    "messages": [
                        {
                            "role": "user",
                            "content": content,
                        }
                    ]
                },
                config={
                    "configurable": {"thread_id": thread_id},
                    "callbacks": [self._usage_callback],
                },
            )
        except Exception:
            # The exception itself rarely carries message history (e.g.
            # GraphRecursionError does not), so recover it from the
            # checkpointer's last persisted state for this attempt.
            self._raw_messages = self._checkpointed_messages(thread_id)
            raise
        if not isinstance(raw, Mapping):
            raise HookError("Hook agent response must be a mapping.")

        # Store raw messages for trajectory construction
        self._raw_messages = (
            raw.get("messages", []) if isinstance(raw, Mapping) else []
        )

        try:
            return HookResult.model_validate(raw["structured_response"])
        except (KeyError, TypeError, ValueError) as error:
            raise HookError(f"Invalid hook agent response: {error}") from error

    def _checkpointed_messages(self, thread_id: str) -> list[Any]:
        """Return the last checkpointed messages for one agent thread."""

        if self.checkpointer is None:
            return []
        config = {"configurable": {"thread_id": thread_id}}
        checkpoint_tuple = next(self.checkpointer.list(config, limit=1), None)
        if checkpoint_tuple is None:
            return []
        return list(
            checkpoint_tuple.checkpoint.get("channel_values", {}).get(
                "messages", []
            )
        )

    def _resource_blocks(
        self,
        resource_paths: Sequence[str],
    ) -> list[dict[str, Any]]:
        if len(resource_paths) > MAX_HOOK_ATTACHMENTS:
            raise HookError(f"resources must contain at most {MAX_HOOK_ATTACHMENTS} paths")

        blocks: list[dict[str, Any]] = []
        total_bytes = 0
        resource_sizes = {
            item["path"]: item["size"]
            for item in self.workspace.list_resources()
        }
        for reference in resource_paths:
            relative = validate_relative_path(reference)
            if reference not in resource_sizes:
                raise HookError(f"Workspace resource does not exist: {reference}")
            total_bytes += resource_sizes[reference]
            if total_bytes > MAX_HOOK_ATTACHMENT_BYTES:
                raise HookError(
                    "Hook resources exceed the 20 MiB total limit."
                )
            data = self.workspace.read_resource(
                reference,
                limit=max(1, resource_sizes[reference]),
            )
            mime_type = mimetypes.guess_type(reference)[0]
            if mime_type is None:
                raise HookError(f"Cannot determine resource type: {reference}")
            media_type = mime_type.partition("/")[0]
            block_type = (
                media_type if media_type in {"image", "video"} else "file"
            )
            block = {
                "type": block_type,
                "base64": base64.b64encode(data).decode("ascii"),
                "mime_type": mime_type,
            }
            if block_type == "file":
                block["filename"] = relative.name
            blocks.append(block)
        return blocks


class GraphHook(Hook):
    """Base class for a hook that runs once before or after the graph."""


class NodeHook(Hook):
    """Base class for a hook that runs before or after one graph node."""

    def __init__(
        self,
        *,
        node_id: str,
        node_attempt: int | None = None,
        node_result: Mapping[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.node_id = node_id
        self.node_attempt = node_attempt
        self.node_result = node_result

    @property
    def hook_id(self) -> str:
        return format_hook_id(self.phase, self.node_id)
