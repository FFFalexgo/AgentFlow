"""Node-level lifecycle hooks for paystub_standard: preload CRA/RQ cap data.

Preloading avoids the EI/CPP check nodes needing read_request_document for
the CPP/CPP2/QPP/QPP2/EI resource CSVs, which previously caused cpp_check to
loop on "already provided" redirects until it hit the recursion limit.

Each note carries only the caps its node compares against, as bare numbers,
and only for the pension regime the province selects.
"""

import csv
import io

from executor.hook.hook import HookResult, NodeHook
from executor.middleware.memory import MemoryDocumentUpdate
from executor.workspace.workspace import ExecutionWorkspace

EI_CAP_COLUMN = "Maximum annual employee premium"

# Bullet label, resource, and source column for each pension regime.
PENSION_CAPS = {
    "CPP": (
        ("CPP_Cap", "CPP.csv", "Maximum annual employee and employer contribution"),
        ("CPP2_Cap", "CPP2.csv", "Maximum annual employee and employer contribution"),
        ("CPP_Pensionable_Cap", "CPP.csv", "Maximum annual pensionable earnings"),
    ),
    "QPP": (
        ("QPP_Cap", "QPP.csv", "Employee's maximum contribution"),
        ("QPP2_Cap", "QPP2.csv", "Employee's maximum second additional contribution"),
        ("QPP_Pensionable_Cap","QPP.csv","Maximum pensionable earnings (salary or wages)"),
    ),
}


class LoadEiCap(NodeHook):
    """Put the payment year's CRA EI maximum into memory before
    ei_value_pattern_check, plus a deterministic YTD_EI vs EI_Cap comparison
    so the agent never has to do that comparison itself."""

    def attempt(self) -> HookResult:
        document_fields = _document_fields(self.workspace)
        year = _payment_year(document_fields)
        cap: str | None = None
        if year is None:
            lines = ["Payment year unavailable; no EI cap was preloaded."]
        else:
            cap = _cap(self.workspace, "EI.csv", EI_CAP_COLUMN, year)
            if cap is None:
                lines = [f"EI.csv has no row for {year}; no EI cap was preloaded."]
            else:
                lines = [f"CRA_EI_Record_For_{year}:", f"- EI_Cap: {cap}"]
        lines.append(
            _within_cap_fact(document_fields, "YTD_EI", cap, "Is_YTD_EI_Within_Cap")
        )
        note = "\n".join(lines)
        return HookResult(
            summary=f"Preloaded EI reference data for {self.node_id}.",
            memory=MemoryDocumentUpdate(append_notes=f"### EI_Cap_Reference\n\n{note}"),
        )


class LoadCppCap(NodeHook):
    """Put the payment year's CRA/RQ pension maximums for the province's
    regime into memory before cpp_check, plus deterministic YTD-vs-cap
    comparisons (gross pay vs pensionable cap, base and CPP2/QPP2 deductions
    vs their own caps, and the combined base+CPP2/QPP2 deduction vs the
    combined cap) so the agent never has to compare those numbers itself."""

    def attempt(self) -> HookResult:
        document_fields = _document_fields(self.workspace)
        year = _payment_year(document_fields)
        province = str(document_fields.get("Province", "")).strip()
        pensionable_cap = None
        caps_by_label: dict[str, str | None] = {}
        if year is None:
            lines = ["Payment year unavailable; no CPP/QPP caps were preloaded."]
            regime = "CPP"
        else:
            regime = "QPP" if province == "QC" else "CPP"
            lines = [f"CRA/RQ_Pension_Record_For_{year}:"]
            if province:
                lines.append(f"- Province: {province}")
                lines.append(f"- Regime: {regime}")
            else:
                lines.append("- Province: Unresolved")
                lines.append(
                    "- Regime: CPP (unconfirmed; derive the regime from "
                    "html_table before using these caps)"
                )
            for label, resource, column in PENSION_CAPS[regime]:
                cap_value = _cap(self.workspace, resource, column, year)
                caps_by_label[label] = cap_value
                if cap_value is None:
                    display = f"not available ({resource} has no row for {year})"
                else:
                    display = cap_value
                    if "pensionable" in label.lower():
                        pensionable_cap = cap_value
                lines.append(f"- {label}: {display}")
        lines.extend(_gross_pay_vs_cap(document_fields, pensionable_cap, regime))
        base_cap = caps_by_label.get(f"{regime}_Cap")
        addl_cap = caps_by_label.get(f"{regime}2_Cap")
        lines.append(
            _within_cap_fact(
                document_fields,
                "YTD_CPP_QPP",
                base_cap,
                f"Is_YTD_{regime}_Within_Cap",
            )
        )
        lines.append(
            _within_cap_fact(
                document_fields,
                "YTD_CPP2_QPP2",
                addl_cap,
                f"Is_YTD_{regime}2_Within_Cap",
            )
        )
        lines.append(
            _within_cap_fact(
                document_fields,
                "YTD_CPP_QPP",
                _sum_caps(base_cap, addl_cap),
                f"Is_YTD_Combined_{regime}_Within_Cap",
            )
        )
        note = "\n".join(lines)
        return HookResult(
            summary=f"Preloaded CPP/QPP reference data for {self.node_id}.",
            memory=MemoryDocumentUpdate(append_notes=f"### CPP/QPP_Cap_Reference\n\n{note}"),
        )


