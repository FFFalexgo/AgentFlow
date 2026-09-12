"""Lifecycle hooks for the dlmlfraud_124_paystub policy graph."""

import csv
import io
import re
from datetime import datetime, timezone

from executor.hook import GraphHook, HookResult, NodeHook
from executor.workspace import ExecutionWorkspace

INGEST_INSTRUCTION = """\
Read the paystub supplied as a request document and record what the policy graph
will need from it, so that later nodes do not have to reopen the document.

Steps:
1. Use the request-document tools to list the request documents and read the paystub.
2. Extract the Payment Date (may appear as "Advice Date" or "Check Date") and
   write it in ISO format YYYY-MM-DD.
3. Read the current contents of memory.md. Fill the Value area of the predefined
   `payment_date` variable with that date. Leave it blank if the date is absent
   or cannot be read confidently; never guess.
4. Under "## Agent working memory", add a "### Paystub intake" subsection with
   one bullet per field, labelled as the document labels it, and grouped under
   the table it came from. Keep it terse; every later node pays to read this.
5. Capture at least all of the following, plus anything else the document shows:
   - Employer name, and the employer address exactly as printed, including the
     province or territory code when one appears. Downstream checks select the
     applicable CRA data set from this, so record it verbatim and do not infer
     the province yourself.
   - Employee name and identifier.
   - Pay period begin and end, Payment Date, Check Date, Advice Date.
   - Every earnings line: hours, rate, current amount, YTD hours, YTD amount.
   - Every deduction line under each section, current and YTD.
   - Every summary total: gross pay, each deduction category, net pay, taxable
     wages, current and YTD.
6. Write "not present" for anything the policy needs but the document does not
   show, and never guess a value.
7. Return the complete resulting memory.md as the memory field. Preserve the
   Metadata section and the predefined variable's name, definition, and scope
   exactly; edit only its Value area and the Agent working memory section.
"""


class IngestPaystub(GraphHook):
    """Record the request paystub's fields into execution memory."""

    def attempt(self) -> HookResult:
        return self.invoke_agent(INGEST_INSTRUCTION, include_request=True)


class LoadEiCap(NodeHook):
    """Put the payment year's CRA EI maximum into memory before the EI check."""

    def attempt(self) -> HookResult:
        memory = self.workspace.memory_path.read_text(encoding="utf-8")
        year = _payment_year(memory)
        if year is None:
            note = "Payment year unavailable; no EI cap was preloaded."
        else:
            row = _cra_row(self.workspace, "EI.csv", year)
            if row is None:
                note = f"EI.csv has no row for {year}."
            else:
                note = (
                    f"CRA EI maximums for {year}: "
                    f"insurable earnings {row['Maximum annual insurable earnings'].strip()}, "
                    f"rate {row['Rate (%)'].strip()}%, "
                    f"employee premium {row['Maximum annual employee premium'].strip()}."
                )
        return HookResult(
            summary=f"Preloaded EI reference data for {self.node_id}.",
            memory=_append_note(memory, "EI cap reference", note),
        )


class RecordCppResult(NodeHook):
    """Carry the final CPP/QPP cap result into memory for the run summary."""

    def attempt(self) -> HookResult:
        memory = self.workspace.memory_path.read_text(encoding="utf-8")
        result = self.node_result or {}
        reason_codes = ", ".join(result.get("reason_codes", [])) or "none"
        note = (
            f"{self.node_id} finished on attempt {self.node_attempt}.\n"
            f"- Summary: {result.get('summary', '')}\n"
            f"- Reason codes: {reason_codes}"
        )
        return HookResult(
            summary=f"Recorded the {self.node_id} outcome.",
            memory=_append_note(memory, "CPP/QPP cap outcome", note),
        )


class SummarizeRun(GraphHook):
    """Close execution memory once the graph reaches a terminal status."""

    def attempt(self) -> HookResult:
        memory = self.workspace.memory_path.read_text(encoding="utf-8")
        finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        note = (
            f"Execution {self.workspace.execution_id} finished at {finished_at}."
        )
        return HookResult(
            summary="Closed execution memory.",
            memory=_append_note(memory, "Run complete", note),
        )


def _payment_year(memory: str) -> int | None:
    """Return the year of the `payment_date` value recorded in memory."""

    match = re.search(
        r"###\s+`payment_date`.*?\n\s*Value:\s*(\d{4})-\d{2}-\d{2}",
        memory,
        re.DOTALL,
    )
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


def _append_note(memory: str, heading: str, note: str) -> str:
    """Return memory with one hook note appended to Agent working memory."""

    return f"{memory.rstrip()}\n\n### {heading}\n\n{note}\n"
