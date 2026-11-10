"""AgentFlow adapter: the only evaluator-to-executor boundary.

Converts an `AgentRequest` and case-scoped tools into a bounded executor run and
maps the finalized workspace back into an `AgentReport`. The report references
the workspace artifacts the executor already persisted rather than copying them,
and provider-native state is never placed in the executor request or the report.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path, PureWindowsPath
from typing import Any, Literal
from urllib.parse import quote

from langgraph.checkpoint.sqlite import SqliteSaver
from provider import ModelHandle, ProviderSession

from evaluator.contracts import Agent, AgentReport, AgentRequest, Tool
from evaluator.tools import build_base_tools
from executor.graph import PolicyGraph
from executor.hook import HookExecutor
from executor.node import NodeExecutionSpec, NodeExecutor
from executor.request import RequestDocument, RunRequest
from executor.runtime import ExecutionCoordinator
from executor.settings import (
    DEFAULT_MEMORY_FORMAT,
    DEFAULT_WORKSPACE_STORE_ROOT,
    TrackingSettings,
)
from executor.types import MemoryFormat
from executor.workspace import ExecutionWorkspace


class AgentFlow(Agent):
    """Run a validated policy graph with isolated workspaces on models from a borrowed provider session.

    Supply a package path to load and validate it, or an already-loaded PolicyGraph to reuse across runs.
    """

    def __init__(
        self,
        policy_graph_package: str | Path | PolicyGraph,
        *,
        provider_session: ProviderSession,
        tracking: TrackingSettings | None = None,
        workspace_store_root: str | Path | None = None,
        conversation_mode: Literal["latest", "full"] = "full",
        node_recursion_limit: int | None = None,
        memory_format: MemoryFormat = DEFAULT_MEMORY_FORMAT,
    ) -> None:
        """Configure reusable graph execution on models from a provider session.

        A package path is validated immediately; an existing graph is reused.
        The provider session is borrowed and never closed by AgentFlow.
        The caller must keep it open through execution and scoring.

        Args:
            policy_graph_package: Package directory or an already-loaded policy graph.
            provider_session: Borrowed session with configured executor/hook defaults; workspace node profiles may override the executor profile.
            tracking: Execution tracking settings; defaults to TrackingSettings().
            workspace_store_root: Parent directory for case and attempt workspaces; defaults to the executor's configured workspace store.
            conversation_mode: Public dialogue supplied at each node attempt: full history or the latest user message. Brief task text is always included; messages produced within the attempt stay in its normal model/tool loop.
            node_recursion_limit: Optional positive LangGraph step limit per node attempt. None leaves NodeExecutor's default in effect. This is not a total task or tool-call budget.
            memory_format: Storage format for each case workspace's execution memory; defaults to "json".
        """
        if conversation_mode not in {"latest", "full"}:
            raise ValueError("Conversation mode must be latest or full.")
        self.conversation_mode = conversation_mode
        self._node_recursion_limit = node_recursion_limit
        self._memory_format = memory_format
        self._graph = (
            policy_graph_package
            if isinstance(policy_graph_package, PolicyGraph)
            else PolicyGraph.load(Path(policy_graph_package))
        )
        self._provider_session = provider_session
        self._tracking = tracking or TrackingSettings()
        self._workspace_store_root = Path(
            workspace_store_root
            if workspace_store_root is not None
            else DEFAULT_WORKSPACE_STORE_ROOT
        )

    @staticmethod
    def _to_run_request(request: AgentRequest) -> RunRequest:
        """Project visible text and document bytes into an executor request.

        Args:
            request: Agent-visible case inputs and execution identity.

        Returns:
            A validated RunRequest preserving inline bytes or source paths. Case and execution identifiers are used for workspace placement and are not copied into this request.

        Raises:
            ValueError: Document metadata, size, or request contents fail executor validation.
        """

        documents = tuple(
            RequestDocument(
                name=document.name,
                media_type=document.media_type,
                value=document.content if document.content is not None else document.source_path,
            )
            for document in request.documents
        )
        text = request.text
        if not text and not documents:
            # The executor requires text or documents; retain the initial public dialogue as its input record.
            text = "\n\n".join(f"{message['role']}: {message['content']}" for message in request.messages())
        return RunRequest(
            text=text,
            documents=documents,
        )

    async def run(
        self,
        request: AgentRequest,
        tools: Sequence[Tool],
    ) -> AgentReport:
        """Create a fresh attempt workspace and execute its policy graph.

        Creates an exclusive attempt directory under the escaped task ID, initializes the executor workspace, and runs with the supplied case tools. The SQLite checkpointer closes on success or failure; workspace artifacts remain on disk. Model clients stay open for subsequent runs.

        This method implements the async Agent interface, but coordinator execution is synchronous and blocks the calling thread. Raised setup or execution errors propagate to the caller; the shared evaluator records them when it owns the run.

        Args:
            request: Visible case inputs, source task ID, and a fresh execution ID.
            tools: Case-owned callables made available alongside the executor's tools.

        Returns:
            An AgentReport with the request's execution ID, the coordinator's terminal status, and workspace, memory, and history paths. Output and inline history remain empty; their contents are available through the artifacts.

        Raises:
            ValueError: The execution ID is not a portable directory name, or request/tool validation fails.
            FileExistsError: The task's execution ID already has an attempt directory.
        """

        case_name = quote(request.task_id, safe="").replace(".", "%2E")
        if PureWindowsPath(case_name).is_reserved():
            case_name = f"%{ord(case_name[0]):02X}{case_name[1:]}"
        case_root = self._workspace_store_root.resolve() / case_name
        if (
            request.execution_id in {".", ".."}
            or request.execution_id.endswith((".", " "))
            or any(character in '<>:"/\\|?*' or ord(character) < 32 for character in request.execution_id)
            or PureWindowsPath(request.execution_id).is_reserved()
        ):
            raise ValueError("execution_id must be a plain directory name.")
        attempt_root = case_root / request.execution_id
        attempt_root.mkdir(parents=True, exist_ok=False)
        run_request = self._to_run_request(request)
        path_backed = bool(run_request.documents) and all(
            isinstance(document.value, Path) for document in run_request.documents
        )
        workspace = ExecutionWorkspace.initialize(
            graph=self._graph,
            request=run_request,
            workspace_store_root=attempt_root,
            copy_graph_files=not path_backed,
            memory_format=self._memory_format,
        )
        conversation_mode = self.conversation_mode

        class CaseNodeExecutor(NodeExecutor):
            """Read this case's public input at each node attempt, using the existing executor API."""

            def run_attempt(
                self, *, node: NodeExecutionSpec, attempt: int,
                handle: ModelHandle | None,
                messages: Sequence[Mapping[str, Any]],
            ) -> Any:
                return super().run_attempt(
                    node=node, attempt=attempt, handle=handle,
                    messages=(*request.messages(conversation_mode), *messages),
                )

        with SqliteSaver.from_conn_string(str(workspace.raw_checkpoints_path)) as checkpointer:
            node_options = {}
            if self._node_recursion_limit is not None:
                node_options["recursion_limit"] = self._node_recursion_limit
            executor = CaseNodeExecutor(
                workspace=workspace,
                checkpointer=checkpointer,
                additional_tool_list=build_base_tools(tools),
                **node_options,
            )
            hook = HookExecutor(
                workspace=workspace,
                checkpointer=checkpointer,
                track_usage=self._tracking.usage,
                track_trajectory=self._tracking.trajectory,
                provider_session=self._provider_session,
            )
            coordinator = ExecutionCoordinator(
                workspace=workspace, node_executor=executor, hook_executor=hook,
                provider_session=self._provider_session, tracking=self._tracking,
            )
            status = coordinator.run()
        return AgentReport(
            execution_id=request.execution_id,
            status=status,
            diagnostics={"conversation_mode": conversation_mode, "node_recursion_limit": executor.recursion_limit},
            artifacts={
                "workspace": str(workspace.root),
                "memory": str(workspace.memory_view_path),
                "history": str(workspace.history_path),
            },
        )

    async def aclose(self) -> None:
        """Release no borrowed resources; models and sessions remain caller-owned."""

    async def __aenter__(self) -> "AgentFlow":
        """Return this agent without starting execution or creating a workspace."""
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        """Exit without closing caller-owned models or provider sessions."""
        await self.aclose()
