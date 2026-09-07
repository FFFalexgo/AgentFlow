"""Human-authored lifecycle hook contracts and execution helpers."""

import base64
import importlib.util
import inspect
import mimetypes
import os
import tempfile
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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
from langgraph.checkpoint.base import BaseCheckpointSaver
from pydantic import BaseModel, ConfigDict

from executor.agent.deepagent import SkillsIndex
from executor.agent.permissions import (
    DEFAULT_SKILLS_PATH,
    filesystem_permissions,
)
from executor.node import SummaryText
from executor.request import request_document_tools
from executor.trajectory import build_trajectory, write_trajectory
from executor.usage import Usage, UsageCallback
from executor.validation import validate_relative_path
from executor.workspace import ExecutionWorkspace, SAFE_PATH_SEGMENT

MAX_HOOK_ATTACHMENTS = 10
MAX_HOOK_ATTACHMENT_BYTES = 20 * 1024 * 1024


class HookError(RuntimeError):
    """Raised when a lifecycle hook cannot be loaded or executed safely."""


class HookResult(BaseModel):
    """Validated result returned by one lifecycle hook attempt."""

    model_config = ConfigDict(extra="forbid")

    summary: SummaryText
    memory: str | None = None


class Hook(ABC):
    """Base class for one node-like lifecycle hook."""

    def __init__(
        self,
        *,
        node_id: str,
        workspace: ExecutionWorkspace,
        attempt: int,
        model: BaseChatModel | None = None,
        model_id: str | None = None,
        profile_key: str | None = None,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
    ) -> None:
        self.node_id = node_id
        self.workspace = workspace
        self.attempt_number = attempt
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
        resources: Sequence[str] = (),
        include_request: bool = False,
        tools: Sequence[
            BaseTool | Callable[..., Any] | dict[str, Any]
        ] = (),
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
                excluded_tools=frozenset({"execute"}),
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
            *self._resource_blocks(resources),
        ]
        system_prompt = (
            "# Lifecycle Hook Execution\n\n"
            f"Node ID: {self.node_id}\n"
            f"Attempt: {self.attempt_number}\n\n"
            "Execute only this lifecycle hook. Read workspace evidence as "
            "needed, do not write workspace files directly, and return the "
            "requested memory replacement through the structured "
            "HookResult.\n\n"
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
        agent = create_deep_agent(
            model=self.model,
            tools=[
                *tools,
                *(
                    request_document_tools(self.workspace.request_documents)
                    if include_request
                    else []
                ),
            ],
            subagents=[],
            system_prompt=system_prompt,
            memory=[
                "/"
                + self.workspace.memory_path.relative_to(
                    self.workspace.root
                ).as_posix()
            ],
            backend=backend,
            permissions=filesystem_permissions(
                self.workspace,
                skill_names=tuple(selected_skills),
                allow_memory_write=False,
                allow_resources=False,
            ),
            skills=agent_skills,
            # Force tool-calling structured output; Bedrock's native
            # outputConfig is rejected by some models (e.g. Claude Sonnet).
            response_format=ToolStrategy(HookResult),
            checkpointer=self.checkpointer,
        )
        self._agent_invoked = True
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
                "configurable": {
                    "thread_id": (
                        f"{self.workspace.execution_id}:{self.node_id}:"
                        f"{self.attempt_number}"
                    )
                },
                "callbacks": [self._usage_callback],
            },
        )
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

    def _resource_blocks(
        self,
        resources: Sequence[str],
    ) -> list[dict[str, Any]]:
        if len(resources) > MAX_HOOK_ATTACHMENTS:
            raise HookError(f"resources must contain at most {MAX_HOOK_ATTACHMENTS} paths")

        blocks: list[dict[str, Any]] = []
        total_bytes = 0
        resource_sizes = {
            item["path"]: item["size"]
            for item in self.workspace.list_resources()
        }
        for reference in resources:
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


