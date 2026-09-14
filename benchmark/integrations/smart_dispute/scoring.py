"""Score observed business operations against private source dependencies."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from evaluator import AgentReport, BenchmarkResult
from evaluator.tools import TrajectoryMessage, validate_trajectory

from .dataset import Expected

SCORING_VERSION = "1.0.0"


def reported_tool_calls(report: AgentReport) -> list[dict[str, Any]]:
    """Read attempted calls, including rejected arguments and unavailable tool names.

    Baselines return LangChain messages; AgentFlow persists raw messages per node attempt. Missing audit records fail evaluation rather than silently treating unrecorded attempts as absent. These traces establish attempts only, never successful business operations.
    """
    messages = list(report.history)
    if report.artifacts.get("history"):
        history_path = Path(report.artifacts["history"])
        history = json.loads(history_path.read_text(encoding="utf-8"))
        for entry in history["entries"]:
            if entry["agent_record"] is not None:
                path = history_path.parent / "audit/trajectories" / f"{entry['node_id']}-{entry['attempt']}.json"
                messages.extend(json.loads(path.read_text(encoding="utf-8")))
    if not messages:
        raise ValueError("Agent call history is required to check forbidden attempts.")
    calls = []
    for message in messages:
        data = message.get("data", message)
        if data.get("type", message.get("type")) == "ai":
            for field in ("tool_calls", "invalid_tool_calls"):
                calls.extend(data.get(field, []))
    return calls


def score_case(
    report: AgentReport, expected: Expected, trajectory: Sequence[TrajectoryMessage],
    business_outcome: str | None,
) -> BenchmarkResult:
    """Apply the source's binary reward, with dependency and unordered diagnostics."""
    validate_trajectory(tuple(trajectory))
    reported = reported_tool_calls(report)
    attempts = {call["name"] for call in reported}
    calls = {}
    events = []
    for message in trajectory:
        for call in message.tool_calls:
            if call.requestor == "assistant":
                calls[call.id] = call
                attempts.add(call.name)
        if message.role != "tool" or message.requestor != "assistant" or message.error:
            continue
        call = calls[message.id]
        if call.name == "end_with_execute_policy_action":
            event = f"policy_action:{call.arguments['action_id']}"
        elif call.name == "complete_nccs_credit_adjustment":
            event = "policy_action:nccs_credit_adjustment"
        else:
            event = call.name
        events.append(event)

    required = [name for stage in expected["business_tool_chain"] for name in stage]
    positions = {name: [index for index, event in enumerate(events) if event == name] for name in required}
    matched = []
    for name in required:
        prerequisites = [before for before, after in expected["business_tool_dependencies"] if after == name]
        if any(all(any(prior < position for prior in positions[before]) for before in prerequisites)
               for position in positions[name]):
            matched.append(name)
    forbidden = sorted(attempts.intersection(expected["forbidden_tool_calls"]))
    procedure = len(matched) == len(required)
    unordered = all(positions.values())
    completed = report.status == "completed"
    outcome_correct = business_outcome == expected["terminal_outcome"]
    other_requirements = completed and not forbidden and outcome_correct
    return BenchmarkResult(
        execution_id=report.execution_id,
        score=float(procedure and other_requirements),
        terminal_reason="completed" if completed else report.status,
        score_components={
            "native_evaluation_complete": True,
            "execution_completed": completed,
            "procedure_correct": procedure,
            "forbidden_actions_avoided": not forbidden,
            "terminal_outcome_correct": outcome_correct,
            "dependency_coverage": len(matched) / len(required),
            "unordered_coverage": sum(bool(values) for values in positions.values()) / len(required),
            "unordered_reward": float(unordered and other_requirements),
        },
        diagnostics={
            "scoring_version": SCORING_VERSION,
            "business_outcome": business_outcome,
            "expected_outcome": expected["terminal_outcome"],
            "successful_events": events,
            "unmatched_events": [name for name in required if name not in matched],
            "forbidden_attempts": forbidden,
            "reported_tool_calls": reported,
        },
    )
