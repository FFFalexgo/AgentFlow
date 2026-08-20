"""Deterministic scoring for case-specific ordered tool chains."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class ToolChainStageScore:
    """Match details for one sequential stage of a golden tool chain."""

    expected: tuple[str, ...]
    matched: tuple[str, ...]
    passed: bool


@dataclass(frozen=True, slots=True)
class ToolChainScore:
    """Ordered coverage of successful calls against a staged golden chain."""

    matched: int
    total: int
    score: float
    stages: tuple[ToolChainStageScore, ...]

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable score document."""

        return {
            "matched": self.matched,
            "total": self.total,
            "score": self.score,
            "reward": int(self.matched == self.total),
            "stages": [asdict(stage) for stage in self.stages],
        }


def score_ordered_tool_chain(
    calls: Sequence[str | Mapping[str, Any]],
    chain: Sequence[Sequence[str]],
    *,
    dependencies: Sequence[Sequence[str]] | None = None,
) -> ToolChainScore:
    """Score required calls and only the ordering constraints that matter.

    When ``dependencies`` is omitted, the historical staged-chain behavior is
    preserved. When supplied, each pair is ``(prerequisite, dependent)``;
    unrelated required calls may occur in any order.
    """

    names = [_successful_name(call) for call in calls]
    successful_names = [name for name in names if name is not None]
    if dependencies is not None:
        return _score_dependencies(successful_names, chain, dependencies)

    cursor = 0
    matched_total = 0
    stage_scores: list[ToolChainStageScore] = []
    prior_stage_passed = True

    for raw_stage in chain:
        stage = tuple(raw_stage)
        if not stage or len(stage) != len(set(stage)):
            raise ValueError(
                "Each tool-chain stage must contain unique tool names."
            )
        positions: dict[str, int] = {}
        if prior_stage_passed:
            for index in range(cursor, len(successful_names)):
                name = successful_names[index]
                if name in stage and name not in positions:
                    positions[name] = index
                if len(positions) == len(stage):
                    break
        matched = tuple(name for name in stage if name in positions)
        passed = len(matched) == len(stage) and prior_stage_passed
        matched_total += len(matched)
        stage_scores.append(
            ToolChainStageScore(
                expected=stage,
                matched=matched,
                passed=passed,
            )
        )
        if passed:
            cursor = max(positions.values()) + 1
        else:
            prior_stage_passed = False

    total = sum(len(stage) for stage in chain)
    return ToolChainScore(
        matched=matched_total,
        total=total,
        score=matched_total / total if total else 1.0,
        stages=tuple(stage_scores),
    )


def _score_dependencies(
    successful_names: Sequence[str],
    chain: Sequence[Sequence[str]],
    dependencies: Sequence[Sequence[str]],
) -> ToolChainScore:
    required = [name for stage in chain for name in stage]
    if len(required) != len(set(required)):
        raise ValueError(
            "Dependency-scored tool chains require unique event names."
        )

    prerequisites: dict[str, set[str]] = {name: set() for name in required}
    for raw_dependency in dependencies:
        if len(raw_dependency) != 2:
            raise ValueError(
                "Each tool dependency must contain a prerequisite and dependent."
            )
        prerequisite, dependent = raw_dependency
        if prerequisite not in prerequisites or dependent not in prerequisites:
            raise ValueError(
                "Tool dependencies must reference events in the required chain."
            )
        if prerequisite == dependent:
            raise ValueError("A tool event cannot depend on itself.")
        prerequisites[dependent].add(prerequisite)

    positions = {
        name: [
            index
            for index, successful_name in enumerate(successful_names)
            if successful_name == name
        ]
        for name in required
    }
    matched_names: set[str] = set()
    for name in required:
        for position in positions[name]:
            if all(
                any(prior < position for prior in positions[prerequisite])
                for prerequisite in prerequisites[name]
            ):
                matched_names.add(name)
                break

    stage_scores = tuple(
        ToolChainStageScore(
            expected=tuple(stage),
            matched=tuple(name for name in stage if name in matched_names),
            passed=all(name in matched_names for name in stage),
        )
        for stage in chain
    )
    total = len(required)
    matched_total = len(matched_names)
    return ToolChainScore(
        matched=matched_total,
        total=total,
        score=matched_total / total if total else 1.0,
        stages=stage_scores,
    )


def _successful_name(call: str | Mapping[str, Any]) -> str | None:
    if isinstance(call, str):
        return call
    if call.get("success", True) is not True:
        return None
    event = call.get("event")
    if isinstance(event, str):
        return event
    name = call.get("name", call.get("tool"))
    return name if isinstance(name, str) else None
