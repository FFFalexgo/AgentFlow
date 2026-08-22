import json
from datetime import date
from pathlib import Path

import pytest
from langchain_core.tools import ToolException

from dispute_benchmark.experiments import _invoke_baseline_with_retry
from dispute_benchmark.mock_tools import (
    MockDisputeBackend,
    cce0001_tool_names_by_node,
    tool_event_name,
)
from dispute_benchmark.policy_suite import generate_policy_suite
from dispute_benchmark.scoring import score_ordered_tool_chain
from dispute_benchmark.simulation import _binary_reward

PROJECT_ROOT = Path(__file__).resolve().parents[2]
POLICY_PATH = PROJECT_ROOT / "graph" / "cce0001" / "package" / "policy.md"
SUITE_PATH = PROJECT_ROOT / "fixtures" / "dispute_policy_cases"


def _load_cases(directory: Path = SUITE_PATH) -> list[dict]:
    return [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(directory.glob("*.json"))
    ]


def test_every_graph_node_has_a_scoped_backend_tool_mapping() -> None:
    graph = json.loads(
        (PROJECT_ROOT / "graph" / "cce0001" / "package" / "graph.json").read_text(
            encoding="utf-8"
        )
    )
    mapping = cce0001_tool_names_by_node(tuple(graph["nodes"]))
    available = {
        tool.name for tool in MockDisputeBackend(_load_cases()[0]).tools()
    }
    mapped = set().union(*map(set, mapping.values()))

    assert set(mapping) == set(graph["nodes"])
    assert mapped == available
    assert mapping["step_3"] == ("search_transactions",)
    assert mapping["step_5"] == ()
    assert mapping["step3_recognized_or_withdrawn_action"] == (
        "end_with_execute_policy_action",
    )
    assert mapping["step5_other_customer_liability_action"] == (
        "end_with_execute_policy_action",
    )
    assert mapping["fraud_step_10"] == (
        "check_dispute_eligibility",
        "create_dispute_claim",
    )
    assert mapping["fraud_step_15"] == ("prepare_and_send_dispute_form",)
    assert mapping["fraud_step_13"] == ("open_dispute_resolution_form",)
    assert mapping["nonfraud_step_13"] == ("open_dispute_resolution_form",)
    assert not any(
        "send_secure_upload_link" in tool_names
        or "transfer_to_fraud_team" in tool_names
        for tool_names in mapping.values()
    )
    generic_action_nodes = {
        node_id
        for node_id, tool_names in mapping.items()
        if "end_with_execute_policy_action" in tool_names
    }
    assert generic_action_nodes
    assert all(
        graph["nodes"][node_id]["category"] == "process"
        and graph["nodes"][node_id].get("next") == []
        for node_id in generic_action_nodes
    )
    assert all(
        branch["next"]
        for node in graph["nodes"].values()
        for branch in node.get("branches", {}).values()
    )


def test_graph_requires_reusable_cross_node_state() -> None:
    overlay = json.loads(
        (
            PROJECT_ROOT / "graph" / "cce0001" / "package" / "overlay.json"
        ).read_text(encoding="utf-8")
    )
    schemas = {
        node_id: node["output_schema"]
        for node_id, node in overlay["nodes"].items()
    }

    step_1_required = set(schemas["step_1"]["required"])
    assert {
        "jurisdiction",
        "card_network",
        "card_product",
        "card_last_four",
        "processing_system",
    } <= step_1_required

    step_3_fields = schemas["step_3"]["properties"]
    assert {
        "transaction_id",
        "transaction_amount",
        "transaction_date",
        "transaction_status",
        "transaction_system",
        "recurring_transaction",
    } <= set(step_3_fields)
    assert "transaction_recognized" not in step_3_fields
    assert step_3_fields["transaction_recognition_status"]["enum"] == [
        "recognized",
        "unrecognized",
        "not_specifically_mentioned",
    ]
    for prefix in ("fraud", "nonfraud"):
        form_state = schemas[f"{prefix}_step_11"]
        assert {
            "document_type",
            "form_id",
            "allowed_delivery_methods",
            "completed_form_return_channel",
        } <= set(form_state["required"])
        opened_form_state = schemas[f"{prefix}_step_13"]
        assert opened_form_state["required"] == [
            "opened",
            "document_type",
            "form_id",
        ]


def test_tool_actions_are_not_self_reported_as_state() -> None:
    graph = json.loads(
        (PROJECT_ROOT / "graph" / "cce0001" / "package" / "graph.json").read_text(
            encoding="utf-8"
        )
    )
    overlay = json.loads(
        (
            PROJECT_ROOT / "graph" / "cce0001" / "package" / "overlay.json"
        ).read_text(encoding="utf-8")
    )
    state_fields = {
        node_id: set(
            node["output_schema"].get("properties", {})
        )
        for node_id, node in overlay["nodes"].items()
    }
    assert set(overlay["nodes"]) == set(graph["nodes"])

    action_nodes = {
        "step_6",
        "tsys_writeoff",
        "debit_mastercard_writeoff",
        "nccs_writeoff",
        "nccs_writeoff_step_17",
        "nccs_writeoff_step_18",
        *(
            node_id
            for node_id in graph["nodes"]
            if node_id.startswith("step4_") and node_id.endswith("_action")
        ),
        *(
            f"{prefix}_step_{step}{suffix}"
            for prefix in ("fraud", "nonfraud")
            for step, suffix in (
                ("15", ""),
                ("17", "_direct"),
                ("18", "_direct"),
                ("17", "_mail"),
                ("18", "_mail"),
                ("17", "_email"),
                ("18", "_email"),
            )
        ),
    }
    assert all(not state_fields[node_id] for node_id in action_nodes)
    for node_id in action_nodes:
        state_schema = overlay["nodes"][node_id]["output_schema"]
        if node_id.startswith("step4_"):
            assert state_schema["additionalProperties"] is False

    for prefix in ("fraud", "nonfraud"):
        assert state_fields[f"{prefix}_step_12"] == {"delivery_method"}
        assert state_fields[f"{prefix}_step_13"] == {
            "opened",
            "document_type",
            "form_id",
        }


def test_generated_policy_suite_is_committed_and_reproducible(tmp_path: Path) -> None:
    generated_paths = generate_policy_suite(
        policy_path=POLICY_PATH,
        output_dir=tmp_path,
    )

    assert len(generated_paths) == 50
    for generated_path in generated_paths:
        committed = SUITE_PATH / generated_path.name
        assert committed.read_text(encoding="utf-8") == generated_path.read_text(
            encoding="utf-8"
        )


def test_mail_only_form_requirement_matches_fixture_delivery() -> None:
    for case in _load_cases():
        allowed = case["mock_reference_data"]["form_rule"][
            "allowed_delivery_methods"
        ]
        if allowed == ["mail"]:
            assert case["form_workflow"]["delivery_method"] == "mail"


def test_comparative_golden_has_no_graph_dependency() -> None:
    for case in _load_cases():
        expected_text = json.dumps(case["expected"])
        assert "graph" not in expected_text.lower()
        assert "policy_decisions" in case["expected"]


def test_suite_covers_independent_policy_decision_matrix() -> None:
    expected_values = {
        "caller": {
            "continue_to_account_review",
            "authorized_user_end",
            "can_man_escalation_end",
        },
        "merchant_credit": {"unresolved", "resolved_end"},
        "transaction_recognition": {
            "continue_to_disputability_review",
            "recognized_or_withdrawn_end",
            "debit_mastercard_fraud_transfer_end",
        },
        "disputability": {
            "continue_to_fraud_classification",
            "bmo_life",
            "aimia",
            "paysmart_fee",
            "onguard",
            "cash_advance_partial",
            "card_to_bank_transfer",
            "airport_lounge",
            "retail_cash_advance",
            "cheque",
            "flash",
            "reposted",
            "payment_unrecognized",
            "identity_check_account_takeover",
            "ebt_transfer",
        },
        "fraud_classification": {
            "non_fraud",
            "canadian_consumer_fraud",
            "other_customer_liability_end",
            "other_customer_fraud_continue",
        },
        "writeoff": {
            "tsys_smart_dispute_writeoff",
            "regular_dispute",
            "tsys_missing_transaction_writeoff",
            "nccs_writeoff",
            "debit_mastercard_writeoff",
        },
        "reason_code": {
            "documentation_required",
            "documentation_not_required",
            "no_reason_code_end",
        },
        "timeframe": {
            "twenty_one_days_or_greater",
            "five_to_twenty_days",
            "four_days_or_less_end",
        },
        "form_requirement": {
            "canadian_form_required",
            "us_form_required",
            "form_not_required",
        },
        "form_delivery": {"email", "mail"},
    }
    observed: dict[str, set[str]] = {key: set() for key in expected_values}
    for case in _load_cases():
        for key, value in case["expected"]["policy_decisions"].items():
            observed[key].add(value)

    assert observed == expected_values


