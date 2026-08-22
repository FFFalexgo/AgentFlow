"""Stateful mock production APIs for dispute conversation experiments."""

import re
from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, timedelta
from difflib import SequenceMatcher
from typing import Annotated, Any, Literal

from langchain_core.tools import StructuredTool, ToolException
from pydantic import StringConstraints


@dataclass(frozen=True, slots=True)
class ToolCall:
    """One mock API call and its returned value."""

    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    success: bool = True


_ACTION_ID_STOP_WORDS = {"a", "an", "and", "for", "of", "the", "to"}


def cce0001_tool_names_by_node(
    node_ids: Sequence[str],
) -> dict[str, tuple[str, ...]]:
    """Map each CCE0001 node to only the backend tools it may need."""

    mapping = {node_id: () for node_id in node_ids}

    def assign(node_id: str, *tool_names: str) -> None:
        if node_id not in mapping:
            raise ValueError(f"CCE0001 tool mapping references unknown node: {node_id}")
        mapping[node_id] = tool_names

    assign("step_1", "get_customer_context")
    assign("step_2", "check_merchant_credits")
    assign("step_3", "search_transactions")
    for node_id in (
        "step1_authorized_user_action",
        "step1_can_man_escalation_action",
        "step2_resolved_credit_action",
        "step3_recognized_or_withdrawn_action",
        "step3_debit_mastercard_fraud_transfer_action",
        "step5_other_customer_liability_action",
        "fraud_step7_no_reason_code_action",
        "fraud_step8_timeframe_expired_action",
        "nonfraud_step7_no_reason_code_action",
        "nonfraud_step8_timeframe_expired_action",
    ):
        assign(node_id, "end_with_execute_policy_action")
    assign("step_6", "block_fraud_card")
    assign(
        "tsys_writeoff",
        "check_dispute_eligibility",
        "complete_smart_dispute_writeoff",
    )
    assign("tsys_missing_writeoff", "end_with_execute_policy_action")
    assign("debit_mastercard_writeoff", "end_with_execute_policy_action")
    assign("nccs_writeoff", "complete_nccs_credit_adjustment")
    assign("nccs_writeoff_step_17", "complete_mandatory_disclosure")
    assign("nccs_writeoff_step_18", "memo_dispute_account")

    for node_id in mapping:
        if node_id.startswith("step4_") and node_id.endswith("_action"):
            mapping[node_id] = ("end_with_execute_policy_action",)

    for prefix in ("fraud", "nonfraud"):
        assign(
            f"{prefix}_step_7",
            "lookup_chargeback_rule",
        )
        assign(
            f"{prefix}_step_8",
            "calculate_dispute_timeframe",
        )
        assign(f"{prefix}_step_9", "record_user_provided_best_contact")
        assign(
            f"{prefix}_step_10",
            "check_dispute_eligibility",
            "create_dispute_claim",
        )
        assign(f"{prefix}_step_11", "lookup_dispute_form_requirement")
        assign(
            f"{prefix}_step_12",
            "select_form_delivery_method_with_user_confirmed_method",
        )
        assign(f"{prefix}_step_13", "open_dispute_resolution_form")
        assign(f"{prefix}_step_15", "prepare_and_send_dispute_form")
        for route in ("direct", "mail", "email"):
            assign(
                f"{prefix}_step_17_{route}",
                "complete_mandatory_disclosure",
            )
            assign(f"{prefix}_step_18_{route}", "memo_dispute_account")

    return mapping


def _match_policy_action_id(
    requested: str,
    configured: dict[str, Any],
) -> str | None:
    """Map a model-produced action label to a configured canonical ID."""

    if requested in configured:
        return requested
    if not configured:
        return None

    normalized_requested = _normalize_action_id(requested)
    exact = [
        action_id
        for action_id in configured
        if _normalize_action_id(action_id) == normalized_requested
    ]
    if len(exact) == 1:
        return exact[0]

    ranked = sorted(
        (
            max(
                _action_similarity(normalized_requested, alias)
                for alias in _action_aliases(action_id, result)
            ),
            action_id,
        )
        for action_id, result in configured.items()
    )
    best_score, best_action_id = ranked[-1]
    return best_action_id


