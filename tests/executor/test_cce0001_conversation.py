import json
from pathlib import Path

from executor.conversation import evaluate_conversation_case
from executor.graph import PolicyGraph
from executor.hooks import HookExecutor
from executor.request import RunRequest
from executor.runtime import ExecutionCoordinator
from executor.workspace import ExecutionWorkspace
from tests.executor.runtime_helpers import ScriptedNodeExecutor, ScriptedRunner

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_writeoff_guide_is_compiled_into_graph_routes() -> None:
    graph = PolicyGraph.load(PROJECT_ROOT / "graph" / "cce0001" / "package")

    assert graph.node("step_5")["branches"]["non_fraud"]["next"] == [
        "writeoff_decision"
    ]
    decision = graph.node("writeoff_decision")
    assert "## Write-off Guidelines" in decision["prompt"]
    assert decision["branches"]["regular_dispute"]["next"] == [
        "nonfraud_step_7"
    ]

    action_nodes = {
        "tsys_writeoff": [],
        "tsys_missing_writeoff": [],
        "debit_mastercard_writeoff": [],
        "nccs_writeoff": ["nccs_writeoff_step_17"],
    }
    for node_id, expected_next in action_nodes.items():
        node = graph.node(node_id)
        assert node["next"] == expected_next
        assert "## Write-off Guidelines" not in node["prompt"]

    assert "SB0005" not in graph.node("tsys_writeoff")["prompt"]
    assert "PB890" not in graph.node("nccs_writeoff")["prompt"]
    assert graph.node("nccs_writeoff_step_17")["next"] == [
        "nccs_writeoff_step_18"
    ]
    assert graph.node("nccs_writeoff_step_18")["next"] == []


def test_cross_cutting_rules_are_compiled_at_their_execution_points() -> None:
    graph = PolicyGraph.load(PROJECT_ROOT / "graph" / "cce0001" / "package")

    assert graph.entry_nodes == ("step_1",)
    for node_id in ("step_3", "step_4", "fraud_step_7", "nonfraud_step_7"):
        assert "## Important Reminders" not in graph.node(node_id)["prompt"]
    assert graph.node("fraud_step_10")["next"] == [
        "fraud_step_11"
    ]
    assert graph.node("nonfraud_step_10")["next"] == [
        "nonfraud_step_11"
    ]
    assert "Stop Letter Triggers" in graph.node("fraud_step_10")["prompt"]
    assert "Stop Letter Triggers" in graph.node("nonfraud_step_10")["prompt"]


def test_step_four_routes_to_specific_terminal_actions() -> None:
    graph = PolicyGraph.load(PROJECT_ROOT / "graph" / "cce0001" / "package")
    step_four = graph.node("step_4")

    assert "redirect_or_end" not in step_four["branches"]
    assert step_four["branches"]["bmo_life"]["next"] == [
        "step4_bmo_life_action"
    ]
    assert step_four["branches"]["payment_unrecognized"]["next"] == [
        "step4_payment_unrecognized_action"
    ]
    for outcome, branch in step_four["branches"].items():
        if outcome == "continue_to_fraud_classification":
            continue
        action = graph.node(branch["next"][0])
        assert action["next"] == []
        assert "graph node is terminal" in action["prompt"]


def test_disclosure_nodes_only_include_the_applicable_disclosure_family() -> None:
    graph = PolicyGraph.load(PROJECT_ROOT / "graph" / "cce0001" / "package")

    for node_id in (
        "fraud_step_17_direct",
        "fraud_step_17_mail",
        "fraud_step_17_email",
    ):
        prompt = graph.node(node_id)["prompt"]
        assert "#### Fraud Disclosure" in prompt
        assert "#### Merchant Dispute Disclosures" not in prompt
    for node_id in (
        "nonfraud_step_17_direct",
        "nonfraud_step_17_mail",
        "nonfraud_step_17_email",
        "nccs_writeoff_step_17",
    ):
        prompt = graph.node(node_id)["prompt"]
        assert "#### Merchant Dispute Disclosures" in prompt
        assert "#### Fraud Disclosure" not in prompt


