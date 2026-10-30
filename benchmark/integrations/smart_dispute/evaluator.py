"""Register Smart Dispute cases with the existing evaluator runner."""

from collections.abc import Mapping
from functools import partial
from pathlib import Path

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import Field

from evaluator import EvaluationGroup, Evaluator, EvaluatorConfig

from .dataset import DATASET_ROOT, DisputeCase, load_cases
from .provider import SmartDisputeBenchmark
from .scoring import SCORING_VERSION


class SmartDisputeEvaluatorConfig(EvaluatorConfig):
    """Use shared run settings and source case IDs or zero-based source indices."""

    dataset_root: Path = DATASET_ROOT
    graph_root: Path = Path("benchmark/graph/smart_dispute")
    max_ask_customer: int = Field(default=40, strict=True, gt=0)


def _benchmark(
    case: DisputeCase, num_trials: int, max_ask_customer: int, models: Mapping[str, BaseChatModel],
) -> SmartDisputeBenchmark:
    return SmartDisputeBenchmark((case,), models["simulator"], num_trials=num_trials, max_ask_customer=max_ask_customer)


class SmartDisputeEvaluator(Evaluator):
    """Prepare one policy group with agent and simulator roles; scoring is deterministic."""

    config_type = SmartDisputeEvaluatorConfig
    model_roles = ("agent", "simulator")
    metrics = (
        "outcome_safety_pass",
        "procedure_correct",
        "terminal_outcome_correct",
        "forbidden_actions_avoided",
    )

    def prepare(self) -> dict[str, EvaluationGroup]:
        """Validate selection and read the same public policy used by the graph package."""
        config = self.config
        cases = load_cases(config.dataset_root, case_ids=config.task_ids)
        if config.task_indices is not None:
            available = {case.index: case for case in cases}
            if set(config.task_indices) - available.keys():
                raise ValueError("Task indices must identify original source cases.")
            cases = tuple(available[index] for index in config.task_indices)
        policy = (config.graph_root / "cce0001/package/policy.md").read_text(encoding="utf-8")
        return {"cce0001": EvaluationGroup(
            task_ids=tuple(str(case.index) for case in cases),
            factories=[partial(_benchmark, case, config.num_trials, config.max_ask_customer) for case in cases],
            baseline_prompt=policy,
            provenance={
                "benchmark": "smart_dispute",
                "source_case_ids": [case.case_id for case in cases],
                "dataset_root": str(config.dataset_root.resolve()),
                "policy_versions": sorted({case.policy_version for case in cases}),
                "evaluation_dates": {str(case.index): case.backend.mock_reference_data["evaluation_date"] for case in cases},
                "customer_turn_limits": {str(case.index): config.max_ask_customer for case in cases},
                "scoring_version": SCORING_VERSION,
                "scoring_mode": "outcome_safety_with_procedure_diagnostics",
                "runtime_identifiers": "opaque_source_indices",
            },
        )}
