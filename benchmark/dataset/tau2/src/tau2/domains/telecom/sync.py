# Copyright Sierra
"""Telecom account/device rules extracted from TelecomEnvironment.sync_tools.

The source method uses only its two tool objects. This extraction replaces self.tools and self.user_tools with explicit arguments so callers need no Environment instance or runtime imports. Branches, update order, and errors follow the pinned upstream method; source attribution is in docs/benchmarks/tau2/README.md.
"""

from tau2.domains.telecom.data_model import LineStatus
from tau2.domains.telecom.tools import TelecomTools
from tau2.domains.telecom.user_data_model import PaymentRequest
from tau2.domains.telecom.user_tools import TelecomUserTools


def sync_telecom(agent_tools: TelecomTools, user_tools: TelecomUserTools) -> None:
    """Propagate carrier-account changes and customer payments between case databases.

    Agent tools own carrier records; customer tools own the simulated phone and its surroundings. Phone connectivity calculations read surroundings, so account changes must reach those fields before the next tool call or assertion. Carrier roaming permission is separate from the phone's roaming switch: synchronization updates permission without changing that switch.

    Case execution calls this automatically after initialization, setup calls, and agent/customer domain calls, including private reference actions. It is not an exposed tool and neither model chooses to call it. Callers serialize calls within a case and also synchronize after a tool raises, since that tool may already have mutated state.

    Both supplied databases are mutated in place: account status, roaming permission, and data allowance update phone surroundings; completed customer payments settle account bills; pending account bills produce customer payment requests. Existing unpaid requests are retained, and the first pending bill is selected in source order. A missing scenario phone number is a no-op. No model call, disk write, audio processing, or state restoration occurs.

    Args:
        agent_tools: This case's carrier tools and account database.
        user_tools: The same case's customer tools and phone database.

    Raises:
        ValueError: The scenario phone number has no line, its plan is missing, or a referenced customer or bill cannot be resolved by the domain tools. Earlier mutations are retained if a later check fails.
    """
    if user_tools.db.surroundings.phone_number is None:
        return
    phone_number = user_tools.db.surroundings.phone_number
    line = agent_tools._get_line_by_phone(phone_number)
    if line is None:
        raise ValueError(
            f"Wrong scenario, line not found for phone number: {phone_number}"
        )
    # These are carrier conditions observed by the phone, not device settings.
    if line.status == LineStatus.ACTIVE:
        user_tools.db.surroundings.line_active = True
    else:
        user_tools.db.surroundings.line_active = False

    if line.roaming_enabled:
        user_tools.db.surroundings.roaming_allowed = True
    else:
        user_tools.db.surroundings.roaming_allowed = False

    plan = agent_tools._get_plan_by_id(line.plan_id)
    if plan is None:
        raise ValueError(
            f"Wrong scenario, invalid plan id ({line.plan_id}) for the phone number {phone_number}"
        )
    if line.data_used_gb >= plan.data_limit_gb + line.data_refueling_gb:
        user_tools.db.surroundings.mobile_data_usage_exceeded = True
    else:
        user_tools.db.surroundings.mobile_data_usage_exceeded = False

    # Settle a completed payment before exposing the next account request.
    current_payment_request = user_tools.db.surroundings.payment_request
    if current_payment_request is not None:
        if current_payment_request.paid:
            agent_tools._set_bill_to_paid(current_payment_request.bill_id)
            user_tools.db.surroundings.payment_request = None

    current_payment_request = user_tools.db.surroundings.payment_request
    if current_payment_request is None:
        customer = agent_tools.get_customer_by_phone(phone_number)
        bills = agent_tools._get_bills_awaiting_payment(customer)
        if len(bills) != 0:
            bill = bills[0]
            user_tools.db.surroundings.payment_request = PaymentRequest(
                bill_id=bill.bill_id, amount_due=bill.total_due
            )