class HookExecutor:
    """Run configured pre-run and post-run hooks for one workspace."""

    def __init__(
        self,
        *,
        workspace: ExecutionWorkspace,
        model: BaseChatModel | None = None,
        model_id: str | None = None,
        profile_key: str | None = None,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
        track_usage: bool = True,
        track_trajectory: bool = True,
    ) -> None:
        self.workspace = workspace
        self.model = model
        self.model_id = model_id
        self.profile_key = profile_key
        self.checkpointer = checkpointer
        self.track_usage = track_usage
        self.track_trajectory = track_trajectory
        self._current_hook_id: str | None = None

    @property
    def current_hook_id(self) -> str | None:
        """Return the lifecycle phase currently executing."""

        return self._current_hook_id

    def pre_run(self) -> None:
        """Run the configured pre-run hook once."""

        self._run("pre_run")

    def post_run(self) -> None:
        """Run the configured post-run hook once."""

        self._run("post_run")

    def _run(self, node_id: str) -> None:
        class_reference = self.workspace.graph.hook_classes.get(node_id)
        if class_reference is None:
            return
        entries = [
            entry for entry in self.workspace.history.hook_entries if entry["node_id"] == node_id
        ]
        if any(entry["status"] == "completed" for entry in entries):
            return
        if node_id == "pre_run" and self.workspace.history.entries:
            raise HookError("Cannot run a missing pre_run hook after graph nodes exist.")

        self._current_hook_id = node_id
        attempt = len(entries) + 1
        hook: Hook | None = None
        entry: dict[str, Any] = {
            "node_id": node_id,
            "hook_class": class_reference,
            "attempt": attempt,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "errors": [],
            "result": None,
            "agent_record": None,
        }
        if self.track_usage:
            entry["usage"] = None
        try:
            hook_class = load_hook_class(
                self.workspace.audit_directory,
                class_reference,
            )
            hook = hook_class(
                node_id=node_id,
                workspace=self.workspace,
                attempt=attempt,
                model=self.model,
                model_id=self.model_id,
                profile_key=self.profile_key,
                checkpointer=self.checkpointer,
            )
            result = HookResult.model_validate(hook.attempt())
            apply_hook_result(self.workspace, result)
        except Exception as error:
            self._current_hook_id = None
            entry["status"] = "failed"
            entry["completed_at"] = datetime.now(timezone.utc).isoformat()
            if hook is not None and hook.agent_invoked:
                entry["agent_record"] = self._agent_record(hook.model_id)
                if self.track_usage:
                    entry["usage"] = hook.current_usage
                # Write raw trajectory file for audit backup
                raw_messages = hook.raw_messages
                if raw_messages:
                    write_trajectory(
                        audit_directory=self.workspace.audit_directory,
                        node_id=node_id,
                        attempt=attempt,
                        messages=raw_messages,
                    )
                    if self.track_trajectory:
                        entry["trajectory"] = build_trajectory(raw_messages)
            entry["errors"] = [{
                "code": "hook_error",
                "message": str(error) or type(error).__name__,
                "at": entry["completed_at"],
                "retryable": True,
            }]
            self.workspace.history.append_hook(entry=entry)
            raise HookError(f"Lifecycle hook {node_id!r} failed: {error}") from error

        self._current_hook_id = None
        entry["status"] = "completed"
        entry["completed_at"] = datetime.now(timezone.utc).isoformat()
        entry["result"] = result.model_dump()
        if hook is not None and hook.agent_invoked:
            entry["agent_record"] = self._agent_record(hook.model_id)
            if self.track_usage:
                entry["usage"] = hook.current_usage
            # Write raw trajectory file for audit backup
            raw_messages = hook.raw_messages
            if raw_messages:
                write_trajectory(
                    audit_directory=self.workspace.audit_directory,
                    node_id=node_id,
                    attempt=attempt,
                    messages=raw_messages,
                )
                if self.track_trajectory:
                    entry["trajectory"] = build_trajectory(raw_messages)
        self.workspace.history.append_hook(entry=entry)

    @staticmethod
    def _agent_record(model_id: str) -> dict[str, str]:
        return {
            "model": model_id,
            "reasoning_effort": "unspecified",
        }


def load_hook_class(
    snapshot_root: Path,
    class_reference: str,
) -> type[Hook]:
    """Load one concrete Hook subclass from an audited source file."""

    path_text, _, symbol = class_reference.rpartition(":")
    path = snapshot_root / Path(*path_text.split("/"))
    if not path.is_file():
        raise HookError(
            "Hook source does not exist in the audit snapshot: "
            f"{path_text}"
        )

    module_name = f"_executor_hook_{symbol}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise HookError(f"Cannot load hook module: {path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    candidate = getattr(module, symbol, None)
    if (
        not isinstance(candidate, type)
        or not issubclass(candidate, Hook)
        or inspect.isabstract(candidate)
    ):
        raise HookError(
            "Hook class reference must name a concrete Hook subclass: "
            f"{class_reference}"
        )
    return candidate


def apply_hook_result(
    workspace: ExecutionWorkspace,
    result: HookResult,
) -> None:
    """Apply a validated hook-requested memory replacement."""

    if result.memory is None:
        return
    path = workspace.memory_path
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(result.memory)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_path, path)
    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise
