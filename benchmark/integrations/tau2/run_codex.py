"""Run five cases per domain through AgentFlow and a DeepAgent baseline."""

import argparse
import asyncio
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from time import perf_counter

from codex_provider import CodexAppServerChatModel, CodexProviderError
from evaluator import AgentFlow, BaselineDeepAgent, save_results, save_summary
from executor.graph import PolicyGraph

from .dataset import load_tasks
from .provider import Tau2Benchmark, Tau2Config

MODEL = "gpt-5.6-luna"
PACKAGE = Path(__file__).with_name("smoke_package")
ROOT = Path(__file__).resolve().parents[3]
BASELINE_PROMPT = "This is a conversation integration smoke test; native business tools are unavailable. Call ask_customer once to clarify the request, unless the opening already contains a termination token. Do not claim to look up or change orders, accounts, or devices. Summarize the customer's request and explain what requires native tools. Do not ask another question after a termination token."


async def main() -> None:
    """Validate selection, then execute and save explicitly labeled smoke results."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--agent", choices=("agentflow", "baseline", "both"), default="both")
    parser.add_argument("--max-steps", type=int, default=200, help="DeepAgent baseline graph-step budget (separate from customer-call limits).")
    parser.add_argument("--output-dir", type=Path, help="New directory for persistent results and case histories.")
    parser.add_argument("--num-trials", type=int, default=1)
    args = parser.parse_args()
    if args.max_steps < 1:
        parser.error("--max-steps must be at least 1.")
    if args.num_trials < 1:
        parser.error("--num-trials must be at least 1.")
    output = (args.output_dir or ROOT / "runtime" / f"tau2_codex_{datetime.now():%Y%m%d_%H%M%S_%f}").resolve()
    if output.exists():
        parser.error(f"Output directory already exists: {output}")
    PolicyGraph.load(PACKAGE)
    selections = {}
    for domain in ("retail", "telecom"):
        selections[domain] = tuple(task.id for task in load_tasks(domain)[:5])
        if len(selections[domain]) != 5:
            raise ValueError(f"Five {domain} cases are required.")
        print(f"{domain}: {', '.join(selections[domain])}", flush=True)
    if args.check_only:
        print(f"Baseline max steps: {args.max_steps}; output: {output}", flush=True)
        return

    model = CodexAppServerChatModel(model=MODEL, reasoning_effort="low")
    user_model = CodexAppServerChatModel(model=MODEL, reasoning_effort="low")

    def customer(system: str, messages: Sequence[dict[str, str]]) -> str:
        response = user_model.invoke([
            ("system", system),
            *((message["role"], message["content"]) for message in messages),
        ])
        if not isinstance(response.content, str):
            raise ValueError("The customer simulator must return text.")
        return response.content

    try:
        model.invoke("Reply with OK.")
        output.mkdir(parents=True, exist_ok=False)
        print(f"Conversation smoke artifacts: {output}", flush=True)
        agent_names = ("agentflow", "baseline") if args.agent == "both" else (args.agent,)
        failed = False
        summary = []
        for agent_name in agent_names:
            agent = AgentFlow(
                PACKAGE, model=model, model_id=MODEL, profile_key="codex",
                workspace_store_root=output / agent_name / "cases",
            ) if agent_name == "agentflow" else BaselineDeepAgent(
                model,
                system_prompt=BASELINE_PROMPT,
                max_steps=args.max_steps,
            )
            for domain, task_ids in selections.items():
                print(f"Running {agent_name}: {domain} ({len(task_ids)} cases)", flush=True)
                benchmark = Tau2Benchmark(
                    Tau2Config(domain=domain, task_ids=task_ids, num_trials=args.num_trials, max_ask_customer=2),
                    chat_model=customer,
                )
                started = perf_counter()
                cases = list(benchmark.cases())
                run = await benchmark.evaluate(agent)
                # Preserve native case identity even when preparation or execution failed.
                run = run.model_copy(update={"benchmark_results": tuple(
                    result.model_copy(update={"native_ids": {
                        **result.native_ids,
                        "index": case.task.index,
                        "task_id": case.task.id,
                        "trial": case.trial,
                    }})
                    for case, result in zip(cases, run.benchmark_results, strict=True)
                )})
                document = {
                    "scoring_mode": "conversation_smoke_only",
                    "agent": agent_name,
                    "architecture": "agentflow" if agent_name == "agentflow" else "deepagent",
                    "provider": "codex",
                    "model": MODEL,
                    "simulator_model": MODEL,
                    "reasoning_effort": "low",
                    "max_ask_customer": 2,
                    "domain": domain,
                    "group_duration_seconds": perf_counter() - started,
                }
                if agent_name == "baseline":
                    document["max_steps"] = args.max_steps
                summary.extend(save_results(
                    run, output / agent_name / domain, document,
                ))
                save_summary(summary, output)
                for report, result in zip(run.agent_reports, run.benchmark_results):
                    failed |= report.status != "completed" or result.terminal_reason.endswith("_error")
                    print(
                        f"{agent_name} {report.run_id}: status={report.status}, "
                        f"communication_smoke_score={result.score}",
                        flush=True,
                    )
        if failed:
            raise SystemExit("Some smoke cases failed; inspect the saved reports.")
    finally:
        model.close()
        user_model.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except CodexProviderError as error:
        raise SystemExit(str(error)) from None