def test_customer_answerable_decisions_have_explicit_evidence() -> None:
    for case in _load_cases():
        decisions = case["expected"]["policy_decisions"]
        evidence = " ".join(
            [
                case["simulation"]["initial_message"],
                *case["simulation"]["customer_facts"],
            ]
        ).lower()

        recognition = decisions.get("transaction_recognition")
        if recognition == "recognized_or_withdrawn_end":
            assert "recognize it and no longer want to dispute it" in evidence
        elif recognition == "debit_mastercard_fraud_transfer_end":
            assert "do not recognize or authorize" in evidence

        reaches_fraud_classification = (
            recognition == "continue_to_disputability_review"
            and decisions.get("disputability")
            == "continue_to_fraud_classification"
        )
        if reaches_fraud_classification:
            classification = decisions["fraud_classification"]
            if classification == "non_fraud":
                assert "originally authorized" in evidence
                assert (
                    "it is not an unauthorized-card or fraud claim" in evidence
                )
            elif classification in {
                "canadian_consumer_fraud",
                "other_customer_fraud_continue",
            }:
                assert "did not make, recognize, or authorize" in evidence
            elif classification == "other_customer_liability_end":
                assert "knowingly shared the card details" in evidence

        if (
            reaches_fraud_classification
            and decisions.get("fraud_classification")
            != "other_customer_liability_end"
            and decisions.get("reason_code") == "documentation_required"
        ):
            assert "you can provide merchant correspondence" in evidence

        delivery = decisions.get("form_delivery") if reaches_fraud_classification else None
        if delivery == "mail":
            assert "explicitly request delivery by mail" in evidence
        elif delivery == "email":
            assert "receive and return a required dispute form by email" in evidence


def test_debit_mastercard_fraud_transfer_does_not_require_transaction_search(
) -> None:
    case = next(
        case
        for case in _load_cases()
        if case["case_id"] == "p10_debit_mastercard_fraud_transfer"
    )
    events = [stage[0] for stage in case["expected"]["business_tool_chain"]]
    evidence = " ".join(case["simulation"]["customer_facts"]).lower()

    assert events == [
        "get_customer_context",
        "check_merchant_credits",
        "policy_action:transfer_debit_fraud_to_banking",
    ]
    assert "search_transactions" not in case["expected"]["required_tool_calls"]
    assert "do not recognize or authorize" in evidence
    assert "originally authorized" not in evidence


@pytest.mark.parametrize(
    "case_id",
    ["p36_tsys_over_50_regular", "p39_nccs_50_regular_boundary"],
)
def test_nonfraud_boundaries_give_customer_an_unambiguous_answer(
    case_id: str,
) -> None:
    case = next(case for case in _load_cases() if case["case_id"] == case_id)
    evidence = " ".join(case["simulation"]["customer_facts"]).lower()

    assert "originally authorized" in evidence
    assert "it is not an unauthorized-card or fraud claim" in evidence
    assert "did not make, recognize, or authorize" not in evidence


def test_every_case_has_a_complete_binary_golden_contract() -> None:
    for case in _load_cases():
        expected = case["expected"]
        chain = expected["tool_chain"]
        exact_events = [stage[0] for stage in chain]
        score = score_ordered_tool_chain(
            exact_events,
            chain,
            dependencies=expected["business_tool_dependencies"],
        )

        assert case["source_kind"] == "policy_derived_conversation_simulation"
        assert case["policy_version"] == "V58.0"
        assert score.as_dict()["reward"] == 1


