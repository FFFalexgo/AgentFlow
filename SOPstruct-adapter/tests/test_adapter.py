import json
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (
    REPO_ROOT
    / "SOPstruct-adapter"
    / "adapt-sopstruct-graph"
    / "scripts"
    / "adapter.py"
)


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def legacy_graph() -> dict:
    nodes = {
        "knowledge_summary": {
            "name": "knowledge_summary",
            "description": "Policy summary.",
            "dependencies": [],
            "category": "Knowledge",
        },
        "check_value": {
            "name": "check_value",
            "description": "Calculate the value.",
            "static_prompt": "Human-authored instruction: calculate the value carefully.",
            "dependencies": ["knowledge_summary"],
            "category": "Information Processing",
        },
        "decide_result": {
            "name": "decide_result",
            "description": "Select pass or fail.",
            "dependencies": ["check_value"],
            "category": "Decision",
        },
        "end_pass": {
            "name": "end_pass",
            "description": "End with pass.",
            "dependencies": ["decide_result"],
            "category": "Information Processing",
        },
        "end_fail": {
            "name": "end_fail",
            "description": "End with fail.",
            "dependencies": ["decide_result"],
            "category": "Information Processing",
        },
    }
    return {
        "sop_metadata": {
            "title": "Example",
            "version": "1.0.0",
        },
        "segments": [
            {
                "segment_id": 1,
                "title": "Policy checks",
                "subtask_names": list(nodes),
            }
        ],
        "structured_sop": nodes,
        "edges": [
            {
                "from": "knowledge_summary",
                "to": "check_value",
                "edge_type": "sequential",
                "condition": None,
            },
            {
                "from": "check_value",
                "to": "decide_result",
                "edge_type": "sequential",
                "condition": None,
            },
            {
                "from": "decide_result",
                "to": "end_pass",
                "edge_type": "conditional",
                "condition": "Value is acceptable",
            },
            {
                "from": "decide_result",
                "to": "end_fail",
                "edge_type": "conditional",
                "condition": "Value is unacceptable",
            },
        ],
        "initial_state": ["document"],
        "goal_state": ["pass", "fail"],
        "validation": {},
    }


def adaptation_plan() -> dict:
    return {
        "adapter_metadata": {
            "graph_id": "example_graph",
            "graph_version": "1.0.0",
            "policy_id": "example_policy",
            "policy_source": {
                "source_id": "policy",
                "title": "Example Policy",
                "version": "1.0.0",
                "uri": "policy.md",
            },
            "default_control": {
                "on_missing_input": "needs_review",
                "on_invalid_output": "retry",
                "on_error": "needs_review",
                "max_attempts": 2,
            },
        },
        "entry_nodes": ["check_value"],
        "nodes": {
            "check_value": {
                "source_node_ids": ["check_value"],
                "title": "Calculate value",
                "category": "process",
                "prompt": "Calculate the policy value from the document.",
                "result_requirement": "Summarize the calculated value.",
                "segment_id": "segment_1",
                "policy_segment_ids": ["segment_1"],
                "knowledge_refs": [],
                "skills": [],
                "routing": {
                    "next": ["decide_result"],
                },
            },
            "decide_result": {
                "source_node_ids": ["decide_result"],
                "title": "Determine result",
                "category": "decide",
                "prompt": "Apply the policy criteria and select pass or fail.",
                "result_requirement": "Return pass or fail with supporting evidence.",
                "segment_id": "segment_1",
                "policy_segment_ids": ["segment_1"],
                "knowledge_refs": [],
                "skills": [],
                "routing": {
                    "branches": {
                        "pass": {
                            "description": "The value satisfies the policy.",
                            "next": [],
                        },
                        "fail": {
                            "description": "The value does not satisfy the policy.",
                            "next": [],
                        },
                    }
                },
            },
        },
        "removed_nodes": [
            {
                "node_id": "knowledge_summary",
                "reason": "Descriptive source summary, not an executable operation.",
            },
            {
                "node_id": "end_pass",
                "reason": "The final action only restates the pass outcome.",
            },
            {
                "node_id": "end_fail",
                "reason": "The final action only restates the fail outcome.",
            },
        ],
        "source_corrections": [],
        "topology_notes": [
            "Removed the summary entry node and collapsed terminal outcome nodes."
        ],
        "warnings": [],
    }


