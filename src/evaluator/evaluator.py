"""Configurable experiment lifecycle shared by registered benchmark evaluators."""

import asyncio
import json
import os
import shutil
import warnings
from collections.abc import Generator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from threading import Lock
from time import perf_counter, sleep
from typing import Annotated, Any, ClassVar, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from evaluator.agentflow import AgentFlow
from evaluator.baseline import BaselineDeepAgent
from evaluator.llm_routing import LLMRoutingAgent
from evaluator.contracts import Benchmark
from evaluator.results import create_eval_run_dir, save_run_results, save_summary
from executor.graph import PolicyGraph
from executor.settings import DEFAULT_MEMORY_FORMAT, NODE_RECURSION_LIMIT
from executor.types import MemoryFormat
from executor.validation import canonical_graph_hash, validate_graph, validate_overlay
from provider import ModelProvider, ModelSelection, ProviderConfigurationError, ProviderSession
from provider.config import DEFAULT_PROVIDER_CONFIG, ProviderConfig, load_provider_config

# Roles that configure a built-in profile; every other role (judge, simulator) uses "others".
_ROLE_PROFILES = {"agent": "executor", "hook": "hook"}


class BenchmarkFactory(Protocol):
    """Construct a benchmark that resolves its own models from the attempt's provider session."""

    def __call__(
        self, *, provider_session: ProviderSession,
        model_selections: Mapping[str, ModelSelection],
    ) -> Benchmark: ...


_RUNTIME_EVENT_CONTEXT: ContextVar[str] = ContextVar(
    "evaluator_runtime_event_context",
    default="evaluator",
)


