import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from dispute_benchmark.experiments import run_full_policy_online
from dispute_benchmark.fixture import load_checkpoints
from dispute_benchmark.mock_tools import MockDisputeBackend
from dispute_benchmark.scoring import score_ordered_tool_chain
from dispute_benchmark.simulation import (
    run_full_policy_simulation,
    run_llm_router_simulation,
)
from executor.graph import PolicyGraph

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCENARIO_PATH = PROJECT_ROOT / "fixtures" / "dispute_happy_path_mock.json"
ADDITIONAL_SCENARIOS = [
    PROJECT_ROOT / "fixtures" / "dispute_incorrect_details_mock.json",
    PROJECT_ROOT / "fixtures" / "dispute_pending_transaction_mock.json",
    PROJECT_ROOT / "fixtures" / "dispute_fraud_off_ramp_mock.json",
    PROJECT_ROOT / "fixtures" / "dispute_recurring_netflix_mock.json",
]


def _scenario() -> dict:
    return json.loads(SCENARIO_PATH.read_text(encoding="utf-8"))


def test_happy_path_is_split_without_ai_guidance_leakage() -> None:
    scenario = _scenario()

    checkpoints = load_checkpoints(PROJECT_ROOT / scenario["source"])

    assert [item.checkpoint_id for item in checkpoints] == [
        f"G{number}" for number in range(1, 14)
    ]
    assert sum(len(item.messages) for item in checkpoints) == 45
    assert checkpoints[0].messages[1]["speaker"] == "client"
    assert checkpoints[0].messages[1]["text"].startswith(
        "Hi Rubi. I'm calling because I was charged $20.69"
    )
    serialized = json.dumps(
        [item.messages for item in checkpoints],
        ensure_ascii=False,
    )
    assert "G1 persists" not in serialized
    assert "eligible for dispute and there is no existing case" not in serialized


@pytest.mark.parametrize("scenario_path", ADDITIONAL_SCENARIOS)
def test_additional_production_case_has_valid_offline_contract(
    scenario_path: Path,
) -> None:
    scenario = json.loads(scenario_path.read_text(encoding="utf-8"))

    checkpoints = load_checkpoints(PROJECT_ROOT / scenario["source"])
    chain = scenario["expected"]["tool_chain"]
    exact_events = [stage[0] for stage in chain]
    score = score_ordered_tool_chain(exact_events, chain)

    assert checkpoints
    assert scenario["simulation"]["initial_message"]
    assert scenario["simulation"]["customer_facts"]
    assert all(stage for stage in chain)
    assert score.as_dict()["reward"] == 1


def test_additional_case_specific_terminal_actions() -> None:
    pending = json.loads(ADDITIONAL_SCENARIOS[1].read_text(encoding="utf-8"))
    pending_backend = MockDisputeBackend(pending)
    pending_backend.search_transactions()
    with pytest.raises(ValueError, match="pending transaction"):
        pending_backend.complete_smart_dispute_writeoff(
            "txn_amazon_pending_3299"
        )
    assert pending_backend.calls[-1].name == "complete_smart_dispute_writeoff"
    assert pending_backend.calls[-1].success is False
    pending_backend.check_dispute_eligibility("txn_amazon_pending_3299")
    assert pending_backend.business_outcome() == "await_posted_transaction"

    fraud = json.loads(ADDITIONAL_SCENARIOS[2].read_text(encoding="utf-8"))
    fraud_backend = MockDisputeBackend(fraud)
    assert fraud_backend.transfer_to_fraud_team()["transferred"] is True
    assert fraud_backend.business_outcome() == "fraud_investigation_handoff"

    recurring = json.loads(
        ADDITIONAL_SCENARIOS[3].read_text(encoding="utf-8")
    )
    recurring_backend = MockDisputeBackend(recurring)
    recurring_backend.search_transactions()
    claim = recurring_backend.create_dispute_claim(
        "txn_netflix_1599",
        "cancelled_recurring_transaction",
    )
    replayed_claim = recurring_backend.create_dispute_claim(
        "txn_netflix_1599",
        "cancelled_recurring_transaction",
    )
    assert claim["claim_reference"] == "DISP78451239"
    assert replayed_claim == claim
    assert all(
        call.success
        for call in recurring_backend.calls
        if call.name == "create_dispute_claim"
    )
    with pytest.raises(ValueError, match="already been created"):
        recurring_backend.create_dispute_claim(
            "txn_netflix_1599",
            "fraud",
        )
    assert recurring_backend.business_outcome() == "regular_nonfraud_dispute"


