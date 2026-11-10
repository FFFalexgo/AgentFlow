"""Human-authored lifecycle hook contracts and execution helpers."""

import base64
import mimetypes
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Annotated, Any, Literal, Optional

from deepagents import (
    create_deep_agent,
)
from deepagents.backends import CompositeBackend
from deepagents.backends.filesystem import FilesystemBackend
from langchain.agents.structured_output import ToolStrategy
from langchain_core.messages import BaseMessage
from langchain_core.tools import BaseTool
from langchain.agents.middleware.types import AgentMiddleware
from langgraph.checkpoint.base import BaseCheckpointSaver
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, create_model
from provider import ModelHandle, ModelSelection, ProviderSession

from executor.middleware.document import DocumentMiddleware
from executor.middleware.memory import ExecutorMemoryMiddleware, MemoryDocumentUpdate
from executor.agent.deepagent.harness import (
    EXECUTOR_HARNESS, harness_profile_key, register_harness_profile,
)
from executor.agent.deepagent.permissions import filesystem_permissions
from executor.agent.deepagent.skills_index import SkillsIndex

from executor.settings import DEFAULT_SKILLS_PATH
from executor.tool.tool_utils import enable_recoverable_arguments
from provider.telemetry import UsageTotals
from executor.types import ExecutorType, HookPhase
from executor.utils import format_hook_id, json_schema_to_pydantic_type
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


class HookResultWithDecision(HookResult):
    """Hook result that also selects the branch of the decide node it feeds.

    Only a no_llm decide node's pre_node hook may set `decision`; any other hook fails the attempt.
    """

    decision: Optional[str] = Field(
        default=None,
        description=(
            "Branch name for the decide node this hook feeds, or null when "
            "the node is not a decide node."
        ),
    )


def build_hook_result_model(
    hook_id: str,
    decision_choices: Sequence[str] | None,
    output_schema: dict[str, Any] | None = None,
) -> type[HookResult]:
    """Return the result model for one hook slot.

    Pass decision_choices only for a no_llm decide node's pre_node hook; its `decision` is limited to those branch names.
    Pass output_schema only for a no_llm node's pre_node hook; it makes `structured_result` required and typed, as build_node_result_model does for nodes.
    """
    if not decision_choices and output_schema is None:
        return HookResult
    stem = hook_id.replace(".", "_")
    overrides: dict[str, Any] = {}
    if decision_choices:
        overrides["decision"] = (
            Literal[tuple(decision_choices)] | None,
            Field(
                default=None,
                description="Branch name of this decide node's branches, or null.",
            ),
        )
    if output_schema is not None:
        overrides["structured_result"] = (
            json_schema_to_pydantic_type(output_schema, f"{stem}_structured"),
            Field(
                description=(
                    "Required domain payload matching this hook's output schema. "
                    "Set it as the top-level structured_result field alongside "
                    "summary; never encode it inside summary."
                )
            ),
        )
    return create_model(
        "Hook_Result_" + stem,
        __base__=HookResultWithDecision,
        **overrides,
    )