def _action_aliases(action_id: str, result: Any) -> set[str]:
    aliases = {_normalize_action_id(action_id)}

    def collect(value: Any) -> None:
        if isinstance(value, str):
            aliases.add(_normalize_action_id(value))
        elif isinstance(value, dict):
            for nested in value.values():
                collect(nested)
        elif isinstance(value, list):
            for nested in value:
                collect(nested)

    collect(result)
    return {alias for alias in aliases if alias}


def _normalize_action_id(value: str) -> str:
    tokens = re.findall(r"[a-z0-9]+", value.lower())
    return " ".join(
        token for token in tokens if token not in _ACTION_ID_STOP_WORDS
    )


def _normalize_merchant(value: str) -> str:
    return "".join(
        character for character in value.casefold() if character.isalnum()
    )


def _action_similarity(left: str, right: str) -> float:
    left_tokens = set(left.split())
    right_tokens = set(right.split())
    token_score = (
        len(left_tokens & right_tokens) / min(len(left_tokens), len(right_tokens))
        if left_tokens and right_tokens
        else 0.0
    )
    return max(SequenceMatcher(None, left, right).ratio(), token_score)


def tool_event_name(call: ToolCall) -> str:
    """Return the scoreable event represented by one recorded tool call."""

    if call.name in {
        "complete_nccs_credit_adjustment",
        "end_with_execute_policy_action",
    }:
        action_id = call.arguments.get("action_id")
        if isinstance(action_id, str) and action_id:
            return f"policy_action:{action_id}"
    return call.name


