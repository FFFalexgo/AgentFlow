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
    def __init__(self, task_id: str):
        super().__init__(
            text=f"handle {task_id}",
            tools=[EvaluatorTool(name="noop", description="does nothing", func=lambda: "ok")],
        )

    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        score = 1.0 if report.status == "completed" else 0.0
        return BenchmarkResult(execution_id=report.execution_id, score=score)


class FakeBenchmark(Benchmark):
    def cases(self):
        return ["task_0", "task_1"]

    def prepare_case(self, case):
        return FakeCase(case)

    def task_id(self, case):
        return case


class FakeAgent:
    async def run(self, request: AgentRequest, tools) -> AgentReport:
        return AgentReport(execution_id=request.execution_id, status="completed")


def main() -> None:
    run = asyncio.run(FakeBenchmark().evaluate(FakeAgent()))
    for result in run.benchmark_results:
        print(f"{result.execution_id}: score={result.score}")


if __name__ == "__main__":
    main()
