"""Node-level lifecycle hooks for paystub_standard: preload CRA/RQ cap data.

Preloading avoids ei_check and cpp_check needing read_request_document for
the CPP/CPP2/QPP/QPP2/EI resource CSVs, which previously caused cpp_check to
loop on "already provided" redirects until it hit the recursion limit.
"""

import csv
import io
import json
import re

from executor.hook import HookResult, NodeHook
from executor.workspace import ExecutionWorkspace


class LoadEiCap(NodeHook):
    """Put the payment year's CRA EI maximum into memory before ei_check."""

    def attempt(self) -> HookResult:
        memory = self.workspace.memory_path.read_text(encoding="utf-8")
        document_fields = _memory_json(memory, "document_fields")
        year = _payment_year(document_fields)
        if year is None:
            note = "Payment year unavailable; no EI cap was preloaded."
        else:
            row = _cra_row(self.workspace, "EI.csv", year)
            if row is None:
                note = f"EI.csv has no row for {year}."
            else:
                note = (
                    f"CRA EI maximums for {year}: "
                    f"maximum annual insurable earnings "
                    f"{row['Maximum annual insurable earnings'].strip()}, "
                    f"rate {row['Rate (%)'].strip()}%, "
                    f"maximum annual employee premium "
                    f"{row['Maximum annual employee premium'].strip()}."
                )
        return HookResult(
            summary=f"Preloaded EI reference data for {self.node_id}.",
            memory=_append_note(memory, "EI cap reference", note),
        )


class LoadCppCap(NodeHook):
    """Put the payment year's CRA/RQ CPP/CPP2/QPP/QPP2 maximums into memory
    before cpp_check."""

    def attempt(self) -> HookResult:
        memory = self.workspace.memory_path.read_text(encoding="utf-8")
        document_fields = _memory_json(memory, "document_fields")
        year = _payment_year(document_fields)
        province = str(document_fields.get("Province", "")).strip()
        if year is None:
            note = "Payment year unavailable; no CPP/QPP caps were preloaded."
        else:
            if not province:
                preamble = (
                    "Province is unavailable in document_fields; do not select a "
                    "pension regime or cap set."
                )
            else:
                regime = "QPP/QPP2" if province == "QC" else "CPP/CPP2"
                preamble = (
                    f"Province is {province}, resolved by the pre-run hook. Use this "
                    f"province as given and use the {regime} cap set below."
                )
            lines = [f"CRA/RQ pension maximums for {year}. {preamble}"]
            for resource, label in (
                ("CPP.csv", "CPP"),
                ("CPP2.csv", "CPP2"),
                ("QPP.csv", "QPP"),
                ("QPP2.csv", "QPP2"),
            ):
                row = _cra_row(self.workspace, resource, year)
                if row is None:
                    lines.append(f"- {label}: no row for {year}.")
                    continue
                fields = ", ".join(
                    f"{key.strip()} {value.strip()}"
                    for key, value in row.items()
                    if key != "Year"
                )
                lines.append(f"- {label}: {fields}")
            note = "\n".join(lines)
        return HookResult(
            summary=f"Preloaded CPP/QPP reference data for {self.node_id}.",
            memory=_append_note(memory, "CPP/QPP cap reference", note),
        )


def _memory_json(memory: str, variable: str) -> dict:
    """Return one predefined memory variable's JSON value, or {} when absent."""

    match = re.search(
        rf"###\s+`{re.escape(variable)}`.*?Value:\s*\n\n(.*?)\n\n#",
        memory,
        re.DOTALL,
    )
    if not match:
        return {}
    try:
        parsed = json.loads(match.group(1))
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _payment_year(document_fields: dict) -> int | None:
    """Return the pay year from document_fields, or None when undeterminable.

    Prefer Pay_Date. When Pay_Date is absent, fall back to the pay-period
    Start_Date first, then End_Date: the period start reliably sits in the
    correct earnings year, whereas an end date can spill one day into the next
    January (e.g. a period ending 20250101 that belongs to 2024).
    """

    for key in ("Pay_Date", "Start_Date", "End_Date"):
        value = str(document_fields.get(key, "")).strip()
        if len(value) >= 4 and value[:4].isdigit():
            return int(value[:4])
    return None


def _cra_row(
    workspace: ExecutionWorkspace,
    resource: str,
    year: int,
) -> dict[str, str] | None:
    """Return one CRA/RQ limits row for a year, or None when it is absent."""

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
