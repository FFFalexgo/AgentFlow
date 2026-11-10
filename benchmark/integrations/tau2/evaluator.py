"""Tau2 dataset preparation and judge preflight for the shared Evaluator."""

import json
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from evaluator import EvaluationGroup, Evaluator, EvaluatorConfig, TrajectoryMessage

from .dataset import _DEFAULT_DATASET_ROOT, load_tasks, validate_native_task
from .provider import Tau2Benchmark, Tau2Config
from .scoring import judge_assertions
from .tools import SOURCE_ROOT

SOURCE_REVISION = "672227c6b6676edc20d57ea53b7000262aae77b9"
# Match tau2.agent.llm_agent without importing its optional LiteLLM runtime.
BASELINE_PROMPT = """<instructions>
You are a customer service agent that helps the user according to the <policy> provided below.
In each turn you can either:
- Send a message to the user.
- Make a tool call.
You cannot do both at the same time.

Try to be helpful and always follow the policy. Always make sure you generate valid JSON only.
</instructions>
<policy>
{domain_policy}
</policy>"""


class Tau2EvaluatorConfig(EvaluatorConfig):
    """Add Tau2 domains, split selection, and customer interaction budgets."""

    dataset_root: Path = _DEFAULT_DATASET_ROOT
    graph_root: Path = Path("benchmark/graph/tau2")
    domains: tuple[Literal["retail", "telecom"], ...] = ("retail", "telecom")
    split: str = "test"
    max_ask_customer: int = Field(default=40, strict=True, gt=0)
    max_user_tool_turns: int = Field(default=20, strict=True, gt=0)

    @model_validator(mode="after")
    def validate_domains(self) -> "Tau2EvaluatorConfig":
        """Keep explicit source IDs unambiguous across domains."""
        if not self.domains or len(set(self.domains)) != len(self.domains):
            raise ValueError("Select each domain once.")
        if (self.task_ids is not None or self.task_indices is not None) and len(self.domains) != 1:
            raise ValueError("Task IDs/indices require exactly one domain.")
        return self


def load_baseline_prompt(config: Tau2Config) -> str:
    """Match native tau2's system prompt and selected domain policy formatting."""
    filenames = {"retail": ("policy.md",), "telecom": ("main_policy.md", "tech_support_manual.md")}[config.domain]
    folder = (config.dataset_root or _DEFAULT_DATASET_ROOT) / "domains" / config.domain
    policies = [(folder / name).read_text(encoding="utf-8") for name in filenames]
    domain_policy = policies[0]
    if config.domain == "telecom":
        domain_policy = f"<main_policy>\n{policies[0]}\n</main_policy>\n<tech_support_policy>\n{policies[1]}\n</tech_support_policy>"
    return BASELINE_PROMPT.format(domain_policy=domain_policy)


class Tau2Evaluator(Evaluator):
    """Prepare fresh native tasks; the base class owns agents and batch execution."""

    config_type = Tau2EvaluatorConfig
    model_roles = ("agent", "simulator", "judge")
    metrics = ("environment_reward", "action_reward")

    def prepare(self) -> dict[str, EvaluationGroup]:
        """Validate native criteria and select source tasks without invoking models."""
        config = self.config
        groups = {}
        self.needs_judge = False
        for domain in config.domains:
            tasks = load_tasks(domain, dataset_root=config.dataset_root, task_split=config.split, task_ids=config.task_ids)
            if config.task_indices is not None:
                by_index = {task.index: task for task in tasks}
                if set(config.task_indices) - by_index.keys():
                    raise ValueError("Source indices must belong to the selected split.")
                tasks = [by_index[index] for index in config.task_indices]
            if not tasks:
                raise ValueError("Selection contains no tasks.")
            for task in tasks:
                validate_native_task(task)
                criteria = task.raw.get("evaluation_criteria") or {}
                self.needs_judge |= "NL_ASSERTION" in criteria.get("reward_basis", ["DB", "COMMUNICATE"]) and bool(criteria.get("nl_assertions"))
            native = Tau2Config(domain=domain, task_ids=tuple(task.id for task in tasks), dataset_root=config.dataset_root,
                                task_split=config.split, num_trials=config.num_trials, max_ask_customer=config.max_ask_customer,
                                max_user_tool_turns=config.max_user_tool_turns)
            groups[domain] = EvaluationGroup(
                task_ids=native.task_ids,
                factories=[partial(Tau2Benchmark, replace(native, task_ids=(task.id,))) for task in tasks],
                baseline_prompt=load_baseline_prompt(native) if "baseline" in config.agents else "",
                provenance={"domain": domain, "task_ids": native.task_ids, "split": config.split,
                            "scoring_mode": "native", "source_revision": SOURCE_REVISION,
                            "data_revision": SOURCE_REVISION if config.dataset_root.resolve() == _DEFAULT_DATASET_ROOT.resolve() else None,
                            "source_loading": "direct", "tau2_source_root": str(SOURCE_ROOT), "simulator_seed": None},
            )
        return groups

    def preflight(self) -> None:
        """Probe required NL judging once and save the probe separately from task scores."""
        if self.needs_judge:
            with self.provider.open() as session:
                handle = session.resolve(self.model_selections["judge"], scope="evaluator/preflight/judge")
                probe: list[bool] | None = None
                try:
                    probe = judge_assertions(
                        (TrajectoryMessage(role="assistant", content="Hello"),),
                        ["The agent said Hello."], handle.model,
                    )
                finally:
                    (self.output_dir / "judge_probe.json").write_text(json.dumps({
                        "valid_response": probe is not None, "outcomes": probe,
                        "agent_record": handle.metadata.model_dump(mode="json", exclude_none=True),
                        "usage": handle.usage,
                    }), encoding="utf-8")