def test_comparative_golden_contains_only_business_events() -> None:
    for case in _load_cases():
        expected = case["expected"]
        business_chain = expected["business_tool_chain"]
        assert business_chain == expected["tool_chain"]
        assert expected["terminal_outcome"]


def test_correct_terminal_does_not_hide_a_skipped_business_tool() -> None:
    case = next(
        case
        for case in _load_cases()
        if case["case_id"] == "p28_fraud_rush_email_path"
    )
    expected = case["expected"]
    exact_events = [stage[0] for stage in expected["business_tool_chain"]]
    calls = [
        {"name": event, "event": event, "success": True}
        for event in exact_events
        if event != "calculate_dispute_timeframe"
    ]
    coverage = score_ordered_tool_chain(
        calls,
        expected["business_tool_chain"],
        dependencies=expected["business_tool_dependencies"],
    )

    reward = _binary_reward(
        status="completed",
        calls=calls,
        expected=expected,
        procedure_reward=coverage.as_dict()["reward"],
        business_outcome=expected["terminal_outcome"],
    )

    assert reward["reward_components"]["terminal_outcome"] == 1
    assert reward["reward_components"]["procedure"] == 0
    assert reward["final_reward"] == 0


def test_late_customer_facing_steps_are_observable_business_tools() -> None:
    case = next(
        case
        for case in _load_cases()
        if case["case_id"] == "p28_fraud_rush_email_path"
    )
    events = [stage[0] for stage in case["expected"]["business_tool_chain"]]
    assert events[-6:] == [
        "lookup_dispute_form_requirement",
        "select_form_delivery_method_with_user_confirmed_method",
        "open_dispute_resolution_form",
        "prepare_and_send_dispute_form",
        "complete_mandatory_disclosure",
        "memo_dispute_account",
    ]
    assert "record_user_provided_best_contact" in events

    backend = MockDisputeBackend(case)
    transaction_id = "txn_p28_fraud_rush_email_path"
    backend.search_transactions()
    rule = backend.lookup_chargeback_rule("fraud")
    backend.check_dispute_eligibility(transaction_id)
    claim = backend.create_dispute_claim(transaction_id, "fraud")
    form = backend.lookup_dispute_form_requirement("Canadian Consumer")
    backend.record_user_provided_best_contact("8847")
    backend.select_form_delivery_method_with_user_confirmed_method("email")
    with pytest.raises(ToolException, match="Open the dispute form"):
        backend.prepare_and_send_dispute_form(
            "alex.morgan@example.test",
            form["document_type"],
            rule["reason_code"],
            claim["claim_reference"],
        )
    opened_form = backend.open_dispute_resolution_form()
    backend.prepare_and_send_dispute_form(
        "alex.morgan@example.test",
        opened_form["document_type"],
        rule["reason_code"],
        claim["claim_reference"],
    )
    backend.complete_mandatory_disclosure()
    memo = backend.memo_dispute_account()

    assert memo == {
        "memoed": True,
        "claim_reference": "CL-p28_fraud_rush_email_path",
    }
    assert backend.business_outcome() == "fraud_claim_completed_email"


def test_prototypes_and_amount_boundaries_follow_policy_contracts() -> None:
    cases = {case["case_id"]: case for case in _load_cases()}

    expected_outcomes = {
        "p01_dominos_under_50_writeoff": "tsys_smart_dispute_writeoff",
        "p02_incorrect_details_then_writeoff": "tsys_smart_dispute_writeoff",
        "p03_netflix_recurring_full_workflow": "nonfraud_claim_completed_email",
        "p04_amazon_now_posted_full_resolution": "tsys_smart_dispute_writeoff",
        "p05_fraud_continue_after_card_block": "fraud_claim_completed_email",
        "p34_tsys_49_99_writeoff": "tsys_smart_dispute_writeoff",
        "p35_tsys_50_regular_boundary": "nonfraud_claim_completed_email",
        "p40_debit_mc_24_99_writeoff": "debit_mc_service_request",
        "p41_debit_mc_25_regular_boundary": "nonfraud_claim_completed_email",
    }
    for case_id, outcome in expected_outcomes.items():
        assert cases[case_id]["expected"]["terminal_outcome"] == outcome


