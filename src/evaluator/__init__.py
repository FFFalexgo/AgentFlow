"""AgentFlow benchmark evaluator bridge.

Core contracts, the shared serial evaluation loop, graph loading, and optional Codex/AWS model setup. Benchmark integrations live outside this package and are imported explicitly by callers. Concrete model providers are loaded only when selected.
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
    ConversationMessage,
    ConversationTurn,
    PreparedCase,
    RequestDocumentSpec,
    Tool,
)
from evaluator.evaluate import evaluate
from evaluator.evaluator import EvaluationGroup, Evaluator, EvaluatorConfig
from evaluator.interaction import ModelConversation
from evaluator.llm_routing import LLMRoutingAgent
from evaluator.providers import ModelProvider
from evaluator.results import (
    create_eval_run_dir,
    save_run_results,
    save_summary,
)
from evaluator.tools import (
    EvaluatorTool,
    ToolCallRecord,
    ToolSession,
    TrajectoryMessage,
    build_base_tool,
    build_base_tools,
    index_tools,
)
from executor.graph import PolicyGraph

__all__ = [
    "Agent",
    "AgentFlow",
    "AgentReport",
    "AgentRequest",
    "Benchmark",
    "BenchmarkResult",
    "BenchmarkRun",
    "BaselineDeepAgent",
    "ConversationMessage",
    "ConversationTurn",
    "EvaluatorTool",
    "Evaluator",
    "EvaluatorConfig",
    "EvaluationGroup",
    "LLMRoutingAgent",
    "ModelProvider",
    "ModelConversation",
    "PolicyGraph",
    "PreparedCase",
    "RequestDocumentSpec",
    "Tool",
    "ToolCallRecord",
    "ToolSession",
    "TrajectoryMessage",
    "build_base_tool",
    "build_base_tools",
    "index_tools",
    "evaluate",
    "create_eval_run_dir",
    "save_run_results",
    "save_summary",
]
