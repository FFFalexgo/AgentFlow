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
from pathlib import Path, PurePosixPath
from typing import Any

from deepagents import (
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    create_deep_agent,
    register_harness_profile,
)
from deepagents.backends import CompositeBackend
from deepagents.backends.filesystem import FilesystemBackend
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from pydantic import BaseModel, ConfigDict

from executor.agent.deepagent import BoundSkillsIndex
from executor.agent.permissions import (
    DEFAULT_SKILLS_PATH,
    filesystem_permissions,
)
from executor.node import SummaryText
from executor.request import request_document_tools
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
        self._agent_invoked = True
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

        skill_directories: dict[str, Path] = {}
        for name in skills:
            if not isinstance(name, str) or not SAFE_PATH_SEGMENT.fullmatch(
                name
            ):
                raise HookError(f"Invalid hook skill name: {name!r}")
            if name in skill_directories:
                raise HookError(f"Duplicate hook skill name: {name!r}")
            matching_ref = next(
                (
                    ref
                    for ref in self.workspace.skill_directories
                    if ref.removeprefix("skill://").partition("@")[0]
                    == name
                ),
                None,
            )
            directory = (
                self.workspace.skill_directory(matching_ref)
                if matching_ref is not None
                else self.workspace.skills_directory / name
            )
            if not (directory / "SKILL.md").is_file():
                raise HookError(f"Hook skill does not exist: {name!r}")
            skill_directories[name] = directory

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
        if skill_directories:
            routes = {
                f"{DEFAULT_SKILLS_PATH}/": BoundSkillsIndex(
                    tuple(skill_directories)
                ),
                **{
                    f"{DEFAULT_SKILLS_PATH}/{name}/": FilesystemBackend(
                        root_dir=directory,
                        virtual_mode=True,
                    )
                    for name, directory in skill_directories.items()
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
                    request_document_tools(
                        self.workspace.request_documents,
                        self.workspace.list_request_documents(),
                    )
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
                skill_names=tuple(skill_directories),
                allow_memory_write=False,
                allow_resources=False,
            ),
            skills=agent_skills,
            response_format=HookResult,
            checkpointer=self.checkpointer,
        )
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
        try:
            return HookResult.model_validate(raw["structured_response"])
        except (KeyError, TypeError, ValueError) as error:
            raise HookError(f"Invalid hook agent response: {error}") from error

    def _resource_blocks(
        self,
        resources: Sequence[str],
    ) -> list[dict[str, Any]]:
        if (
            isinstance(resources, str)
            or len(resources) > MAX_HOOK_ATTACHMENTS
        ):
            raise HookError(
                f"resources must contain at most {MAX_HOOK_ATTACHMENTS} paths"
            )

        blocks: list[dict[str, Any]] = []
        total_bytes = 0
        seen: set[str] = set()
        resource_sizes = {
            item["path"]: item["size"]
            for item in self.workspace.list_resources()
        }
        for reference in resources:
            if not isinstance(reference, str):
                raise HookError("resource paths must be strings")
            try:
                relative = validate_relative_path(reference)
            except ValueError as error:
                raise HookError(
                    f"Unsafe resource path: {reference!r}"
                ) from error
            if reference in seen:
                raise HookError(f"Duplicate hook resource: {reference!r}")
            seen.add(reference)
            if reference not in resource_sizes:
                raise HookError(f"Workspace resource does not exist: {reference}")
            total_bytes += resource_sizes[reference]
            if total_bytes > MAX_HOOK_ATTACHMENT_BYTES:
                raise HookError(
                    "Hook resources exceed the 20 MiB total limit."
                )
            try:
                data = self.workspace.read_resource(
                    reference,
                    limit=max(1, resource_sizes[reference]),
                )
            except ValueError as error:
                raise HookError(str(error)) from error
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
    ) -> None:
        self.workspace = workspace
        self.model = model
        self.model_id = model_id
        self.profile_key = profile_key
        self.checkpointer = checkpointer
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
            entry
            for entry in self.workspace.history.hook_entries
            if entry["node_id"] == node_id
        ]
        if any(entry["status"] == "completed" for entry in entries):
            return
        if node_id == "pre_run" and self.workspace.history.entries:
            raise HookError(
                "Cannot run a missing pre_run hook after graph nodes exist."
            )

        self._current_hook_id = node_id
        attempt = len(entries) + 1
        started_at = datetime.now(timezone.utc)
        hook: Hook | None = None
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
            completed_at = datetime.now(timezone.utc)
            agent_invoked = (
                hook is not None
                and hook.agent_invoked
                and hook.model_id is not None
            )
            self._current_hook_id = None
            self.workspace.history.append_hook(
                {
                    "node_id": node_id,
                    "hook_class": class_reference,
                    "attempt": attempt,
                    "status": "failed",
                    "started_at": started_at.isoformat(),
                    "completed_at": completed_at.isoformat(),
                    "result": None,
                    "agent_record": (
                        self._agent_record(hook.model_id)
                        if agent_invoked
                        else None
                    ),
                    "usage": hook.current_usage if agent_invoked else None,
                    "errors": [
                        {
                            "code": "hook_error",
                            "message": str(error) or type(error).__name__,
                            "at": completed_at.isoformat(),
                            "retryable": True,
                        }
                    ],
                }
            )
            raise HookError(
                f"Lifecycle hook {node_id!r} failed: {error}"
            ) from error

        completed_at = datetime.now(timezone.utc)
        agent_invoked = hook.agent_invoked and hook.model_id is not None
        self._current_hook_id = None
        self.workspace.history.append_hook(
            {
                "node_id": node_id,
                "hook_class": class_reference,
                "attempt": attempt,
                "status": "completed",
                "started_at": started_at.isoformat(),
                "completed_at": completed_at.isoformat(),
                "result": result.model_dump(),
                "agent_record": (
                    self._agent_record(hook.model_id)
                    if agent_invoked
                    else None
                ),
                "usage": hook.current_usage if agent_invoked else None,
                "errors": [],
            }
        )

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

    path_text, separator, symbol = class_reference.rpartition(":")
    if not separator:
        raise HookError(f"Invalid hook class reference: {class_reference}")
    relative_path = PurePosixPath(path_text)
    if (
        relative_path.is_absolute()
        or ".." in relative_path.parts
        or relative_path.as_posix() != path_text
    ):
        raise HookError(f"Unsafe hook class reference: {class_reference}")

    resolved_root = snapshot_root.resolve()
    path = (resolved_root / Path(*relative_path.parts)).resolve()
    if not path.is_relative_to(resolved_root) or not path.is_file():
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
        path.parent.mkdir(parents=True, exist_ok=True)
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
