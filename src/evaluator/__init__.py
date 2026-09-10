"""AgentFlow benchmark evaluator bridge.

Core contracts and the shared serial evaluation loop. Benchmark provider
integrations live outside this package and are imported explicitly by callers,
so the core stays importable when a provider's dependencies are unavailable.
"""

from evaluator.agentflow import AgentFlow
from evaluator.baseline import BaselineDeepAgent
from evaluator.contracts import (
    Agent,
    AgentReport,
    AgentRequest,
    Benchmark,
    BenchmarkResult,
    BenchmarkRun,
    PreparedCase,
    RequestDocumentSpec,
    Tool,
)
from evaluator.evaluate import evaluate
from evaluator.results import (
    create_eval_run_dir,
    save_run_results,
    save_summary,
)
from evaluator.tools import EvaluatorTool, build_base_tool, build_base_tools

__all__ = [
    "Agent",
    "AgentFlow",
    "AgentReport",
    "AgentRequest",
    "Benchmark",
    "BenchmarkResult",
    "BenchmarkRun",
    "BaselineDeepAgent",
    "EvaluatorTool",
    "PreparedCase",
    "RequestDocumentSpec",
    "Tool",
    "build_base_tool",
    "build_base_tools",
    "evaluate",
    "create_eval_run_dir",
    "save_run_results",
    "save_summary",
]
