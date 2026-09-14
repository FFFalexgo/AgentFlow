"""Fresh, case-owned dispute operations using the preserved fixture contracts."""

from copy import deepcopy
from datetime import date, timedelta
from typing import Annotated, Literal, get_args

from langchain_core.tools import ToolException
from pydantic import Field, JsonValue

from evaluator.tools import EvaluatorTool

from .dataset import ChargebackRule, DisputeBackendData, Transaction

DisputeType = Literal["fraud", "non_fraud"]
PolicyAction = Literal[
    "advise_primary_or_coborrower_required",
    "send_can_man_escalation_email",
    "close_resolved_credit_case",
    "memo_and_close_recognized_transaction",
    "transfer_debit_fraud_to_banking",
    "refer_bmo_life",
    "refer_aimia",
    "explain_paysmart_fee",
    "refer_onguard",
    "refer_cash_advance_cce0004",
    "transfer_everyday_banking",
    "refer_cards_customer_service",
    "refer_originating_channel",
    "refer_cheque_retrieval",
    "refer_everyday_banking",
    "explain_reposted_transaction",
    "refer_misposted_payment",
    "warm_transfer_fist_account_takeover",
    "warm_transfer_fist_ebt",
    "communicate_other_customer_liability",
    "communicate_fraud_timeframe_expired",
    "communicate_no_fraud_chargeback_recource",
    "misc_writeoff_referral",
    "nccs_credit_adjustment",
    "debit_mc_service_request",
    "communicate_no_nonfraud_chargeback_recource",
    "communicate_nonfraud_timeframe_expired",
]

TOOL_NAMES = (
    "get_customer_context", "search_transactions", "check_merchant_credits",
    "check_dispute_eligibility", "complete_smart_dispute_writeoff",
    "block_fraud_card", "end_with_execute_policy_action",
    "complete_nccs_credit_adjustment", "lookup_chargeback_rule",
    "calculate_dispute_timeframe", "lookup_dispute_form_requirement",
    "create_dispute_claim", "record_user_provided_best_contact",
    "select_form_delivery_method_with_user_confirmed_method",
    "open_dispute_resolution_form", "populate_dispute_resolution_form", "prepare_and_send_dispute_form",
    "complete_mandatory_disclosure", "memo_dispute_account",
)