def _prepare_full_policy_package(source: PolicyGraph, destination: Path | None = None) -> None:
    """Validate the ablation, optionally saving a fresh package for one run.

    Append the package's policy.md without changing existing node instructions, and expose the union of overlay local and MCP tools at every node. Benchmark-supplied tools already reach every node. Omitting destination performs validation without writes; supplying it copies supporting files and saves the derived graph and overlay without modifying the source.
    """
    policy_path = source.package_root / "policy.md"
    try:
        policy = policy_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise ValueError(f"Full-policy ablation requires readable UTF-8 policy.md: {policy_path}") from error
    if not policy.strip():
        raise ValueError(f"Full-policy ablation requires nonempty policy.md: {policy_path}")
    graph = json.loads(source.graph_path.read_text(encoding="utf-8"))
    for node in graph["nodes"].values():
        node["prompt"] += "\n\nFull policy reference:\n\n" + policy
    overlay = None
    if source.overlay_path is not None:
        overlay = json.loads(source.overlay_path.read_text(encoding="utf-8"))
        for key in ("local_tools", "mcp_tools"):
            # The first config seen for a reference wins when nodes configure it differently.
            entries: dict[str, dict[str, Any]] = {}
            for node in overlay["nodes"].values():
                for entry in node.get(key, []):
                    entries.setdefault(entry["tool_reference"], entry)
            if entries:
                for node_id in graph["nodes"]:
                    overlay["nodes"].setdefault(node_id, {})[key] = [dict(entry) for entry in entries.values()]
        # Refresh the existing required overlay binding after changing prompts.
        overlay["overlay_metadata"]["target_graph"]["graph_hash"] = canonical_graph_hash(graph)
    validate_graph(graph)
    if overlay is not None:
        validate_overlay(overlay, graph)
    if destination is not None:
        if destination.resolve().is_relative_to(source.package_root):
            raise ValueError("Generated packages must be outside the source package.")
        shutil.copytree(source.package_root, destination, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (destination / "graph.json").write_text(json.dumps(graph, indent=2) + "\n", encoding="utf-8")
        if overlay is not None:
            (destination / "overlay.json").write_text(json.dumps(overlay, indent=2) + "\n", encoding="utf-8")


def current_runtime_event_context() -> str:
    """Return the evaluator task or phase emitting a runtime event."""

    return _RUNTIME_EVENT_CONTEXT.get()


@contextmanager
def _runtime_event_context(task: str, attempt: int | None = None) -> Generator[None]:
    """Associate warnings and logs with the current evaluator work item."""

    label = f"{task} (attempt {attempt})" if attempt is not None else task
    token = _RUNTIME_EVENT_CONTEXT.set(label)
    try:
        yield
    finally:
        _RUNTIME_EVENT_CONTEXT.reset(token)


@contextmanager
def _deduplicate_run_warnings() -> Generator[None]:
    """Display each warning category/message pair at most once during a run."""

    seen: set[tuple[type[Warning], str]] = set()
    lock = Lock()
    original_showwarning = warnings.showwarning

    def showwarning(
        message,
        category,
        filename,
        lineno,
        file=None,
        line=None,
    ):
        key = (category, str(message))
        with lock:
            if key in seen:
                return
            seen.add(key)
        original_showwarning(
            message,
            category,
            filename,
            lineno,
            file=file,
            line=line,
        )

    warnings.showwarning = showwarning
    try:
        yield
    finally:
        warnings.showwarning = original_showwarning


class EvaluatorConfig(BaseModel):
    """Shared settings; subclasses add native fields or narrow supported values.

    Paths resolve from the working directory. `models` maps the subclass's declared roles (or "hook") to entry keys in provider_config (config/agents.toml); provider and inference settings live in those entries. `model_overrides` maps a selected role to parameters that replace (and an optional `unset` list that removes) the selected entry's settings for this run only. max_steps controls the baseline; node_recursion_limit controls LangGraph steps per AgentFlow node attempt or LLM-routing step, using the executor default when omitted. Task indices refer to source rows, never positions after filtering.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, validate_default=True)

    benchmark: str = Field(default="evaluation", pattern=r"^[a-z][a-z0-9_]*$")
    provider_config: Path = DEFAULT_PROVIDER_CONFIG
    models: dict[str, str] = Field(default_factory=dict)
    model_overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)
    agents: tuple[Literal["agentflow", "agentflow_full_policy", "agentflow_llm_routing", "baseline"], ...] = ("agentflow",)
    dataset_root: Path | None = None
    graph_root: Path | None = None
    task_ids: tuple[str, ...] | None = None
    task_indices: tuple[Annotated[int, Field(strict=True, ge=0)], ...] | None = None
    num_trials: int = Field(default=1, strict=True, gt=0)
    workers: int = Field(default=5, strict=True, gt=0)
    max_retries: int = Field(default=0, strict=True, ge=0)
    max_steps: int = Field(default=200, strict=True, gt=0)
    node_recursion_limit: int | None = Field(default=None, strict=True, gt=0)
    conversation_mode: Literal["full", "latest"] = "full"
    memory_format: MemoryFormat = DEFAULT_MEMORY_FORMAT
    output_dir: Path | None = None

    @model_validator(mode="after")
    def validate_selection(self) -> "EvaluatorConfig":
        """Reject conflicting selections and retry/trial semantics before preparation."""
        if not self.agents or len(set(self.agents)) != len(self.agents):
            raise ValueError("Select distinct agentflow/agentflow_full_policy/agentflow_llm_routing/baseline arms.")
        if self.task_ids is not None and self.task_indices is not None:
            raise ValueError("Use task_ids or task_indices, not both.")
        for values in (self.task_ids, self.task_indices):
            if values is not None and (not values or len(set(values)) != len(values)):
                raise ValueError("Task selections must be nonempty and distinct.")
        if self.max_retries and self.num_trials != 1:
            raise ValueError("Use num_trials=1 with retries, or max_retries=0 for independent trials.")
        return self


@dataclass(frozen=True)
class EvaluationGroup:
    """A native selection passed to the shared runner, with one fresh factory per task.

    Factories receive the attempt's provider_session and model_selections as
    keywords and resolve any role models they need in distinct scopes. Factories may include serial trials when
    retries are disabled. Baseline instructions and native provenance stay
    with the selection; graph loading uses the group name under graph_root.
    """

    task_ids: tuple[str, ...]
    factories: Sequence[BenchmarkFactory]
    baseline_prompt: str = "Complete the supplied task using its instructions and tools."
    provenance: dict[str, Any] = field(default_factory=dict)


class Evaluator:
    """Own validation, model configuration, batch execution, retries, and artifacts.

    Subclasses implement prepare() and optionally preflight(). Declare config_type, model_roles, and progress metrics on the subclass. validate() performs no model calls or writes; run() validates, creates artifacts, runs preflight, then executes jobs with private model scopes. Native scoring stays in each Benchmark.
    """

    config_type: ClassVar[type[EvaluatorConfig]] = EvaluatorConfig
    model_roles: ClassVar[tuple[str, ...]] = ("agent",)
    metrics: ClassVar[tuple[str, ...]] = ()

    def __init__(self, config: EvaluatorConfig | Mapping[str, Any]) -> None:
        self.config = self.config_type.model_validate(config)
        self.groups: dict[str, EvaluationGroup] = {}
        self.graphs: dict[str, PolicyGraph] = {}
        self._full_policy_graphs: dict[str, PolicyGraph] = {}
        self.settings: dict[str, Any] = {}
        self.provider: ModelProvider | None = None
        self.model_selections: dict[str, ModelSelection] = {}
        self.output_dir: Path | None = None
        self.progress: dict[str, Any] = {}
        self._lock = Lock()
        self._terminal: dict[int, list[dict[str, Any]]] = {}
        self._first: dict[int, list[dict[str, Any]]] = {}
        self._exceptions: dict[int, Exception] = {}

    def prepare(self) -> dict[str, EvaluationGroup]:
        """Load and validate native selections without model calls or artifact writes."""
        raise NotImplementedError("Implement dataset preparation in the registered Evaluator subclass.")

    def preflight(self) -> None:
        """Perform any native model probe after validation and artifact initialization."""

    def _profile_overrides(
        self, provider_config: ProviderConfig, defaults: Mapping[str, str],
    ) -> dict[str, dict[str, dict[str, Any]]]:
        """Map each role's override to the (profile, model) entry that role selects.

        Roles sharing one entry must agree, because the entry is shared in the session.
        """
        unknown = self.config.model_overrides.keys() - self.model_selections.keys()
        if unknown:
            raise ValueError(f"model_overrides must refer to selected model roles, not {sorted(unknown)}.")
        overrides: dict[str, dict[str, dict[str, Any]]] = {}
        owner: dict[tuple[str, str], str] = {}
        for role, override in self.config.model_overrides.items():
            selection = self.model_selections[role]
            model_id = provider_config.resolve(
                ModelSelection(selection.profile, selection.model_id or defaults.get(selection.profile)),
            ).model_id
            key = (selection.profile, model_id)
            if key in owner and overrides[key[0]][key[1]] != override:
                raise ValueError(
                    f"Roles {owner[key]!r} and {role!r} select the same model with different overrides."
                )
            owner[key] = role
            overrides.setdefault(selection.profile, {})[model_id] = override
        return overrides

    def validate(self) -> dict[str, Any]:
        """Resolve models, native selections, and graphs once, without creating clients.

        Returns the resolved settings saved by run(). Invalid settings, native data, or graph packages raise before any output directory is created.
        """
        if self.settings:
            return self.settings
        config = self.config
        roles = self.model_roles
        if not roles or len(set(roles)) != len(roles) or any(
            not isinstance(role, str) or not role.strip() for role in roles
        ):
            raise ValueError("Model roles must be distinct nonempty names.")
        if "agent" not in roles:
            raise ValueError("Evaluator model roles must include agent.")
        model_params_defaults = {
            profile: config.models[role] for role, profile in _ROLE_PROFILES.items() if role in config.models
        }
        provider_config = load_provider_config(config.provider_config)
        if "hook" not in config.models and "hook" in provider_config.profiles:
            # With no hook model selected, hook agents run on the executor's model.
            executor_model = provider_config.resolve(
                ModelSelection("executor", config.models.get("agent")),
            ).model_id
            if executor_model not in provider_config.profiles["hook"].models:
                raise ProviderConfigurationError(
                    f"The hook profile does not offer the executor model {executor_model!r}; "
                    "select models.hook or add the model to [agents.hook.models]."
                )
            model_params_defaults["hook"] = executor_model
        sections = {role: _ROLE_PROFILES.get(role, "others") for role in roles}
        # A hook role is reported only when a hook model is selected.
        if "hook" in config.models:
            sections["hook"] = _ROLE_PROFILES["hook"]
        if config.models.keys() - sections.keys():
            raise ValueError("Model selections must refer to requested roles or hook.")
        self.model_selections = {
            role: ModelSelection(section, config.models.get(role))
            for role, section in sections.items()
        }
        self.provider = ModelProvider(
            config.provider_config, model_params_defaults=model_params_defaults,
            model_params_overrides=self._profile_overrides(provider_config, model_params_defaults),
        )
        self.provider.validate(list(self.model_selections.values()))
        metadata = {
            role: self.provider.describe(selection)
            for role, selection in self.model_selections.items()
        }
        model_provenance: dict[str, JsonValue] = {
            "models": {
                role: {
                    "model": value.model_id, "model_id": value.model_id,
                    "provider": value.provider,
                    "params": value.model_dump(mode="json")["parameters"], "region": value.region,
                }
                for role, value in metadata.items()
            },
        }
        self.groups = self.prepare()
        if not self.groups:
            raise ValueError("Supply nonempty evaluation groups.")
        for name, group in self.groups.items():
            if not name or name in {".", ".."} or name.endswith((".", " ")) or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name) or PureWindowsPath(name).is_reserved():
                raise ValueError("Group names must be plain, portable directory names.")
            if not group.task_ids or len(group.task_ids) != len(group.factories) or any(not callable(factory) for factory in group.factories):
                raise ValueError("Each group requires one fresh benchmark factory per selected task.")
        node_limit = None
        if any(agent != "baseline" for agent in config.agents):
            node_limit = NODE_RECURSION_LIMIT if config.node_recursion_limit is None else config.node_recursion_limit
            if config.graph_root is None:
                raise ValueError("Supply graph_root for AgentFlow.")
            self.graphs = {name: PolicyGraph.load(config.graph_root / name / "package") for name in self.groups}
            if "agentflow_full_policy" in config.agents:
                for graph in self.graphs.values():
                    _prepare_full_policy_package(graph)
        self.settings = {**config.model_dump(mode="json"), **model_provenance,
                         "registered_benchmark": config.benchmark,
                         "evaluator": f"{type(self).__module__}:{type(self).__name__}",
                         "tasks": {name: list(group.task_ids) for name, group in self.groups.items()},
                         "node_recursion_limit": node_limit}
        return self.settings

    def publish(self) -> None:
        """Save an atomic progress snapshot; concurrent callers hold the evaluator lock."""
        self.progress["updated_at"] = datetime.now(timezone.utc).isoformat()
        temporary = self.output_dir / "progress.tmp"
        temporary.write_text(json.dumps(self.progress, indent=2) + "\n", encoding="utf-8")
        for attempt in range(5):
            try:
                temporary.replace(self.output_dir / "progress.json")
                break
            except PermissionError:
                if attempt == 4:
                    raise
                # Windows readers can briefly prevent replacement of an open file.
                sleep(0.05)

    def run(self) -> list[dict[str, Any]]:
        """Run the entire configured batch and return ordered results, retaining every attempt.

        Valid zero scores are complete outcomes and are never retried. Execution/scoring failures get at most max_retries fresh attempts. A role model that cannot be built stops the run before any job starts; later per-job model construction failures retain failure.json and ultimately raise; persistence failures propagate immediately. Existing run artifacts are never overwritten.
        """
        self.validate()
        if self.output_dir is not None:
            raise RuntimeError("Create a new Evaluator for another run.")
        output = self.config.output_dir
        if output is not None:
            output = output.resolve()
            if any((output / name).exists() for name in ("run_settings.json", "summary.json", "progress.json")):
                raise FileExistsError("The experiment settings, summary, or progress already exists.")
            output.mkdir(parents=True, exist_ok=True)
        else:
            output = create_eval_run_dir(self.config.benchmark)
        self.output_dir = output
        (output / "run_settings.json").write_text(json.dumps(self.settings, indent=2), encoding="utf-8")
        with _deduplicate_run_warnings():
            try:
                with _runtime_event_context("preflight"):
                    if "agentflow_full_policy" in self.config.agents:
                        for name, graph in self.graphs.items():
                            package = output / "agentflow_full_policy" / name / "package"
                            _prepare_full_policy_package(graph, package)
                            self._full_policy_graphs[name] = PolicyGraph.load(package)
                    with self.provider.open() as session:
                        for role, selection in self.model_selections.items():
                            session.resolve(selection, scope=f"evaluator/check/{role}")
                    self.preflight()
            except Exception as error:
                (output / "preflight_failure.json").write_text(json.dumps({"exception_type": type(error).__name__}), encoding="utf-8")
                raise
            jobs = [{"agent": agent, "group": name, "job": index, "task_id": group.task_ids[index],
                     "state": "pending", "attempts": []}
                    for agent in self.config.agents for name, group in self.groups.items() for index in range(len(group.factories))]
            self.progress = {"phase": "running", "started_at": datetime.now(timezone.utc).isoformat(), "workers": self.config.workers, "jobs": jobs}
            self.publish()
            try:
                with ThreadPoolExecutor(max_workers=self.config.workers) as pool:
                    # Interleave groups while keeping persisted results in selection order.
                    pending = {pool.submit(self._run_job, p) for p in sorted(range(len(jobs)), key=lambda p: jobs[p]["job"])}
                    for future in as_completed(pending):
                        future.result()
                self.progress["phase"] = "failed" if self._exceptions else "finished"
            except BaseException:
                self.progress["phase"] = "interrupted"
                raise
            finally:
                self.progress["finished_at"] = datetime.now(timezone.utc).isoformat()
                self.publish()
            if self._exceptions:
                raise RuntimeError(f"{len(self._exceptions)} jobs ended with runner errors; inspect progress.json and failure.json.") from next(iter(self._exceptions.values()))
            return [row for p in sorted(self._terminal) for row in self._terminal[p]]

    def _run_job(self, position: int) -> None:
        """Run one scheduled agent/task job, saving its attempts and any fresh retries."""
        job = self.progress["jobs"][position]
        agent_name, name, index = job["agent"], job["group"], job["job"]
        prompt = self.groups[name].baseline_prompt if agent_name == "baseline" else None
        graph = None
        if agent_name in {"agentflow", "agentflow_llm_routing"}:
            graph = self.graphs[name]
        elif agent_name == "agentflow_full_policy":
            graph = self._full_policy_graphs[name]
        for attempt in range(1, self.config.max_retries + 2):
            folder = self.output_dir / agent_name / name / f"job_{index}" / f"attempt_{attempt}"
            store = folder / "workspaces"
            if os.name == "nt":
                store = Path("\\\\?\\" + str(store))
            info = {"attempt": attempt, "state": "running", "started_at": datetime.now(timezone.utc).isoformat()}
            with self._lock:
                job.update(state="running")
                job["attempts"].append(info)
                self.publish()
            started = perf_counter()
            error = None
            task = f"{agent_name}/{name}/{job.get('task_id', index)}"
            with _runtime_event_context(task, attempt):
                try:
                    with self.provider.open() as session:
                        factory = self.groups[name].factories[index]
                        benchmark = factory(provider_session=session, model_selections=self.model_selections)
                        if self.config.max_retries and len(list(benchmark.cases())) != 1:
                            raise ValueError("Retries require one case per benchmark factory.")
                        if agent_name == "agentflow_llm_routing":
                            agent = LLMRoutingAgent(
                                graph, node_recursion_limit=self.settings["node_recursion_limit"],
                                provider_session=session,
                            )
                        elif graph is not None:
                            agent = AgentFlow(
                                graph, provider_session=session,
                                workspace_store_root=store,
                                conversation_mode=self.config.conversation_mode,
                                node_recursion_limit=self.settings["node_recursion_limit"],
                                memory_format=self.config.memory_format,
                            )
                        else:
                            agent = BaselineDeepAgent(
                                system_prompt=prompt, max_steps=self.config.max_steps,
                                provider_session=session,
                            )
                        run_result = asyncio.run(benchmark.evaluate(agent))
                    failed = any(report.status != "completed" or result.diagnostics.get("exception_type")
                                 or any(key.endswith("_error") for key in result.diagnostics)
                                 for report, result in zip(run_result.agent_reports, run_result.benchmark_results, strict=True))
                except Exception as caught:
                    error, failed, run_result = caught, True, None
            details = {**self.settings, **self.groups[name].provenance,
                       "models": self.settings["models"],
                       "agent": agent_name, "group": name, "workers": self.config.workers,
                       "attempt": attempt, "max_retries": self.config.max_retries, "duration_seconds": perf_counter() - started,
                       "max_steps": self.config.max_steps if agent_name == "baseline" else None,
                       "node_recursion_limit": self.settings["node_recursion_limit"] if graph is not None else None,
                       "baseline_prompt": prompt if agent_name == "baseline" else None,
                       "conversation_mode": "full" if agent_name == "agentflow_llm_routing" else self.config.conversation_mode if graph is not None else None,
                       "graph_package": str(graph.package_root) if graph is not None else None}
            # Persistence failures propagate: retrying cannot repair unwritable artifacts.
            rows = save_run_results(run_result, folder, details) if run_result is not None else []
            if error:
                folder.mkdir(parents=True, exist_ok=True)
                failure = {"exception_type": type(error).__name__, **details}
                if getattr(error, "retryable", True) is False:
                    failure["retryable"] = False
                (folder / "failure.json").write_text(json.dumps(failure), encoding="utf-8")
            outcomes = [{key: row[key] for key in ("native_ids", "status", "score", "result")} |
                        {"metrics": {key: row["score_components"].get(key) for key in self.metrics}} for row in rows]
            retry_forbidden = getattr(error, "retryable", True) is False or (
                run_result is not None and any(
                    record.diagnostics.get("retryable") is False
                    for record in (*run_result.agent_reports, *run_result.benchmark_results)
                )
            )
            retry = failed and not retry_forbidden and attempt <= self.config.max_retries
            with self._lock:
                info.update(state="finished", finished_at=datetime.now(timezone.utc).isoformat(), failed=bool(failed), outcomes=outcomes)
                if retry_forbidden:
                    info["retryable"] = False
                if error:
                    info["exception_type"] = type(error).__name__
                job.update(state="retrying" if retry else "finished", failed=bool(failed))
                if attempt == 1:
                    self._first[position] = rows
                    (self.output_dir / "first_attempt_summary.json").write_text(json.dumps([row for p in sorted(self._first) for row in self._first[p]], indent=2), encoding="utf-8")
                if not retry:
                    self._terminal[position] = rows
                    if error:
                        self._exceptions[position] = error
                    save_summary([row for p in sorted(self._terminal) for row in self._terminal[p]], self.output_dir)
                self.publish()
            if not retry:
                return