class MockDisputeBackend:
    """Serve one fixture's API responses while enforcing production ordering."""

    def __init__(self, scenario: dict[str, Any]) -> None:
        self.scenario = deepcopy(scenario)
        self.calls: list[ToolCall] = []
        self.searched_transaction_ids: set[str] = set()
        self.created_claim_reference: str | None = None
        self.created_claim_transaction_id: str | None = None
        self.created_claim_dispute_type: str | None = None
        self.smart_writeoff_completed = False
        self.upload_link_sent = False
        self.form_delivery_method: str | None = None
        self.opened_form_type: str | None = None
        self.form_sent = False
        self.disclosure_completed = False
        self.memo_completed = False

    def tools(self) -> list[StructuredTool]:
        """Return the mock APIs exposed to either experiment arm."""

        tools = [
            StructuredTool.from_function(
                self.get_customer_context,
                name="get_customer_context",
                description=(
                    "Read caller authentication, caller type, card product, "
                    "jurisdiction, network, and processing system."
                ),
            ),
            StructuredTool.from_function(
                self.search_transactions,
                name="search_transactions",
                description=(
                    "Search posted and pending card transactions using any "
                    "customer-supplied merchant, amount, or date."
                ),
            ),
            StructuredTool.from_function(
                self.check_merchant_credits,
                name="check_merchant_credits",
                description=(
                    "Review all account accesses for full or partial merchant "
                    "credits and whether they resolve the dispute."
                ),
            ),
            StructuredTool.from_function(
                self.check_dispute_eligibility,
                name="check_dispute_eligibility",
                description=(
                    "Check whether a transaction returned by the latest search "
                    "can be disputed "
                    "and whether an existing claim already exists. Use this "
                    "immediately before the selected terminal claim action, "
                    "not during earlier classification steps."
                ),
            ),
            StructuredTool.from_function(
                self.complete_smart_dispute_writeoff,
                name="complete_smart_dispute_writeoff",
                description=(
                    "Create and qualify a TSYS Smart Disputes claim for an "
                    "eligible non-fraud write-off under the policy threshold. "
                    "Call only while executing the terminal TSYS write-off "
                    "operation, never while merely deciding its route."
                ),
            ),
            StructuredTool.from_function(
                self.block_fraud_card,
                name="block_fraud_card",
                description=(
                    "Block the compromised card and arrange its configured "
                    "replacement while executing the fraud-card action step."
                ),
            ),
            StructuredTool.from_function(
                self.end_with_execute_policy_action,
                name="end_with_execute_policy_action",
                description=(
                    "Use only inside a terminal process/action node reached "
                    "after a decision selected an END path. This completes the "
                    "required customer communication, referral, transfer, memo, "
                    "or write-off and ends the policy process. Do not call from "
                    "a decision node. Do not call for a continuing route, "
                    "lookup, query, or placeholder."
                ),
                handle_tool_error=True,
            ),
            StructuredTool.from_function(
                self.complete_nccs_credit_adjustment,
                name="complete_nccs_credit_adjustment",
                description=(
                    "Complete the selected non-fraud NCCS credit adjustment "
                    "before proceeding to the mandatory disclosures. This "
                    "action does not end the policy process."
                ),
                handle_tool_error=True,
            ),
            StructuredTool.from_function(
                self.lookup_chargeback_rule,
                name="lookup_chargeback_rule",
                description=(
                    "Look up the fixture JA0111 reference record for the "
                    "transaction returned by search_transactions and the "
                    "fraud or non_fraud dispute. The transaction ID may be "
                    "omitted when the latest search returned exactly one "
                    "transaction. "
                    "Returns raw reason-code, documentation, and maximum-day "
                    "fields; it never returns a graph branch outcome."
                ),
                handle_tool_error=True,
            ),
            StructuredTool.from_function(
                self.calculate_dispute_timeframe,
                name="calculate_dispute_timeframe",
                description=(
                    "Calculate the raw deadline and days remaining from the "
                    "date of the transaction returned by search_transactions, "
                    "the evaluation date, and the "
                    "previously looked-up chargeback rule. The reason code "
                    "and transaction ID may be omitted when the latest search "
                    "returned exactly one transaction."
                ),
                handle_tool_error=True,
            ),
            StructuredTool.from_function(
                self.lookup_dispute_form_requirement,
                name="lookup_dispute_form_requirement",
                description=(
                    "Look up the authoritative dispute-form requirement, exact "
                    "document_type/form_id, and delivery constraints for the "
                    "previously found reason code and customer jurisdiction. "
                    "Use the returned document type at the form-opening step; "
                    "it is backend reference data and must not be requested "
                    "from the customer. The reason code may be omitted after "
                    "lookup. Does not return a graph outcome."
                ),
                handle_tool_error=True,
            ),
            StructuredTool.from_function(
                self.create_dispute_claim,
                name="create_dispute_claim",
                description=(
                    "Create the configured regular fraud or non-fraud claim "
                    "for the eligible transaction returned by "
                    "search_transactions at the policy's claim-creation step."
                ),
            ),
            StructuredTool.from_function(
                self.record_user_provided_best_contact,
                name="record_user_provided_best_contact",
                description="Record the best contact number explicitly provided by the customer.",
            ),
            StructuredTool.from_function(
                self.select_form_delivery_method_with_user_confirmed_method,
                name="select_form_delivery_method_with_user_confirmed_method",
                description=(
                    "Record the customer's explicitly confirmed dispute-form "
                    "delivery method."
                ),
            ),
            StructuredTool.from_function(
                self.open_dispute_resolution_form,
                name="open_dispute_resolution_form",
                description=(
                    "Open the configured policy-listed Dispute Resolution "
                    "eForm at Step 13. This mock operation requires no "
                    "classification arguments and returns opened=true plus "
                    "the specific document_type/form_id that later form "
                    "steps must reuse."
                ),
            ),
            StructuredTool.from_function(
                self.prepare_and_send_dispute_form,
                name="prepare_and_send_dispute_form",
                description=(
                    "Populate and send the exact document_type returned by "
                    "open_dispute_resolution_form to the customer's confirmed "
                    "email. The form-opening tool must succeed first."
                ),
            ),
            StructuredTool.from_function(
                self.complete_mandatory_disclosure,
                name="complete_mandatory_disclosure",
                description="Complete the applicable mandatory disclosure in full.",
            ),
            StructuredTool.from_function(
                self.memo_dispute_account,
                name="memo_dispute_account",
                description="Write the final dispute details and claim reference to the account memo.",
            ),
        ]
        for tool in tools:
            def validation_error(error: Any, _tool: StructuredTool = tool) -> str:
                details = error.errors(include_url=False)
                self.calls.append(
                    ToolCall(
                        name=_tool.name,
                        arguments={"validation_errors": deepcopy(details)},
                        result={
                            "error": "Invalid tool arguments.",
                            "error_type": type(error).__name__,
                        },
                        success=False,
                    )
                )
                return "Invalid tool arguments."

            tool.handle_validation_error = validation_error
            function = tool.func
            if function is None:
                continue

            def tracked(
                *args: Any,
                _tool: StructuredTool = tool,
                _function: Any = function,
                **kwargs: Any,
            ) -> Any:
                call_count = len(self.calls)
                try:
                    return _function(*args, **kwargs)
                except Exception as error:
                    if len(self.calls) == call_count:
                        self.calls.append(
                            ToolCall(
                                name=_tool.name,
                                arguments=deepcopy(kwargs),
                                result={
                                    "error": str(error),
                                    "error_type": type(error).__name__,
                                },
                                success=False,
                            )
                        )
                    raise

            tool.func = tracked
        return tools

    def get_customer_context(self) -> dict[str, Any]:
        """Return authenticated caller and account context."""

        return self._record(
            "get_customer_context",
            {},
            self.scenario["customer_context"],
        )

    def search_transactions(
        self,
        merchant: str | None = None,
        amount: float | None = None,
        date: str | None = None,
    ) -> dict[str, Any]:
        """Return transaction candidates matching supplied fields."""

        candidates = self.scenario["transactions"]
        normalized_merchant = (
            _normalize_merchant(merchant) if merchant is not None else None
        )
        matches = [
            item
            for item in candidates
            if (
                merchant is None
                or (
                    bool(normalized_merchant)
                    and normalized_merchant
                    in _normalize_merchant(item["merchant"])
                )
            )
            and (amount is None or float(item["amount"]) == amount)
            and (
                date is None
                or date.lower() in item["date"].lower()
                or date == item.get("date_iso")
            )
        ]
        if matches:
            self.searched_transaction_ids = {
                item["transaction_id"] for item in matches
            }
        return self._record(
            "search_transactions",
            {"merchant": merchant, "amount": amount, "date": date},
            {"transactions": matches},
        )

    def check_merchant_credits(self) -> dict[str, Any]:
        """Return the account-wide merchant-credit review."""

        return self._record(
            "check_merchant_credits",
            {},
            self.scenario["merchant_credits"],
        )

    def check_dispute_eligibility(
        self,
        transaction_id: str,
    ) -> dict[str, Any]:
        """Return eligibility for a transaction found by the latest search."""

        self._require_searched(transaction_id)
        return self._record(
            "check_dispute_eligibility",
            {"transaction_id": transaction_id},
            self.scenario["eligibility"],
        )

    def complete_smart_dispute_writeoff(
        self,
        transaction_id: str,
    ) -> dict[str, Any]:
        """Complete the low-value TSYS non-fraud write-off operation."""

        transaction = self._require_searched(transaction_id)
        if transaction["system"] != "TSYS":
            self._reject(
                "complete_smart_dispute_writeoff",
                {"transaction_id": transaction_id},
                "Smart Disputes write-off requires a TSYS transaction.",
            )
        if transaction["status"] != "posted":
            self._reject(
                "complete_smart_dispute_writeoff",
                {"transaction_id": transaction_id},
                "A pending transaction cannot be disputed.",
            )
        if transaction["recurring"] or float(transaction["amount"]) >= 50:
            self._reject(
                "complete_smart_dispute_writeoff",
                {"transaction_id": transaction_id},
                "Smart Disputes write-off requires a non-recurring amount "
                "under $50.",
            )
        if not self.scenario["eligibility"]["eligible"]:
            self._reject(
                "complete_smart_dispute_writeoff",
                {"transaction_id": transaction_id},
                "An ineligible transaction cannot be written off.",
            )
        if self.created_claim_reference is not None:
            raise ValueError("A claim has already been created for this session.")
        result = self.scenario["smart_dispute_writeoff"]
        self.created_claim_reference = result["claim_reference"]
        self.smart_writeoff_completed = True
        return self._record(
            "complete_smart_dispute_writeoff",
            {"transaction_id": transaction_id},
            result,
        )

    def send_secure_upload_link(self, channel: str) -> dict[str, Any]:
        """Send the configured upload link once by the selected channel."""

        if channel not in {"email", "text"}:
            raise ValueError("Upload-link channel must be email or text.")
        if self.upload_link_sent:
            raise ValueError("The upload link has already been sent.")
        configured = self.scenario["secure_upload_link"]
        if channel != configured["channel"]:
            raise ValueError(f"Fixture requires upload channel {configured['channel']!r}.")
        self.upload_link_sent = True
        return self._record(
            "send_secure_upload_link",
            {"channel": channel},
            configured,
        )

    def block_fraud_card(self) -> dict[str, Any]:
        """Complete the configured fraud card-block action once."""

        if any(call.name == "block_fraud_card" for call in self.calls):
            raise ValueError("The fraud card has already been blocked.")
        return self._record(
            "block_fraud_card",
            {},
            self.scenario["fraud_card_action"],
        )

    def create_dispute_claim(
        self,
        transaction_id: str,
        dispute_type: str,
    ) -> dict[str, Any]:
        """Create the fixture's regular dispute claim once."""

        self._require_searched(transaction_id)
        if not self.scenario["eligibility"]["eligible"]:
            raise ValueError("An ineligible transaction cannot have a claim.")
        if self.created_claim_reference is not None:
            if (
                transaction_id == self.created_claim_transaction_id
                and dispute_type == self.created_claim_dispute_type
            ):
                return self._record(
                    "create_dispute_claim",
                    {
                        "transaction_id": transaction_id,
                        "dispute_type": dispute_type,
                    },
                    self.scenario["dispute_claim"],
                )
            raise ValueError("A claim has already been created for this session.")
        result = self.scenario["dispute_claim"]
        self.created_claim_reference = result["claim_reference"]
        self.created_claim_transaction_id = transaction_id
        self.created_claim_dispute_type = dispute_type
        return self._record(
            "create_dispute_claim",
            {
                "transaction_id": transaction_id,
                "dispute_type": dispute_type,
            },
            result,
        )

    def transfer_to_fraud_team(self) -> dict[str, Any]:
        """Complete the configured production fraud-team handoff once."""

        if any(call.name == "transfer_to_fraud_team" for call in self.calls):
            raise ValueError("The case was already transferred to the fraud team.")
        return self._record(
            "transfer_to_fraud_team",
            {},
            self.scenario["fraud_handoff"],
        )

    def record_user_provided_best_contact(
        self,
        phone_last_four: Annotated[
            str,
            StringConstraints(pattern=r"^\d{4}$"),
        ],
    ) -> dict[str, Any]:
        """Record the fixture customer's confirmed contact number."""

        expected = self.scenario["customer_contact"]["phone_last_four"]
        if phone_last_four != expected:
            raise ToolException("Contact number does not match customer confirmation.")
        return self._record(
            "record_user_provided_best_contact",
            {"phone_last_four": phone_last_four},
            {"recorded": True, "phone_last_four": phone_last_four},
        )

    def select_form_delivery_method_with_user_confirmed_method(
        self,
        method: Literal["email", "mail"],
    ) -> dict[str, Any]:
        """Record the case-supported form delivery method."""

        configured = self.scenario["form_workflow"]["delivery_method"]
        if method not in {"email", "mail"} or method != configured:
            raise ToolException(f"Fixture requires delivery method {configured!r}.")
        self.form_delivery_method = method
        return self._record(
            "select_form_delivery_method_with_user_confirmed_method",
            {"method": method},
            {"selected": True, "method": method},
        )

    def open_dispute_resolution_form(self) -> dict[str, Any]:
        """Open the fixture's single configured policy-listed eForm."""

        form_rule = self.scenario["mock_reference_data"]["form_rule"]
        if not form_rule["form_required"]:
            raise ToolException("This case does not require a dispute form.")
        document_type = form_rule["document_type"]
        form_id = form_rule["form_id"]
        if not isinstance(document_type, str) or not isinstance(form_id, str):
            raise ToolException("The configured dispute form is unavailable.")
        self.opened_form_type = document_type
        return self._record(
            "open_dispute_resolution_form",
            {},
            {
                "opened": True,
                "document_type": document_type,
                "form_id": form_id,
            },
        )

    def prepare_and_send_dispute_form(
        self,
        email: str,
        document_type: str,
        reason_code: str | None = None,
        claim_reference: str | None = None,
    ) -> dict[str, Any]:
        """Open, populate, and send the configured email dispute form."""

        rule = self._looked_up_chargeback_rule(reason_code)
        if self.form_delivery_method != "email":
            raise ToolException("Email delivery must be selected first.")
        form_rule = self.scenario["mock_reference_data"]["form_rule"]
        if not form_rule["form_required"]:
            raise ToolException("This case does not require a dispute form.")
        if self.opened_form_type is None:
            raise ToolException("Open the dispute form before preparing it.")
        if document_type != self.opened_form_type:
            raise ToolException(
                "Document type does not match the opened dispute form."
            )
        expected_claim = self.created_claim_reference
        if expected_claim is None:
            raise ToolException("Create the dispute claim first.")
        if claim_reference is not None and claim_reference != expected_claim:
            raise ToolException("Claim reference does not match the created claim.")
        expected = self.scenario["customer_contact"]["email"]
        if email != expected:
            raise ToolException("Email does not match customer confirmation.")
        self.form_sent = True
        return self._record(
            "prepare_and_send_dispute_form",
            {
                "email": email,
                "document_type": document_type,
                "reason_code": rule["reason_code"],
                "claim_reference": expected_claim,
            },
            {
                "prepared": True,
                "sent": True,
                "email": email,
                "document_type": document_type,
                "form_id": form_rule["form_id"],
                "claim_reference": expected_claim,
            },
        )

    def complete_mandatory_disclosure(self) -> dict[str, Any]:
        """Record that the applicable disclosure played in full."""

        nccs_writeoff = any(
            tool_event_name(call) == "policy_action:nccs_credit_adjustment"
            for call in self.calls
        )
        if self.form_delivery_method == "email" and not self.form_sent:
            raise ToolException("Prepare and send the email form first.")
        if self.form_delivery_method is None and not nccs_writeoff:
            form_required = self.scenario["mock_reference_data"]["form_rule"][
                "form_required"
            ]
            if form_required and self.scenario["customer_context"][
                "jurisdiction"
            ].startswith("Canadian"):
                raise ToolException("Complete the applicable form delivery first.")
        self.disclosure_completed = True
        return self._record(
            "complete_mandatory_disclosure",
            {},
            {"completed": True},
        )

    def memo_dispute_account(self) -> dict[str, Any]:
        """Record the final account memo after disclosure completion."""

        if not self.disclosure_completed:
            raise ToolException("Complete the mandatory disclosure first.")
        self.memo_completed = True
        return self._record(
            "memo_dispute_account",
            {},
            {
                "memoed": True,
                "claim_reference": self.created_claim_reference,
            },
        )

    def end_with_execute_policy_action(
        self,
        action_id: str,
        evidence_refs: list[str],
    ) -> dict[str, Any]:
        """Resolve and execute one scenario-configured policy action."""

        configured = self.scenario.get("policy_actions", {})
        canonical_action_id = _match_policy_action_id(action_id, configured)
        if canonical_action_id is None:
            raise ToolException(
                f"Policy action {action_id!r} is not supported by this case."
            )
        if any(
            tool_event_name(call) == f"policy_action:{canonical_action_id}"
            for call in self.calls
        ):
            raise ToolException(
                f"Policy action {canonical_action_id!r} was already completed."
            )
        arguments: dict[str, Any] = {
            "action_id": canonical_action_id,
            "evidence_refs": evidence_refs,
        }
        if canonical_action_id != action_id:
            arguments["requested_action_id"] = action_id
        return self._record(
            "end_with_execute_policy_action",
            arguments,
            configured[canonical_action_id],
        )

    def complete_nccs_credit_adjustment(
        self,
        evidence_refs: list[str],
    ) -> dict[str, Any]:
        """Complete the NCCS write-off action before required disclosures."""

        action_id = "nccs_credit_adjustment"
        configured = self.scenario.get("policy_actions", {})
        if action_id not in configured:
            raise ToolException(
                "The NCCS credit adjustment is not supported by this case."
            )
        if any(
            tool_event_name(call) == f"policy_action:{action_id}"
            for call in self.calls
        ):
            raise ToolException(
                "The NCCS credit adjustment was already completed."
            )
        return self._record(
            "complete_nccs_credit_adjustment",
            {"action_id": action_id, "evidence_refs": evidence_refs},
            configured[action_id],
        )

    def business_outcome(self) -> str | None:
        """Derive the terminal result from observable backend state and calls."""

        successful_names = {call.name for call in self.calls if call.success}
        for call in reversed(self.calls):
            if call.success and call.name in {
                "complete_nccs_credit_adjustment",
                "end_with_execute_policy_action",
            }:
                action_id = call.arguments.get("action_id")
                if isinstance(action_id, str):
                    return action_id
        if self.smart_writeoff_completed:
            return "tsys_smart_dispute_writeoff"
        if "transfer_to_fraud_team" in successful_names:
            return "fraud_investigation_handoff"
        if (
            "mock_reference_data" not in self.scenario
            and self.created_claim_reference is not None
        ):
            return "regular_nonfraud_dispute"
        if (
            "check_dispute_eligibility" in successful_names
            and len(self.searched_transaction_ids) == 1
            and self._transaction(next(iter(self.searched_transaction_ids)))[
                "status"
            ] == "pending"
        ):
            return "await_posted_transaction"
        if not self.memo_completed or self.created_claim_dispute_type is None:
            return None
        prefix = (
            "fraud"
            if self.created_claim_dispute_type == "fraud"
            else "nonfraud"
        )
        form_rule = self.scenario["mock_reference_data"]["form_rule"]
        if not form_rule["form_required"] or self.scenario["customer_context"][
            "jurisdiction"
        ].startswith("US"):
            suffix = "no_email"
        else:
            suffix = self.form_delivery_method
        if suffix not in {"email", "mail", "no_email"}:
            return None
        return f"{prefix}_claim_completed_{suffix}"

    def lookup_chargeback_rule(
        self,
        dispute_type: str,
        transaction_id: str | None = None,
    ) -> dict[str, Any]:
        """Return raw synthetic chargeback-reference fields."""

        transaction_id, transaction = self._current_transaction(transaction_id)
        if dispute_type not in {"fraud", "non_fraud"}:
            raise ToolException("dispute_type must be fraud or non_fraud.")
        rule = self.scenario["mock_reference_data"]["chargeback_rule"]
        if rule["dispute_type"] != dispute_type:
            raise ToolException(
                f"No {dispute_type!r} chargeback rule matches this case."
            )
        if rule["processing_system"] != transaction["system"]:
            raise ToolException("Chargeback rule does not match the transaction system.")
        return self._record(
            "lookup_chargeback_rule",
            {"transaction_id": transaction_id, "dispute_type": dispute_type},
            rule,
        )

    def calculate_dispute_timeframe(
        self,
        reason_code: str | None = None,
        transaction_id: str | None = None,
    ) -> dict[str, Any]:
        """Calculate raw deadline values without assigning a graph branch."""

        transaction_id, transaction = self._current_transaction(transaction_id)
        rule = self._looked_up_chargeback_rule(reason_code)
        transaction_date = date.fromisoformat(transaction["date_iso"])
        evaluation_date = date.fromisoformat(
            self.scenario["mock_reference_data"]["evaluation_date"]
        )
        deadline = transaction_date + timedelta(
            days=rule["maximum_calendar_days"]
        )
        result = {
            "transaction_date": transaction_date.isoformat(),
            "evaluation_date": evaluation_date.isoformat(),
            "deadline_date": deadline.isoformat(),
            "maximum_calendar_days": rule["maximum_calendar_days"],
            "days_remaining": (deadline - evaluation_date).days,
        }
        return self._record(
            "calculate_dispute_timeframe",
            {"transaction_id": transaction_id, "reason_code": reason_code},
            result,
        )

    def lookup_dispute_form_requirement(
        self,
        jurisdiction: str,
        reason_code: str | None = None,
    ) -> dict[str, Any]:
        """Return the authoritative form type and delivery constraints."""

        chargeback_rule = self._looked_up_chargeback_rule(reason_code)
        effective_reason_code = chargeback_rule["reason_code"]
        expected_jurisdiction = self.scenario["customer_context"]["jurisdiction"]
        if jurisdiction != expected_jurisdiction:
            raise ToolException("Jurisdiction does not match customer context.")
        form_rule = self.scenario["mock_reference_data"]["form_rule"]
        if form_rule["reason_code"] != effective_reason_code:
            raise ToolException("No form rule matches the supplied reason code.")
        return self._record(
            "lookup_dispute_form_requirement",
            {
                "reason_code": effective_reason_code,
                "jurisdiction": jurisdiction,
            },
            form_rule,
        )

    def _looked_up_chargeback_rule(
        self,
        reason_code: str | None,
    ) -> dict[str, Any]:
        rule = self.scenario["mock_reference_data"]["chargeback_rule"]
        expected_code = rule["reason_code"]
        if not rule["chargeback_available"] or expected_code is None:
            raise ToolException("No applicable chargeback reason code is available.")
        if reason_code is not None and reason_code != expected_code:
            raise ToolException("Reason code does not match the reference lookup.")
        if not any(call.name == "lookup_chargeback_rule" for call in self.calls):
            raise ToolException("Look up the chargeback rule first.")
        return rule

    def _current_transaction(
        self,
        transaction_id: str | None,
    ) -> tuple[str, dict[str, Any]]:
        if not self.searched_transaction_ids:
            raise ToolException("Search for the disputed transaction first.")
        if transaction_id is not None:
            if transaction_id not in self.searched_transaction_ids:
                raise ToolException(
                    "Transaction was not returned by the latest search."
                )
            return transaction_id, self._transaction(transaction_id)
        if len(self.searched_transaction_ids) != 1:
            raise ToolException(
                "Provide a transaction_id returned by the latest search."
            )
        resolved_id = next(iter(self.searched_transaction_ids))
        return resolved_id, self._transaction(resolved_id)

    def _require_searched(self, transaction_id: str) -> dict[str, Any]:
        if transaction_id not in self.searched_transaction_ids:
            raise ValueError(
                "Search for the disputed transaction before this API call."
            )
        return self._transaction(transaction_id)

    def _transaction(self, transaction_id: str) -> dict[str, Any]:
        for transaction in self.scenario["transactions"]:
            if transaction["transaction_id"] == transaction_id:
                return transaction
        raise ValueError(f"Unknown transaction_id: {transaction_id!r}.")

    def _record(
        self,
        name: str,
        arguments: dict[str, Any],
        result: dict[str, Any],
    ) -> dict[str, Any]:
        returned = deepcopy(result)
        self.calls.append(ToolCall(name, deepcopy(arguments), returned))
        return returned

    def _reject(
        self,
        name: str,
        arguments: dict[str, Any],
        message: str,
    ) -> None:
        self.calls.append(
            ToolCall(
                name=name,
                arguments=deepcopy(arguments),
                result={"error": message},
                success=False,
            )
        )
        raise ValueError(message)
