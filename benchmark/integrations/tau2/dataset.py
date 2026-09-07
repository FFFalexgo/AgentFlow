"""Read tau2 task cases directly from the dataset JSON.

No dependency on the tau2 Python package. This reads the task files shipped in
``benchmark/dataset/tau2`` so the interface layer needs only the dataset, not
tau2's runtime, environment, or evaluator code.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_DEFAULT_DATASET_ROOT = (
    Path(__file__).resolve().parents[2] / "dataset" / "tau2" / "data" / "tau2"
)


@dataclass(frozen=True, slots=True)
class Tau2Task:
    """One tau2 task case, as loaded from the dataset JSON."""

    id: str
    domain: str
    instructions: str
    communicate_info: tuple[str, ...] = ()
    raw: dict[str, Any] = field(default_factory=dict)


def _instructions_text(user_scenario: dict[str, Any]) -> str:
    instructions = user_scenario.get("instructions")
    if isinstance(instructions, str):
        return instructions
    if not isinstance(instructions, dict):
        return ""
    parts: list[str] = []
    for key in ("reason_for_call", "known_info", "unknown_info", "task_instructions"):
        value = instructions.get(key)
        if value:
            parts.append(f"{key}: {value}")
    persona = user_scenario.get("persona")
    if persona:
        parts.append(f"persona: {persona}")
    return "\n".join(parts)


def domain_tasks_path(domain: str, dataset_root: Path | None = None) -> Path:
    """Return the tasks.json path for one domain."""

    root = dataset_root or _DEFAULT_DATASET_ROOT
    return root / "domains" / domain / "tasks.json"


def load_tasks(
    domain: str,
    *,
    dataset_root: Path | None = None,
    task_ids: tuple[str, ...] | None = None,
) -> list[Tau2Task]:
    """Load tasks for one domain, optionally filtered to an ordered id subset."""

    path = domain_tasks_path(domain, dataset_root)
    if not path.is_file():
        raise FileNotFoundError(f"tau2 tasks not found: {path}")
    raw_tasks = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw_tasks, list):
        raise ValueError(f"Expected a list of tasks in {path}")

    tasks = [_to_task(raw, domain) for raw in raw_tasks]
    if task_ids is None:
        return tasks

    requested = list(task_ids)
    if len(requested) != len(set(requested)):
        raise ValueError("task_ids must be unique.")
    by_id = {task.id: task for task in tasks}
    missing = [task_id for task_id in requested if task_id not in by_id]
    if missing:
        raise ValueError(f"Unknown tau2 task ids: {missing}")
    return [by_id[task_id] for task_id in requested]


def _to_task(raw: dict[str, Any], domain: str) -> Tau2Task:
    criteria = raw.get("evaluation_criteria") or {}
    communicate = criteria.get("communicate_info") or []
    return Tau2Task(
        id=str(raw["id"]),
        domain=domain,
        instructions=_instructions_text(raw.get("user_scenario") or {}),
        communicate_info=tuple(str(item) for item in communicate),
        raw=raw,
    )
