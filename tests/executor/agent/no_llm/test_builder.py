"""The "no_llm" builder (src/executor/agent/no_llm/builder.py): a no-op agent."""

from pathlib import Path

import pytest

from executor.agent.no_llm import build_no_llm
from executor.agent.no_llm.builder import NO_LLM_SUMMARY
from executor.hook import HookExecutor
from executor.node import DecideResult, NodeExecutionSpec
from executor.workspace import ExecutionWorkspace
from tests.executor.runtime_helpers import create_workspace, node

HOOK_MODULE = '''
from executor.hook import HookResult, HookResultWithDecision, NodeHook
from executor.hook.hook import build_hook_result_model
from executor.utils import format_hook_id


class ProcessHook(NodeHook):
    def attempt(self):
        return HookResult(summary="Checked the paystub.")


class DecideHook(NodeHook):
    def attempt(self):
        return HookResultWithDecision(summary="Checked the paystub.", decision="valid")


class DecideWithoutDecisionHook(NodeHook):
    def attempt(self):
        return HookResultWithDecision(summary="Checked the paystub.")


class StructuredHook(NodeHook):
    def attempt(self):
        model = build_hook_result_model(
            format_hook_id(self.phase, self.node_id),
            None,
            self.workspace.graph.output_schema(self.node_id),
        )
        return model(summary="Checked the paystub.", structured_result={"count": 2})


class StructuredDecideHook(NodeHook):
    def attempt(self):
        model = build_hook_result_model(
            format_hook_id(self.phase, self.node_id),
            ("valid", "invalid"),
            self.workspace.graph.output_schema(self.node_id),
        )
        return model(
            summary="Checked the paystub.", decision="valid", structured_result={"count": 2}
        )
'''

COUNT_SCHEMA = {
    "type": "object",
    "properties": {"count": {"type": "integer"}},
    "required": ["count"],
    "additionalProperties": False,
}


def _spec_after_pre_node(
    tmp_path: Path,
    *,
    category: str,
    hook_class: str | None,
    output_schema: dict | None = None,
) -> tuple[ExecutionWorkspace, NodeExecutionSpec]:
    branches = {"valid": [], "invalid": []} if category == "decide" else None
    hooks = (
        {"check": {"pre_node": f"hooks/runtime_hooks.py:{hook_class}"}}
        if hook_class
        else None
    )
    workspace, _ = create_workspace(
        tmp_path,
        entries=["check"],
        nodes={"check": node(category, branches=branches)},
        node_hook_classes=hooks,
        hook_module=HOOK_MODULE,
        node_agent_types={"check": "no_llm"},
        node_output_schemas={"check": output_schema} if output_schema else None,
    )
    if hook_class:
        HookExecutor(workspace=workspace).pre_node("check")
    return workspace, NodeExecutionSpec(workspace=workspace, node_id="check")


def test_no_llm_process_node_uses_pre_node_summary(tmp_path: Path) -> None:
    workspace, spec = _spec_after_pre_node(
        tmp_path, category="process", hook_class="ProcessHook"
    )

    output = build_no_llm(workspace=workspace, node=spec).invoke({"messages": []})

    assert output["messages"] == []
    assert output["structured_response"].summary == "Checked the paystub."
    assert output["structured_response"].evidence_refs == ["pre_node.check"]


def test_no_llm_decide_node_uses_pre_node_decision(tmp_path: Path) -> None:
    workspace, spec = _spec_after_pre_node(
        tmp_path, category="decide", hook_class="DecideHook"
    )

    output = build_no_llm(workspace=workspace, node=spec).invoke({"messages": []})

    assert isinstance(output["structured_response"], DecideResult)
    assert output["structured_response"].decision == "valid"
    assert output["structured_response"].evidence_refs == ["pre_node.check"]


def test_no_llm_decide_node_without_pre_node_decision_fails(tmp_path: Path) -> None:
    workspace, spec = _spec_after_pre_node(
        tmp_path, category="decide", hook_class="DecideWithoutDecisionHook"
    )

    with pytest.raises(ValueError, match="needs a decision"):
        build_no_llm(workspace=workspace, node=spec).invoke({"messages": []})


def test_no_llm_without_pre_node_hook_uses_default_summary(tmp_path: Path) -> None:
    workspace, spec = _spec_after_pre_node(
        tmp_path, category="process", hook_class=None
    )

    output = build_no_llm(workspace=workspace, node=spec).invoke({"messages": []})

    assert output["structured_response"].summary == NO_LLM_SUMMARY


def test_no_llm_process_node_loads_structured_result(tmp_path: Path) -> None:
    workspace, spec = _spec_after_pre_node(
        tmp_path, category="process", hook_class="StructuredHook", output_schema=COUNT_SCHEMA
    )

    output = build_no_llm(workspace=workspace, node=spec).invoke({"messages": []})

    assert output["structured_response"].structured_result.count == 2


def test_no_llm_decide_node_loads_decision_and_structured_result(tmp_path: Path) -> None:
    workspace, spec = _spec_after_pre_node(
        tmp_path, category="decide", hook_class="StructuredDecideHook", output_schema=COUNT_SCHEMA
    )

    output = build_no_llm(workspace=workspace, node=spec).invoke({"messages": []})

    assert output["structured_response"].decision == "valid"
    assert output["structured_response"].structured_result.count == 2


def test_no_llm_node_with_output_schema_needs_structured_result(tmp_path: Path) -> None:
    workspace, spec = _spec_after_pre_node(
        tmp_path, category="process", hook_class=None, output_schema=COUNT_SCHEMA
    )

    with pytest.raises(ValueError, match="needs a structured_result"):
        build_no_llm(workspace=workspace, node=spec).invoke({"messages": []})
