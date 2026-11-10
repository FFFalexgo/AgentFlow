"""Native referral-abuse tools and decision scoring with shared case execution."""

import csv
import importlib.util
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pandas as pd
from langchain_core.tools import ToolException
from pydantic import Field, create_model

from evaluator import AgentReport, Benchmark, BenchmarkResult, EvaluatorTool, PreparedCase, RequestDocumentSpec
from evaluator.tools import ToolSession
from provider import ModelSelection, ProviderSession

DATASET_ROOT = Path(__file__).resolve().parents[2] / "dataset/sop-bench"
BENCHMARK_NAME = "referral_abuse_detection_v2"
FINAL_DECISION_NODE = "emit_final_decision_xml"


def _load_source(path: Path) -> ModuleType:
    """Load standalone native tools/parser without the upstream package's agent imports."""
    spec = importlib.util.spec_from_file_location(f"sop_bench_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load SOP-Bench source: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@dataclass(frozen=True)
class SOPTask:
    """One CSV row with public inputs separated from its private decision label."""

    index: int
    inputs: dict[str, str]
    expected_output: str


class SOPBench(Benchmark):
    """Select referral-abuse v2 rows; models and execution belong to the caller.

    Args:
        task_ids: Original CSV row IDs in requested order, or all rows when omitted.
        num_trials: Positive number of independent trials per selected row.
        dataset_root: Download root containing src/amazon_sop_bench; defaults to the repository snapshot.
    """

    def __init__(
        self, *, task_ids: Sequence[str] | None = None, num_trials: int = 1, dataset_root: Path = DATASET_ROOT,
        provider_session: ProviderSession | None = None,
        model_selections: Mapping[str, ModelSelection] | None = None,
    ) -> None:
        super().__init__(provider_session=provider_session, model_selections=model_selections)
        if num_trials < 1:
            raise ValueError("num_trials must be positive.")
        self.dataset_root = Path(dataset_root).resolve()
        self.folder = self.dataset_root / "src/amazon_sop_bench/benchmarks/data" / BENCHMARK_NAME
        metadata = json.loads((self.folder / "metadata.json").read_text(encoding="utf-8"))
        if metadata["input_columns"] != ["account_id"] or metadata["output_columns"] != ["final_decision"]:
            raise ValueError("This integration supports referral-abuse v2's account_id/final_decision contract.")
        with (self.folder / "test_set_with_outputs.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        if not rows or any(not row.get("account_id") or not row.get("final_decision") for row in rows):
            raise ValueError("Every task requires account_id and final_decision.")
        if len({row["account_id"] for row in rows}) != len(rows):
            raise ValueError("Account IDs must identify unique source rows.")
        available = {str(index): SOPTask(index, {"account_id": row["account_id"]}, row["final_decision"]) for index, row in enumerate(rows)}
        self.task_ids = tuple(available) if task_ids is None else tuple(task_ids)
        if not self.task_ids or len(set(self.task_ids)) != len(self.task_ids) or set(self.task_ids) - available.keys():
            raise ValueError("Task IDs must be distinct original CSV row IDs.")
        self.tasks = tuple(available[task_id] for task_id in self.task_ids)
        self.num_trials = num_trials
        self.sop = (self.folder / "sop.txt").read_text(encoding="utf-8")

    def cases(self) -> Iterable[tuple[SOPTask, int]]:
        """Keep source row and trial order independent of execution IDs."""
        return ((task, trial) for task in self.tasks for trial in range(self.num_trials))

    def task_id(self, case: tuple[SOPTask, int]) -> str:
        return str(case[0].index)

    def native_ids(self, case: tuple[SOPTask, int]) -> dict[str, str | int]:
        task, trial = case
        return {"benchmark": BENCHMARK_NAME, "task_id": str(task.index), "index": task.index, "trial": trial, **task.inputs}

    def prepare_case(self, case: tuple[SOPTask, int]) -> "SOPPreparedCase":
        return SOPPreparedCase(case[0], self.dataset_root)

    def finalize_result(self, case: tuple[SOPTask, int], prepared: "SOPPreparedCase | None", result: BenchmarkResult) -> BenchmarkResult:
        """Retain native call evidence and completeness even on failed executions."""
        trajectory = prepared.session.trajectory if prepared is not None else ()
        results = [message for message in trajectory if message.role == "tool"]
        successful = sum(not message.error for message in results)
        return result.model_copy(update={
            "score_components": {"native_evaluation_complete": False, **result.score_components,
                                 "tool_call_count": len(results), "successful_tool_calls": successful,
                                 "tool_accuracy": successful / len(results) if results else None},
            "diagnostics": {**result.diagnostics, "trajectory": [message.model_dump(mode="json") for message in trajectory]},
        })


class SOPPreparedCase(PreparedCase):
    """Own native tools and score the terminal structured decision or baseline output."""

    def __init__(self, task: SOPTask, dataset_root: Path) -> None:
        self.task = task
        self.dataset_root = dataset_root
        self.session = ToolSession({"assistant": ()})
        self.manager = None
        self.parser = None
        super().__init__((), text=(
            f"Process account_id={task.inputs['account_id']} using the supplied SOP and benchmark tools. "
            "task.json contains the case identifier; obtain other account evidence through the tools. "
            "Return the final decision as <final_decision>your decision</final_decision>."
        ), documents=(RequestDocumentSpec(name="task.json", media_type="application/json", content=json.dumps(task.inputs).encode("utf-8")),))

    def open(self) -> None:
        """Load fresh native evidence and automatically expose the supplied tool specs."""
        source = self.dataset_root / "src/amazon_sop_bench"
        folder = source / "benchmarks/data" / BENCHMARK_NAME
        self.manager = _load_source(folder / "tools.py").ReferralAbuseDetectionV2Manager()
        self.parser = _load_source(source / "evaluation/parser.py").OutputParser()
        definitions = json.loads((folder / "toolspecs.json").read_text(encoding="utf-8"))
        tools = []
        for definition in definitions:
            spec = definition["toolSpec"]
            name = spec["name"]
            schema = spec["inputSchema"]["json"]
            if schema.get("required") != ["account_id"] or set(schema["properties"]) != {"account_id"} or schema["properties"]["account_id"]["type"] != "string":
                raise ValueError(f"Unsupported native argument schema for {name}.")
            args_schema = create_model(f"{name}Input", account_id=(str, Field(description=schema["properties"]["account_id"].get("description", ""))))
            method = getattr(self.manager, name)

            def invoke(account_id: str, _method=method) -> dict:
                try:
                    value = _method(account_id=account_id)
                except ValueError as error:
                    raise ToolException(str(error)) from error
                # pandas treats the policy enum "None" as NaN. Preserve real null dates.
                if "account_rehabilitation_status" in value and pd.isna(value["account_rehabilitation_status"]):
                    value["account_rehabilitation_status"] = "None"
                return value

            tools.append(EvaluatorTool(name, spec["description"], invoke, args_schema))
        self.session = ToolSession({"assistant": tools})
        self.tools = tuple(self.session.wrap_tool("assistant", tool.name) for tool in tools)

    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        """Use the native parser/comparison; a wrong answer remains a complete zero."""
        if self.session.execution_error:
            raise RuntimeError("Native tool execution failed.")
        if report.status != "completed":
            return BenchmarkResult(
                execution_id=report.execution_id, score=0.0,
                terminal_reason=report.status,
                score_components={"native_evaluation_complete": False, "execution_completed": False},
            )
        output = _decision_output(report)
        parsed = self.parser.parse_decision(output, ["final_decision"])
        correct = self.parser.compare_decisions(parsed.get("decision"), self.task.expected_output)
        return BenchmarkResult(
            execution_id=report.execution_id, score=float(correct),
            score_components={"native_evaluation_complete": True, "decision_correct": correct, "execution_completed": True},
            terminal_reason="completed",
            diagnostics={"predicted_output": parsed.get("decision"), "output_format": parsed["format"]},
        )

    def close(self) -> None:
        """Release native evidence and prevent calls after case completion."""
        self.session.close()
        self.tools = ()
        self.manager = None
        self.parser = None


def _decision_output(report: AgentReport) -> str:
    """Read validated terminal XML from AgentFlow history, or explicit baseline text."""
    history_path = report.artifacts.get("history")
    if not history_path:
        return report.output
    history = json.loads(Path(history_path).read_text(encoding="utf-8"))
    terminal = next(
        (entry for entry in reversed(history["entries"])
         if entry["node_id"] == FINAL_DECISION_NODE),
        None,
    )
    if terminal is None or terminal["status"] != "completed":
        raise ValueError(f"SOP-Bench requires a completed {FINAL_DECISION_NODE} result.")
    result = terminal.get("result") or {}
    structured = result.get("structured_result") or {}
    output = structured.get("final_decision_xml")
    match = (
        re.fullmatch(r"<final_decision>([^<>&]+)</final_decision>", output)
        if isinstance(output, str) else None
    )
    if match is None or not match.group(1).strip():
        raise ValueError("SOP-Bench requires valid structured_result.final_decision_xml.")
    return output