class Hook(ABC):
    """Shared base for graph-level and node-level lifecycle hooks."""

    def __init__(
        self,
        *,
        phase: HookPhase,
        workspace: ExecutionWorkspace,
        attempt: int,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
        provider_session: ProviderSession | None = None,
    ) -> None:
        self.phase = phase
        self.workspace = workspace
        self.hook_attempt = attempt
        self.checkpointer = checkpointer
        self.provider_session = provider_session
        self._agent_invoked = False
        self._handle: ModelHandle | None = None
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
    def current_usage(self) -> UsageTotals | None:
        """Return usage collected by this hook's agent invocation."""

        if self._handle is None:
            return None
        return self._handle.usage

    @property
    def raw_messages(self) -> list[Any]:
        """Return raw messages from agent invocation for trajectory building."""

        return self._raw_messages

    @property
    def agent_record(self) -> dict[str, Any] | None:
        """Return the resolved model independently of trajectory tracking."""

        if self._handle is None:
            return None
        return self._handle.metadata.model_dump(mode="json", exclude_none=True)

    @abstractmethod
    def attempt(self) -> HookResult:
        """Execute one hook attempt and return requested state changes."""

    def invoke_base_model(
        self,
        messages: Sequence[BaseMessage],
        output_schema: type[BaseModel],
        *,
        model_profile: str = "hook",
        max_attempts: int = 1,
        validate: Callable[[Any, bool], Any] | None = None,
    ) -> Any:
        """Call the profile's model directly, without an agent, for structured output.

        The model is forced to call one tool named after `output_schema` (a
        Pydantic model, whose JSON schema defines the tool parameters), and the
        tool-call arguments are validated into an instance of it. A missing tool
        call, arguments failing validation, or an exception from `validate`
        fails the attempt and retries with 1s, 2s, 4s... backoff, up to
        `max_attempts` calls. `validate(instance, is_last_attempt)` may check or
        transform the instance and returns the final result; without it the
        instance is returned. Shares the once-per-attempt limit with
        `invoke_agent`; every model call is recorded as this hook attempt's
        attribution and usage.
        """

        if self._agent_invoked:
            raise HookError("A hook attempt may use its model only once.")
        if not isinstance(model_profile, str) or not model_profile.strip():
            raise HookError("model_profile must be a nonempty profile name.")
        if not (isinstance(output_schema, type) and issubclass(output_schema, BaseModel)):
            raise HookError("output_schema must be a Pydantic model class.")
        if not isinstance(max_attempts, int) or max_attempts < 1:
            raise HookError("max_attempts must be a positive integer.")
        if self.provider_session is None:
            raise HookError("Hook model resources are not configured.")
        self._handle = self._resolve_handle(model_profile)
        self._agent_invoked = True
        tool_name = output_schema.__name__
        tool_spec = {
            "type": "function",
            "function": {
                "name": tool_name,
                "description": (output_schema.__doc__ or "").strip(),
                "parameters": output_schema.model_json_schema(),
            },
        }
        model = self._handle.model.bind_tools([tool_spec], tool_choice=tool_name)

        last_error: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            is_last = attempt == max_attempts
            try:
                response = model.invoke(list(messages))
                if not response.tool_calls:
                    raise ValueError(f"No tool call in response: content={response.content!r}")
                result = output_schema.model_validate(response.tool_calls[0]["args"])
                return result if validate is None else validate(result, is_last)
            except Exception as error:
                last_error = error
                if not is_last:
                    time.sleep(2 ** (attempt - 1))
        raise HookError(
            f"Model call failed after {max_attempts} attempts: {last_error}"
        ) from last_error

    def _resolve_handle(self, model_profile: str) -> ModelHandle:
        return self.provider_session.resolve(
            ModelSelection(model_profile),
            scope=f"{self.workspace.execution_id}/hook/{self.hook_id}/attempt/{self.hook_attempt}",
        )

    def invoke_agent(
        self,
        instruction: str,
        *,
        resource_paths: Sequence[str] = (),
        include_request: bool = False,
        tools: Sequence[BaseTool] = (),
        skills: Sequence[str] = (),
        model_profile: str = "hook",
        agent_type: ExecutorType = ExecutorType.deepagent,
    ) -> HookResult:
        """Invoke one bounded agent for this hook attempt.

        `model_profile` names the provider profile whose model runs the agent;
        the hook author chooses it, defaulting to the `hook` profile.
        `agent_type` selects the agent runtime; only `deepagent` is implemented.
        """

        if self._agent_invoked:
            raise HookError("A hook attempt may invoke its agent only once.")
        if agent_type == ExecutorType.no_llm:
            raise HookError("A hook agent must use a model; no_llm is not allowed.")
        if agent_type != ExecutorType.deepagent:
            raise HookError(f"Hook agent type is not implemented: {agent_type}")
        if not isinstance(model_profile, str) or not model_profile.strip():
            raise HookError("model_profile must be a nonempty profile name.")
        if self.provider_session is None or self.checkpointer is None:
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

        self._handle = self._resolve_handle(model_profile)
        register_harness_profile(
            harness_profile_key(self._handle.model),
            EXECUTOR_HARNESS,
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
            model=self._handle.model,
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
                config={"configurable": {"thread_id": thread_id}},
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
