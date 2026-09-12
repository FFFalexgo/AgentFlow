"""Read tau2 task cases directly from the dataset JSON.

No dependency on the tau2 Python package. This reads the task files shipped in
``benchmark/dataset/tau2`` so the interface layer needs only the dataset, not
tau2's runtime, environment, or evaluator code.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ConfigDict, JsonValue, TypeAdapter
from typing_extensions import NotRequired, Required, TypedDict
from typing import Literal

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
    index: int | None = None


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


def load_tasks(
    domain: str,
    *,
    dataset_root: Path | None = None,
    task_ids: tuple[str, ...] | None = None,
    task_split: str | None = None,
) -> list[Tau2Task]:
    """Load tasks for one domain, optionally filtered to an ordered id subset."""

    root = dataset_root or _DEFAULT_DATASET_ROOT
    path = root / "domains" / domain / "tasks.json"
    if not path.is_file():
        raise FileNotFoundError(f"tau2 tasks not found: {path}")
    raw_tasks = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw_tasks, list):
        raise ValueError(f"Expected a list of tasks in {path}")

    tasks = [_to_task(raw, domain, index) for index, raw in enumerate(raw_tasks)]
    if task_split is not None:
        splits = json.loads((path.parent / "split_tasks.json").read_text(encoding="utf-8"))
        if task_split not in splits:
            raise ValueError(f"Unknown task split: {task_split}")
        selected = set(splits[task_split])
        tasks = [task for task in tasks if task.id in selected]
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


def _to_task(raw: dict[str, Any], domain: str, index: int) -> Tau2Task:
    criteria = raw.get("evaluation_criteria") or {}
    communicate = (criteria.get("communicate_info") or []) if isinstance(criteria, dict) else []
    return Tau2Task(
        id=str(raw["id"]),
        domain=domain,
        instructions=_instructions_text(raw.get("user_scenario") or {}),
        communicate_info=tuple(str(item) for item in communicate),
        raw=raw,
        index=index,
    )


class ActionData(TypedDict):
    action_id: str
    name: str
    arguments: dict[str, JsonValue]
    requestor: NotRequired[Literal["assistant", "user"]]
    compare_args: NotRequired[list[str] | None]


class StateCallData(TypedDict):
    env_type: Literal["assistant", "user"]
    func_name: str
    arguments: dict[str, JsonValue]
    assert_value: NotRequired[bool]
    message: NotRequired[str | None]


class CriteriaData(TypedDict, total=False):
    actions: list[ActionData] | None
    env_assertions: list[StateCallData] | None
    communicate_info: list[str] | None
    nl_assertions: list[str] | None
    reward_basis: list[Literal["DB", "ENV_ASSERTION", "ACTION", "COMMUNICATE", "NL_ASSERTION"]]


class InitializationData(TypedDict, total=False):
    agent_data: dict[str, JsonValue] | None
    user_data: dict[str, JsonValue] | None


class InitialData(TypedDict, total=False):
    initialization_data: InitializationData | None
    initialization_actions: list[StateCallData] | None
    message_history: list[dict[str, JsonValue]] | None


class TaskData(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(strict=True, extra="allow")
    id: Required[str]
    evaluation_criteria: CriteriaData | None
    initial_state: InitialData | None
    user_tools: list[str] | None


_TASK_DATA = TypeAdapter(TaskData)


def validate_native_task(task: Tau2Task) -> None:
    """Validate source fields once without retaining a second task representation."""
    _TASK_DATA.validate_python(task.raw, strict=True)
    history = (task.raw.get("initial_state") or {}).get("message_history") or []
    for message in history:
        if message.get("tool_calls") or message.get("role") not in {"assistant", "user"}:
            raise ValueError("Tool-call initialization history is unsupported.")
        if not isinstance(message.get("content"), str):
            raise ValueError("Initial conversation content must be text.")
