"""Lifecycle hooks for the dlmlfraud_124_paystub policy graph."""

import csv
import inspect
import io
import re
from datetime import datetime, timezone

from executor.hook.hook import (
    GraphHook,
    HookError,
    HookResult,
    HookResultWithDecision,
    NodeHook,
    build_hook_result_model,
)
from executor.middleware.memory import MemoryDocument, MemoryDocumentUpdate, MemoryVariable
from executor.utils import format_hook_id
from executor.workspace.workspace import ExecutionWorkspace

INGEST_INSTRUCTION = """\
Read the paystub supplied as a request document and record what the policy graph
needs from it as structured memory variables.

Steps:
1. Use the request-document tools to list the request documents and read the paystub.
2. Fill the variables below through the memory field's `values`, keyed by
   variable name. The graph declares them, so only their values change here.
   - `payment_date`: the Payment Date, which may appear as "Advice Date" or
     "Check Date", in ISO format YYYY-MM-DD. Omit it when the date is absent or
     cannot be read confidently; never guess.
   - `paystub_header`: employer name; the employer address exactly as printed,
     including the province or territory code when one appears; employee name
     and identifier; pay period begin and end; check date; advice date; check
     number. Record the address verbatim and do not infer the province yourself,
     because the annual-cap checks select the applicable CRA data set from it.
   - `earnings_lines`: one entry per earnings line, each with the description as
     printed, hours, rate, current amount, YTD hours, and YTD amount.
   - `deduction_lines`: one entry per deduction line, grouped by the section it
     appears under, each with the description as printed and its current and YTD
     amounts. Cover every section the document shows, including pre-tax
     deductions, employee taxes, and post-tax deductions.
   - `summary_totals`: the reported gross pay, each deduction category total,
     and net pay, each with its current and YTD amount.
3. Record each value as structured data, an object or a list of objects, not as
   prose. A later node can read `earnings_lines` and address one line of it; it
   cannot address a sentence buried in a paragraph.
4. Label every field as the document labels it and keep the document's own
   grouping, so a later node can match what it reads against the document.
5. State that a field is absent when the policy needs it but the document does
   not show it, and never guess a value. Keep a blank distinguishable from a
   zero: the checks treat them differently.
6. Put an observation about one variable in that variable's `note`, for example
   a label the document uses that differs from the definition, or why a field is
   absent. Never put a value a later node has to read in a note.
7. Do not add free-form prose. Everything the graph needs has a variable above,
   and prose cannot be addressed by a later node.
8. Return only these changes. The memory field is a delta, not a replacement:
   the executor applies it, so metadata, variable definitions, and scopes stay
   as the graph declared them and cannot be edited here.
"""


class IngestPaystub(GraphHook):
    """Record the request paystub's fields into execution memory."""

    def attempt(self) -> HookResult:
        return self.invoke_agent(INGEST_INSTRUCTION, include_request=True)


class LoadEiCap(NodeHook):
    """Put the payment year's CRA EI maximum into memory before the EI check."""

    def attempt(self) -> HookResult:
        year = _payment_year(self.workspace.memory_store.read())
        if year is None:
            reference = "Payment year unavailable; no EI cap was preloaded."
        else:
            row = _cra_row(self.workspace, "EI.csv", year)
            if row is None:
                reference = f"EI.csv has no row for {year}."
            else:
                reference = (
                    f"CRA EI maximums for {year}: "
                    f"insurable earnings {row['Maximum annual insurable earnings'].strip()}, "
                    f"rate {row['Rate (%)'].strip()}%, "
                    f"employee premium {row['Maximum annual employee premium'].strip()}."
                )
        # A value the EI check reads back, so it belongs in a variable rather
        # than in free-form notes.
        return HookResult(
            summary=f"Preloaded EI reference data for {self.node_id}.",
            memory=MemoryDocumentUpdate(
                working_variables_overrides={
                    "ei_cap_reference": MemoryVariable(
                        definition=(
                            "CRA EI maximums for the payment year, preloaded "
                            "for the EI annual limit check."
                        ),
                        scope_kind="Execution",
                        value=reference,
                    )
                }
            ),
        )


