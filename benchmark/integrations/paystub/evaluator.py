"""Paystub dataset preparation for the shared Evaluator."""

from collections.abc import Mapping
from functools import partial
from pathlib import Path

from langchain_core.language_models.chat_models import BaseChatModel

from evaluator import EvaluationGroup, Evaluator, EvaluatorConfig

from .provider import DEFAULT_DATASET, PaystubBenchmark, load_tasks

GROUP_NAME = "paystub"


class PaystubEvaluatorConfig(EvaluatorConfig):
    """Use the paystub dataset and graph with shared selection and run settings."""

    dataset_path: Path = DEFAULT_DATASET
    graph_root: Path = Path("benchmark/graph")


def _benchmark(task_id: str, config: PaystubEvaluatorConfig, models: Mapping[str, BaseChatModel]) -> PaystubBenchmark:
    return PaystubBenchmark(dataset_path=config.dataset_path, task_ids=(task_id,), num_trials=config.num_trials)


class PaystubEvaluator(Evaluator):
    """Prepare native paystub pages; this benchmark needs only the agent model."""

    config_type = PaystubEvaluatorConfig
    metrics = ("check_accuracy",)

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
                factories=[partial(_benchmark, task_id, config) for task_id in selection.task_ids],
                provenance={
                    "benchmark": GROUP_NAME,
                    "task_ids": selection.task_ids,
                    "dataset_path": str(config.dataset_path),
                    "scoring_mode": "per_check_verdict_agreement",
                },
            )
        }
