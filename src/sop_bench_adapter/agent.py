"""Adapt SOP-Bench mock tools to one AgentFlow graph execution."""

import json
import re
import tempfile
import threading
import time
from hashlib import sha256
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, create_model

from executor.cli import _close_provider_models, _coordinator
from executor.graph import PolicyGraph
from executor.request import RequestDocument, RunRequest
from executor.workspace import ExecutionWorkspace

_FINAL_DECISION = re.compile(
    r"<final_decision>\s*(.*?)\s*</final_decision>",
    re.IGNORECASE | re.DOTALL,
)
_FINAL_OUTPUT = re.compile(
    r"<final_output>\s*(.*?)\s*</final_output>",
    re.IGNORECASE | re.DOTALL,
)

BENCHMARK_INTERFACE_CONTRACT = """## SOP-Bench interface contract

Use the structured task data supplied with the request as case inputs and use
the available benchmark tools for verification.
SOP-Bench does not provide separate real-world PDFs, document images, identity
cards, certificates, or other physical-document files. In this test harness,
the structured task fields and results from the available mock tools are the
evidence interfaces. The absence of a separate document file is a property of
the test harness and, by itself, is not missing case information.
Prescribed-format validation evidence may be established through basic,
commonly accepted format checks on the structured task values.
Examples include a plausible URL or domain, a valid email structure, a
non-empty address with recognizable location details, and valid identifier
syntax. Do not require separate document evidence when these checks pass.
Treat information as missing only when the structured task data is unavailable,
a policy-required field is absent, null, or empty, or a required structured
value fails an applicable basic format check. Do not classify information as
missing only because a separate PDF, image, certificate, or other physical
document is not provided. Do not assume that an unavailable file exists.
"""

AGENTFLOW_TASK_LOCATION = """## Task location

The only benchmark input is the account ID. It is present in the request text,
the `account_id` runtime-state value, and the `files/task.json` request document. Use
`list_request_documents` and `read_request_document` to inspect that document.
"""


@dataclass(slots=True)
class SOPBenchAgentResult:
    """Result shape consumed by SOP-Bench's evaluator."""

    output: str
    tool_calls: list[dict[str, Any]]
    reasoning_trace: str | None = None
    execution_time: float = 0.0
    success: bool = True
    error: str | None = None


class AgentFlowSOPBenchAgent:
    """Run a SOP-Bench task through a pre-generated AgentFlow graph."""

    def __init__(
        self,
        package: Path,
        *,
        provider: str = "openrouter",
        workspace_root: Path | None = None,
        model_id: str = "anthropic/claude-sonnet-5",
        reasoning_effort: str = "medium",
    ) -> None:
        self.package = package.resolve()
        self.provider = provider
        self.workspace_root = workspace_root
        self.model_id = model_id
        self.reasoning_effort = reasoning_effort
        self._metrics_lock = threading.Lock()
        self._task_metrics: dict[str, dict[str, int | float]] = {}

    def execute(
        self,
        sop: str,
        task: dict[str, Any],
        tools: Any,
    ) -> SOPBenchAgentResult:
        """Execute one benchmark task and return its scored decision."""

        del sop  # The generated graph is the reviewed SOP representation.
        started_at = time.perf_counter()
        task_key = _task_key(task)
        calls: list[dict[str, Any]] = []
        runtime_tools = _wrap_tools(tools, calls)
        temporary_root: tempfile.TemporaryDirectory[str] | None = None
        if self.workspace_root is None:
            temporary_root = tempfile.TemporaryDirectory(
                prefix="agentflow-sop-bench-"
            )
            workspace_root = Path(temporary_root.name)
        else:
            task_key = str(
                task.get("account_id")
                or task.get("po_number")
                or task.get("business_id")
                or json.dumps(task, sort_keys=True)
            )
            task_directory = re.sub(
                r"[^A-Za-z0-9._-]",
                "_",
                task_key,
            )[:80]
            digest = sha256(task_key.encode("utf-8")).hexdigest()[:8]
            workspace_root = (
                self.workspace_root / f"{task_directory}-{digest}"
            )

        coordinator = None
        workspace: ExecutionWorkspace | None = None
        try:
            workspace = ExecutionWorkspace.initialize(
                graph=PolicyGraph.load(self.package),
                request=RunRequest(
                    text=(
                        "Execute this SOP-Bench case using the generated "
                        f"{self.package.name} graph package. The only case "
                        f"input is account_id={task_key}."
                    ),
                    documents=(
                        RequestDocument(
                            name="task.json",
                            media_type="application/json",
                            value=json.dumps(task).encode("utf-8"),
                        ),
                    ),
                    retain_documents=False,
                ),
                workspace_store_root=workspace_root,
            )
            workspace.update_runtime_state({"account_id": task_key})
            _add_benchmark_runtime_guidance(workspace.executor_prompt_path)
            coordinator = _coordinator(
                workspace,
                self.provider,
                record_model_calls=True,
                tools=runtime_tools,
                executor_model=self.model_id,
                executor_reasoning_effort=self.reasoning_effort,
            )
            status = coordinator.run()
            summaries = [
                entry["result"]["summary"]
                for entry in workspace.history.entries
                if entry["status"] == "completed" and entry["result"]
            ]
            reasoning = "\n\n".join(summaries)
            decision = _extract_final_decision(reasoning)
            success = status == "completed" and decision is not None
            return SOPBenchAgentResult(
                output=(
                    f"<final_decision>{decision}</final_decision>"
                    if decision is not None
                    else ""
                ),
                tool_calls=calls,
                reasoning_trace=reasoning,
                execution_time=time.perf_counter() - started_at,
                success=success,
                error=None if success else f"AgentFlow ended with status {status}",
            )
        except Exception as error:
            return SOPBenchAgentResult(
                output="",
                tool_calls=calls,
                execution_time=time.perf_counter() - started_at,
                success=False,
                error=str(error),
            )
        finally:
            if workspace is not None:
                self._record_metrics(
                    task_key,
                    workspace,
                    time.perf_counter() - started_at,
                )
            if coordinator is not None:
                _close_provider_models(coordinator)
                connection = getattr(
                    coordinator.executor.checkpointer,
                    "conn",
                    None,
                )
                if connection is not None:
                    connection.close()
            if temporary_root is not None:
                temporary_root.cleanup()

    def benchmark_task_metrics(self) -> dict[str, dict[str, int | float]]:
        """Return isolated per-task model usage for benchmark reporting."""
        with self._metrics_lock:
            return {
                key: dict(metrics) for key, metrics in self._task_metrics.items()
            }

    def _record_metrics(
        self,
        task_key: str,
        workspace: ExecutionWorkspace,
        execution_time: float,
    ) -> None:
        usages = [
            entry.get("usage") or {}
            for entry in workspace.history.entries
        ]
        input_tokens = sum(int(usage.get("input_tokens", 0)) for usage in usages)
        output_tokens = sum(int(usage.get("output_tokens", 0)) for usage in usages)
        metrics: dict[str, int | float] = {
            "model_call_count": sum(
                int(usage.get("model_call_count", 0)) for usage in usages
            ),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "cache_read_tokens": sum(
                int(usage.get("cache_read_tokens", 0)) for usage in usages
            ),
            "model_latency_ms": sum(
                int(usage.get("model_latency_ms", 0)) for usage in usages
            ),
            "execution_time_seconds": execution_time,
        }
        with self._metrics_lock:
            self._task_metrics[task_key] = metrics