def test_reference_tools_return_raw_inputs_without_branch_outcomes() -> None:
    cases = {case["case_id"]: case for case in _load_cases()}
    backend = MockDisputeBackend(cases["p28_fraud_rush_email_path"])
    transaction_id = "txn_p28_fraud_rush_email_path"
    backend.search_transactions()
    rule = backend.lookup_chargeback_rule("fraud")
    timeframe = backend.calculate_dispute_timeframe(
        rule["reason_code"]
    )
    form = backend.lookup_dispute_form_requirement(
        "Canadian Consumer", rule["reason_code"]
    )

    assert rule["reason_code"] == "4853"
    assert form["reason_code"] == rule["reason_code"]
    assert rule["required_documents"] == []
    assert timeframe["days_remaining"] == 12
    assert form["form_required"] is True
    assert (
        form["document_type"]
        == "goods_defective_not_as_described_counterfeit_goods"
    )
    assert form["form_id"] == form["document_type"]
    assert all("outcome" not in result for result in (rule, timeframe, form))
    assert [tool_event_name(call) for call in backend.calls[-3:]] == [
        "lookup_chargeback_rule",
        "calculate_dispute_timeframe",
        "lookup_dispute_form_requirement",
    ]


def test_raw_reference_fields_derive_every_expected_late_branch() -> None:
    for case in _load_cases():
        decisions = case["expected"]["policy_decisions"]
        reference = case["mock_reference_data"]
        rule = reference["chargeback_rule"]
        form = reference["form_rule"]
        reason_code = decisions.get("reason_code")
        if reason_code is not None:
            derived_reason_code = (
                "no_reason_code_end"
                if not rule["chargeback_available"]
                else "documentation_required"
                if rule["required_documents"]
                else "documentation_not_required"
            )
            assert derived_reason_code == reason_code

        timeframe = decisions.get("timeframe")
        if timeframe is not None:
            transaction = case["transactions"][0]
            elapsed_days = (
                date.fromisoformat(reference["evaluation_date"])
                - date.fromisoformat(transaction["date_iso"])
            ).days
            days_remaining = rule["maximum_calendar_days"] - elapsed_days
            derived_timeframe = (
                "twenty_one_days_or_greater"
                if days_remaining >= 21
                else "five_to_twenty_days"
                if days_remaining >= 5
                else "four_days_or_less_end"
            )
            assert transaction["date_iso"] == "2026-06-15"
            assert derived_timeframe == timeframe

        form_requirement = decisions.get("form_requirement")
        if form_requirement is not None:
            jurisdiction = case["customer_context"]["jurisdiction"]
            derived_form_requirement = (
                "form_not_required"
                if not form["form_required"]
                else "us_form_required"
                if jurisdiction.startswith("US")
                else "canadian_form_required"
            )
            assert derived_form_requirement == form_requirement

        assert case["expected"]["form_document_type"] == form["document_type"]

        assert reference["fixture_kind"] == "policy_vocabulary_reference_subset"
        assert reference["not_official_ja0111_data"] is True
        assert '"outcome"' not in json.dumps(reference)


def test_reference_reason_codes_use_policy_vocabulary() -> None:
    policy = (PROJECT_ROOT / "graph" / "cce0001" / "package" / "policy.md").read_text(
        encoding="utf-8"
    )
    for case in _load_cases():
        reference = case["mock_reference_data"]
        code = reference["chargeback_rule"]["reason_code"]
        if code is None:
            continue
        assert code in {"13.3", "4853"}
        assert code in policy
        assert code == reference["form_rule"]["reason_code"]


def test_4853_never_requires_supporting_documents() -> None:
    for case in _load_cases():
        rule = case["mock_reference_data"]["chargeback_rule"]
        if rule["reason_code"] == "4853":
            assert rule["required_documents"] == []


