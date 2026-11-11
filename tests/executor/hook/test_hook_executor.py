"""HookExecutor orchestration around ExecutionCoordinator (src/executor/hook/hook_executor.py).

Firing order, retries, resume skip logic, and dynamic hook-class loading.
Hook/GraphHook.invoke_agent() behavior itself lives in test_hook.py.
"""

from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from executor.graph import PolicyGraph
from executor.hook import HookError, HookExecutor
from executor.middleware.memory import MemoryDocument
from executor.runtime import create_coordinator
from executor.settings import TrackingSettings
from executor.types import HookPhase
from executor.workspace import ExecutionWorkspace
from tests.executor.runtime_helpers import (
    ScriptedRunner,
    control,
    coordinator,
    create_workspace,
    node,
)


def test_cancelled_hook_records_failed_attempt_and_reraises_cancellation(
    tmp_path, monkeypatch,
):
    import asyncio

    from langgraph.checkpoint.memory import InMemorySaver

    from executor.runtime import create_coordinator
    from tests.evaluator.model_helpers import ScriptedModel
    from tests.session_helpers import model_session

    class CancelledModel(ScriptedModel):
        def _generate(self, *args, **kwargs):
            raise asyncio.CancelledError()

    workspace, _ = create_workspace(
        tmp_path, entries=["process"], nodes={"process": node("process")},
        hook_classes={"pre_run": "hooks/runtime_hooks.py:Before"},
        hook_module=(
            "from executor.hook import GraphHook\n"
            "class Before(GraphHook):\n"
            "    def attempt(self):\n"
            "        return self.invoke_agent('Prepare.')\n"
        ),
    )
    with model_session(monkeypatch, CancelledModel(responses=[])) as session:
        execution = create_coordinator(
            workspace=workspace, provider_session=session, checkpointer=InMemorySaver(),
        )
        with pytest.raises(asyncio.CancelledError):
            execution.run()

    entry = workspace.history.hook_entries[0]
    assert entry["status"] == "failed"
    assert entry["agent_record"]["model_id"] == "fake-model"
    assert entry["errors"]
    assert execution.hook_executor.current_hook_id is None


@pytest.mark.parametrize("tracking_enabled", [False, True])
def test_selected_hook_model_survives_tool_and_output_retries(
    tmp_path, scripted_model_provider, tracking_enabled,
):
    provider, responses, models = scripted_model_provider
    workspace, _ = create_workspace(
        tmp_path, entries=["check"], nodes={"check": node("process")},
        hook_classes={"pre_run": "hooks/runtime_hooks.py:Before"},
        hook_module=(
            "from executor.hook import GraphHook\n"
            "from langchain_core.tools import tool\n"
            "@tool\n"
            "def noop() -> str:\n"
            "    '''Do nothing.'''\n"
            "    return 'hook fact'\n"
            "class Before(GraphHook):\n"
            "    def attempt(self):\n"
            "        return self.invoke_agent('Prepare.', tools=[noop])\n"
        ),
    )
    responses["executor"] = [AIMessage(content="", tool_calls=[{
        "name": "Submit_Result_check", "args": {"summary": "Done."}, "id": "node-result",
    }])]
    responses["hook"] = [
        response.model_copy(update={"response_metadata": {"model_usage": {
            "input_tokens": 2, "output_tokens": 1,
        }}}) for response in [
            AIMessage(content="", tool_calls=[{"name": "noop", "args": {}, "id": "domain-call"}]),
            AIMessage(content="", tool_calls=[{"name": "HookResult", "args": {}, "id": "invalid"}]),
            AIMessage(content="", tool_calls=[{"name": "HookResult", "args": {"summary": "Done."}, "id": "valid"}]),
        ]
    ]
    with provider.open() as session:
        execution = create_coordinator(
            workspace=workspace, provider_session=session, checkpointer=InMemorySaver(),
            tracking=TrackingSettings(usage=tracking_enabled, trajectory=tracking_enabled),
        )
        assert execution.run() == "completed"
    entry = workspace.history.hook_entries[0]
    assert entry["agent_record"]["model_id"] == "hook-selected"
    model = models["hook"][0]
    assert len(model._contexts) == 3
    assert "domain-call" in str(model._contexts[-1])
    assert "hook fact" in str(model._contexts[-1])
    assert "invalid" in str(model._contexts[-1])
    if tracking_enabled:
        assert entry["usage"]["input_tokens"] == 6
        assert len(entry["trajectory"]["turns"]) == 3
    else:
        assert "trajectory" not in entry