def _document_fields(workspace: ExecutionWorkspace) -> dict:
    """Return the pre-run hook's document_fields value, or {} when absent."""

    document = workspace.memory_store.read()
    variable = document.predefined_variables.get("document_fields")
    value = variable.value if variable else None
    return value if isinstance(value, dict) else {}


def _payment_year(document_fields: dict) -> int | None:
    """Return the pay year from document_fields.Pay_Date, or None when absent."""

    value = str(document_fields.get("Pay_Date", "")).strip()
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


def _cap(
    workspace: ExecutionWorkspace,
    resource: str,
    column: str,
    year: int,
) -> str | None:
    """Return one cap as a bare number, or None when the row is absent."""

    row = _cra_row(workspace, resource, year)
    if row is None or column not in row:
        return None
    return row[column].replace("$", "").replace(",", "").strip()


def _parse_amount(value: object) -> float | None:
    """Parse a monetary value into a float, or None when not parseable."""

    text = str(value).replace("$", "").replace(",", "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _gross_pay_vs_cap(
    document_fields: dict, pensionable_cap: str | None, regime: str
) -> list[str]:
    """Return the preloaded YTD_Gross_Pay value plus a tri-state
    Is_YTD_Gross_Pay_Exceed_{regime}_Pensionable_Cap fact, so downstream
    nodes never have to compare the two numbers themselves."""

    exceed_key = f"Is_YTD_Gross_Pay_Exceed_{regime}_Pensionable_Cap"
    ytd_gross = _parse_amount(document_fields.get("YTD_Gross_Pay", ""))
    cap = _parse_amount(pensionable_cap) if pensionable_cap is not None else None
    if ytd_gross is None or cap is None:
        return [
            f"- YTD_Gross_Pay: {ytd_gross:.2f}" if ytd_gross is not None else "- YTD_Gross_Pay: unavailable",
            f"- {exceed_key}: Cannot_Be_Determined (re-derive YTD_Gross_Pay from "
            "document_fields/html_table and compare it yourself against the "
            "pensionable cap above)",
        ]
    return [
        f"- YTD_Gross_Pay: {ytd_gross:.2f}",
        f"- {exceed_key}: {'True' if ytd_gross > cap else 'False'}",
    ]


def _within_cap_fact(
    document_fields: dict, ytd_field: str, cap: str | None, fact_key: str
) -> str:
    """Return one `- {fact_key}: True|False|Cannot_Be_Determined` line
    comparing document_fields[ytd_field] against cap (YTD <= cap), so
    downstream nodes never have to compare the two numbers themselves."""

    ytd = _parse_amount(document_fields.get(ytd_field, ""))
    cap_amount = _parse_amount(cap) if cap is not None else None
    if ytd is None or cap_amount is None:
        return (
            f"- {fact_key}: Cannot_Be_Determined (re-derive {ytd_field} from "
            "document_fields/html_table and compare it yourself against the "
            "cap above)"
        )
    return f"- {fact_key}: {'True' if ytd <= cap_amount else 'False'}"


def _sum_caps(base_cap: str | None, addl_cap: str | None) -> str | None:
    """Return the combined base+CPP2/QPP2 cap as a bare string, or None
    when either cap is unavailable or unparseable."""

    base_amount = _parse_amount(base_cap) if base_cap is not None else None
    addl_amount = _parse_amount(addl_cap) if addl_cap is not None else None
    if base_amount is None or addl_amount is None:
        return None
    return str(base_amount + addl_amount)


def _append_note(memory: str, heading: str, note: str) -> str:
    """Return memory with one hook note appended to Agent working memory."""

    return f"{memory.rstrip()}\n\n### {heading}\n\n{note}\n"