def memory_template() -> str:
    return """# Runtime Memory

## Metadata

- Memory format: 1.0.0
- Execution ID: `<execution_id>`
- Graph ID: `example_graph`

## Predefined variables

### `policy_value`

Definition: Policy value calculated from the source document.

Scope: Document ID

Values:

## Agent working memory
"""


def run_adapter(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *arguments],
        cwd=REPO_ROOT,
        capture_output=True,
        check=False,
        text=True,
    )


def test_prepare_and_compile_valid_adaptation(tmp_path: Path) -> None:
    policy_path = tmp_path / "policy.md"
    legacy_path = tmp_path / "legacy.json"
    context_path = tmp_path / "context.json"
    plan_path = tmp_path / "plan.json"
    memory_path = tmp_path / "memory-template.md"
    output_dir = tmp_path / "adapted-input"
    report_path = tmp_path / "conversion-report.json"
    policy_path.write_text(
        """Example Policy, release 1.0.0

Check Value

Calculate the policy value from the document.

Decision Logic

Return pass when the value satisfies the policy; otherwise return fail.
""",
        encoding="utf-8",
    )
    write_json(legacy_path, legacy_graph())
    write_json(plan_path, adaptation_plan())
    memory_path.write_text(memory_template(), encoding="utf-8")

    prepared = run_adapter(
        "prepare",
        "--policy",
        str(policy_path),
        "--legacy",
        str(legacy_path),
        "--output",
        str(context_path),
    )
    assert prepared.returncode == 0, prepared.stderr
    context = json.loads(context_path.read_text(encoding="utf-8"))
    assert context["policy"]["text"] == policy_path.read_text(encoding="utf-8")
    assert context["segment_catalog"] == [
        {
            "segment_id": "segment_1",
            "title": "Policy checks",
            "source_node_ids": list(legacy_graph()["structured_sop"]),
            "source_segment": legacy_graph()["segments"][0],
        }
    ]
    assert "recommended_metadata" not in context
    assert "policy_hash" not in context["inputs"]
    assert "legacy_hash" not in context["inputs"]
    assert context["diagnostics"] == []

    compiled = run_adapter(
        "compile",
        "--context",
        str(context_path),
        "--plan",
        str(plan_path),
        "--memory",
        str(memory_path),
        "--output-dir",
        str(output_dir),
        "--report-output",
        str(report_path),
        "--model",
        "test-model",
        "--reasoning-effort",
        "test",
        "--generated-at",
        "2026-07-29T00:00:00Z",
    )
    assert compiled.returncode == 0, compiled.stderr + compiled.stdout

    graph = json.loads((output_dir / "graph.json").read_text(encoding="utf-8"))
    overlay = json.loads((output_dir / "overlay.json").read_text(encoding="utf-8"))
    memory = (output_dir / "memory.md").read_text(encoding="utf-8")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert (output_dir / "policy.md").read_text(encoding="utf-8") == policy_path.read_text(
        encoding="utf-8"
    )
    assert {path.name for path in output_dir.iterdir()} == {
        "policy.md",
        "graph.json",
        "overlay.json",
        "memory.md",
    }
    assert graph["segments"] == [
        {
            "segment_id": "segment_1",
            "title": "Policy checks",
            "node_ids": ["check_value", "decide_result"],
        }
    ]
    assert graph["entry_nodes"] == ["check_value"]
    assert graph["policy_sources"]["policy"]["uri"] == "policy.md"
    assert graph["graph_metadata"]["generator"] == {
        "model": "test-model",
        "reasoning_effort": "test",
    }
    assert graph["nodes"]["check_value"]["policy_refs"] == [
        {"source_id": "policy", "segment_id": "segment_1"}
    ]
    assert graph["nodes"]["check_value"]["next"] == ["decide_result"]
    assert set(graph["nodes"]["decide_result"]["branches"]) == {"pass", "fail"}
    assert overlay["overlay_metadata"]["target_graph"]["graph_id"] == "example_graph"
    assert overlay["nodes"] == {
        "check_value": {
            "guidance": "Human-authored instruction: calculate the value carefully."
        }
    }
    assert "### `policy_value`" in memory
    assert "Definition: Policy value calculated from the source document." in memory
    assert "Scope: Document ID" in memory
    assert "Values:\n\n## Agent working memory" in memory
    assert "_None recorded._" not in memory
    assert memory == memory_template()
    assert report["status"] == "valid"
    assert "memory_variables" not in report
    assert report["validation_errors"] == []


