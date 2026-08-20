"""Run the late-path CCE0001 conversation through a live executor model."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from executor.cli import _close_provider_models, _coordinator
from executor.graph import PolicyGraph
from executor.request import RunRequest
from executor.workspace import ExecutionWorkspace


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--fixture",
        type=Path,
        default=PROJECT_ROOT / "fixtures" / "cce0001_conversation_late_path.json",
    )
    parser.add_argument(
        "--package",
        type=Path,
        default=PROJECT_ROOT / "graph" / "cce0001" / "package",
    )
    parser.add_argument(
        "--workspace-root",
        type=Path,
        default=PROJECT_ROOT / "results" / "cce0001-conversation-live",
    )
    parser.add_argument("--provider", default="codex")
    parser.add_argument("--model", default="gpt-5.6-luna")
    parser.add_argument("--reasoning-effort", default="medium")
    arguments = parser.parse_args()

    fixture = json.loads(arguments.fixture.read_text(encoding="utf-8"))
    workspace = ExecutionWorkspace.initialize(
        graph=PolicyGraph.load(arguments.package),
        request=RunRequest(
            text=(
                "Evaluate the supplied dispute-agent/client conversation "
                "incrementally against CCE0001."
            ),
            documents=(),
            retain_documents=False,
        ),
        workspace_store_root=arguments.workspace_root,
    )
    coordinator = _coordinator(
        workspace,
        arguments.provider,
        record_model_calls=True,
        executor_model=arguments.model,
        executor_reasoning_effort=arguments.reasoning_effort,
    )
    phase_results: list[dict[str, Any]] = []
    try:
        coordinator.start_conversation()
        for index, chunk in enumerate(fixture["conversation"], start=1):
            result = coordinator.advance_conversation(chunk)
            phase_results.append(
                {"phase": index, "status": result.status, "node_id": result.node_id}
            )
            print(json.dumps(phase_results[-1]), flush=True)
            if result.status != "waiting":
                break
        final = coordinator.finish_conversation()
    finally:
        _close_provider_models(coordinator)
        connection = getattr(coordinator.executor.checkpointer, "conn", None)
        if connection is not None:
            connection.close()

    completed_nodes = [
        entry["node_id"]
        for entry in workspace.history.entries
        if entry["status"] == "completed"
    ]
    actual_phase_nodes = [item["node_id"] for item in phase_results]
    report = {
        "case_id": fixture["case_id"],
        "status": final.status,
        "expected_end_node": fixture["end_node"],
        "actual_end_node": final.node_id,
        "end_node_passed": final.node_id == fixture["end_node"],
        "expected_phase_nodes": fixture["expected_phase_nodes"],
        "actual_phase_nodes": actual_phase_nodes,
        "phase_nodes_passed": actual_phase_nodes == fixture["expected_phase_nodes"],
        "expected_route": fixture["expected_route"],
        "completed_nodes": completed_nodes,
        "route_passed": completed_nodes == fixture["expected_route"],
        "history_entries": len(workspace.history.entries),
        "workspace": str(workspace.root),
    }
    report_path = workspace.root / "conversation-live-report.json"
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not all(
        (
            report["end_node_passed"],
            report["phase_nodes_passed"],
            report["route_passed"],
        )
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
