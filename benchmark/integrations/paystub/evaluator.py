"""Paystub dataset preparation for the shared Evaluator."""

from functools import partial
from pathlib import Path

from evaluator import EvaluationGroup, Evaluator, EvaluatorConfig

from .provider import DEFAULT_DATASET, PaystubBenchmark, load_tasks

GROUP_NAME = "paystub"

# The AgentFlow graph reports each check as a separate node's structured_result; the
# baseline has no graph nodes, so its contract is one JSON object keyed by check name
# instead (read back in provider.py's `baseline_structured_results`). The 11 names and
# the shape of each "verification" object are exactly those the policy below defines.
_BASELINE_CHECKS = (
    "Current_Base_Pay", "Current_Gross_Pay", "YTD_Gross_Pay", "Current_Total_Deductions",
    "YTD_Total_Deductions", "Current_Net_Pay", "YTD_Net_Pay", "Expected_Fields",
    "Numerical_Fields", "EI", "CPP",
)
BASELINE_PROMPT = (
    "Verify this paystub page using the policy below. For each of these checks, apply its rule and "
    f"produce the structured result it defines: {', '.join(_BASELINE_CHECKS)}.\n\n"
    "Respond with ONLY one JSON object (no prose, no markdown fence) whose top-level keys are "
    "exactly those check names. Each value must be an object with a single \"verification\" key "
    "holding exactly the fields that check's rule defines (see \"Shared output fields\" for the "
    "calculation checks, and each rule's own output fields for Expected_Fields, Numerical_Fields, "
    "EI, and CPP), including an empty \"_sources\": {} inside each verification object."
)


class PaystubEvaluatorConfig(EvaluatorConfig):
    """Use the paystub dataset and graph with shared selection and run settings."""

    dataset_path: Path = DEFAULT_DATASET
    graph_root: Path = Path("benchmark/graph")


def load_baseline_prompt(graph_root: Path) -> str:
    """Pair the JSON output contract with the same public policy the graph nodes use."""
    policy = (graph_root / GROUP_NAME / "package/policy.md").read_text(encoding="utf-8")
    return "\n\n".join([BASELINE_PROMPT, policy])


class PaystubEvaluator(Evaluator):
    """Prepare native paystub pages; this benchmark needs only the agent model."""

    config_type = PaystubEvaluatorConfig
    metrics = ("procedure_correct", "outcome_correct", "check_accuracy")

    def prepare(self) -> dict[str, EvaluationGroup]:
        """Select source pages and fresh per-page benchmark constructors."""
        config = self.config
        available = load_tasks(config.dataset_path)
        if config.task_indices is not None:
            order = list(available)
            task_ids = tuple(order[index] for index in config.task_indices)
        elif config.task_ids is not None:
            task_ids = config.task_ids
        else:
            task_ids = tuple(available)
        selection = PaystubBenchmark(dataset_path=config.dataset_path, task_ids=task_ids, num_trials=config.num_trials)
        return {
            GROUP_NAME: EvaluationGroup(
                task_ids=selection.task_ids,
                factories=[partial(PaystubBenchmark, dataset_path=config.dataset_path, task_ids=(task_id,), num_trials=config.num_trials) for task_id in selection.task_ids],
                baseline_prompt=load_baseline_prompt(config.graph_root) if "baseline" in config.agents else "",
                provenance={
                    "benchmark": GROUP_NAME,
                    "task_ids": selection.task_ids,
                    "dataset_path": str(config.dataset_path),
                    "scoring_mode": "binary_case_judgement",
                },
            )
        }
