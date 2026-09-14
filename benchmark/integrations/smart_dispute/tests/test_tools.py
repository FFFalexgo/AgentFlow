"""Verify source loading and fresh dispute operations without models or external APIs."""

import json

import pytest
from langchain_core.tools import ToolException
from pydantic import ValidationError

from benchmark.integrations.smart_dispute import DisputeBackendData, DisputeTools, load_cases
from benchmark.integrations.smart_dispute.dataset import DATASET_ROOT
from benchmark.integrations.smart_dispute.scoring import score_case
from benchmark.integrations.smart_dispute.tools import TOOL_NAMES
from evaluator import AgentReport
from evaluator.tools import ToolSession, build_base_tools


@pytest.fixture(scope="module")
def cases():
    return load_cases()


def test_backend_boundary_and_runtime_ids(cases):
    first = cases[2]
    selected = load_cases(case_ids=[first.case_id, cases[0].case_id])
    assert [case.index for case in selected] == [2, 0]
    assert selected[0].backend == first.backend
    data = first.backend.model_dump()
    assert not {"expected", "simulation", "policy_actions", "case_id"}.intersection(data)
    assert first.case_id not in json.dumps(data)
    assert data["transactions"][0]["transaction_id"] == "txn_003_1"
    assert data["dispute_claim"]["claim_reference"] == "claim_003"
    raw = json.loads((DATASET_ROOT / "dispute_policy_cases" / f"{first.case_id}.json").read_text())
    assert first.case_id in raw["transactions"][0]["transaction_id"]
    with pytest.raises(ValidationError):
        DisputeBackendData.model_validate({**data, "expected": first.expected})
    with pytest.raises(ValueError):
        load_cases(case_ids=[first.case_id, first.case_id])
    with pytest.raises(ValueError):
        load_cases(case_ids=["unknown"])