def test_every_node_uses_short_scaffolding_and_verbatim_policy_text() -> None:
    package = PROJECT_ROOT / "graph" / "cce0001" / "package"
    policy = (package / "policy.md").read_text(encoding="utf-8")
    graph = json.loads((package / "graph.json").read_text(encoding="utf-8"))
    marker = "Policy text (apply verbatim):\n"

    for node_id, node in graph["nodes"].items():
        assert marker in node["prompt"], node_id
        scaffolding, quoted = node["prompt"].split(marker, 1)
        assert len(scaffolding.split()) <= 30, node_id
        for line in quoted.splitlines():
            if line.strip():
                assert line.strip() in policy, (node_id, line)
        assert len(node["result_requirement"].split()) <= 30, node_id
        for branch in node.get("branches", {}).values():
            assert len(branch["description"].split()) <= 30, node_id


def test_cce0001_conversation_stops_at_expected_node(tmp_path: Path) -> None:
    graph = PolicyGraph.load(PROJECT_ROOT / "graph" / "cce0001" / "package")
    workspace = ExecutionWorkspace.initialize(
        graph=graph,
        request=RunRequest(
            text="Evaluate an incremental dispute conversation.",
            documents=(),
            retain_documents=False,
        ),
        workspace_store_root=tmp_path / "runtime",
    )
    missing_credit_review = {
        "summary": "The conversation does not yet state whether merchant credits appear.",
        "reason_codes": ["missing_input"],
    }
    missing_transaction_review = {
        "summary": "The conversation does not yet identify the disputed transaction.",
        "reason_codes": ["missing_input"],
    }
    runner = ScriptedRunner(
        {
            "step_1": [
                {
                    "summary": "The caller is an authenticated primary cardholder.",
                    "outcome": "continue_to_account_review",
                    "evidence_refs": ["conversation:chunk_1"],
                    "state_updates": {
                        "caller_type": "Primary",
                        "caller_authenticated": True,
                        "jurisdiction": "US",
                        "card_network": "Mastercard",
                        "card_product": "Credit",
                        "card_last_four": "1234",
                        "processing_system": "TSYS",
                    },
                }
            ],
            "step_2": [
                missing_credit_review,
                {
                    "summary": "No merchant credit appears, so the dispute remains unresolved.",
                    "outcome": "unresolved",
                    "evidence_refs": ["conversation:chunk_2"],
                    "state_updates": {
                        "merchant_credit_found": False,
                        "merchant_credit_resolved": False,
                    },
                },
            ],
            "step_3": [missing_transaction_review],
        }
    )
    executor = ScriptedNodeExecutor(
        workspace,
        runner,
        has_checkpoint=False,
    )
    coordinator = ExecutionCoordinator(
        workspace=workspace,
        executor=executor,  # type: ignore[arg-type]
        hook=HookExecutor(workspace=workspace),
    )

    result = evaluate_conversation_case(
        coordinator,
        {
            "conversation": [
                [
                    {
                        "speaker": "client",
                        "text": (
                            "I am the primary cardholder, I authenticated, "
                            "and I want to dispute a charge."
                        ),
                    }
                ],
                [
                    {
                        "speaker": "dispute_agent",
                        "text": "I reviewed the account and found no merchant credit.",
                    }
                ],
            ],
            "end_node": "step_3",
        },
    )

    assert result.passed is True
    assert result.status == "waiting"
    assert result.actual_end_node == "step_3"
    assert result.chunks_consumed == 2
    assert runner.calls == [
        ("step_1", 1),
        ("step_2", 1),
        ("step_2", 1),
        ("step_3", 1),
    ]
    assert [entry["node_id"] for entry in workspace.history.entries] == [
        "step_1",
        "step_2",
    ]