HOOK_MODULE = '''
from executor.hook import GraphHook, HookResult


class PreRunHook(GraphHook):
    def attempt(self):
        return HookResult(
            summary="Prepared memory.",
            memory={
                "working_variables_overrides": {
                    "pre_run_note": {
                        "definition": "Note recorded by the pre-run hook.",
                        "scope_kind": "Execution",
                        "value": "Prepared by pre-run hook.",
                    }
                }
            },
        )


class PostRunHook(GraphHook):
    def attempt(self):
        return HookResult(
            summary="Graph finished.",
        )
'''


PREDEFINED_HOOK_MODULE = '''
from executor.hook import GraphHook, HookResult


class PreRunHook(GraphHook):
    def attempt(self):
        return HookResult(
            summary="Recorded the pay date.",
            memory={
                "predefined_variable_updates": {
                    "payment_date": {"value": "2026-08-14"}
                }
            },
        )
'''


def test_hook_memory_update_cannot_drop_predefined_variables(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A hook records values without replacing the whole document.

    Regression test: HookResult.memory used to be a complete replacement, so a
    hook that rendered only the variables it cared about silently deleted every
    other predefined variable the graph had declared, leaving later nodes with
    no slot to write to.
    """

    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        hook_classes={"pre_run": "hooks/runtime_hooks.py:PreRunHook"},
        hook_module=PREDEFINED_HOOK_MODULE,
    )
    # Serialize rather than hand-write the document, so the fixture matches the
    # canonical format the executor persists.
    declared = MemoryDocument.model_validate({
        "metadata": {"execution_id": "exec_1", "graph_id": "runtime_test_graph"},
        "predefined_variables": {
            "payment_date": {
                "definition": "Paystub payment date.",
                "scope": "The document under review",
                "scope_kind": "Document",
                "value": None,
            },
            "current_ei": {
                "definition": "Current-period EI deduction.",
                "scope": "The document under review",
                "scope_kind": "Document",
                "value": None,
            },
        },
    })
    workspace.memory_store.write(declared)
    assert set(
        workspace.memory_store.read().predefined_variables
    ) == {"payment_date", "current_ei"}
    execution = coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )

    assert execution.run() == "completed"
    document = workspace.memory_store.read()
    assert document.predefined_variables["payment_date"].value == "2026-08-14"
    # The variable the hook never mentioned survives.
    assert "current_ei" in document.predefined_variables


def test_hooks_persist_results_and_update_memory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        hook_classes={
            "pre_run": "hooks/runtime_hooks.py:PreRunHook",
            "post_run": "hooks/runtime_hooks.py:PostRunHook",
        },
        hook_module=HOOK_MODULE,
    )
    execution = coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )

    assert execution.run() == "completed"
    assert "Prepared by pre-run hook." in workspace.memory_path.read_text(
        encoding="utf-8"
    )
    assert [entry["phase"] for entry in workspace.history.hook_entries] == [
        "pre_run",
        "post_run",
    ]
    assert all(
        entry["status"] == "completed"
        for entry in workspace.history.hook_entries
    )
    assert workspace.history.hook_entries[-1]["result"]["summary"] == (
        "Graph finished."
    )


def test_hooks_and_tools_run_without_copies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        hook_classes={
            "pre_run": "hooks/runtime_hooks.py:PreRunHook",
            "post_run": "hooks/runtime_hooks.py:PostRunHook",
        },
        hook_module=HOOK_MODULE,
        copy_graph_files=False,
    )

    assert workspace.copy_graph_files is False
    assert not (workspace.audit_directory / "hooks").exists()
    assert workspace.source_root == package.resolve()

    execution = coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )

    assert execution.run() == "completed"
    assert "Prepared by pre-run hook." in workspace.memory_path.read_text(
        encoding="utf-8"
    )
    assert workspace.history.hook_entries[-1]["result"]["summary"] == (
        "Graph finished."
    )


def test_failed_pre_run_hook_can_be_retried(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hook_module = '''
from executor.hook import GraphHook, HookResult


class PreRunHook(GraphHook):
    def attempt(self):
        if self.hook_attempt == 1:
            raise RuntimeError("not ready")
        return HookResult(summary="Ready.")
'''
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        hook_classes={
            "pre_run": "hooks/runtime_hooks.py:PreRunHook",
        },
        hook_module=hook_module,
    )

    first = coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )
    with pytest.raises(HookError, match="not ready"):
        first.run()
    assert workspace.history.entries == ()
    assert workspace.history.hook_entries[0]["status"] == "failed"

    second = coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )
    assert second.resume() == "completed"
    assert [
        entry["attempt"] for entry in workspace.history.hook_entries
    ] == [1, 2]


def test_hook_retry_limit_applies_to_each_node(tmp_path: Path) -> None:
    hook_class = "hooks/runtime_hooks.py:Before"
    workspace, _ = create_workspace(
        tmp_path, entries=["first"],
        nodes={"first": node("process", next_nodes=["second"]), "second": node("process")},
        node_hook_classes={name: {"pre_node": hook_class} for name in ("first", "second")},
        hook_module=(
            "from executor.hook import NodeHook, HookResult\n"
            "class Before(NodeHook):\n"
            "    def attempt(self):\n"
            "        if self.node_id == 'second':\n"
            "            raise ValueError('not ready')\n"
            "        return HookResult(summary='Ready.')\n"
        ),
    )
    executor = HookExecutor(workspace=workspace)
    executor.pre_node("first")
    for _ in range(3):
        with pytest.raises(HookError, match="not ready"):
            executor.pre_node("second")
    with pytest.raises(HookError, match="exceeded max_attempts"):
        executor.pre_node("second")
    assert not executor.is_pending(HookPhase.pre_node, "first")
    executor.pre_node("first")
    assert [(entry["node_id"], entry["attempt"]) for entry in workspace.history.hook_entries] == [
        ("first", 1), ("second", 1), ("second", 2), ("second", 3),
    ]


def test_resume_skips_completed_hooks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        hook_classes={
            "pre_run": "hooks/runtime_hooks.py:PreRunHook",
            "post_run": "hooks/runtime_hooks.py:PostRunHook",
        },
        hook_module=HOOK_MODULE,
    )
    coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    ).run()
    reloaded = ExecutionWorkspace.load(
        workspace.root,
        graph=PolicyGraph.load(package),
    )

    assert coordinator(
        reloaded,
        ScriptedRunner({}),
        monkeypatch,
    ).resume() == "completed"
    assert len(reloaded.history.hook_entries) == 2


def test_workspace_load_uses_audited_hook_after_source_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        hook_classes={
            "pre_run": "hooks/runtime_hooks.py:PreRunHook",
        },
        hook_module=HOOK_MODULE,
    )
    (package / "hooks" / "runtime_hooks.py").write_text(
        "changed = True\n",
        encoding="utf-8",
    )

    loaded = ExecutionWorkspace.load(
        workspace.root,
        graph=workspace.graph,
    )

    execution = coordinator(
        loaded,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )
    assert execution.run() == "completed"
    assert loaded.history.hook_entries[0]["result"]["summary"] == (
        "Prepared memory."
    )


NODE_HOOK_MODULE = '''
from executor.hook import NodeHook, HookResult


class PreNodeHook(NodeHook):
    def attempt(self):
        return HookResult(
            summary=f"Prepared {self.node_id}.",
            memory={
                "working_variables_overrides": {
                    f"pre_node_{self.node_id}": {
                        "definition": "Note recorded by the pre-node hook.",
                        "scope_kind": "Execution",
                        "value": f"Prepared {self.node_id}.",
                    }
                }
            },
        )


class PostNodeHook(NodeHook):
    def attempt(self):
        self.node_result["evidence_refs"].append("hook-local")
        return HookResult(
            summary=(
                f"{self.node_id} attempt {self.node_attempt} said "
                f"{self.node_result['summary']}"
            ),
        )
'''


def test_node_hooks_run_around_their_node(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["first"],
        nodes={
            "first": node("process", next_nodes=["second"]),
            "second": node("process"),
        },
        node_hook_classes={
            "first": {
                "pre_node": "hooks/runtime_hooks.py:PreNodeHook",
                "post_node": "hooks/runtime_hooks.py:PostNodeHook",
            }
        },
        hook_module=NODE_HOOK_MODULE,
    )
    execution = coordinator(
        workspace,
        ScriptedRunner(
            {
                "first": [{"summary": "First done."}],
                "second": [{"summary": "Second done."}],
            }
        ),
        monkeypatch,
    )

    assert execution.run() == "completed"
    assert [
        (entry["phase"], entry["node_id"], entry["node_attempt"])
        for entry in workspace.history.hook_entries
    ] == [
        ("pre_node", "first", None),
        ("post_node", "first", 1),
    ]
    assert workspace.history.hook_entries[-1]["result"]["summary"] == (
        "first attempt 1 said First done."
    )
    assert "hook-local" not in workspace.history.entries[0]["result"]["evidence_refs"]
    assert "Prepared first." in workspace.memory_path.read_text(
        encoding="utf-8"
    )


def test_pre_node_hook_runs_once_across_node_retries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node("process", node_control=control(invalid="retry"))
        },
        node_hook_classes={
            "process": {"pre_node": "hooks/runtime_hooks.py:PreNodeHook"}
        },
        hook_module=NODE_HOOK_MODULE,
    )
    execution = coordinator(
        workspace,
        ScriptedRunner(
            {"process": [{"summary": ""}, {"summary": "Done."}]}
        ),
        monkeypatch,
    )

    assert execution.run() == "completed"
    assert len(workspace.history.entries) == 2
    assert len(workspace.history.hook_entries) == 1


def test_failed_post_node_hook_is_retried_on_resume(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hook_module = '''
from executor.hook import NodeHook, HookResult


class PostNodeHook(NodeHook):
    def attempt(self):
        if self.hook_attempt == 1:
            raise RuntimeError("not ready")
        return HookResult(summary="Reviewed.")
'''
    workspace, package = create_workspace(
        tmp_path,
        entries=["first"],
        nodes={
            "first": node("process", next_nodes=["second"]),
            "second": node("process"),
        },
        node_hook_classes={
            "first": {"post_node": "hooks/runtime_hooks.py:PostNodeHook"}
        },
        hook_module=hook_module,
    )
    script = {
        "first": [{"summary": "First done."}],
        "second": [{"summary": "Second done."}],
    }
    with pytest.raises(HookError, match="not ready"):
        coordinator(workspace, ScriptedRunner(script), monkeypatch).run()
    assert len(workspace.history.entries) == 1

    reloaded = ExecutionWorkspace.load(
        workspace.root,
        graph=PolicyGraph.load(package),
    )
    assert coordinator(
        reloaded,
        ScriptedRunner(script),
        monkeypatch,
    ).resume() == "completed"
    assert [
        entry["attempt"] for entry in reloaded.history.hook_entries
    ] == [1, 2]
    assert len(reloaded.history.entries) == 2


def test_node_hook_reference_rejects_graph_hook_class(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="concrete NodeHook subclass"):
        create_workspace(
            tmp_path,
            entries=["process"],
            nodes={"process": node("process")},
            node_hook_classes={
                "process": {"pre_node": "hooks/runtime_hooks.py:PreRunHook"}
            },
            hook_module=HOOK_MODULE,
        )


DECISION_HOOK_MODULE = '''
from executor.hook import HookResultWithDecision, NodeHook


class UndeclaredDecisionHook(NodeHook):
    def attempt(self):
        return HookResultWithDecision(summary="Checked.", decision="maybe")


class DecisionOnProcessHook(NodeHook):
    def attempt(self):
        return HookResultWithDecision(summary="Checked.", decision="valid")


class ValidDecisionHook(NodeHook):
    def attempt(self):
        return HookResultWithDecision(summary="Checked.", decision="valid")
'''


def test_undeclared_decision_fails_the_decide_node_hook(tmp_path: Path) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["check"],
        nodes={"check": node("decide", branches={"valid": [], "invalid": []})},
        node_hook_classes={
            "check": {"pre_node": "hooks/runtime_hooks.py:UndeclaredDecisionHook"}
        },
        hook_module=DECISION_HOOK_MODULE,
        node_agent_types={"check": "no_llm"},
    )

    with pytest.raises(HookError):
        HookExecutor(workspace=workspace).pre_node("check")
    assert workspace.history.hook_entries[-1]["status"] == "failed"


def test_decision_on_deepagent_decide_node_fails_the_hook(tmp_path: Path) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["check"],
        nodes={"check": node("decide", branches={"valid": [], "invalid": []})},
        node_hook_classes={
            "check": {"pre_node": "hooks/runtime_hooks.py:ValidDecisionHook"}
        },
        hook_module=DECISION_HOOK_MODULE,
    )

    with pytest.raises(HookError):
        HookExecutor(workspace=workspace).pre_node("check")
    assert workspace.history.hook_entries[-1]["status"] == "failed"


def test_decision_on_non_decide_node_fails_the_hook(tmp_path: Path) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["check"],
        nodes={"check": node("process")},
        node_hook_classes={
            "check": {"pre_node": "hooks/runtime_hooks.py:DecisionOnProcessHook"}
        },
        hook_module=DECISION_HOOK_MODULE,
    )

    with pytest.raises(HookError):
        HookExecutor(workspace=workspace).pre_node("check")


def test_decision_in_post_node_hook_fails_the_hook(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["check"],
        nodes={"check": node("decide", branches={"valid": [], "invalid": []})},
        node_hook_classes={
            "check": {"post_node": "hooks/runtime_hooks.py:ValidDecisionHook"}
        },
        hook_module=DECISION_HOOK_MODULE,
        node_agent_types={"check": "no_llm"},
    )

    with pytest.raises(HookError, match="decision"):
        coordinator(
            workspace,
            ScriptedRunner(
                {
                    "check": [
                        {
                            "summary": "Checked.",
                            "decision": "valid",
                            "evidence_refs": ["/resources/check"],
                        }
                    ]
                }
            ),
            monkeypatch,
        ).run()
    assert workspace.history.hook_entries[-1]["status"] == "failed"


STRUCTURE_HOOK_MODULE = '''
from executor.hook import HookResult, NodeHook
from executor.hook.hook import build_hook_result_model
from executor.utils import format_hook_id


class StructuredHook(NodeHook):
    def attempt(self):
        model = build_hook_result_model(
            format_hook_id(self.phase, self.node_id),
            None,
            self.workspace.graph.output_schema(self.node_id),
        )
        return model(summary="Counted.", structured_result={"count": 2})


class PlainHook(NodeHook):
    def attempt(self):
        return HookResult(summary="Counted.")


class StructuredDecisionHook(NodeHook):
    def attempt(self):
        model = build_hook_result_model(
            format_hook_id(self.phase, self.node_id),
            ("valid", "invalid"),
            self.workspace.graph.output_schema(self.node_id),
        )
        return model(
            summary="Checked.", decision="valid", structured_result={"count": 1}
        )


class UncheckedStructuredHook(NodeHook):
    def attempt(self):
        # Build a model as if the node declared an output schema, so the
        # structured_result survives model_dump() and reaches the executor,
        # which rebuilds the model from the node's real (absent) schema.
        model = build_hook_result_model(
            format_hook_id(self.phase, self.node_id),
            ("valid", "invalid"),
            {
                "type": "object",
                "properties": {"count": {"type": "integer"}},
                "required": ["count"],
                "additionalProperties": False,
            },
        )
        return model(
            summary="Checked.", decision="valid", structured_result={"count": 1}
        )
'''

COUNT_SCHEMA = {
    "type": "object",
    "properties": {"count": {"type": "integer"}},
    "required": ["count"],
    "additionalProperties": False,
}


def test_no_llm_pre_node_hook_stores_structured_result(tmp_path: Path) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["check"],
        nodes={"check": node("process")},
        node_hook_classes={
            "check": {"pre_node": "hooks/runtime_hooks.py:StructuredHook"}
        },
        hook_module=STRUCTURE_HOOK_MODULE,
        node_agent_types={"check": "no_llm"},
        node_output_schemas={"check": COUNT_SCHEMA},
    )

    HookExecutor(workspace=workspace).pre_node("check")

    assert workspace.history.hook_entries[-1]["result"]["structured_result"] == {
        "count": 2
    }


def test_no_llm_pre_node_hook_without_structured_result_fails(
    tmp_path: Path,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["check"],
        nodes={"check": node("process")},
        node_hook_classes={
            "check": {"pre_node": "hooks/runtime_hooks.py:PlainHook"}
        },
        hook_module=STRUCTURE_HOOK_MODULE,
        node_agent_types={"check": "no_llm"},
        node_output_schemas={"check": COUNT_SCHEMA},
    )

    with pytest.raises(HookError):
        HookExecutor(workspace=workspace).pre_node("check")
    assert workspace.history.hook_entries[-1]["status"] == "failed"


def test_structured_result_on_agent_node_pre_hook_fails(tmp_path: Path) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["check"],
        nodes={"check": node("process")},
        node_hook_classes={
            "check": {"pre_node": "hooks/runtime_hooks.py:StructuredHook"}
        },
        hook_module=STRUCTURE_HOOK_MODULE,
        node_output_schemas={"check": COUNT_SCHEMA},
    )

    with pytest.raises(HookError):
        HookExecutor(workspace=workspace).pre_node("check")
    assert workspace.history.hook_entries[-1]["status"] == "failed"


def test_no_llm_decide_pre_node_hook_stores_decision_and_structured_result(
    tmp_path: Path,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["check"],
        nodes={"check": node("decide", branches={"valid": [], "invalid": []})},
        node_hook_classes={
            "check": {"pre_node": "hooks/runtime_hooks.py:StructuredDecisionHook"}
        },
        hook_module=STRUCTURE_HOOK_MODULE,
        node_agent_types={"check": "no_llm"},
        node_output_schemas={"check": COUNT_SCHEMA},
    )

    HookExecutor(workspace=workspace).pre_node("check")

    result = workspace.history.hook_entries[-1]["result"]
    assert result["decision"] == "valid"
    assert result["structured_result"] == {"count": 1}


def test_decision_hook_without_output_schema_rejects_structured_result_e2e(
    tmp_path: Path,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["check"],
        nodes={"check": node("decide", branches={"valid": [], "invalid": []})},
        node_hook_classes={
            "check": {"pre_node": "hooks/runtime_hooks.py:UncheckedStructuredHook"}
        },
        hook_module=STRUCTURE_HOOK_MODULE,
        node_agent_types={"check": "no_llm"},
    )

    with pytest.raises(HookError):
        HookExecutor(workspace=workspace).pre_node("check")
    assert workspace.history.hook_entries[-1]["status"] == "failed"
