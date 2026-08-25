"""Run the minimal happy-path conversation simulation experiment."""

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from codex import CodexAppServerChatModel
from dispute_benchmark.simulation import (
    LLMCustomerSimulator,
    run_full_policy_simulation,
    run_graph_simulation,
    run_llm_router_simulation,
)
from executor.graph import PolicyGraph
from executor.usage import UsageCallback
from openrouter_client import create_openrouter_model


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run graph, LLM-router, and raw-policy simulations."
    )
    parser.add_argument(
        "--scenario",
        type=Path,
        default=PROJECT_ROOT / "fixtures" / "dispute_happy_path_mock.json",
    )
    parser.add_argument(
        "--package",
        type=Path,
        default=PROJECT_ROOT / "graph" / "cce0001" / "package",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "results" / "dispute-happy-path-simulation",
    )
    parser.add_argument(
        "--arm",
        choices=("graph", "llm-router", "baseline", "both", "all"),
        default="both",
    )
    parser.add_argument("--model", default="gpt-5.6-terra")
    parser.add_argument("--customer-model", default="gpt-5.6-terra")
    parser.add_argument(
        "--agent-provider",
        choices=("codex", "openrouter", "openrouter-haiku"),
        default="codex",
        help="Provider used by the tested graph, router, or baseline agent.",
    )
    parser.add_argument("--reasoning-effort", default="medium")
    parser.add_argument("--customer-reasoning-effort", default="medium")
    arguments = parser.parse_args()

    scenario = json.loads(arguments.scenario.read_text(encoding="utf-8"))
    arguments.output_dir.mkdir(parents=True, exist_ok=True)
    reports: dict[str, object] = {}

    if arguments.arm in {"graph", "both", "all"}:
        customer_model = CodexAppServerChatModel(
            model=arguments.customer_model,
            reasoning_effort=arguments.customer_reasoning_effort,
        )
        try:
            customer = LLMCustomerSimulator(
                customer_model,
                scenario["simulation"]["customer_facts"],
            )
            reports["graph"] = run_graph_simulation(
                graph=PolicyGraph.load(arguments.package),
                scenario=scenario,
                customer=customer,
                workspace_store_root=arguments.output_dir / "graph-runtime",
                provider=arguments.agent_provider,
                model=arguments.model,
                reasoning_effort=arguments.reasoning_effort,
            )
            reports["graph"]["models"] = _model_provenance(arguments)
        finally:
            customer_model.close()
        _write_report(arguments.output_dir / "graph-report.json", reports["graph"])

    if arguments.arm in {"llm-router", "all"}:
        router_model, usage_callback = _direct_model(arguments)
        customer_model = CodexAppServerChatModel(
            model=arguments.customer_model,
            reasoning_effort=arguments.customer_reasoning_effort,
        )
        try:
            customer = LLMCustomerSimulator(
                customer_model,
                scenario["simulation"]["customer_facts"],
            )
            task_key = scenario["case_id"]
            if arguments.agent_provider == "codex":
                with router_model.track_task(task_key):
                    reports["llm-router"] = run_llm_router_simulation(
                        graph=PolicyGraph.load(arguments.package),
                        scenario=scenario,
                        customer=customer,
                        model=router_model,
                        haiku_compat=False,
                    )
                model_usage = router_model.benchmark_task_metrics()[task_key]
            else:
                reports["llm-router"] = run_llm_router_simulation(
                    graph=PolicyGraph.load(arguments.package),
                    scenario=scenario,
                    customer=customer,
                    model=router_model,
                    haiku_compat=(
                        arguments.agent_provider == "openrouter-haiku"
                    ),
                    model_callbacks=[usage_callback],
                )
                model_usage = usage_callback.snapshot() or {}
                model_usage["total_tokens"] = (
                    int(model_usage.get("input_tokens", 0))
                    + int(model_usage.get("output_tokens", 0))
                )
            reports["llm-router"]["model_usage"] = model_usage
            reports["llm-router"]["models"] = _model_provenance(arguments)
        finally:
            close = getattr(router_model, "close", None)
            if callable(close):
                close()
            customer_model.close()
        _write_report(
            arguments.output_dir / "llm-router-report.json",
            reports["llm-router"],
        )

    if arguments.arm in {"baseline", "both", "all"}:
        baseline_model, usage_callback = _direct_model(arguments)
        customer_model = CodexAppServerChatModel(
            model=arguments.customer_model,
            reasoning_effort=arguments.customer_reasoning_effort,
        )
        try:
            customer = LLMCustomerSimulator(
                customer_model,
                scenario["simulation"]["customer_facts"],
            )
            task_key = scenario["case_id"]
            if arguments.agent_provider == "codex":
                with baseline_model.track_task(task_key):
                    reports["baseline"] = run_full_policy_simulation(
                        policy=(arguments.package / "policy.md").read_text(
                            encoding="utf-8"
                        ),
                        scenario=scenario,
                        customer=customer,
                        haiku_compat=arguments.agent_provider == "openrouter-haiku",
                        model=baseline_model,
                    )
                model_usage = baseline_model.benchmark_task_metrics()[task_key]
            else:
                reports["baseline"] = run_full_policy_simulation(
                    policy=(arguments.package / "policy.md").read_text(
                        encoding="utf-8"
                    ),
                    scenario=scenario,
                    customer=customer,
                    model=baseline_model,
                    model_callbacks=[usage_callback],
                )
                model_usage = usage_callback.snapshot() or {}
                model_usage["total_tokens"] = (
                    int(model_usage.get("input_tokens", 0))
                    + int(model_usage.get("output_tokens", 0))
                )
            reports["baseline"]["model_usage"] = model_usage
            reports["baseline"]["models"] = _model_provenance(arguments)
        finally:
            close = getattr(baseline_model, "close", None)
            if callable(close):
                close()
            customer_model.close()
        _write_report(
            arguments.output_dir / "baseline-report.json",
            reports["baseline"],
        )

    print(json.dumps(reports, indent=2, ensure_ascii=False))


def _write_report(path: Path, report: object) -> None:
    path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _direct_model(arguments: argparse.Namespace) -> tuple[object, UsageCallback | None]:
    """Build a model used directly by a non-executor benchmark arm."""

    if arguments.agent_provider == "codex":
        return (
            CodexAppServerChatModel(
                model=arguments.model,
                reasoning_effort=arguments.reasoning_effort,
            ),
            None,
        )
    return (
        create_openrouter_model(
            arguments.model,
            arguments.reasoning_effort,
            strict_tools=arguments.agent_provider != "openrouter-haiku",
        ),
        UsageCallback(),
    )


def _model_provenance(arguments: argparse.Namespace) -> dict[str, object]:
    return {
        "tested_agent": {
            "provider": arguments.agent_provider,
            "model": arguments.model,
            "reasoning_effort": arguments.reasoning_effort,
        },
        "customer_simulator": {
            "provider": "codex",
            "model": arguments.customer_model,
            "reasoning_effort": arguments.customer_reasoning_effort,
        },
    }


if __name__ == "__main__":
    main()