def test_fraud_transcript_preserves_transfer_as_an_operational_event() -> None:
    scenario = json.loads(
        ADDITIONAL_SCENARIOS[2].read_text(encoding="utf-8")
    )

    checkpoints = load_checkpoints(PROJECT_ROOT / scenario["source"])
    speakers = {
        message["speaker"]
        for checkpoint in checkpoints
        for message in checkpoint.messages
    }

    assert "operational_event" in speakers


def test_mock_backend_enforces_searched_transaction_and_writeoff_rules() -> None:
    backend = MockDisputeBackend(_scenario())

    with pytest.raises(ValueError, match="Search for the disputed transaction"):
        backend.check_dispute_eligibility("txn_dominos_2069")

    search = backend.search_transactions(merchant="Dominos", amount=20.69)
    eligibility = backend.check_dispute_eligibility("txn_dominos_2069")
    writeoff = backend.complete_smart_dispute_writeoff("txn_dominos_2069")

    assert [item["transaction_id"] for item in search["transactions"]] == [
        "txn_dominos_2069"
    ]
    assert eligibility == {"eligible": True, "existing_claim": False}
    assert writeoff["handling"] == "tsys_smart_dispute_writeoff"
    assert backend.business_outcome() == "tsys_smart_dispute_writeoff"
    with pytest.raises(ValueError, match="already been created"):
        backend.complete_smart_dispute_writeoff("txn_dominos_2069")


def test_empty_search_preserves_last_successful_transaction() -> None:
    backend = MockDisputeBackend(_scenario())

    first = backend.search_transactions(merchant="Dominos", amount=20.69)
    empty = backend.search_transactions(merchant="not a real merchant")
    eligibility = backend.check_dispute_eligibility("txn_dominos_2069")

    assert [item["transaction_id"] for item in first["transactions"]] == [
        "txn_dominos_2069"
    ]
    assert empty == {"transactions": []}
    assert eligibility == {"eligible": True, "existing_claim": False}


def test_merchant_search_ignores_punctuation_and_case() -> None:
    scenario = json.loads(
        (
            PROJECT_ROOT
            / "fixtures"
            / "dispute_policy_cases"
            / "p01_dominos_under_50_writeoff.json"
        ).read_text(encoding="utf-8")
    )
    backend = MockDisputeBackend(scenario)

    result = backend.search_transactions(
        merchant="Domino's",
        amount=20.69,
    )

    assert [item["transaction_id"] for item in result["transactions"]] == [
        "txn_p01_dominos_under_50_writeoff"
    ]


def test_transaction_tool_descriptions_match_search_based_contract() -> None:
    descriptions = {
        tool.name: tool.description for tool in MockDisputeBackend(_scenario()).tools()
    }

    for name in (
        "lookup_chargeback_rule",
        "calculate_dispute_timeframe",
        "create_dispute_claim",
    ):
        description = descriptions[name].lower()
        assert "returned by search_transactions" in description
        assert "selected transaction" not in description
        assert "after selection" not in description
        assert "already selected" not in description