def test_generic_policy_action_tool_emits_distinct_event() -> None:
    cases = {case["case_id"]: case for case in _load_cases()}

    action_backend = MockDisputeBackend(cases["p06_us_authorized_user_end"])
    action_tool = next(
        tool
        for tool in action_backend.tools()
        if tool.name == "end_with_execute_policy_action"
    )
    assert "only inside a terminal process/action node" in action_tool.description
    assert "Do not call for a continuing route" in action_tool.description
    action = action_backend.end_with_execute_policy_action(
        "advise_primary_or_coborrower_required",
        ["tool:get_customer_context"],
    )
    assert action["completed"] is True
    assert tool_event_name(action_backend.calls[-1]) == (
        "policy_action:advise_primary_or_coborrower_required"
    )


@pytest.mark.parametrize(
    ("case_id", "requested_action_id", "expected_action_id"),
    [
        (
            "p17_airport_lounge_redirect",
            "refer_to_cards_customer_service",
            "refer_cards_customer_service",
        ),
        (
            "p07_can_man_escalation_end",
            "can_man_chargeback_callback",
            "send_can_man_escalation_email",
        ),
    ],
)
def test_generic_policy_action_fuzzy_matches_canonical_id(
    case_id: str,
    requested_action_id: str,
    expected_action_id: str,
) -> None:
    cases = {case["case_id"]: case for case in _load_cases()}
    backend = MockDisputeBackend(cases[case_id])

    backend.end_with_execute_policy_action(requested_action_id, ["case evidence"])

    call = backend.calls[-1]
    assert call.arguments["action_id"] == expected_action_id
    assert call.arguments["requested_action_id"] == requested_action_id
    assert tool_event_name(call) == f"policy_action:{expected_action_id}"


def test_generic_policy_action_uses_closest_match_for_single_action_case() -> None:
    cases = {case["case_id"]: case for case in _load_cases()}
    backend = MockDisputeBackend(cases["p11_bmo_life_redirect"])

    backend.end_with_execute_policy_action(
        "Proceed to Step 2 - Review Account for authenticated Primary caller",
        ["tool:get_customer_context"],
    )

    assert tool_event_name(backend.calls[-1]) == "policy_action:refer_bmo_life"


def test_backend_records_failed_tool_attempts() -> None:
    case = next(
        case for case in _load_cases()
        if case["case_id"] == "p28_fraud_rush_email_path"
    )
    backend = MockDisputeBackend(case)
    tools = {tool.name: tool for tool in backend.tools()}

    with pytest.raises(Exception, match="does not match"):
        tools["record_user_provided_best_contact"].invoke({"phone_last_four": "0000"})
    tools["record_user_provided_best_contact"].invoke({})

    assert len(backend.calls) == 2
    assert all(call.success is False for call in backend.calls)
    assert backend.calls[0].arguments == {"phone_last_four": "0000"}
    assert "validation_errors" in backend.calls[1].arguments


def test_customer_confirmed_input_tools_have_constrained_schemas() -> None:
    case = next(
        case
        for case in _load_cases()
        if case["case_id"] == "p28_fraud_rush_email_path"
    )
    tools = {tool.name: tool for tool in MockDisputeBackend(case).tools()}

    contact_schema = tools[
        "record_user_provided_best_contact"
    ].args_schema.model_json_schema()
    delivery_schema = tools[
        "select_form_delivery_method_with_user_confirmed_method"
    ].args_schema.model_json_schema()

    assert contact_schema["properties"]["phone_last_four"]["pattern"] == r"^\d{4}$"
    assert delivery_schema["properties"]["method"]["enum"] == ["email", "mail"]


def test_baseline_retries_malformed_structured_output_once() -> None:
    class FakeAgent:
        calls = 0

        def invoke(self, payload: dict) -> dict:
            self.calls += 1
            if self.calls == 1:
                return {"structured_response": {"status": "not-valid"}}
            return {
                "structured_response": {
                    "status": "completed",
                    "summary": "done",
                }
            }

    agent = FakeAgent()
    failures: list[dict] = []
    _, result = _invoke_baseline_with_retry(agent, {}, failures)

    assert result.status == "completed"
    assert agent.calls == 2
    assert failures[0]["attempt"] == 1
