"""Banking selection and validation for the standard AgentFlow evaluator."""

from typing import Literal

from evaluator import EvaluationGroup

from benchmark.integrations.scheduled import ScheduledConfig, ScheduledEvaluator

from .provider import BankingBenchmark


class BankingConfig(ScheduledConfig):
    """Reject configurations intended for another registry entry."""

    benchmark: Literal["tau_banking"] = "tau_banking"


class BankingEvaluator(ScheduledEvaluator):
    """Run the Banking text suite with all 698 public documents."""

    config_type = BankingConfig
    dataset = "tau"
    revision = "fc0055dc4e0a316c3f83133267fbd6faaa770992"

    def prepare(self) -> dict[str, EvaluationGroup]:
        """Select tasks and group them by their native domain."""
        return self.prepare_groups(BankingBenchmark)