def test_full_policy_baseline_receives_checkpoints_incrementally() -> None:
    scenario = _scenario()
    checkpoints = load_checkpoints(PROJECT_ROOT / scenario["source"])[0:2]
    compiled = Mock()

    def invoke(payload: dict) -> dict:
        count = compiled.invoke.call_count
        status = "waiting" if count == 1 else "completed"
        return {
            "messages": payload["messages"],
            "structured_response": {
                "status": status,
                "summary": status,
            },
        }

    compiled.invoke.side_effect = invoke
    model = FakeListChatModel(responses=["unused"])
    with patch(
        "dispute_benchmark.experiments.create_deep_agent",
        return_value=compiled,
    ) as create:
        report = run_full_policy_online(
            policy="RAW CCE0001 POLICY",
            scenario=scenario,
            checkpoints=checkpoints,
            model=model,
        )

    assert report["checkpoints_consumed"] == 2
    first_messages = compiled.invoke.call_args_list[0].args[0]["messages"]
    second_messages = compiled.invoke.call_args_list[1].args[0]["messages"]
    assert len(first_messages) == 1
    assert len(second_messages) == 2
    assert "G2" not in first_messages[0]["content"]
    assert "G2" in second_messages[-1]["content"]
    prompt = create.call_args.kwargs["system_prompt"]
    assert "RAW CCE0001 POLICY" in prompt
    assert "future conversation is unavailable" in prompt
    assert "When an available tool represents a required backend check" in prompt
    assert "action, call that tool at the applicable policy step" in prompt
    assert "unless the corresponding tool call succeeded" in prompt
    assert "Call applicable tools first" in prompt
    assert "Do not ask the customer to replace a system query" in prompt
    assert "correct explanation alone does not complete an" in prompt
    assert "Do not guess, invent, or use placeholder values" in prompt
    assert "Never substitute `MISSING`, `UNKNOWN`, `N/A`" in prompt
    assert "return `missing_input` and" in prompt
    assert "fraud_step_7" not in prompt
    exposed_tools = {
        tool.name for tool in create.call_args.kwargs["tools"]
    }
    assert "complete_policy_step" not in exposed_tools
    assert create.call_args.kwargs["memory"] is None
    assert create.call_args.kwargs["skills"] is None


@pytest.mark.parametrize(
    ("calls", "matched"),
    [
        (["A", "B", "C", "D"], 4),
        (["A", "C", "B", "D"], 4),
        (["A", "B", "D"], 2),
        (["B", "A", "C", "D"], 2),
        (["A", "D", "B", "C"], 3),
        (["A", "B", "D", "C", "D"], 4),
        (["A", "A", "B", "B", "C", "D"], 4),
    ],
)
def test_ordered_tool_chain_supports_parallel_stages_and_duplicates(
    calls: list[str],
    matched: int,
) -> None:
    score = score_ordered_tool_chain(calls, [["A"], ["B", "C"], ["D"]])

    assert score.matched == matched
    assert score.total == 4
    assert score.score == matched / 4


def test_ordered_tool_chain_ignores_failed_and_unrelated_calls() -> None:
    score = score_ordered_tool_chain(
        [
            {"name": "noise", "success": True},
            {"name": "A", "success": False},
            {"name": "A", "success": True},
            {"name": "B", "success": True},
        ],
        [["A"], ["B"]],
    )

    assert score.matched == 2
    assert score.score == 1.0
    assert score.as_dict()["reward"] == 1


def test_tool_dependencies_allow_unrelated_calls_in_either_order() -> None:
    chain = [["context"], ["credits"], ["search"], ["select"], ["finish"]]
    dependencies = [
        ["context", "credits"],
        ["context", "search"],
        ["search", "select"],
        ["credits", "finish"],
        ["select", "finish"],
    ]

    score = score_ordered_tool_chain(
        ["context", "search", "select", "credits", "finish"],
        chain,
        dependencies=dependencies,
    )

    assert score.matched == 5
    assert score.as_dict()["reward"] == 1


def test_tool_dependency_violation_does_not_hide_later_matches() -> None:
    calls = ["select", "search", "finish"]
    chain = [["search"], ["select"], ["finish"]]
    score = score_ordered_tool_chain(
        calls,
        chain,
        dependencies=[["search", "select"], ["select", "finish"]],
    )
    unordered = score_ordered_tool_chain(calls, chain, dependencies=[])

    assert score.matched == 2
    assert score.stages[1].passed is False
    assert score.stages[2].passed is True
    assert unordered.matched == 3
    assert unordered.as_dict()["reward"] == 1


