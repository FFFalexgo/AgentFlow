"""Script the known Banking controls using only test models."""

import json
from pathlib import Path

from tests.evaluator.native_replay import main

from ..provider import BankingBenchmark


def actions(harness: Path, task: str) -> list[tuple]:
    """Read test-only control actions without adding the scoring key to model context."""
    path = harness / "data/tau2/domains/banking_knowledge/tasks" / f"{task}.json"
    expected = json.loads(path.read_bytes())["evaluation_criteria"]["actions"]
    return [(a["name"], a["arguments"]) for a in expected if a["requestor"] == "assistant"]


def steps(root: Path, task: str) -> list[tuple]:
    """Supply only the allowlisted Banking actor actions."""
    calls = [("KB_search", {"query": "policy"})]
    if task == "task_102":
        calls.extend(actions(root, task))
        message = "Consider TechFlow Labs."
    elif task == "task_001":
        message = "Consider the Gold Rewards Card."
    elif task == "task_004":
        message = "I will transfer you to a human agent."
    else:
        raise ValueError("Unexpected Banking replay task")
    calls.append(("ask_customer", {"message": message}))
    return calls


if __name__ == "__main__":
    main("tau_banking", BankingBenchmark, steps)
