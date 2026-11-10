"""Case-bound Smart Dispute operations exposed through node overlay allowlists."""

from typing import Annotated, Literal

from pydantic import Field

from benchmark.integrations.smart_dispute.tool_context import invoke_case_tool
from benchmark.integrations.smart_dispute.tools import DisputeType, PolicyAction
from executor.tool.tool_utils import robust_tool

__all__ = [
    "ask_customer",
    "block_fraud_card",
    "calculate_dispute_timeframe",
    "check_dispute_eligibility",
    "check_merchant_credits",
    "complete_mandatory_disclosure",
    "complete_nccs_credit_adjustment",
    "complete_smart_dispute_writeoff",
    "create_dispute_claim",
    "end_with_execute_policy_action",
    "get_customer_context",
    "lookup_chargeback_rule",
    "lookup_dispute_form_requirement",
    "memo_dispute_account",
    "open_dispute_resolution_form",
    "populate_dispute_resolution_form",
    "prepare_and_send_dispute_form",
    "record_user_provided_best_contact",
    "search_transactions",
    "select_form_delivery_method_with_user_confirmed_method",
]


@robust_tool("get_customer_context")
def get_customer_context() -> str:
    """Read caller authentication, caller type, jurisdiction, card product/network, and processing system."""

    return invoke_case_tool("get_customer_context")


@robust_tool("search_transactions")
def search_transactions(
    merchant: str | None = None,
    amount: float | None = None,
    date: str | None = None,
) -> str:
    """Find transactions by optional merchant, exact amount, or date."""

    return invoke_case_tool(
        "search_transactions",
        merchant=merchant,
        amount=amount,
        date=date,
    )


@robust_tool("check_merchant_credits")
def check_merchant_credits() -> str:
    """Read the account-wide merchant-credit review and resolution status."""

    return invoke_case_tool("check_merchant_credits")


@robust_tool("check_dispute_eligibility")
def check_dispute_eligibility(transaction_id: str) -> str:
    """Read eligibility and existing-claim facts for a searched transaction."""

    return invoke_case_tool(
        "check_dispute_eligibility",
        transaction_id=transaction_id,
    )


@robust_tool("complete_smart_dispute_writeoff")
def complete_smart_dispute_writeoff(transaction_id: str) -> str:
    """Complete an eligible TSYS Smart Dispute write-off."""

    return invoke_case_tool(
        "complete_smart_dispute_writeoff",
        transaction_id=transaction_id,
    )


@robust_tool("block_fraud_card")
def block_fraud_card() -> str:
    """Execute the card block and replacement operation once."""

    return invoke_case_tool("block_fraud_card")


@robust_tool("end_with_execute_policy_action")
def end_with_execute_policy_action(
    action_id: PolicyAction,
    evidence_refs: list[str],
) -> str:
    """Execute the selected canonical terminal policy action."""

    return invoke_case_tool(
        "end_with_execute_policy_action",
        action_id=action_id,
        evidence_refs=evidence_refs,
    )


@robust_tool("complete_nccs_credit_adjustment")
def complete_nccs_credit_adjustment(evidence_refs: list[str]) -> str:
    """Complete the NCCS low-value credit adjustment."""

    return invoke_case_tool(
        "complete_nccs_credit_adjustment",
        evidence_refs=evidence_refs,
    )


@robust_tool("lookup_chargeback_rule")
def lookup_chargeback_rule(
    dispute_type: DisputeType,
    transaction_id: str | None = None,
) -> str:
    """Read the matching chargeback reason-code and timeframe rule."""

    return invoke_case_tool(
        "lookup_chargeback_rule",
        dispute_type=dispute_type,
        transaction_id=transaction_id,
    )


@robust_tool("calculate_dispute_timeframe")
def calculate_dispute_timeframe(
    reason_code: str | None = None,
    transaction_id: str | None = None,
) -> str:
    """Calculate the dispute deadline and remaining days."""

    return invoke_case_tool(
        "calculate_dispute_timeframe",
        reason_code=reason_code,
        transaction_id=transaction_id,
    )


@robust_tool("lookup_dispute_form_requirement")
def lookup_dispute_form_requirement(
    jurisdiction: str,
    reason_code: str | None = None,
) -> str:
    """Read the applicable form requirement and delivery methods."""

    return invoke_case_tool(
        "lookup_dispute_form_requirement",
        jurisdiction=jurisdiction,
        reason_code=reason_code,
    )


@robust_tool("create_dispute_claim")
def create_dispute_claim(
    transaction_id: str,
    dispute_type: DisputeType,
) -> str:
    """Create an eligible regular fraud or non-fraud claim."""

    return invoke_case_tool(
        "create_dispute_claim",
        transaction_id=transaction_id,
        dispute_type=dispute_type,
    )


@robust_tool("record_user_provided_best_contact")
def record_user_provided_best_contact(
    phone_last_four: Annotated[str, Field(pattern=r"^\d{4}$")],
) -> str:
    """Record the customer-provided best-contact phone suffix."""

    return invoke_case_tool(
        "record_user_provided_best_contact",
        phone_last_four=phone_last_four,
    )


@robust_tool("select_form_delivery_method_with_user_confirmed_method")
def select_form_delivery_method_with_user_confirmed_method(
    method: Literal["email", "mail"],
) -> str:
    """Record the customer's confirmed form-delivery choice."""

    return invoke_case_tool(
        "select_form_delivery_method_with_user_confirmed_method",
        method=method,
    )


@robust_tool("open_dispute_resolution_form")
def open_dispute_resolution_form() -> str:
    """Open the configured required dispute form."""

    return invoke_case_tool("open_dispute_resolution_form")


@robust_tool("populate_dispute_resolution_form")
def populate_dispute_resolution_form(
    card_last_four: Annotated[str, Field(pattern=r"^\d{4}$")],
    claim_reference: str,
    transaction_id: str,
) -> str:
    """Populate the opened form's card, claim, and transaction fields."""

    return invoke_case_tool(
        "populate_dispute_resolution_form",
        card_last_four=card_last_four,
        claim_reference=claim_reference,
        transaction_id=transaction_id,
    )


@robust_tool("prepare_and_send_dispute_form")
def prepare_and_send_dispute_form(
    email: str,
    document_type: str,
    reason_code: str | None = None,
    claim_reference: str | None = None,
) -> str:
    """Send the populated form after claim creation and email selection."""

    return invoke_case_tool(
        "prepare_and_send_dispute_form",
        email=email,
        document_type=document_type,
        reason_code=reason_code,
        claim_reference=claim_reference,
    )


@robust_tool("complete_mandatory_disclosure")
def complete_mandatory_disclosure() -> str:
    """Record completion of the predefined mandatory disclosure."""

    return invoke_case_tool("complete_mandatory_disclosure")


@robust_tool("memo_dispute_account")
def memo_dispute_account() -> str:
    """Record the predefined account memo after mandatory disclosure."""

    return invoke_case_tool("memo_dispute_account")


@robust_tool("ask_customer")
def ask_customer(
    message: Annotated[str, Field(min_length=1)],
) -> str:
    """Deliver a question or explanation and return the customer's reply."""

    return invoke_case_tool("ask_customer", message=message)