@pytest.mark.parametrize("failure", ["cycle", "endpoint", "duplicate_event", "filename", "missing_field"])
def test_invalid_source_cases_fail_before_tool_creation(tmp_path, cases, failure):
    case_id = cases[0].case_id
    raw = json.loads((DATASET_ROOT / "dispute_policy_cases" / f"{case_id}.json").read_text())
    if failure == "cycle":
        raw["expected"]["business_tool_dependencies"].append(["search_transactions", "get_customer_context"])
    elif failure == "endpoint":
        raw["expected"]["business_tool_dependencies"].append(["unknown", "get_customer_context"])
    elif failure == "duplicate_event":
        raw["expected"]["business_tool_chain"].append(["get_customer_context"])
    elif failure == "filename":
        raw["case_id"] = "another_id"
    else:
        del raw["transactions"][0]["recurring"]
    folder = tmp_path / "dispute_policy_cases"
    folder.mkdir()
    (folder / f"{case_id}.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError):
        load_cases(tmp_path)


def test_search_filters_isolation_and_returned_values(cases):
    backend = DisputeTools(cases[0].backend)
    other = DisputeTools(cases[0].backend)
    with pytest.raises(ToolException):
        backend.check_dispute_eligibility("txn_001_1")
    matches = backend.search_transactions(merchant="Domino's", amount=20.69, date="2026-06-15")
    assert len(matches["transactions"]) == 1
    matches["transactions"][0]["amount"] = 1000
    assert backend.search_transactions()["transactions"][0]["amount"] == 20.69
    assert backend.search_transactions(merchant="unknown") == {"transactions": []}
    assert backend.check_dispute_eligibility("txn_001_1")["eligible"]
    assert not other.searched_ids and cases[0].backend.transactions[0]["amount"] != 1000
    backend.complete_smart_dispute_writeoff("txn_001_1")
    assert backend.business_outcome() == "tsys_smart_dispute_writeoff"
    assert other.business_outcome() is None and other.claim_reference is None
    with pytest.raises(ToolException):
        backend.complete_smart_dispute_writeoff("txn_001_1")


@pytest.mark.parametrize("index,allowed", [(33, True), (34, False), (35, False), (2, False)])
def test_tsys_amount_and_recurring_boundaries(cases, index, allowed):
    backend = DisputeTools(cases[index].backend)
    transaction_id = backend.search_transactions()["transactions"][0]["transaction_id"]
    if allowed:
        assert backend.complete_smart_dispute_writeoff(transaction_id)["created"]
    else:
        with pytest.raises(ToolException):
            backend.complete_smart_dispute_writeoff(transaction_id)
        assert backend.claim_reference is None and not backend.writeoff_completed


def test_reference_checks_and_full_email_workflow(cases):
    backend = DisputeTools(cases[2].backend)
    transaction_id = backend.search_transactions()["transactions"][0]["transaction_id"]
    with pytest.raises(ToolException):
        backend.calculate_dispute_timeframe()
    with pytest.raises(ToolException):
        backend.lookup_chargeback_rule("fraud")
    assert backend.lookup_chargeback_rule("non_fraud")["reason_code"] == "4853"
    timeframe = backend.calculate_dispute_timeframe()
    assert timeframe["deadline_date"] == "2026-10-02" and timeframe["days_remaining"] == 45
    with pytest.raises(ToolException):
        backend.record_user_provided_best_contact("0000")
    backend.record_user_provided_best_contact("8847")
    backend.check_dispute_eligibility(transaction_id)
    claim = backend.create_dispute_claim(transaction_id, "non_fraud")
    assert backend.create_dispute_claim(transaction_id, "non_fraud") == claim
    with pytest.raises(ToolException):
        backend.create_dispute_claim(transaction_id, "fraud")
    form = backend.lookup_dispute_form_requirement("Canadian Consumer")
    backend.select_form_delivery_method_with_user_confirmed_method("email")
    with pytest.raises(ToolException):
        backend.prepare_and_send_dispute_form("alex.morgan@example.test", form["document_type"])
    with pytest.raises(ToolException, match="open the dispute form"):
        backend.populate_dispute_resolution_form("4407", claim["claim_reference"], transaction_id)
    backend.open_dispute_resolution_form()
    with pytest.raises(ToolException):
        backend.complete_mandatory_disclosure()
    with pytest.raises(ToolException):
        backend.prepare_and_send_dispute_form("alex.morgan@example.test", "incorrect_form")
    with pytest.raises(ToolException, match="Populate"):
        backend.prepare_and_send_dispute_form("alex.morgan@example.test", form["document_type"])
    assert not backend.form_sent and backend.form_fields is None
    with pytest.raises(ToolException, match="card suffix"):
        backend.populate_dispute_resolution_form("0000", claim["claim_reference"], transaction_id)
    with pytest.raises(ToolException, match="claim's reference"):
        backend.populate_dispute_resolution_form("4407", "incorrect_claim", transaction_id)
    populated = backend.populate_dispute_resolution_form("4407", claim["claim_reference"], transaction_id)
    assert populated["populated"] and len(populated["form_fields_completed"]) == 3
    assert populated["fields"]["transaction_details"]["amount"] == 15.99
    assert "required_information" not in populated["fields"] and not backend.form_sent
    populated["fields"]["claim_number"] = "changed_return_value"
    assert backend.form_fields["claim_number"] == claim["claim_reference"]
    backend.prepare_and_send_dispute_form("alex.morgan@example.test", form["document_type"], claim_reference=claim["claim_reference"])
    backend.complete_mandatory_disclosure()
    backend.memo_dispute_account()
    assert backend.business_outcome() == "nonfraud_claim_completed_email"


def test_requested_actions_are_not_replaced_with_the_expected_action(cases):
    backend = DisputeTools(cases[10].backend)
    with pytest.raises(ToolException):
        backend.end_with_execute_policy_action("Proceed to Step 2", [])
    assert backend.business_outcome() is None
    result = backend.end_with_execute_policy_action("refer_aimia", ["customer message"])
    assert result["action_id"] == backend.business_outcome() == "refer_aimia"
    assert backend.business_outcome() != cases[10].expected["terminal_outcome"]
    with pytest.raises(ToolException):
        backend.end_with_execute_policy_action("refer_aimia", [])


@pytest.mark.parametrize("index", range(50))
def test_each_source_business_workflow_has_executable_operations(cases, index):
    case = cases[index]
    backend = DisputeTools(case.backend)
    session = ToolSession({"assistant": backend.tools()})
    tools = {tool.name: tool for tool in build_base_tools([
        session.wrap_tool("assistant", name) for name in TOOL_NAMES
    ])}
    data = case.backend
    transaction_id = data.transactions[0]["transaction_id"]
    arguments = {
        "check_dispute_eligibility": {"transaction_id": transaction_id},
        "complete_smart_dispute_writeoff": {"transaction_id": transaction_id},
        "lookup_chargeback_rule": {"dispute_type": data.mock_reference_data["chargeback_rule"]["dispute_type"]},
        "record_user_provided_best_contact": {"phone_last_four": data.customer_contact["phone_last_four"]},
        "create_dispute_claim": {"transaction_id": transaction_id, "dispute_type": data.mock_reference_data["chargeback_rule"]["dispute_type"]},
        "lookup_dispute_form_requirement": {"jurisdiction": data.customer_context["jurisdiction"]},
        "select_form_delivery_method_with_user_confirmed_method": {"method": data.form_workflow["delivery_method"]},
        "prepare_and_send_dispute_form": {"email": data.customer_contact["email"], "document_type": data.mock_reference_data["form_rule"]["document_type"]},
    }
    for stage in case.expected["business_tool_chain"]:
        for event in stage:
            if event.startswith("policy_action:"):
                action_id = event.removeprefix("policy_action:")
                if action_id == "nccs_credit_adjustment":
                    tools["complete_nccs_credit_adjustment"].invoke({"evidence_refs": []})
                else:
                    tools["end_with_execute_policy_action"].invoke({"action_id": action_id, "evidence_refs": []})
            else:
                if event == "prepare_and_send_dispute_form":
                    tools["populate_dispute_resolution_form"].invoke({
                        "card_last_four": data.customer_context["card_last_four"],
                        "claim_reference": backend.claim_reference, "transaction_id": transaction_id,
                    })
                tools[event].invoke(arguments.get(event, {}))
    assert backend.business_outcome() == case.expected["terminal_outcome"]
    report = AgentReport(execution_id="reference", status="completed", history=({"type": "ai", "content": "Done."},))
    result = score_case(report, case.expected, session.trajectory, backend.business_outcome())
    assert result.score == result.score_components["unordered_reward"] == 1.0