def test_compile_rejects_unaccounted_legacy_node(tmp_path: Path) -> None:
    policy_path = tmp_path / "policy.md"
    legacy_path = tmp_path / "legacy.json"
    context_path = tmp_path / "context.json"
    plan_path = tmp_path / "plan.json"
    memory_path = tmp_path / "memory-template.md"
    output_dir = tmp_path / "adapted-input"
    report_path = tmp_path / "conversion-report.json"
    policy_path.write_text(
        "# Example Policy\n\n## Check Value\n\nCheck.\n\n## Decision Logic\n\nDecide.\n",
        encoding="utf-8",
    )
    write_json(legacy_path, legacy_graph())
    incomplete_plan = adaptation_plan()
    incomplete_plan["removed_nodes"] = incomplete_plan["removed_nodes"][:-1]
    write_json(plan_path, incomplete_plan)
    memory_path.write_text(memory_template(), encoding="utf-8")

    prepared = run_adapter(
        "prepare",
        "--policy",
        str(policy_path),
        "--legacy",
        str(legacy_path),
        "--output",
        str(context_path),
    )
    assert prepared.returncode == 0

    compiled = run_adapter(
        "compile",
        "--context",
        str(context_path),
        "--plan",
        str(plan_path),
        "--memory",
        str(memory_path),
        "--output-dir",
        str(output_dir),
        "--report-output",
        str(report_path),
        "--model",
        "test-model",
        "--reasoning-effort",
        "test",
        "--generated-at",
        "2026-07-29T00:00:00Z",
    )
    assert compiled.returncode == 1
    assert not output_dir.exists()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["status"] == "invalid"
    assert any("end_fail" in error for error in report["validation_errors"])


def test_compile_rejects_memory_placeholder(tmp_path: Path) -> None:
    policy_path = tmp_path / "policy.md"
    legacy_path = tmp_path / "legacy.json"
    context_path = tmp_path / "context.json"
    plan_path = tmp_path / "plan.json"
    memory_path = tmp_path / "memory-template.md"
    output_dir = tmp_path / "adapted-input"
    report_path = tmp_path / "conversion-report.json"
    policy_path.write_text(
        "# Example Policy\n\n## Check Value\n\nCheck.\n\n## Decision Logic\n\nDecide.\n",
        encoding="utf-8",
    )
    write_json(legacy_path, legacy_graph())
    write_json(plan_path, adaptation_plan())
    memory_path.write_text(
        memory_template().replace(
            "Values:\n\n## Agent working memory",
            "Values:\n\n_None recorded._\n\n## Agent working memory",
        ),
        encoding="utf-8",
    )

    prepared = run_adapter(
        "prepare",
        "--policy",
        str(policy_path),
        "--legacy",
        str(legacy_path),
        "--output",
        str(context_path),
    )
    assert prepared.returncode == 0

    compiled = run_adapter(
        "compile",
        "--context",
        str(context_path),
        "--plan",
        str(plan_path),
        "--memory",
        str(memory_path),
        "--output-dir",
        str(output_dir),
        "--report-output",
        str(report_path),
        "--model",
        "test-model",
        "--reasoning-effort",
        "test",
        "--generated-at",
        "2026-07-29T00:00:00Z",
    )
    assert compiled.returncode == 2
    assert not output_dir.exists()
    assert not report_path.exists()
    assert "blank value areas without placeholders" in compiled.stderr