def test_minimal_baseline_simulation_asks_customer_until_complete() -> None:
    scenario = _scenario()
    scenario["simulation"]["max_turns"] = 2
    compiled = Mock()

    def invoke(_: dict) -> dict:
        waiting = compiled.invoke.call_count == 1
        return {
            "structured_response": {
                "status": "waiting" if waiting else "completed",
                "summary": "Need confirmation." if waiting else "Done.",
                "assistant_message": (
                    "Did you place the order?" if waiting else None
                ),
            }
        }

    compiled.invoke.side_effect = invoke

    class Customer:
        def respond(self, assistant_message: str, transcript: object) -> str:
            assert assistant_message == "Did you place the order?"
            return "Yes, I placed it myself."

    with patch(
        "dispute_benchmark.simulation.create_deep_agent",
        return_value=compiled,
    ):
        report = run_full_policy_simulation(
            policy="RAW POLICY",
            scenario=scenario,
            customer=Customer(),
            model=FakeListChatModel(responses=["unused"]),
        )

    assert report["status"] == "completed"
    assert report["transcript"][-1] == {
        "speaker": "client",
        "text": "Yes, I placed it myself.",
    }
    assert len(report["steps"]) == 2
    assert report["ordered_tool_coverage"]["score"] == 0.0
    assert report["unordered_tool_coverage"]["score"] == 0.0
    assert report["final_reward"] == 0
    assert report["reward_components"]["procedure"] == 0
    assert set(report["evaluation_matrix"]) == {
        "policy_dependencies",
        "unordered_tools",
    }
    assert (
        report["evaluation_matrix"]["unordered_tools"]["final_reward"] == 0
    )


def test_llm_router_receives_graph_current_prompt_and_persistent_history() -> None:
    scenario = _scenario()
    graph = PolicyGraph.load(
        PROJECT_ROOT / "graph" / "cce0001" / "package"
    )
    compiled = Mock()

    def invoke(payload: dict, _: object = None) -> dict:
        first_step = compiled.invoke.call_count == 1
        structured_response = (
            {
                "status": "advance",
                "summary": "Continue to step 2.",
                "assistant_message": "I will continue reviewing the case.",
                "next_node_id": "step_2",
            }
            if first_step
            else {
                "status": "completed",
                "summary": "Stopped for the unit test.",
                "assistant_message": "The test is complete.",
            }
        )
        return {
            "messages": [
                *payload["messages"],
                {
                    "role": "assistant",
                    "content": structured_response["summary"],
                },
            ],
            "structured_response": structured_response,
        }

    compiled.invoke.side_effect = invoke

    class Customer:
        def respond(self, assistant_message: str, transcript: object) -> str:
            raise AssertionError("This scripted router never waits.")

    with patch(
        "dispute_benchmark.simulation.create_deep_agent",
        return_value=compiled,
    ) as create:
        report = run_llm_router_simulation(
            graph=graph,
            scenario=scenario,
            customer=Customer(),
            model=FakeListChatModel(responses=["unused"]),
        )

    prompt = create.call_args.kwargs["system_prompt"]
    assert '"entry_nodes"' in prompt
    assert '"step_2"' in prompt
    assert graph.node("step_2")["prompt"] not in prompt
    first_messages = compiled.invoke.call_args_list[0].args[0]["messages"]
    second_messages = compiled.invoke.call_args_list[1].args[0]["messages"]
    first_node_input = json.loads(first_messages[-1]["content"])
    second_node_input = json.loads(second_messages[-1]["content"])
    assert first_node_input["node_prompt"] == graph.node("step_1")["prompt"]
    assert second_node_input["node_prompt"] == graph.node("step_2")["prompt"]
    assert first_messages[-1] in second_messages
    assert report["status"] == "completed"
    assert report["route"] == ["step_1", "step_2"]
    assert {
        "speaker": "dispute_agent",
        "text": "I will continue reviewing the case.",
    } in report["transcript"]
    assert report["transcript"][-1] == {
        "speaker": "dispute_agent",
        "text": "The test is complete.",
    }
