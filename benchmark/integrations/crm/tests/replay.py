"""Script the known CRM controls using only test models."""

from pathlib import Path

from tests.evaluator.native_replay import main

from ..provider import CrmBenchmark


def steps(root: Path, task: str) -> list[tuple]:
    """Supply only the allowlisted CRM actor actions."""
    if task != "commerce_returns_23":
        raise ValueError("Unexpected CRM replay task")
    return [
        ("search_policy", {"query": "returns"}),
        ("authenticate_customer", {"customer_id": "CUST-501", "pin": "1234"}),
        ("ask_customer", {"message": "Please confirm."}),
        ("check_return_eligibility", {"order_id": "ORD-9002"}),
        ("ask_customer", {"message": "I cannot return that order."}),
    ]


if __name__ == "__main__":
    main("crm", CrmBenchmark, steps)
