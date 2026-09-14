"""Load preserved dispute scenarios and separate backend data from private criteria."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from typing_extensions import TypedDict

DATASET_ROOT = Path(__file__).resolve().parents[2] / "dataset/smart-dispute"


class CustomerContext(TypedDict):
    """Account facts returned by the context API."""

    customer_name: str
    caller_type: str
    authenticated: bool
    jurisdiction: str
    card_network: str
    card_product: str
    card_last_four: str
    system: Literal["TSYS", "NCCS"]


class Transaction(TypedDict):
    """One searchable transaction from the source fixture."""

    transaction_id: str
    merchant: str
    amount: float
    currency: str
    date: str
    date_iso: str
    posted_time: str
    status: Literal["posted", "pending", "missing_from_tsys"]
    system: Literal["TSYS", "NCCS"]
    transaction_type: str
    mcc: str
    mcc_description: str
    credential_on_file: bool
    recurring: bool


class MerchantCredits(TypedDict):
    """Account-wide credit review."""

    full_credit_found: bool
    partial_credit_found: bool
    situation_resolved: bool
    systems_reviewed: list[str]


class Eligibility(TypedDict):
    """Configured eligibility facts, independent of this attempt's mutations."""

    eligible: bool
    existing_claim: bool


class Writeoff(TypedDict):
    """Configured successful write-off response."""

    created: bool
    qualified: bool
    handling: str
    claim_reference: str


class Claim(TypedDict):
    """Configured successful claim response."""

    created: bool
    claim_reference: str
    system: Literal["TSYS", "NCCS"]


class CustomerContact(TypedDict):
    """Private contact values used to validate supplied arguments."""

    phone_last_four: str
    email: str


class FormWorkflow(TypedDict):
    """Configured delivery choice, not a completed selection."""

    delivery_method: Literal["email", "mail"] | None


class CardAction(TypedDict):
    """Configured successful card-protection response."""

    blocked: bool
    replacement_ordered: bool


class ChargebackRule(TypedDict):
    """Synthetic chargeback-reference facts."""

    rule_id: str
    processing_system: Literal["TSYS", "NCCS"]
    dispute_type: Literal["fraud", "non_fraud"]
    chargeback_available: bool
    reason_code: str | None
    required_documents: list[str]
    maximum_calendar_days: int


class FormRule(TypedDict):
    """Synthetic form-reference facts."""

    reason_code: str | None
    form_required: bool
    document_type: str | None
    form_id: str | None
    customer_must_sign: bool
    allowed_delivery_methods: list[Literal["email", "mail"]]
    completed_form_return_channel: str


class ReferenceData(TypedDict):
    """Reference provenance and fixed-date inputs."""

    fixture_kind: str
    source_policy: str
    not_official_ja0111_data: bool
    evaluation_date: str
    chargeback_rule: ChargebackRule
    form_rule: FormRule


class DisputeBackendData(BaseModel):
    """Only backend-owned records; grading and simulator inputs are forbidden."""

    model_config = ConfigDict(extra="forbid", strict=True)

    customer_context: CustomerContext
    transactions: list[Transaction] = Field(min_length=1)
    merchant_credits: MerchantCredits
    eligibility: Eligibility
    smart_dispute_writeoff: Writeoff
    dispute_claim: Claim
    customer_contact: CustomerContact
    form_workflow: FormWorkflow
    fraud_card_action: CardAction
    mock_reference_data: ReferenceData


class Expected(TypedDict):
    """Private source scoring criteria used by the evaluator."""

    basis: str
    tool_chain: list[list[str]]
    business_tool_chain: list[list[str]]
    business_tool_dependencies: list[list[str]]
    terminal_outcome: str
    policy_decisions: dict[str, str]
    form_document_type: str | None
    required_tool_calls: list[str]
    forbidden_tool_calls: list[str]


class Simulation(TypedDict):
    """Initial dialogue and private customer instructions."""

    max_turns: int
    initial_message: str
    customer_facts: list[str]


@dataclass(frozen=True)
class DisputeCase:
    """A selected source case with explicit backend, simulator, and scoring boundaries."""

    case_id: str
    index: int
    policy_version: str
    backend: DisputeBackendData
    simulation: Simulation
    expected: Expected


def load_cases(
    dataset_root: Path = DATASET_ROOT,
    *,
    case_ids: Sequence[str] | None = None,
) -> tuple[DisputeCase, ...]:
    """Validate source cases and assign opaque runtime IDs without changing files.

    Selection retains original source indices and caller order. Backend records exclude expected decisions, configured terminal actions, simulator facts, and descriptive source identifiers. Missing or malformed records raise before any tools execute.
    """
    cases = {}
    paths = sorted((Path(dataset_root) / "dispute_policy_cases").glob("*.json"))
    if not paths:
        raise ValueError("No dispute scenarios found.")
    for index, path in enumerate(paths):
        raw = json.loads(path.read_text(encoding="utf-8"))
        case_id = raw["case_id"]
        if case_id != path.stem or case_id in cases:
            raise ValueError("Case IDs must be unique and match source filenames.")
        backend = DisputeBackendData.model_validate({
            key: raw[key] for key in DisputeBackendData.model_fields
        })
        expected = TypeAdapter(Expected).validate_python(raw["expected"], strict=True)
        simulation = TypeAdapter(Simulation).validate_python(raw["simulation"], strict=True)
        if simulation["max_turns"] < 1 or not simulation["initial_message"].strip():
            raise ValueError("Cases require an opening message and positive turn limit.")
        events = [event for stage in expected["business_tool_chain"] for event in stage]
        if not events or len(events) != len(set(events)):
            raise ValueError("Required business events must be nonempty and unique.")
        pending = {event: set() for event in events}
        for dependency in expected["business_tool_dependencies"]:
            if len(dependency) != 2 or any(event not in pending for event in dependency):
                raise ValueError("Dependencies must reference two required business events.")
            pending[dependency[1]].add(dependency[0])
        while pending:
            ready = {event for event, prerequisites in pending.items() if not prerequisites}
            if not ready:
                raise ValueError("Business dependencies contain a cycle.")
            pending = {event: prerequisites - ready for event, prerequisites in pending.items() if event not in ready}
        source_ids = [transaction["transaction_id"] for transaction in backend.transactions]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("Transaction IDs must be unique within a case.")
        for position, transaction in enumerate(backend.transactions, 1):
            date.fromisoformat(transaction["date_iso"])
            transaction["transaction_id"] = f"txn_{index + 1:03}_{position}"
        date.fromisoformat(backend.mock_reference_data["evaluation_date"])
        backend.dispute_claim["claim_reference"] = f"claim_{index + 1:03}"
        backend.smart_dispute_writeoff["claim_reference"] = f"writeoff_{index + 1:03}"
        backend.mock_reference_data["chargeback_rule"]["rule_id"] = f"rule_{index + 1:03}"
        cases[case_id] = DisputeCase(case_id, index, raw["policy_version"], backend, simulation, expected)
    selected = tuple(cases) if case_ids is None else tuple(case_ids)
    if not selected or len(selected) != len(set(selected)) or set(selected) - cases.keys():
        raise ValueError("Select distinct existing source case IDs.")
    return tuple(cases[case_id] for case_id in selected)