class CheckPayDateRecorded(NodeHook):
    """Example no_llm pre-node hook: check predefined memory and report a decision."""

    def attempt(self) -> HookResultWithDecision:
        def check_pay_date_recorded(payment_date: str | None) -> str:
            """Return "valid" when the paystub payment date was captured."""

            return "valid" if payment_date else "invalid"

        payment_date = self.workspace.get_predefined_var_from_memory("payment_date").value

        verdict = check_pay_date_recorded(
            payment_date=payment_date
        )

        is_decide = self.workspace.graph.node(self.node_id)["category"] == "decide"

        return HookResultWithDecision(
            summary=f"Checked payment_date: {verdict}.",
            decision=verdict if is_decide else None,
        )


class ResolvePaymentYear(NodeHook):
    """No_llm pre-node hook: return the payment year as the node's structured result."""

    def attempt(self) -> HookResult:
        year = _payment_year(self.workspace.memory_store.read())
        if year is None:
            raise HookError("payment_date is not a readable YYYY-MM-DD date.")
        model = build_hook_result_model(
            format_hook_id(self.phase, self.node_id),
            None,
            self.workspace.graph.output_schema(self.node_id),
        )
        structured_result = {
            "payment_year": year
        }
        return model(
            summary=f"Resolved the payment year {year}.",
            structured_result=structured_result,
        )


class RecordCppResult(NodeHook):
    """Carry the final CPP/QPP cap result into memory for the run summary."""

    def attempt(self) -> HookResult:
        result = self.node_result or {}
        reason_codes = ", ".join(result.get("reason_codes", [])) or "none"
        outcome = (
            f"Finished on attempt {self.node_attempt}. "
            f"Summary: {result.get('summary', '')} "
            f"Reason codes: {reason_codes}"
        )
        return HookResult(
            summary=f"Recorded the {self.node_id} outcome.",
            memory=MemoryDocumentUpdate(
                working_variables_overrides={
                    "cpp_qpp_cap_outcome": MemoryVariable(
                        definition=(
                            "Outcome of the CPP/QPP annual limit check, kept "
                            "for the run summary."
                        ),
                        scope_kind="Execution",
                        value=outcome,
                    )
                }
            ),
        )


class SummarizeRun(GraphHook):
    """Close execution memory once the graph reaches a terminal status."""

    def attempt(self) -> HookResult:
        finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        # Run narrative rather than a value any node reads back, so it goes to
        # the free-form notes.
        return HookResult(
            summary="Closed execution memory.",
            memory=MemoryDocumentUpdate(
                append_notes=(
                    f"Execution {self.workspace.execution_id} finished at "
                    f"{finished_at}."
                )
            ),
        )


def _payment_year(memory: MemoryDocument) -> int | None:
    """Return the year of the `payment_date` value recorded in memory.

    Reads the structured document rather than scraping the Markdown view,
    which is a rendering and may lag the authoritative JSON.
    """

    variable = memory.predefined_variables.get("payment_date")
    value = variable.value if variable is not None else None
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"(\d{4})-\d{2}-\d{2}", value.strip())
    return int(match.group(1)) if match else None


def _cra_row(
    workspace: ExecutionWorkspace,
    resource: str,
    year: int,
) -> dict[str, str] | None:
    """Return one CRA limits row for a year, or None when it is absent."""

    sizes = {item["path"]: item["size"] for item in workspace.list_resources()}
    if resource not in sizes:
        return None
    content = workspace.read_resource(
        resource,
        limit=max(1, sizes[resource]),
    ).decode("utf-8")
    for row in csv.DictReader(io.StringIO(content)):
        if row["Year"].strip() == str(year):
            return row
    return None
