"""AgentFlow adapter: the only evaluator-to-executor boundary.

Converts an `AgentRequest` and case-scoped tools into a bounded executor run and
maps the finalized workspace back into an `AgentReport`. The report references
the workspace artifacts the executor already persisted rather than copying them,
and provider-native state is never placed in the executor request or the report.
"""

from collections.abc import Sequence
from pathlib import Path

from langchain_core.language_models import BaseChatModel

from evaluator.contracts import Agent, AgentReport, AgentRequest, Tool
from evaluator.tools import build_base_tools
from executor.agent.deepagent import NodeExecutor
from executor.graph import PolicyGraph
from executor.hooks import HookExecutor
from executor.request import RequestDocument, RunRequest
from executor.runtime import ExecutionCoordinator
from executor.settings import TrackingSettings
from executor.workspace import ExecutionWorkspace

_PROFILE_KEY = "amazon_bedrock"


class AgentFlow(Agent):
    """Run a validated policy graph package as the system under test."""

    def __init__(
        self,
        policy_graph_package: str | Path,
        *,
        model: BaseChatModel,
        model_id: str | None = None,
        hook_model: BaseChatModel | None = None,
        tracking: TrackingSettings | None = None,
        workspace_store_root: str | Path | None = None,
    ) -> None:
        self._graph = PolicyGraph.load(Path(policy_graph_package))
        self._model = model
        self._model_id = model_id
        self._hook_model = hook_model or model
        self._tracking = tracking or TrackingSettings()
        self._workspace_store_root = workspace_store_root

    @staticmethod
    def _to_run_request(request: AgentRequest) -> RunRequest:
        """Convert an agent-visible request into the executor's `RunRequest`."""

        documents = tuple(
            RequestDocument(
                name=document.name,
                media_type=document.media_type,
                value=document.content,
            )
            for document in request.documents
        )
        return RunRequest(
            text=request.text,
            documents=documents,
            retain_documents=bool(documents),
        )

    async def run(
        self,
        request: AgentRequest,
        tools: Sequence[Tool],
    ) -> AgentReport:
        """Execute one isolated workspace and return its agent report."""

        # Lazy import: keep importing AgentFlow free of the CLI/AWS stack.
        from executor.cli import build_checkpointer

        workspace = ExecutionWorkspace.initialize(
            graph=self._graph,
            request=self._to_run_request(request),
            workspace_store_root=self._workspace_store_root,
        )
        checkpointer = build_checkpointer(workspace)
        executor = NodeExecutor(
            workspace=workspace,
            model=self._model,
            model_id=self._model_id,
            profile_key=_PROFILE_KEY,
            checkpointer=checkpointer,
            additional_tool_list=build_base_tools(tools),
        )
        hook = HookExecutor(
            workspace=workspace,
            model=self._hook_model,
            model_id=self._model_id,
            profile_key=_PROFILE_KEY,
            checkpointer=checkpointer,
            track_usage=self._tracking.usage,
            track_trajectory=self._tracking.trajectory,
        )
        coordinator = ExecutionCoordinator(
            workspace=workspace,
            executor=executor,
            hook=hook,
            tracking=self._tracking,
        )
        status = coordinator.run()
        return AgentReport(
            run_id=request.run_id,
            status=status,
            artifacts={
                "workspace": str(workspace.root),
                "memory": str(workspace.memory_path),
                "history": str(workspace.history_path),
            },
        )

    async def aclose(self) -> None:
        """Release the shared model client(s). Call once after the whole run."""

        models = {id(self._model): self._model, id(self._hook_model): self._hook_model}
        for model in models.values():
            close = getattr(model, "close", None)
            if callable(close):
                close()

    async def __aenter__(self) -> "AgentFlow":
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()
