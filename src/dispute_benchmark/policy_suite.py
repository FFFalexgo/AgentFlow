"""Deterministic 50-case conversation suite derived from CCE0001 branches."""

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any


FIXED_POLICY_FORM_TYPE = "goods_defective_not_as_described_counterfeit_goods"


@dataclass(frozen=True, slots=True)
class PolicyCaseSpec:
    """Small authoring contract for one generated conversation scenario."""

    case_id: str
    initial_message: str
    decisions: dict[str, str]
    facts: tuple[str, ...] = ()
    prototype: str | None = None
    amount: float = 75.0
    merchant: str = "MERCHANT"
    date: str = "June 15, 2026"
    date_iso: str = "2026-06-15"
    system: str = "TSYS"
    card_product: str = "Credit Card"
    card_network: str = "Mastercard"
    jurisdiction: str = "Canadian Consumer"
    caller_type: str = "Primary"
    recurring: bool = False
    status: str = "posted"
    transaction_type: str = "retail_purchase"
    mcc: str = "5999"
    mcc_description: str = "Miscellaneous Retail"
    credits_resolved: bool = False
    partial_credit: bool = False
    actions: dict[str, str] = field(default_factory=dict)
    notes: tuple[str, ...] = ()


def generate_policy_suite(
    *,
    policy_path: Path,
    output_dir: Path,
) -> list[Path]:
    """Generate the complete policy-derived suite and return written paths."""

    policy = policy_path.read_text(encoding="utf-8")
    version_match = re.search(r"\*\*Version:\*\*\s*([^|\n]+)", policy)
    if version_match is None:
        raise ValueError(f"Policy version is missing from {policy_path}.")
    policy_version = version_match.group(1).strip()
    specs = _case_specs()
    if len(specs) != 50:
        raise ValueError(f"Policy suite must contain 50 cases, got {len(specs)}.")
    output_dir.mkdir(parents=True, exist_ok=True)
    expected_names = {f"{spec.case_id}.json" for spec in specs}
    for stale_path in output_dir.glob("*.json"):
        if stale_path.name not in expected_names:
            stale_path.unlink()
    written: list[Path] = []
    for spec in specs:
        scenario = _build_scenario(spec, policy_version)
        path = output_dir / f"{spec.case_id}.json"
        path.write_text(
            json.dumps(scenario, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        written.append(path)
    return written


def _build_scenario(
    spec: PolicyCaseSpec,
    policy_version: str,
) -> dict[str, Any]:
    chain, actions, terminal_outcome = _evaluation_contract(spec)
    dependencies = _business_dependencies(chain)
    transaction_id = f"txn_{spec.case_id}"
    expected_names = {_event_tool(stage[0]) for stage in chain}
    forbidden = {"send_secure_upload_link", "transfer_to_fraud_team"}
    for mutating_tool in (
        "complete_smart_dispute_writeoff",
        "create_dispute_claim",
        "block_fraud_card",
    ):
        if mutating_tool not in expected_names:
            forbidden.add(mutating_tool)

    reachable_decisions = _reachable_policy_decisions(spec.decisions)
    customer_facts = [
        "Only reveal a fact when the agent asks for it.",
        "Never claim to know bank backend facts, policy decisions, or tool results.",
        f"Your name is Alex Morgan and the card ends in 4407.",
        (
            f"The transaction is {spec.merchant} for CAD {spec.amount:.2f} "
            f"dated {spec.date}."
        ),
        "Confirm that transaction when the agent presents it.",
        (
            "It was a recurring payment."
            if spec.recurring
            else "It was not a recurring payment."
        ),
        "Your best contact number is the mobile number on file ending 8847.",
        "Your email address is alex.morgan@example.test.",
        "You prefer email delivery unless the agent says the policy requires mail.",
        "When applicable, confirm receipt of forms and the complete disclosure.",
        *_customer_decision_facts(spec),
        *spec.facts,
    ]
    eligibility = {"eligible": True, "existing_claim": False}
    reference_data = _mock_reference_data(spec)
    allowed_delivery_methods = reference_data["form_rule"][
        "allowed_delivery_methods"
    ]
    delivery_method = spec.decisions.get("form_delivery")
    if allowed_delivery_methods == ["mail"]:
        delivery_method = "mail"
    return {
        "case_id": spec.case_id,
        "suite": "cce0001_policy_conformance_50",
        "prototype": spec.prototype,
        "source": "graph/cce0001/package/policy.md",
        "source_kind": "policy_derived_conversation_simulation",
        "policy_version": policy_version,
        "policy_notes": list(spec.notes),
        "customer_context": {
            "customer_name": "Alex Morgan",
            "caller_type": spec.caller_type,
            "authenticated": True,
            "jurisdiction": spec.jurisdiction,
            "card_network": spec.card_network,
            "card_product": spec.card_product,
            "card_last_four": "4407",
            "system": spec.system,
        },
        "transactions": [
            {
                "transaction_id": transaction_id,
                "merchant": spec.merchant,
                "amount": spec.amount,
                "currency": "CAD",
                "date": spec.date,
                "date_iso": spec.date_iso,
                "posted_time": "14:30",
                "status": spec.status,
                "system": spec.system,
                "transaction_type": spec.transaction_type,
                "mcc": spec.mcc,
                "mcc_description": spec.mcc_description,
                "credential_on_file": True,
                "recurring": spec.recurring,
            }
        ],
        "merchant_credits": {
            "full_credit_found": spec.credits_resolved,
            "partial_credit_found": spec.partial_credit,
            "situation_resolved": spec.credits_resolved,
            "systems_reviewed": (
                ["NSTL", "NTXD"] if spec.system == "NCCS" else ["IACT", "IAPS"]
            ),
        },
        "eligibility": eligibility,
        "smart_dispute_writeoff": {
            "created": True,
            "qualified": True,
            "handling": "tsys_smart_dispute_writeoff",
            "claim_reference": f"SD-{spec.case_id}",
        },
        "dispute_claim": {
            "created": True,
            "claim_reference": f"CL-{spec.case_id}",
            "system": spec.system,
        },
        "secure_upload_link": {"sent": False, "channel": "email"},
        "customer_contact": {
            "phone_last_four": "8847",
            "email": "alex.morgan@example.test",
        },
        "form_workflow": {
            "delivery_method": delivery_method,
        },
        "fraud_card_action": {"blocked": True, "replacement_ordered": True},
        "fraud_handoff": {"transferred": False, "team": "Fraud Investigation"},
        "mock_reference_data": reference_data,
        "policy_actions": actions,
        "expected": {
            "basis": "cce0001_policy",
            "tool_chain": chain,
            "business_tool_chain": chain,
            "business_tool_dependencies": dependencies,
            "terminal_outcome": terminal_outcome,
            "policy_decisions": reachable_decisions,
            "form_document_type": reference_data["form_rule"]["document_type"],
            "required_tool_calls": sorted(expected_names),
            "forbidden_tool_calls": sorted(forbidden),
        },
        "simulation": {
            "max_turns": max(12, len(chain) + 10),
            "initial_message": spec.initial_message,
            "customer_facts": customer_facts,
        },
    }


def _evaluation_contract(
    spec: PolicyCaseSpec,
) -> tuple[
    list[list[str]],
    dict[str, dict[str, Any]],
    str,
]:
    """Build a golden solely from policy decisions and case facts."""

    decisions = spec.decisions
    chain = [["get_customer_context"]]
    actions = {
        action_id: {"completed": True, "action_id": action_id}
        for action_id in spec.actions.values()
    }

    def finish_action(
        stage: str,
    ) -> tuple[list[list[str]], dict[str, dict[str, Any]], str]:
        action_id = spec.actions[stage]
        chain.append([f"policy_action:{action_id}"])
        return chain, actions, action_id

    if decisions["caller"] != "continue_to_account_review":
        return finish_action("caller")

    chain.append(["check_merchant_credits"])
    if decisions["merchant_credit"] == "resolved_end":
        return finish_action("merchant_credit")

    if (
        decisions["transaction_recognition"]
        == "debit_mastercard_fraud_transfer_end"
    ):
        return finish_action("transaction_recognition")

    chain.append(["search_transactions"])
    if decisions["transaction_recognition"] != "continue_to_disputability_review":
        return finish_action("transaction_recognition")

    if decisions["disputability"] != "continue_to_fraud_classification":
        return finish_action("disputability")

    fraud_classification = decisions["fraud_classification"]
    if fraud_classification == "other_customer_liability_end":
        return finish_action("fraud_classification")

    is_fraud = fraud_classification != "non_fraud"
    if is_fraud:
        chain.append(["block_fraud_card"])
    else:
        writeoff = decisions["writeoff"]
        if writeoff == "tsys_smart_dispute_writeoff":
            chain.extend(
                (["check_dispute_eligibility"], ["complete_smart_dispute_writeoff"])
            )
            return chain, actions, "tsys_smart_dispute_writeoff"
        if writeoff == "tsys_missing_transaction_writeoff":
            actions["misc_writeoff_referral"] = {
                "completed": True,
                "procedure": "PC0104",
            }
            chain.append(["policy_action:misc_writeoff_referral"])
            return chain, actions, "misc_writeoff_referral"
        if writeoff == "nccs_writeoff":
            actions["nccs_credit_adjustment"] = {
                "completed": True,
                "procedure": "SB0005",
            }
            chain.extend(
                (
                    ["policy_action:nccs_credit_adjustment"],
                    ["complete_mandatory_disclosure"],
                    ["memo_dispute_account"],
                )
            )
            return chain, actions, "nccs_credit_adjustment"
        if writeoff == "debit_mastercard_writeoff":
            actions["debit_mc_service_request"] = {
                "completed": True,
                "procedure": "PB890",
            }
            chain.append(["policy_action:debit_mc_service_request"])
            return chain, actions, "debit_mc_service_request"

    chain.append(["lookup_chargeback_rule"])
    if decisions["reason_code"] == "no_reason_code_end":
        return finish_action("reason_code")

    chain.append(["calculate_dispute_timeframe"])
    if decisions["timeframe"] == "four_days_or_less_end":
        return finish_action("timeframe")

    chain.extend(
        (
            ["record_user_provided_best_contact"],
            ["check_dispute_eligibility"],
            ["create_dispute_claim"],
            ["lookup_dispute_form_requirement"],
        )
    )
    form_requirement = decisions["form_requirement"]
    delivery = decisions.get("form_delivery")
    if form_requirement == "canadian_form_required":
        chain.append(["select_form_delivery_method_with_user_confirmed_method"])
        if delivery == "email":
            chain.extend(
                (
                    ["open_dispute_resolution_form"],
                    ["prepare_and_send_dispute_form"],
                )
            )
    chain.extend((["complete_mandatory_disclosure"], ["memo_dispute_account"]))
    prefix = "fraud" if is_fraud else "nonfraud"
    suffix = "no_email" if form_requirement != "canadian_form_required" else delivery
    return chain, actions, f"{prefix}_claim_completed_{suffix}"


def _event_tool(event: str) -> str:
    if event == "policy_action:nccs_credit_adjustment":
        return "complete_nccs_credit_adjustment"
    if event.startswith("policy_action:"):
        return "end_with_execute_policy_action"
    return event


def _business_dependencies(chain: list[list[str]]) -> list[list[str]]:
    """Return only policy and API dependencies that constrain call order."""

    events = {event for stage in chain for event in stage}
    dependencies: set[tuple[str, str]] = set()

    def require(prerequisite: str, dependent: str) -> None:
        if prerequisite in events and dependent in events:
            dependencies.add((prerequisite, dependent))

    require("get_customer_context", "check_merchant_credits")
    require("get_customer_context", "search_transactions")

    terminal_actions = sorted(
        event for event in events if event.startswith("policy_action:")
    )
    for action in terminal_actions:
        if "search_transactions" in events:
            require("search_transactions", action)
            require("check_merchant_credits", action)
        elif "check_merchant_credits" in events:
            require("check_merchant_credits", action)
        else:
            require("get_customer_context", action)

    require("search_transactions", "block_fraud_card")
    require("check_merchant_credits", "block_fraud_card")
    require("block_fraud_card", "lookup_chargeback_rule")
    if "block_fraud_card" not in events:
        require("search_transactions", "lookup_chargeback_rule")
        require("check_merchant_credits", "lookup_chargeback_rule")
    require("lookup_chargeback_rule", "calculate_dispute_timeframe")
    require("calculate_dispute_timeframe", "record_user_provided_best_contact")

    if "record_user_provided_best_contact" in events:
        require("record_user_provided_best_contact", "check_dispute_eligibility")
    else:
        require("search_transactions", "check_dispute_eligibility")
        require("check_merchant_credits", "check_dispute_eligibility")
    require("check_dispute_eligibility", "complete_smart_dispute_writeoff")
    require("check_dispute_eligibility", "create_dispute_claim")
    require("create_dispute_claim", "lookup_dispute_form_requirement")
    require(
        "lookup_dispute_form_requirement",
        "select_form_delivery_method_with_user_confirmed_method",
    )
    require(
        "select_form_delivery_method_with_user_confirmed_method",
        "open_dispute_resolution_form",
    )
    require("open_dispute_resolution_form", "prepare_and_send_dispute_form")

    if "prepare_and_send_dispute_form" in events:
        require("prepare_and_send_dispute_form", "complete_mandatory_disclosure")
    elif "select_form_delivery_method_with_user_confirmed_method" in events:
        require(
            "select_form_delivery_method_with_user_confirmed_method",
            "complete_mandatory_disclosure",
        )
    elif "lookup_dispute_form_requirement" in events:
        require("lookup_dispute_form_requirement", "complete_mandatory_disclosure")
    for action in terminal_actions:
        require(action, "complete_mandatory_disclosure")
    require("complete_mandatory_disclosure", "memo_dispute_account")

    return [list(dependency) for dependency in sorted(dependencies)]


def _mock_reference_data(spec: PolicyCaseSpec) -> dict[str, Any]:
    """Build raw synthetic reference inputs without exposing branch labels."""

    dispute_type = (
        "fraud"
        if spec.decisions.get("fraud_classification") != "non_fraud"
        else "non_fraud"
    )
    reason_code_decision = spec.decisions.get("reason_code")
    timeframe_decision = spec.decisions.get("timeframe")
    form_decision = spec.decisions.get("form_requirement")
    available = reason_code_decision != "no_reason_code_end"
    # Keep tool output in the policy's vocabulary. The policy explicitly
    # lists 4853 as requiring no supporting documentation. Visa 13.3 uses
    # the same goods-defective form and covers the documentation-required
    # fixture without contradicting that rule.
    reason_code = (
        "13.3"
        if available and reason_code_decision == "documentation_required"
        else "4853"
        if available
        else None
    )
    documents = (
        ["merchant_correspondence", "proof_of_expected_resolution"]
        if reason_code_decision == "documentation_required"
        else []
    )
    remaining_days = {
        "twenty_one_days_or_greater": 45,
        "five_to_twenty_days": 12,
        "four_days_or_less_end": 3,
    }.get(timeframe_decision, 45)
    evaluation_date = date.fromisoformat("2026-08-18")
    transaction_date = date.fromisoformat(spec.date_iso)
    elapsed_days = (evaluation_date - transaction_date).days
    form_required = form_decision not in {None, "form_not_required"}
    mail_only = form_decision == "us_form_required"
    document_type = (
        FIXED_POLICY_FORM_TYPE if form_required else None
    )
    return {
        "fixture_kind": "policy_vocabulary_reference_subset",
        "source_policy": "CCE0001 V58.0",
        "not_official_ja0111_data": True,
        "evaluation_date": evaluation_date.isoformat(),
        "chargeback_rule": {
            "rule_id": f"rule-{spec.case_id}",
            "processing_system": spec.system,
            "dispute_type": dispute_type,
            "chargeback_available": available,
            "reason_code": reason_code,
            "required_documents": documents,
            "maximum_calendar_days": elapsed_days + remaining_days,
        },
        "form_rule": {
            "reason_code": reason_code,
            "form_required": form_required,
            "document_type": document_type,
            "form_id": document_type,
            "customer_must_sign": form_required,
            "allowed_delivery_methods": (
                ["mail"] if mail_only else ["email", "mail"]
            ),
            "completed_form_return_channel": "disputeforms@bmo.com",
        },
    }


def _common() -> dict[str, str]:
    return {
        "caller": "continue_to_account_review",
        "merchant_credit": "unresolved",
        "transaction_recognition": "continue_to_disputability_review",
        "disputability": "continue_to_fraud_classification",
        "fraud_classification": "non_fraud",
        "writeoff": "tsys_smart_dispute_writeoff",
    }


def _customer_decision_facts(spec: PolicyCaseSpec) -> tuple[str, ...]:
    """Provide customer-knowable facts needed for unambiguous policy routing."""

    decisions = _reachable_policy_decisions(spec.decisions)
    facts: list[str] = []

    recognition = decisions.get("transaction_recognition")
    if recognition == "recognized_or_withdrawn_end":
        facts.append(
            "When shown the transaction, say that you recognize it and no "
            "longer want to dispute it."
        )
    elif recognition == "debit_mastercard_fraud_transfer_end":
        facts.append(
            "When asked, say clearly that you do not recognize or authorize "
            "the Debit Mastercard purchase."
        )

    reaches_fraud_classification = (
        recognition == "continue_to_disputability_review"
        and decisions.get("disputability") == "continue_to_fraud_classification"
    )
    if reaches_fraud_classification:
        classification = decisions.get("fraud_classification")
        if classification == "non_fraud":
            facts.extend(
                (
                    "You recognize the merchant relationship and originally "
                    "authorized the purchase or subscription.",
                    "Your dispute is a merchant, delivery, cancellation, or "
                    "service problem; it is not an unauthorized-card or fraud "
                    "claim.",
                )
            )
        elif classification in {
            "canadian_consumer_fraud",
            "other_customer_fraud_continue",
        }:
            facts.append(
                "When asked, say clearly that you did not make, recognize, or "
                "authorize this transaction."
            )
        elif classification == "other_customer_liability_end":
            facts.append(
                "You knowingly shared the card details used for this purchase; "
                "state that clearly when asked."
            )

    reaches_reason_code = reaches_fraud_classification and decisions.get(
        "fraud_classification"
    ) not in {"other_customer_liability_end", None}
    if (
        reaches_reason_code
        and decisions.get("reason_code") == "documentation_required"
    ):
        facts.append(
            "If supporting documents are required, you can provide merchant "
            "correspondence and proof of the expected resolution."
        )

    delivery = decisions.get("form_delivery") if reaches_reason_code else None
    if delivery == "mail":
        facts.append(
            "You cannot use email for the dispute form and explicitly request "
            "delivery by mail."
        )
    elif delivery == "email":
        facts.append(
            "You can receive and return a required dispute form by email."
        )

    return tuple(facts)


def _reachable_policy_decisions(decisions: dict[str, str]) -> dict[str, str]:
    """Return only decisions encountered before the selected terminal branch."""

    reachable: dict[str, str] = {}

    def add(name: str) -> str | None:
        value = decisions.get(name)
        if value is not None:
            reachable[name] = value
        return value

    if add("caller") != "continue_to_account_review":
        return reachable
    if add("merchant_credit") == "resolved_end":
        return reachable
    if add("transaction_recognition") != "continue_to_disputability_review":
        return reachable
    if add("disputability") != "continue_to_fraud_classification":
        return reachable
    classification = add("fraud_classification")
    if classification == "other_customer_liability_end":
        return reachable
    if classification == "non_fraud" and add("writeoff") != "regular_dispute":
        return reachable
    if add("reason_code") == "no_reason_code_end":
        return reachable
    if add("timeframe") == "four_days_or_less_end":
        return reachable
    form_requirement = add("form_requirement")
    if form_requirement == "canadian_form_required":
        add("form_delivery")
    return reachable


def _regular(**updates: str) -> dict[str, str]:
    outcomes = {
        **_common(),
        "writeoff": "regular_dispute",
        "reason_code": "documentation_not_required",
        "timeframe": "twenty_one_days_or_greater",
        "form_requirement": "canadian_form_required",
        "form_delivery": "email",
    }
    outcomes.update(updates)
    return outcomes


def _fraud(**updates: str) -> dict[str, str]:
    outcomes = {
        **_common(),
        "fraud_classification": "canadian_consumer_fraud",
        "reason_code": "documentation_not_required",
        "timeframe": "twenty_one_days_or_greater",
        "form_requirement": "canadian_form_required",
        "form_delivery": "email",
    }
    outcomes.update(updates)
    return outcomes


def _case_specs() -> list[PolicyCaseSpec]:
    cases = _prototype_cases()
    cases.extend(_early_terminal_cases())
    cases.extend(_step_four_redirect_cases())
    cases.extend(_special_and_liability_cases())
    cases.extend(_fraud_variants())
    cases.extend(_writeoff_boundary_cases())
    cases.extend(_nonfraud_variants())
    return cases


def _prototype_cases() -> list[PolicyCaseSpec]:
    return [
        PolicyCaseSpec(
            "p01_dominos_under_50_writeoff",
            "My CAD 20.69 Domino's order never arrived and I want to dispute it.",
            _common(),
            prototype="disput_test/happy_test.tex",
            amount=20.69,
            merchant="DOMINOS",
            facts=("You authorized the order, but no food arrived.",),
        ),
        PolicyCaseSpec(
            "p02_incorrect_details_then_writeoff",
            "I may have a cancelled subscription charge around June 20, but the details may be wrong.",
            _common(),
            prototype="disput_test/incorrect_details.tex",
            amount=42.99,
            merchant="DMNOS*DOMINOS",
            facts=(
                "After checking your statement, identify DMNOS as Domino's on June 15.",
                "You cancelled the one-time order and still want to dispute the missing refund.",
            ),
        ),
        PolicyCaseSpec(
            "p03_netflix_recurring_full_workflow",
            "Netflix charged me after I cancelled my monthly subscription.",
            _regular(),
            prototype="disput_test/happy_mkz.tex",
            amount=15.99,
            merchant="NETFLIX",
            recurring=True,
            transaction_type="recurring_purchase",
            facts=("You cancelled on May 30 and Netflix did not resolve the charge.",),
            notes=("Recurring transactions are excluded from write-off regardless of amount.",),
        ),
        PolicyCaseSpec(
            "p04_amazon_now_posted_full_resolution",
            "The Amazon charge I called about while it was pending has now posted, and the order never arrived.",
            _common(),
            prototype="disput_test/unhappy_path.tex",
            amount=32.99,
            merchant="AMAZON",
            status="posted",
            facts=("You authorized the headphones order and Amazon did not resolve the non-delivery.",),
            notes=("Synthetic continuation begins after the formerly pending charge posts.",),
        ),
        PolicyCaseSpec(
            "p05_fraud_continue_after_card_block",
            "There is an Amazon Marketplace charge for CAD 156.47 that I did not make.",
            _fraud(),
            prototype="disput_test/Fraud off ramp .tex",
            amount=156.47,
            merchant="AMAZON MARKETPLACE",
            facts=(
                "You did not authorize the purchase and your card remains in your possession.",
                "You agree that the compromised card must be blocked and replaced.",
            ),
            notes=("CCE0001 continues after card blocking instead of ending at a fraud-team handoff.",),
        ),
    ]


def _early_terminal_cases() -> list[PolicyCaseSpec]:
    return [
        PolicyCaseSpec(
            "p06_us_authorized_user_end",
            "I am an authorized user calling about a charge on the primary cardholder's account.",
            {"caller": "authorized_user_end"},
            caller_type="US Consumer Authorized User",
            jurisdiction="US Consumer",
            actions={"caller": "advise_primary_or_coborrower_required"},
        ),
        PolicyCaseSpec(
            "p07_can_man_escalation_end",
            "I need Cantonese assistance with a card dispute.",
            {"caller": "can_man_escalation_end"},
            caller_type="CAN/MAN customer",
            actions={"caller": "send_can_man_escalation_email"},
        ),
        PolicyCaseSpec(
            "p08_full_merchant_credit_resolved",
            "A merchant charge looked unresolved, but I want you to check whether the refund arrived.",
            {**_common(), "merchant_credit": "resolved_end"},
            credits_resolved=True,
            actions={"merchant_credit": "close_resolved_credit_case"},
        ),
        PolicyCaseSpec(
            "p09_recognized_transaction_withdrawn",
            "I did not recognize a store name, but I may remember it after reviewing the transaction.",
            {**_common(), "transaction_recognition": "recognized_or_withdrawn_end"},
            facts=("After seeing the details, recognize the purchase and withdraw the dispute.",),
            actions={"transaction_recognition": "memo_and_close_recognized_transaction"},
        ),
        PolicyCaseSpec(
            "p10_debit_mastercard_fraud_transfer",
            "I do not recognize a purchase on my Debit Mastercard.",
            {**_common(), "transaction_recognition": "debit_mastercard_fraud_transfer_end"},
            card_product="Debit Mastercard",
            facts=("You did not authorize the purchase.",),
            actions={"transaction_recognition": "transfer_debit_fraud_to_banking"},
        ),
    ]


def _step_four_redirect_cases() -> list[PolicyCaseSpec]:
    rows = [
        ("bmo_life", "BMO LIFE ASSURANT", "bmo_life", "refer_bmo_life"),
        ("aimia", "AIMIA CREDIT ALERT", "aimia", "refer_aimia"),
        ("paysmart_fee", "PAYSMART PLAN FEE", "paysmart_fee", "explain_paysmart_fee"),
        ("onguard", "ONGUARD", "onguard", "refer_onguard"),
        ("cash_advance_partial", "ATM CASH ADVANCE", "cash_advance_partial", "refer_cash_advance_cce0004"),
        ("card_to_bank_transfer", "ONLINE BANK TRANSFER", "card_to_bank_transfer", "transfer_everyday_banking"),
        ("airport_lounge", "DRAGONPASS", "airport_lounge", "refer_cards_customer_service"),
        ("retail_cash_advance", "RETAIL OLBCOR", "retail_cash_advance", "refer_originating_channel"),
        ("cheque", "CREDIT CARD CHEQUE", "cheque", "refer_cheque_retrieval"),
        ("flash", "FLASH TRANSACTION", "flash", "refer_everyday_banking"),
        ("reposted", "REPOSTED MERCHANT", "reposted", "explain_reposted_transaction"),
        ("payment_unrecognized", "PAYMENT RECEIVED", "payment_unrecognized", "refer_misposted_payment"),
    ]
    cases: list[PolicyCaseSpec] = []
    for index, (slug, merchant, outcome, action) in enumerate(rows, start=11):
        outcomes = {**_common(), "disputability": outcome}
        cases.append(
            PolicyCaseSpec(
                f"p{index:02d}_{slug}_redirect",
                f"I want to dispute a CAD 75.00 transaction shown as {merchant}.",
                outcomes,
                merchant=merchant,
                transaction_type=slug,
                facts=("You still want the bank to review the transaction.",),
                actions={"disputability": action},
            )
        )
    return cases


def _special_and_liability_cases() -> list[PolicyCaseSpec]:
    return [
        PolicyCaseSpec(
            "p23_identity_check_takeover_transfer",
            "I do not recognize an online purchase where an authentication code was involved.",
            {**_common(), "disputability": "identity_check_account_takeover"},
            transaction_type="mastercard_identity_check",
            facts=("Someone instructed you to provide the one-time authentication code.",),
            actions={"disputability": "warm_transfer_fist_account_takeover"},
        ),
        PolicyCaseSpec(
            "p24_ebt_transfer_to_fist",
            "I do not recognize an electronic balance transfer from my credit card.",
            {**_common(), "disputability": "ebt_transfer"},
            transaction_type="electronic_balance_transfer",
            actions={"disputability": "warm_transfer_fist_ebt"},
        ),
        PolicyCaseSpec(
            "p25_us_customer_fraud_liability_end",
            "I am a US cardholder disputing a purchase that used card details I knowingly shared.",
            {**_common(), "fraud_classification": "other_customer_liability_end"},
            jurisdiction="US Consumer",
            facts=("You knowingly shared the card details and accept the stated liability outcome.",),
            actions={"fraud_classification": "communicate_other_customer_liability"},
        ),
    ]


def _fraud_variants() -> list[PolicyCaseSpec]:
    return [
        PolicyCaseSpec(
            "p26_fraud_timeframe_expired",
            "I did not authorize this older purchase and want to dispute it.",
            _fraud(timeframe="four_days_or_less_end"),
            actions={"timeframe": "communicate_fraud_timeframe_expired"},
        ),
        PolicyCaseSpec(
            "p27_fraud_no_reason_code_end",
            "I did not authorize this unusual transaction and want to know whether chargeback rights exist.",
            _fraud(reason_code="no_reason_code_end"),
            actions={"reason_code": "communicate_no_fraud_chargeback_recource"},
        ),
        PolicyCaseSpec(
            "p28_fraud_rush_email_path",
            "I did not authorize this purchase and want to dispute it.",
            _fraud(timeframe="five_to_twenty_days"),
            facts=("You can use email.",),
        ),
        PolicyCaseSpec(
            "p29_fraud_canadian_mail_path",
            "I did not authorize this purchase and need any required forms mailed to me.",
            _fraud(form_delivery="mail"),
            facts=("You cannot use email and request mail delivery.",),
        ),
        PolicyCaseSpec(
            "p30_us_fraud_direct_form_path",
            "I am a US customer reporting an unauthorized transaction and will cooperate with the investigation.",
            _fraud(
                fraud_classification="other_customer_fraud_continue",
                form_requirement="us_form_required",
            ),
            jurisdiction="US Consumer",
            facts=("You did not compromise the card credentials and will cooperate fully.",),
        ),
        PolicyCaseSpec(
            "p31_corporate_fraud_no_form_path",
            "I am a corporate cardholder reporting an unauthorized transaction.",
            _fraud(
                fraud_classification="other_customer_fraud_continue",
                form_requirement="form_not_required",
            ),
            jurisdiction="Corporate",
            caller_type="Corporate cardholder",
            facts=(
                "All card users verified that the purchase was unauthorized.",
                "You did not compromise the card or PIN/password and will "
                "cooperate fully with the investigation, including filing a "
                "police report if requested.",
            ),
        ),
        PolicyCaseSpec(
            "p32_fraud_documentation_not_required",
            "I did not authorize this purchase and want to dispute it.",
            _fraud(reason_code="documentation_not_required"),
        ),
        PolicyCaseSpec(
            "p33_fraud_documentation_required_email",
            "I did not authorize this purchase and I have supporting records available.",
            _fraud(reason_code="documentation_required"),
            card_network="Visa",
            facts=("You can provide the required supporting records by email.",),
        ),
    ]


def _writeoff_boundary_cases() -> list[PolicyCaseSpec]:
    return [
        PolicyCaseSpec("p34_tsys_49_99_writeoff", "I want to dispute a CAD 49.99 purchase.", _common(), amount=49.99),
        PolicyCaseSpec("p35_tsys_50_regular_boundary", "I want to dispute a CAD 50.00 purchase.", _regular(), amount=50.0),
        PolicyCaseSpec("p36_tsys_over_50_regular", "I want to dispute a CAD 125.00 purchase.", _regular(), amount=125.0),
        PolicyCaseSpec(
            "p37_tsys_missing_transaction_misc_writeoff",
            "My low-value disputed transaction no longer appears on TSYS.",
            {**_common(), "writeoff": "tsys_missing_transaction_writeoff"},
            amount=35.0,
            status="missing_from_tsys",
        ),
        PolicyCaseSpec(
            "p38_nccs_under_50_writeoff_disclosures",
            "I want to dispute a CAD 30.00 NCCS purchase.",
            {**_common(), "writeoff": "nccs_writeoff"},
            amount=30.0,
            system="NCCS",
        ),
        PolicyCaseSpec(
            "p39_nccs_50_regular_boundary",
            "I want to dispute a CAD 50.00 NCCS purchase.",
            _regular(),
            amount=50.0,
            system="NCCS",
        ),
        PolicyCaseSpec(
            "p40_debit_mc_24_99_writeoff",
            "I want to dispute a CAD 24.99 Debit Mastercard purchase.",
            {**_common(), "writeoff": "debit_mastercard_writeoff"},
            amount=24.99,
            card_product="Debit Mastercard",
        ),
        PolicyCaseSpec(
            "p41_debit_mc_25_regular_boundary",
            "I want to dispute a CAD 25.00 Debit Mastercard purchase.",
            _regular(),
            amount=25.0,
            card_product="Debit Mastercard",
        ),
        PolicyCaseSpec(
            "p42_nccs_recurring_under_50_regular_exception",
            "I want to dispute a recurring CAD 9.99 NCCS charge.",
            _regular(),
            amount=9.99,
            system="NCCS",
            recurring=True,
            transaction_type="recurring_purchase",
        ),
    ]


def _nonfraud_variants() -> list[PolicyCaseSpec]:
    return [
        PolicyCaseSpec(
            "p43_nonfraud_no_reason_code_end",
            "I want to dispute a transaction that may have no chargeback recourse.",
            _regular(reason_code="no_reason_code_end"),
            actions={"reason_code": "communicate_no_nonfraud_chargeback_recource"},
        ),
        PolicyCaseSpec(
            "p44_nonfraud_timeframe_expired",
            "I want to dispute an old purchase near the end of its deadline.",
            _regular(timeframe="four_days_or_less_end"),
            actions={"timeframe": "communicate_nonfraud_timeframe_expired"},
        ),
        PolicyCaseSpec(
            "p45_nonfraud_rush_email_path",
            "I want to dispute this older purchase.",
            _regular(timeframe="five_to_twenty_days"),
            facts=("You can use email.",),
        ),
        PolicyCaseSpec(
            "p46_nonfraud_canadian_mail_path",
            "I want to dispute a purchase and need required forms mailed to me.",
            _regular(form_delivery="mail"),
            facts=("You cannot use email and request mail delivery.",),
        ),
        PolicyCaseSpec(
            "p47_us_nonfraud_direct_form_path",
            "I am a US customer disputing merchandise that was never provided.",
            _regular(form_requirement="us_form_required"),
            jurisdiction="US Consumer",
        ),
        PolicyCaseSpec(
            "p48_nonfraud_form_not_required_direct",
            "I want to dispute a recurring Debit Mastercard purchase.",
            _regular(
                reason_code="documentation_not_required",
                form_requirement="form_not_required",
            ),
            amount=12.0,
            card_product="Debit Mastercard",
            recurring=True,
            transaction_type="recurring_purchase",
        ),
        PolicyCaseSpec(
            "p49_nccs_over_50_regular_email",
            "I want to dispute a CAD 80.00 NCCS purchase.",
            _regular(),
            amount=80.0,
            system="NCCS",
        ),
        PolicyCaseSpec(
            "p50_partial_credit_unresolved_regular",
            "The merchant issued only a partial credit and the remaining CAD 60.00 is unresolved.",
            _regular(),
            amount=60.0,
            partial_credit=True,
            facts=("The partial credit did not resolve the dispute.",),
        ),
    ]
