"""The "no_llm" builder (src/executor/agent/no_llm/builder.py): a no-op agent."""

from pathlib import Path

from executor.agent.no_llm import build_no_llm
from executor.agent.no_llm.builder import NO_LLM_SUMMARY
from executor.node import NodeExecutionSpec, ProcessResult
from tests.executor.runtime_helpers import create_workspace, node


def test_build_no_llm_returns_static_result_without_invoking_a_model(
    tmp_path: Path,
) -> None:
    # process is the only category with no evidence_refs requirement, so a
    # no_llm (no observation ever made) placeholder result stays valid.
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process_a"],
        nodes={"process_a": node("process")},
    )
    spec = NodeExecutionSpec(workspace=workspace, node_id="process_a")

    agent = build_no_llm(node=spec)
    output = agent.invoke({"messages": []})

    assert output["messages"] == []
    assert output["structured_response"] == ProcessResult(
        summary=NO_LLM_SUMMARY
    ).model_dump()
