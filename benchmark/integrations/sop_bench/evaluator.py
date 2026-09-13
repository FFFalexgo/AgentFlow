"""SOP-Bench dataset preparation for the shared Evaluator."""

from collections.abc import Mapping
from functools import partial
from pathlib import Path

from langchain_core.language_models.chat_models import BaseChatModel

from evaluator import EvaluationGroup, Evaluator, EvaluatorConfig

from .provider import BENCHMARK_NAME, DATASET_ROOT, SOPBench

SOURCE_REVISION = "2fdce4c57e6b02b725d5437ec079c142cffd8e07"


class SOPBenchEvaluatorConfig(EvaluatorConfig):
    """Use the referral-abuse dataset and graph with shared selection and run settings."""

    dataset_root: Path = DATASET_ROOT
    graph_root: Path = Path("benchmark/graph/sop_bench")


def _benchmark(task_id: str, config: SOPBenchEvaluatorConfig, models: Mapping[str, BaseChatModel]) -> SOPBench:
    return SOPBench(task_ids=(task_id,), num_trials=config.num_trials, dataset_root=config.dataset_root)


class SOPBenchEvaluator(Evaluator):
    """Prepare native referral-abuse rows; this benchmark needs only the agent model."""

    config_type = SOPBenchEvaluatorConfig

    def prepare(self) -> dict[str, EvaluationGroup]:
        """Select original CSV rows, the public SOP, and fresh per-task constructors."""
        config = self.config
        ids = tuple(str(index) for index in config.task_indices) if config.task_indices is not None else config.task_ids
        selection = SOPBench(task_ids=ids, num_trials=config.num_trials, dataset_root=config.dataset_root)
        revision = SOURCE_REVISION if selection.dataset_root == DATASET_ROOT.resolve() else None
        return {BENCHMARK_NAME: EvaluationGroup(
            task_ids=selection.task_ids,
            factories=[partial(_benchmark, task_id, config) for task_id in selection.task_ids],
            baseline_prompt=selection.sop,
            provenance={"benchmark": BENCHMARK_NAME, "task_ids": selection.task_ids,
                        "dataset_root": str(selection.dataset_root), "source_revision": revision,
                        "data_revision": revision, "scoring_mode": "native_decision"},
        )}
