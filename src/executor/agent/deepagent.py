"""Reusable Deep Agents runtime for isolated node attempts."""

from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from pathlib import Path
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
from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver

from executor.node import NodeExecutionSpec, NodeResult
from executor.prompt import assemble_node_instruction
from executor.workspace import ExecutionWorkspace

DEFAULT_SKILLS_PATH = "/skills"


class DeepAgentConfigurationError(ValueError):
    """Raised when a bounded node agent cannot be configured safely."""


class _BoundSkillsIndex(BackendProtocol):
    """Expose only the skill directory names bound to one node."""

    def __init__(self, names: Sequence[str]) -> None:
        self.names = tuple(names)

    def ls(self, path: str) -> LsResult:
        if path not in {"", "/"}:
            return LsResult(error=f"Unbound skill path: {path}")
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
        model_profile: Mapping[str, Any],
        checkpointer: BaseCheckpointSaver[Any] | bool | None = None,
    ) -> None:
        model = model_profile.get("model")
        if not isinstance(model, (str, BaseChatModel)):
            raise DeepAgentConfigurationError(
                "model_profile requires a model string or BaseChatModel."
            )
        if isinstance(model, str):
            model = model.strip()
            if not model:
                raise DeepAgentConfigurationError(
                    "model_profile model must be a non-empty string."
                )
        profile_key = model_profile.get("profile_key")
        if profile_key is not None and (
            not isinstance(profile_key, str) or not profile_key.strip()
        ):
            raise DeepAgentConfigurationError(
                "model_profile profile_key must be a non-empty string."
            )
        if isinstance(profile_key, str):
            profile_key = profile_key.strip()
        if profile_key is None:
            if not isinstance(model, str):
                raise DeepAgentConfigurationError(
                    "profile_key is required when model is a pre-built chat "
                    "model."
                )
            profile_key = model
        register_harness_profile(
            profile_key,
            HarnessProfile(
                excluded_tools=frozenset({"execute"}),
                general_purpose_subagent=GeneralPurposeSubagentProfile(
                    enabled=False
                ),
            ),
        )

        self.workspace = workspace
        self.model = model
        self.checkpointer = checkpointer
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
        self._node_instructions: dict[tuple[int, int], str] = {}
        self._node_resources: dict[
            str,
            tuple[
                BackendProtocol,
                list[FilesystemPermission],
                list[str] | None,
            ],
        ] = {}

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
        instruction_key = (id(node), attempt)
        if instruction_key not in self._node_instructions:
            self._node_instructions[instruction_key] = (
                assemble_node_instruction(
                    node_id=node.node_id,
                    attempt=attempt,
                    node=node.node,
                    graph_guidance=node.graph_guidance,
                    node_guidance=node.node_guidance,
                )
            )
        system_prompt = (
            f"{self.executor_prompt.rstrip()}\n\n"
            f"{self._node_instructions[instruction_key].lstrip()}"
        )
        backend, permissions, skills = self._resources_for(node)
        checkpointer_context = (
            SqliteSaver.from_conn_string(
                str(self.workspace.raw_checkpoints_path)
            )
            if self.checkpointer is None
            else nullcontext(self.checkpointer)
        )
        with checkpointer_context as checkpointer:
            agent = create_deep_agent(
                model=self.model,
                tools=[],
                subagents=[],
                system_prompt=system_prompt,
                memory=self.memory_sources,
                backend=backend,
                permissions=permissions,
                skills=skills,
                response_format=NodeResult,
                checkpointer=checkpointer,
            )
            thread_id = (
                f"{self.workspace.execution_id}:{node.node_id}:{attempt}"
            )
            return agent.invoke(
                {"messages": [dict(message) for message in messages]},
                config={"configurable": {"thread_id": thread_id}},
            )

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

        skill_directories: dict[str, Path] = {}
        for binding in node.skill_bindings:
            ref = binding["ref"]
            name = ref.removeprefix("skill://").partition("@")[0]
            skill_directories[name] = self.workspace.skill_directory(ref)

        if not skill_directories:
            resources = (
                self.workspace_backend,
                filesystem_permissions(self.workspace),
                None,
            )
            self._node_resources[node.node_id] = resources
            return resources

        routes: dict[str, BackendProtocol] = {
            f"{DEFAULT_SKILLS_PATH}/": _BoundSkillsIndex(
                tuple(skill_directories)
            )
        }
        for name, directory in skill_directories.items():
            routes[f"{DEFAULT_SKILLS_PATH}/{name}/"] = FilesystemBackend(
                root_dir=directory,
                virtual_mode=True,
            )
        resources = (
            CompositeBackend(default=self.workspace_backend, routes=routes),
            filesystem_permissions(
                self.workspace,
                skill_names=tuple(skill_directories),
            ),
            [DEFAULT_SKILLS_PATH],
        )
        self._node_resources[node.node_id] = resources
        return resources


def filesystem_permissions(
    workspace: ExecutionWorkspace,
    *,
    skill_names: Sequence[str] = (),
) -> list[FilesystemPermission]:
    """Return fail-closed model-initiated workspace permissions."""

    inputs_path = "/" + workspace.inputs_directory.relative_to(
        workspace.root
    ).as_posix()
    memory_path = "/" + workspace.memory_path.relative_to(
        workspace.root
    ).as_posix()
    history_path = "/" + workspace.history_path.relative_to(
        workspace.root
    ).as_posix()
    agents_path = "/" + workspace.agents_directory.relative_to(
        workspace.root
    ).as_posix()
    complete_marker_path = "/" + workspace.complete_marker_path.relative_to(
        workspace.root
    ).as_posix()
    skill_paths: list[str] = []
    if skill_names:
        skill_paths.append(DEFAULT_SKILLS_PATH)
    for name in skill_names:
        skill_path = f"{DEFAULT_SKILLS_PATH}/{name}"
        skill_paths.extend([skill_path, f"{skill_path}/**"])
    return [
        FilesystemPermission(
            operations=["read"],
            paths=[
                inputs_path,
                f"{inputs_path}/**",
                memory_path,
                history_path,
                *skill_paths,
            ],
            mode="allow",
        ),
        FilesystemPermission(
            operations=["read"],
            paths=[
                agents_path,
                f"{agents_path}/**",
                complete_marker_path,
            ],
            mode="deny",
        ),
        FilesystemPermission(
            operations=["read"],
            paths=["/**"],
            mode="deny",
        ),
        FilesystemPermission(
            operations=["write"],
            paths=[memory_path],
            mode="allow",
        ),
        FilesystemPermission(
            operations=["write"],
            paths=[
                agents_path,
                f"{agents_path}/**",
                complete_marker_path,
            ],
            mode="deny",
        ),
        FilesystemPermission(
            operations=["write"],
            paths=["/**"],
            mode="deny",
        ),
    ]
