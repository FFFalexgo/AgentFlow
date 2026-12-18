"""CRM selection and validation for the standard AgentFlow evaluator."""

from typing import Literal

from evaluator import EvaluationGroup

from benchmark.integrations.scheduled import ScheduledConfig, ScheduledEvaluator

from .provider import CrmBenchmark


class CrmConfig(ScheduledConfig):
    """Reject configurations intended for another registry entry."""

    benchmark: Literal["crm"] = "crm"


class CrmEvaluator(ScheduledEvaluator):
    """Evaluate CRM tasks with one isolated policy per domain."""

    config_type = CrmConfig
    dataset = "crm"
    revision = "08d474628c2e4bd287b84bd7fb49f8d8e4ec316f"
    judge_prompt = "semantic-communication-v6"

    def prepare(self) -> dict[str, EvaluationGroup]:
        """Select tasks and group them by their native domain."""
        return self.prepare_groups(CrmBenchmark)
