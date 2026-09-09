"""AgentFlow adapter: the only evaluator-to-executor boundary.

Converts an `AgentRequest` and case-scoped tools into a bounded executor run and
maps the finalized workspace back into an `AgentReport`. The report references
the workspace artifacts the executor already persisted rather than copying them,
and provider-native state is never placed in the executor request or the report.
"""

from collections.abc import Sequence
from pathlib import Path
from tempfile import mkdtemp

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.sqlite import SqliteSaver

from evaluator.contracts import Agent, AgentReport, AgentRequest, Tool
from evaluator.tools import build_base_tools
from executor.graph import PolicyGraph
from executor.request import RequestDocument, RunRequest
from executor.runtime import create_coordinator
from executor.settings import TrackingSettings
from executor.workspace import DEFAULT_WORKSPACE_STORE_ROOT, ExecutionWorkspace


class AgentFlow(Agent):
    """Run a validated policy graph with isolated workspaces and model profiles.

    The profile defaults to aws for both execution and hooks.
    Pass another key explicitly, or None to infer each model's provider.
    """

    def __init__(
        self,
        policy_graph_package: str | Path,
        *,
        model: BaseChatModel,
        model_id: str | None = None,
        hook_model: BaseChatModel | None = None,
        profile_key: str | None = "aws",
        tracking: TrackingSettings | None = None,
        workspace_store_root: str | Path | None = None,
    ) -> None:
        self._graph = PolicyGraph.load(Path(policy_graph_package))
        self._model = model
        self._model_id = model_id
        self._hook_model = hook_model or model
        self._profile_key = profile_key or model._get_ls_params()["ls_provider"]
        self._hook_profile_key = (
            profile_key or self._hook_model._get_ls_params()["ls_provider"]
        )
        self._tracking = tracking or TrackingSettings()
        self._workspace_store_root = Path(
            workspace_store_root
            if workspace_store_root is not None
            else DEFAULT_WORKSPACE_STORE_ROOT
        )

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

        self._workspace_store_root.mkdir(parents=True, exist_ok=True)
        case_root = Path(mkdtemp(prefix="case_", dir=self._workspace_store_root))
        workspace = ExecutionWorkspace.initialize(
            graph=self._graph,
            request=self._to_run_request(request),
            workspace_store_root=case_root,
        )
        with SqliteSaver.from_conn_string(str(workspace.raw_checkpoints_path)) as checkpointer:
            coordinator = create_coordinator(
                workspace=workspace,
                model=self._model,
                checkpointer=checkpointer,
                model_id=self._model_id,
                hook_model=self._hook_model,
                profile_key=self._profile_key,
                hook_profile_key=self._hook_profile_key,
                additional_tools=build_base_tools(tools),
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
