"""Offline smoke run of the tau2 interface layer with fakes.

Uses the real tau2 dataset cases but a fake chat model (user simulator) and a
fake agent, so it needs no network, no LLM, and no tau2 Python package.

Run as a module so the package-relative import resolves:

    PYTHONPATH=src:benchmark/integrations ./.venv/bin/python -m tau2.run_fake
"""

import asyncio

from evaluator import AgentReport

from .provider import Tau2Benchmark, Tau2Config


class FakeChatModel:
    """A deterministic customer: answers once, then ends the conversation."""

    def __call__(self, system, messages) -> str:
        turns = sum(1 for m in messages if m["role"] == "user")
        if turns >= 2:
            return "That's everything, thanks! ###STOP###"
        return "Hi, I need help with my recent order."


class FakeAgent:
    """Asks the customer one question, then reports a fixed answer."""

    async def run(self, request, tools) -> AgentReport:
        ask = next(t for t in tools if t.name == "ask_customer")
        ask.func("Could you share your order number?")
        return AgentReport(
            execution_id=request.execution_id,
            status="completed",
            output="I have resolved your request.",
        )


def main() -> None:
    config = Tau2Config(domain="retail", task_ids=("0", "1"), num_trials=1)
    benchmark = Tau2Benchmark(config, FakeChatModel())
    run = asyncio.run(benchmark.evaluate(FakeAgent()))
    for result in run.benchmark_results:
        print(
            f"{result.execution_id}: score={result.score} "
            f"components={dict(result.score_components)} reason={result.terminal_reason}"
        )


if __name__ == "__main__":
    main()
