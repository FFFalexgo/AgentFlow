"""Deep Agents-backed construction for the "deepagent" executor_type."""

from typing import TYPE_CHECKING, Any
from collections.abc import Sequence

from deepagents import (
    FilesystemPermission,
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    create_deep_agent,
    register_harness_profile,
)
from deepagents.backends import CompositeBackend
from deepagents.backends.filesystem import FilesystemBackend
from deepagents.backends.protocol import BackendProtocol
from langchain.agents.middleware.types import AgentMiddleware
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver

from executor.agent.deepagent.permissions import filesystem_permissions
from executor.agent.deepagent.skills_index import SkillsIndex
from executor.middleware.memory import ExecutorMemoryMiddleware
from executor.settings import DEFAULT_SKILLS_PATH, EXCLUDED_HARNESS_TOOLS
from executor.workspace import ExecutionWorkspace

if TYPE_CHECKING:
    from executor.node import NodeExecutionSpec


def build_deepagent(
    *,
    workspace: ExecutionWorkspace,
    model: BaseChatModel,
    profile_key: str,
    checkpointer: BaseCheckpointSaver[Any],
    builder_state: dict[str, Any],
    node: "NodeExecutionSpec",
    tools: list[BaseTool],
    system_prompt: str,
    middleware: Sequence[AgentMiddleware] = (),
) -> Any:
    """Construct a Deep Agent for one node attempt.

    Lazily registers the harness profile and workspace-backed resources in
    `builder_state` on first use, then reuses them (and any per-node skill
    mounts) across attempts.
    """
    registered_profile_keys = builder_state.setdefault(
        "registered_profile_keys", set()
    )
    if profile_key not in registered_profile_keys:
        register_harness_profile(
            profile_key,
            HarnessProfile(
                excluded_tools=EXCLUDED_HARNESS_TOOLS,
                general_purpose_subagent=GeneralPurposeSubagentProfile(
                    enabled=False
                ),
            ),
        )
        registered_profile_keys.add(profile_key)

    if "workspace_backend" not in builder_state:
        builder_state["workspace_backend"] = FilesystemBackend(
            root_dir=workspace.root,
            virtual_mode=True,
        )
        builder_state["memory_store"] = workspace.memory_store
        builder_state["node_resources"] = {}

    backend, permissions, skills = _resources_for(workspace, node, builder_state)
    return create_deep_agent(
        model=model,
        tools=tools,
        subagents=[],
        system_prompt=system_prompt,
        # Use ExecutorMemoryMiddleware rather than `memory = [memory.md]`
        middleware=[
            ExecutorMemoryMiddleware(builder_state["memory_store"]),
            *middleware,
        ],
        backend=backend,
        permissions=permissions,
        skills=skills,
        response_format=ToolStrategy(node.result_model),
        checkpointer=checkpointer,
    )


def _resources_for(
    workspace: ExecutionWorkspace,
    node: "NodeExecutionSpec",
    builder_state: dict[str, Any],
) -> tuple[BackendProtocol, list[FilesystemPermission], list[str] | None]:
    node_resources = builder_state["node_resources"]
    if node.node_id in node_resources:
        return node_resources[node.node_id]

    selected_skills = {
        name: workspace.skills[name] for name in node.skill_names
    }

    if not selected_skills:
        resources = (
            builder_state["workspace_backend"],
            filesystem_permissions(workspace),
            None,
        )
        node_resources[node.node_id] = resources
        return resources

    routes: dict[str, BackendProtocol] = {
        f"{DEFAULT_SKILLS_PATH}/": SkillsIndex(tuple(selected_skills))
    }
    for name, directory in selected_skills.items():
        routes[f"{DEFAULT_SKILLS_PATH}/{name}/"] = FilesystemBackend(
            root_dir=directory,
            virtual_mode=True,
        )
    resources = (
        CompositeBackend(default=builder_state["workspace_backend"], routes=routes),
        filesystem_permissions(
            workspace,
            skill_names=tuple(selected_skills),
        ),
        [DEFAULT_SKILLS_PATH],
    )
    node_resources[node.node_id] = resources
    return resources
