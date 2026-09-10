"""Run five retail and five telecom conversation smoke tasks using Bedrock."""

import argparse
import asyncio
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from time import perf_counter

from langchain_aws import ChatBedrockConverse

from aws import AWSConfigurationError, AWSSettings, create_bedrock_client, load_aws_settings, load_bedrock_model_ids
from evaluator import AgentFlow, BaselineDeepAgent, BenchmarkRun, save_run_results, save_summary
from executor.graph import PolicyGraph

from .dataset import load_tasks
from .provider import Tau2Benchmark, Tau2Config

PACKAGE = Path(__file__).with_name("smoke_package")
ROOT = Path(__file__).resolve().parents[3]
BASELINE_PROMPT = "This is a conversation integration smoke test; native business tools are unavailable. Call ask_customer once to clarify the request, unless the opening already contains a termination token. Do not claim to look up or change orders, accounts, or devices. Summarize the customer's request and explain what requires native tools. Do not ask another question after a termination token."


def run_task(
    agent_name: str,
    config: Tau2Config,
    output: Path,
    max_steps: int,
    settings: AWSSettings,
    model_id: str,
    customer_model_id: str,
) -> BenchmarkRun:
    """Execute one task's trials with a private Bedrock client and simulator."""
    client = create_bedrock_client(settings)
    try:
        model = ChatBedrockConverse(model=model_id, client=client, bedrock_client=client)
        user_model = ChatBedrockConverse(model=customer_model_id, client=client, bedrock_client=client)

        def customer(system: str, messages: Sequence[dict[str, str]]) -> str:
            response = user_model.invoke([
                ("system", system),
                *((message["role"], message["content"]) for message in messages),
            ])
            return response.text

        agent = AgentFlow(
            PACKAGE, model=model, model_id=model_id, profile_key="amazon_bedrock",
            workspace_store_root=output / agent_name / "cases",
        ) if agent_name == "agentflow" else BaselineDeepAgent(
            model, system_prompt=BASELINE_PROMPT, max_steps=max_steps,
        )
        benchmark = Tau2Benchmark(config, chat_model=customer)
        cases = list(benchmark.cases())
        run = asyncio.run(benchmark.evaluate(agent))
        # Preserve native case identity even when preparation or execution failed.
        return run.model_copy(update={"benchmark_results": tuple(
            result.model_copy(update={"native_ids": {
                **result.native_ids,
                "index": case.task.index,
                "task_id": case.task.id,
                "trial": case.trial,
            }})
            for case, result in zip(cases, run.benchmark_results, strict=True)
        )})
    finally:
        client.close()


def main() -> None:
    """Select fixtures, execute concurrent tasks, and save ordered smoke results."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--agent", choices=("agentflow", "baseline", "both"), default="both")
    parser.add_argument("--model", help="Bedrock model ID; defaults to agents.executor in config/agents.toml.")
    parser.add_argument("--customer-model", help="Customer model ID; defaults to the agent model.")
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--max-steps", type=int, default=200, help="DeepAgent baseline graph-step budget.")
    parser.add_argument("--num-trials", type=int, default=1)
    parser.add_argument("--output-dir", type=Path, help="New directory for results and case histories.")
    args = parser.parse_args()
    for name in ("workers", "max_steps", "num_trials"):
        if getattr(args, name) < 1:
            parser.error(f"--{name.replace('_', '-')} must be at least 1.")
    model_id = args.model if args.model is not None else load_bedrock_model_ids().get("executor")
    if not isinstance(model_id, str) or not model_id.strip():
        parser.error("Provide --model or configure agents.executor.model_id in config/agents.toml.")
    model_id = model_id.strip()
    customer_model_id = model_id if args.customer_model is None else args.customer_model.strip()
    if not customer_model_id:
        parser.error("--customer-model must not be blank.")
    settings = load_aws_settings()
    output = (args.output_dir or ROOT / "runtime" / f"tau2_bedrock_{datetime.now():%Y%m%d_%H%M%S_%f}").resolve()
    if output.exists():
        parser.error(f"Output directory already exists: {output}")
    PolicyGraph.load(PACKAGE)
    selections = {}
    for domain in ("retail", "telecom"):
        selections[domain] = tuple(task.id for task in load_tasks(domain)[:5])
        if len(selections[domain]) != 5:
            raise ValueError(f"Five {domain} cases are required.")
        print(f"{domain}: {', '.join(selections[domain])}", flush=True)
    print(f"Agent model: {model_id}; customer model: {customer_model_id}; workers: {args.workers}", flush=True)
    print(f"Conversation smoke artifacts: {output}", flush=True)
    if args.check_only:
        return

    output.mkdir(parents=True, exist_ok=False)
    agent_names = ("agentflow", "baseline") if args.agent == "both" else (args.agent,)
    summary = []
    failed = False
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for agent_name in agent_names:
            for domain, task_ids in selections.items():
                print(f"Running {agent_name}: {domain} ({len(task_ids)} tasks)", flush=True)
                started = perf_counter()
                futures = [pool.submit(
                    run_task, agent_name,
                    Tau2Config(domain=domain, task_ids=(task_id,), num_trials=args.num_trials, max_ask_customer=2),
                    output, args.max_steps, settings, model_id, customer_model_id,
                ) for task_id in task_ids]
                runs = [future.result() for future in futures]
                run = BenchmarkRun(
                    agent_reports=tuple(report for task_run in runs for report in task_run.agent_reports),
                    benchmark_results=tuple(result for task_run in runs for result in task_run.benchmark_results),
                )
                provenance = {
                    "scoring_mode": "conversation_smoke_only",
                    "agent": agent_name,
                    "architecture": "agentflow" if agent_name == "agentflow" else "deepagent",
                    "provider": "bedrock",
                    "model": model_id,
                    "simulator_model": customer_model_id,
                    "region": settings.effective_region,
                    "max_ask_customer": 2,
                    "domain": domain,
                    "workers": args.workers,
                    "group_duration_seconds": perf_counter() - started,
                }
                if agent_name == "baseline":
                    provenance["max_steps"] = args.max_steps
                summary.extend(save_run_results(run, output / agent_name / domain, provenance))
                save_summary(summary, output)
                for report, result in zip(run.agent_reports, run.benchmark_results, strict=True):
                    failed |= report.status != "completed" or result.terminal_reason.endswith("_error")
                    print(f"{agent_name} {report.execution_id}: status={report.status}, communication_smoke_score={result.score}", flush=True)
    if failed:
        raise SystemExit("Some smoke cases failed; inspect the saved reports.")


if __name__ == "__main__":
    try:
        main()
    except AWSConfigurationError as error:
        raise SystemExit(str(error)) from None