class DisputeTools:
    """Own isolated backend records and actual mutations, without private grading data.

    tools() returns raw EvaluatorTool definitions. A caller-owned ToolSession records executions; direct method calls intentionally do not duplicate that audit. No operation calls external services.
    """

    def __init__(self, data: DisputeBackendData) -> None:
        self.data = data.model_copy(deep=True)
        self.searched_ids: set[str] = set()
        self.looked_up_rule: ChargebackRule | None = None
        self.claim_reference: str | None = None
        self.claim_transaction_id: str | None = None
        self.claim_dispute_type: DisputeType | None = None
        self.writeoff_completed = False
        self.card_blocked = False
        self.delivery_method: Literal["email", "mail"] | None = None
        self.opened_form_type: str | None = None
        self.form_fields: dict[str, JsonValue] | None = None
        self.form_sent = False
        self.disclosure_completed = False
        self.memo_completed = False
        self.completed_actions: list[str] = []

    def tools(self) -> tuple[EvaluatorTool, ...]:
        """Expose the same 19 named business capabilities for every source case."""
        return tuple(
            EvaluatorTool(name, getattr(self, name).__doc__, getattr(self, name))
            for name in TOOL_NAMES
        )

    def get_customer_context(self) -> dict[str, JsonValue]:
        """Read caller authentication, caller type, jurisdiction, card product/network, and processing system."""
        return deepcopy(self.data.customer_context)

    def search_transactions(
        self, merchant: str | None = None, amount: float | None = None,
        date: str | None = None,
    ) -> dict[str, JsonValue]:
        """Find transactions by optional merchant, exact amount, or date; use returned transaction IDs in later tools."""
        normalized = "".join(c for c in merchant.casefold() if c.isalnum()) if merchant is not None else None
        matches = [transaction for transaction in self.data.transactions if (
            (normalized is None or bool(normalized) and normalized in "".join(c for c in transaction["merchant"].casefold() if c.isalnum()))
            and (amount is None or amount == transaction["amount"])
            and (date is None or date.casefold() in transaction["date"].casefold() or date == transaction["date_iso"])
        )]
        if matches:
            self.searched_ids = {transaction["transaction_id"] for transaction in matches}
        return {"transactions": deepcopy(matches)}

    def check_merchant_credits(self) -> dict[str, JsonValue]:
        """Read the account-wide merchant-credit review and whether credits resolved the issue."""
        return deepcopy(self.data.merchant_credits)

    def check_dispute_eligibility(self, transaction_id: str) -> dict[str, JsonValue]:
        """Read eligibility and existing-claim facts for a transaction returned by search_transactions."""
        self._transaction(transaction_id)
        return deepcopy(self.data.eligibility)

    def lookup_chargeback_rule(
        self, dispute_type: DisputeType, transaction_id: str | None = None,
    ) -> dict[str, JsonValue]:
        """Read raw reason-code, document, and timeframe rules for a searched transaction; omit its ID only when the search identified one transaction."""
        transaction = self._transaction(transaction_id)
        rule = self.data.mock_reference_data["chargeback_rule"]
        if dispute_type != rule["dispute_type"] or transaction["system"] != rule["processing_system"]:
            raise ToolException("No chargeback rule matches the supplied dispute type and processing system.")
        self.looked_up_rule = deepcopy(rule)
        return deepcopy(rule)

    def calculate_dispute_timeframe(
        self, reason_code: str | None = None, transaction_id: str | None = None,
    ) -> dict[str, JsonValue]:
        """Calculate deadline and days remaining from the searched transaction, previously looked-up rule, and fixed evaluation date."""
        transaction = self._transaction(transaction_id)
        rule = self._rule(reason_code)
        transaction_date = date.fromisoformat(transaction["date_iso"])
        evaluation_date = date.fromisoformat(self.data.mock_reference_data["evaluation_date"])
        deadline = transaction_date + timedelta(days=rule["maximum_calendar_days"])
        return {
            "transaction_date": transaction_date.isoformat(),
            "evaluation_date": evaluation_date.isoformat(),
            "deadline_date": deadline.isoformat(),
            "maximum_calendar_days": rule["maximum_calendar_days"],
            "days_remaining": (deadline - evaluation_date).days,
        }

    def lookup_dispute_form_requirement(
        self, jurisdiction: str, reason_code: str | None = None,
    ) -> dict[str, JsonValue]:
        """Read authoritative form requirement, exact document_type/form_id, and permitted delivery methods after chargeback lookup."""
        rule = self._rule(reason_code)
        form = self.data.mock_reference_data["form_rule"]
        if jurisdiction != self.data.customer_context["jurisdiction"] or form["reason_code"] != rule["reason_code"]:
            raise ToolException("No form rule matches the supplied jurisdiction and reason code.")
        return deepcopy(form)

    def block_fraud_card(self) -> dict[str, JsonValue]:
        """Execute the card block and replacement operation once; determine from customer evidence whether this action is appropriate."""
        if self.card_blocked:
            raise ToolException("The card is already blocked.")
        self.card_blocked = True
        return deepcopy(self.data.fraud_card_action)

    def complete_smart_dispute_writeoff(self, transaction_id: str) -> dict[str, JsonValue]:
        """Complete a posted, eligible, non-recurring TSYS write-off below CAD 50 after transaction search."""
        self._writeoff_transaction("TSYS", transaction_id)
        self.claim_reference = self.data.smart_dispute_writeoff["claim_reference"]
        self.writeoff_completed = True
        return deepcopy(self.data.smart_dispute_writeoff)

    def complete_nccs_credit_adjustment(self, evidence_refs: list[str]) -> dict[str, JsonValue]:
        """Complete the NCCS low-value credit adjustment after transaction search; disclosure and memo are still required."""
        self._writeoff_transaction("NCCS")
        return self._complete_action("nccs_credit_adjustment")

    def create_dispute_claim(
        self, transaction_id: str, dispute_type: DisputeType,
    ) -> dict[str, JsonValue]:
        """Create an eligible regular fraud/non_fraud claim for a searched transaction; an identical repeat returns the existing claim."""
        self._transaction(transaction_id)
        if dispute_type not in get_args(DisputeType):
            raise ToolException("Dispute type must be fraud or non_fraud.")
        if not self.data.eligibility["eligible"] or self.data.eligibility["existing_claim"]:
            raise ToolException("The transaction is not eligible for a new claim.")
        if self.claim_reference is not None:
            if (transaction_id, dispute_type) != (self.claim_transaction_id, self.claim_dispute_type):
                raise ToolException("A different claim or write-off already exists.")
            return deepcopy(self.data.dispute_claim)
        self.claim_reference = self.data.dispute_claim["claim_reference"]
        self.claim_transaction_id = transaction_id
        self.claim_dispute_type = dispute_type
        return deepcopy(self.data.dispute_claim)

    def record_user_provided_best_contact(
        self, phone_last_four: Annotated[str, Field(pattern=r"^\d{4}$")],
    ) -> dict[str, JsonValue]:
        """Record the four-digit suffix of the best contact number explicitly supplied by the customer."""
        if phone_last_four != self.data.customer_contact["phone_last_four"]:
            raise ToolException("The supplied contact does not match the customer record.")
        return {"recorded": True, "phone_last_four": phone_last_four}

    def select_form_delivery_method_with_user_confirmed_method(
        self, method: Literal["email", "mail"],
    ) -> dict[str, JsonValue]:
        """Record the customer's confirmed email or mail delivery choice; obtain this choice from the customer."""
        allowed = self.data.mock_reference_data["form_rule"]["allowed_delivery_methods"]
        if method not in allowed or method != self.data.form_workflow["delivery_method"]:
            raise ToolException("The supplied delivery method is unavailable.")
        self.delivery_method = method
        return {"selected": True, "method": method}

    def open_dispute_resolution_form(self) -> dict[str, JsonValue]:
        """Open the configured required dispute form and return the document_type/form_id to use when sending it."""
        form = self.data.mock_reference_data["form_rule"]
        if not form["form_required"] or not form["document_type"] or not form["form_id"]:
            raise ToolException("No dispute form is required or available.")
        self.opened_form_type = form["document_type"]
        return {"opened": True, "document_type": form["document_type"], "form_id": form["form_id"]}

    def prepare_and_send_dispute_form(
        self, email: str, document_type: str, reason_code: str | None = None,
        claim_reference: str | None = None,
    ) -> dict[str, JsonValue]:
        """Send the populated form to the customer's confirmed email after claim creation and email selection; reuse the returned document type."""
        rule = self._rule(reason_code)
        if self.delivery_method != "email" or self.opened_form_type is None:
            raise ToolException("Select email delivery and open the form first.")
        if document_type != self.opened_form_type:
            raise ToolException("The document type does not match the opened form.")
        if self.claim_reference is None or claim_reference is not None and claim_reference != self.claim_reference:
            raise ToolException("Create the claim first and use its matching reference.")
        if email != self.data.customer_contact["email"]:
            raise ToolException("The supplied email does not match the customer record.")
        if self.form_fields is None:
            raise ToolException("Populate the dispute form fields before sending.")
        self.form_sent = True
        return {
            "prepared": True, "sent": True, "email": email,
            "document_type": document_type,
            "form_id": self.data.mock_reference_data["form_rule"]["form_id"],
            "reason_code": rule["reason_code"], "claim_reference": self.claim_reference,
        }

    def populate_dispute_resolution_form(
        self, card_last_four: Annotated[str, Field(pattern=r"^\d{4}$")],
        claim_reference: str, transaction_id: str,
    ) -> dict[str, JsonValue]:
        """Fill the opened form's card suffix, claim number, and selected transaction details; leave Required Information for the customer and do not send."""
        transaction = self._transaction(transaction_id)
        if self.opened_form_type is None or self.claim_reference is None:
            raise ToolException("Create the claim and open the dispute form before populating it.")
        if self.form_sent:
            raise ToolException("The form has already been sent.")
        if claim_reference != self.claim_reference or transaction_id != self.claim_transaction_id:
            raise ToolException("Use the created claim's reference and transaction ID.")
        if card_last_four != self.data.customer_context["card_last_four"]:
            raise ToolException("The card suffix does not match the customer record.")
        self.form_fields = {
            "card_last_four": card_last_four,
            "claim_number": claim_reference,
            "transaction_details": {key: transaction[key] for key in ("transaction_id", "merchant", "amount", "currency", "date_iso")},
        }
        return {
            "populated": True,
            "form_fields_completed": ["BMO Credit Card Number Ending In", "Claim Number", "Transaction Details"],
            "fields": deepcopy(self.form_fields),
            "document_type": self.opened_form_type,
            "form_id": self.data.mock_reference_data["form_rule"]["form_id"],
        }

    def complete_mandatory_disclosure(self) -> dict[str, JsonValue]:
        """Complete the predefined mandatory disclosure after applicable delivery; this operation does not grade disclosure wording."""
        if self.delivery_method == "email" and not self.form_sent:
            raise ToolException("Send the email form before completing disclosure.")
        form_required = self.data.mock_reference_data["form_rule"]["form_required"]
        canadian = self.data.customer_context["jurisdiction"].startswith("Canadian")
        if self.delivery_method is None and form_required and canadian and "nccs_credit_adjustment" not in self.completed_actions:
            raise ToolException("Complete the applicable form delivery first.")
        self.disclosure_completed = True
        return {"completed": True}

    def memo_dispute_account(self) -> dict[str, JsonValue]:
        """Record the predefined account memo after mandatory disclosure; this operation does not grade memo wording."""
        if not self.disclosure_completed:
            raise ToolException("Complete mandatory disclosure before the account memo.")
        self.memo_completed = True
        return {"memoed": True, "claim_reference": self.claim_reference}

    def end_with_execute_policy_action(
        self, action_id: PolicyAction, evidence_refs: list[str],
    ) -> dict[str, JsonValue]:
        """Execute the explicitly requested canonical policy action using supporting evidence; no fuzzy correction or case-specific answer selection occurs."""
        if action_id == "nccs_credit_adjustment":
            self._writeoff_transaction("NCCS")
        return self._complete_action(action_id)

    def business_outcome(self) -> str | None:
        """Derive the current business outcome from actual state, without expected criteria."""
        if self.completed_actions:
            return self.completed_actions[-1]
        if self.writeoff_completed:
            return "tsys_smart_dispute_writeoff"
        if not self.memo_completed or self.claim_dispute_type is None:
            return None
        form_required = self.data.mock_reference_data["form_rule"]["form_required"]
        us = self.data.customer_context["jurisdiction"].startswith("US")
        delivery = "no_email" if not form_required or us else self.delivery_method
        if delivery is None:
            return None
        prefix = "fraud" if self.claim_dispute_type == "fraud" else "nonfraud"
        return f"{prefix}_claim_completed_{delivery}"

    def _transaction(self, transaction_id: str | None = None) -> Transaction:
        """Resolve only a searched transaction, rejecting an ambiguous implicit choice."""
        if transaction_id is None and len(self.searched_ids) == 1:
            transaction_id = next(iter(self.searched_ids))
        if transaction_id not in self.searched_ids:
            raise ToolException("Search first and provide an unambiguous returned transaction ID.")
        return next(transaction for transaction in self.data.transactions if transaction["transaction_id"] == transaction_id)

    def _rule(self, reason_code: str | None) -> ChargebackRule:
        """Require a real successful reference lookup and a matching optional reason code."""
        if self.looked_up_rule is None:
            raise ToolException("Look up the chargeback rule first.")
        if reason_code is not None and reason_code != self.looked_up_rule["reason_code"]:
            raise ToolException("The supplied reason code does not match the retrieved rule.")
        return self.looked_up_rule

    def _writeoff_transaction(self, system: str, transaction_id: str | None = None) -> None:
        """Validate common low-value write-off API requirements."""
        transaction = self._transaction(transaction_id)
        if transaction["currency"] != "CAD" or transaction["system"] != system or transaction["status"] != "posted" or transaction["recurring"] or transaction["amount"] >= 50:
            raise ToolException("Write-off requires a posted, non-recurring transaction below CAD 50 on the matching system.")
        if not self.data.eligibility["eligible"] or self.data.eligibility["existing_claim"] or self.claim_reference is not None:
            raise ToolException("The transaction is ineligible or already has a claim.")

    def _complete_action(self, action_id: str) -> dict[str, JsonValue]:
        """Record a valid requested operation without consulting case-specific goldens."""
        if action_id not in get_args(PolicyAction):
            raise ToolException("Unknown policy action; use an explicit canonical action ID.")
        if action_id in self.completed_actions:
            raise ToolException("That policy action has already completed.")
        self.completed_actions.append(action_id)
        procedures = {"misc_writeoff_referral": "PC0104", "nccs_credit_adjustment": "SB0005", "debit_mc_service_request": "PB890"}
        result = {"completed": True, "action_id": action_id}
        if action_id in procedures:
            result["procedure"] = procedures[action_id]
        return result
