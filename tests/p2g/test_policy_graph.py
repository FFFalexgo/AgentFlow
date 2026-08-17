import json
from argparse import Namespace
from pathlib import Path

from p2g.policy2graph.scripts.policy_graph import (
    _plan_integrity_issues,
    _validate_plan_schema,
    build_overlay,
    command_compile,
)
from executor.graph import PolicyGraph


def output_schema() -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": [
            "summary",
            "evidence_refs",
            "reason_codes",
            "state_updates",
        ],
        "properties": {
            "summary": {"type": "string", "minLength": 1},
            "evidence_refs": {"type": "array", "items": {"type": "string"}},
            "reason_codes": {"type": "array", "items": {"type": "string"}},
            "state_updates": {"type": "object", "additionalProperties": True},
        },
    }


def plan() -> dict:
    policy_rule = "The reviewer must compare the amount with the limit."
    info_rule = "The annual limit is 100."
    return {
        "plan_metadata": {
            "policy_id": "policy",
            "graph_id": "policy",
            "graph_version": "1.0.0",
            "generated_at": "2026-08-16T12:00:00Z",
        },
        "policy_sources": {
            "policy": {"title": "Policy", "version": "1", "uri": "policy.md"}
        },
        "segments": [
            {
                "segment_id": "review",
                "title": "Review",
                "locator": {"start": "line 1", "end": "line 2"},
                "text": f"{policy_rule}\n{info_rule}",
            }
        ],
        "source_items": [
            {
                "source_item_id": "compare_amount",
                "segment_id": "review",
                "text": policy_rule,
                "disposition": "node",
            },
            {
                "source_item_id": "annual_limit",
                "segment_id": "review",
                "text": info_rule,
                "disposition": "info",
                "consuming_node_ids": ["compare_amount"],
            },
        ],
        "target_nodes": [
            {
                "node_id": "compare_amount",
                "segment_id": "review",
                "source_item_ids": ["compare_amount"],
                "title": "Compare amount",
                "category": "process",
                "prompt": f"Apply these exact Policy rules:\n{policy_rule}\n{info_rule}",
                "result_requirement": "Return the comparison summary.",
                "output_schema": output_schema(),
                "policy_refs": [{"source_id": "policy", "segment_id": "review"}],
                "knowledge_refs": [],
                "skills": [],
                "control": {
                    "on_missing_input": "fail",
                    "on_invalid_output": "retry",
                    "on_error": "fail",
                    "max_attempts": 2,
                },
                "next": [],
            }
        ],
        "entry_nodes": ["compare_amount"],
        "topology_transformations": [],
        "warnings": [],
        "review_status": "generated",
    }


def test_plan_requires_verbatim_node_and_info_text() -> None:
    authored = plan()
    assert _validate_plan_schema(authored) == []
    assert _plan_integrity_issues(authored) == []

    authored["target_nodes"][0]["prompt"] = "Paraphrased instruction."
    issues = _plan_integrity_issues(authored)
    assert any("does not quote source item" in issue for issue in issues)
    assert any("info item" in issue for issue in issues)


def test_overlay_contains_every_authored_output_schema() -> None:
    authored = plan()
    overlay = build_overlay("policy", "sha256:" + "0" * 64, authored["target_nodes"])
    assert overlay["nodes"] == {
        "compare_amount": {"output_schema": output_schema()}
    }


def test_compile_emits_output_contract_without_memory_template(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.md"
    source.write_text("# Policy\nRules.\n", encoding="utf-8")
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    package = tmp_path / "package"
    context_path = artifacts / "prepare-context.json"
    context_path.write_text(
        json.dumps(
            {
                "paths": {
                    "artifacts_dir": str(artifacts),
                    "package_dir": str(package),
                    "policy_source": str(source),
                }
            }
        ),
        encoding="utf-8",
    )
    plan_path = artifacts / "authoring-plan.json"
    plan_path.write_text(json.dumps(plan()), encoding="utf-8")

    assert command_compile(Namespace(context=str(context_path), plan=str(plan_path))) == 0
    assert (package / "graph.json").is_file()
    assert (package / "overlay.json").is_file()
    assert not (package / "memory.md").exists()
    graph = PolicyGraph.load(package)
    assert graph.output_schema("compare_amount") == output_schema()
