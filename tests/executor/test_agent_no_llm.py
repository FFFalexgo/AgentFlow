"""Verify the "no_llm" executor_type builds a no-op agent (no LLM invocation)."""

from pathlib import Path

from executor.agent.no_llm import build_no_llm
from executor.agent.no_llm.builder import NO_LLM_SUMMARY
from executor.node import NodeExecutionSpec, ObserveResult
from tests.executor.runtime_helpers import create_workspace, node


def test_build_no_llm_returns_static_result_without_invoking_a_model(
    tmp_path: Path,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["observe_a"],
        nodes={"observe_a": node("observe")},
    )
    spec = NodeExecutionSpec(workspace=workspace, node_id="observe_a")

    agent = build_no_llm(node=spec)
    output = agent.invoke({"messages": []})

    assert output["messages"] == []
    assert output["structured_response"] == ObserveResult(
        summary=NO_LLM_SUMMARY
    ).model_dump()
