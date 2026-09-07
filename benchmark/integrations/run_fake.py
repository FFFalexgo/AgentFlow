"""Offline smoke run of the bridge with a fake benchmark/agent.

Shows the intended pattern: subclass `Benchmark` and `PreparedCase`, implement
the abstract methods, and call `benchmark.evaluate(agent)`.

Run: PYTHONPATH=src ./.venv/bin/python benchmark/integrations/run_fake.py
"""

import asyncio

from evaluator import (
    AgentReport,
    AgentRequest,
    Benchmark,
    BenchmarkResult,
    EvaluatorTool,
    PreparedCase,
)


class FakeCase(PreparedCase):
    def __init__(self, run_id: str):
        super().__init__(
            request=AgentRequest(run_id=run_id, text=f"handle {run_id}"),
            tools=[EvaluatorTool(name="noop", description="does nothing", func=lambda: "ok")],
        )

    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        score = 1.0 if report.status == "completed" else 0.0
        return BenchmarkResult(run_id=report.run_id, score=score)


class FakeBenchmark(Benchmark):
    def cases(self):
        return ["task_0", "task_1"]

    def prepare_case(self, case):
        return FakeCase(case)


class FakeAgent:
    async def run(self, request: AgentRequest, tools) -> AgentReport:
        return AgentReport(run_id=request.run_id, status="completed")


def main() -> None:
    run = asyncio.run(FakeBenchmark().evaluate(FakeAgent()))
    for result in run.benchmark_results:
        print(f"{result.run_id}: score={result.score}")


if __name__ == "__main__":
    main()
