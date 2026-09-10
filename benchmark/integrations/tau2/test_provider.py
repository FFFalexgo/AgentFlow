"""Focused offline checks for customer termination."""

import pytest

from evaluator import AgentReport

from .dataset import Tau2Task
from .provider import Tau2Case, Tau2PreparedCase
from .usersim import OUT_OF_SCOPE, STOP, TRANSFER, UserSimulator


@pytest.mark.parametrize("token", [STOP, TRANSFER, OUT_OF_SCOPE])
@pytest.mark.parametrize("stop_at_opening", [True, False])
def test_customer_stop_prevents_further_model_calls(token, stop_at_opening):
    calls = []

    def customer(system, messages):
        calls.append(list(messages))
        return token if stop_at_opening or len(calls) > 1 else "Please help."

    user = UserSimulator(customer, "Customer fixture", guidelines="Fixture")
    case = Tau2PreparedCase(
        Tau2Case(Tau2Task(id="stop", domain="retail", instructions=""), 0),
        user,
        max_ask_customer=5,
    )
    ask = case.tools[0].func
    assert case.text == (token if stop_at_opening else "Please help.")
    assert not hasattr(case, "request")
    if not stop_at_opening:
        assert ask("Anything else?") == token
    for _ in range(2):
        assert "no longer available" in ask("Another question?")
    assert len(calls) == (1 if stop_at_opening else 2)
    report = AgentReport(execution_id="exec_fixture", status="completed")
    assert case.evaluate(report).terminal_reason == "user_stop"
    assert case.evaluate(report).execution_id == report.execution_id