def _extract_final_decision(text: str) -> str | None:
    outputs = _FINAL_OUTPUT.findall(text)
    if outputs:
        try:
            value = json.loads(outputs[-1])
        except json.JSONDecodeError:
            return None
        decision = value.get("escalation_status")
        return decision.strip() if isinstance(decision, str) else None
    matches = _FINAL_DECISION.findall(text)
    return matches[-1].strip() if matches else None


def _task_key(task: dict[str, Any]) -> str:
    account_id = task.get("account_id")
    if isinstance(account_id, str) and account_id:
        return account_id
    return json.dumps(task, ensure_ascii=False, sort_keys=True, default=str)


def _add_benchmark_runtime_guidance(prompt_path: Path) -> None:
    """Add benchmark-only guidance to the runtime system prompt."""

    prompt = prompt_path.read_text(encoding="utf-8")
    sections = []
    if BENCHMARK_INTERFACE_CONTRACT.strip() not in prompt:
        sections.append(BENCHMARK_INTERFACE_CONTRACT.strip())
    if AGENTFLOW_TASK_LOCATION.strip() not in prompt:
        sections.append(AGENTFLOW_TASK_LOCATION.strip())
    if not sections:
        return
    appended = "\n\n".join(sections)
    prompt_path.write_text(
        f"{prompt.rstrip()}\n\n{appended}\n",
        encoding="utf-8",
    )


def _wrap_tools(
    manager: Any,
    calls: list[dict[str, Any]],
) -> list[StructuredTool]:
    wrapped: list[StructuredTool] = []
    for item in manager.get_tool_specs():
        spec = item.get("toolSpec", item)
        name = spec["name"]
        schema = spec.get("inputSchema", {}).get("json", {})
        args_schema = _args_model(name, schema)

        def invoke(_name: str = name, **parameters: Any) -> Any:
            parameters = {
                key: value
                for key, value in parameters.items()
                if value is not None
            }
            call = manager.execute_tool(_name, parameters)
            record = {
                "tool": call.tool_name,
                "parameters": call.parameters,
                "result": call.result,
                "success": call.success,
                "error": call.error,
            }
            calls.append(record)
            if not call.success:
                raise ValueError(call.error or f"Tool {_name} failed")
            return call.result

        wrapped.append(
            StructuredTool.from_function(
                func=invoke,
                name=name,
                description=spec.get("description", name),
                args_schema=args_schema,
            )
        )
    return wrapped


def _args_model(name: str, schema: dict[str, Any]) -> type[BaseModel]:
    required = set(schema.get("required", []))
    fields: dict[str, tuple[Any, Any]] = {}
    for field_name, field_schema in schema.get("properties", {}).items():
        annotation = _json_type(field_schema)
        default = ... if field_name in required else None
        if default is None:
            annotation = annotation | None
        fields[field_name] = (annotation, default)
    return create_model(f"{name}Input", **fields)


def _json_type(schema: dict[str, Any]) -> Any:
    value_type = schema.get("type")
    if value_type == "integer":
        return int
    if value_type == "number":
        return float
    if value_type == "boolean":
        return bool
    if value_type == "array":
        return list[_json_type(schema.get("items", {}))]
    if value_type == "object":
        return dict[str, Any]
    return str
