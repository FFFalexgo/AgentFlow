"""Node-level lifecycle hooks for paystub_standard: preload CRA/RQ cap data.

Preloading avoids the EI/CPP check nodes needing read_request_document for
the CPP/CPP2/QPP/QPP2/EI resource CSVs, which previously caused cpp_check to
loop on "already provided" redirects until it hit the recursion limit.

Each preloaded variable carries only the caps its node compares against,
and only for the pension regime the province selects.
"""

import csv
import io

from executor.hook.hook import HookResult, HookResultWithDecision, NodeHook, build_hook_result_model
from executor.middleware.memory import MemoryDocumentUpdate, MemoryVariableUpdate
from executor.utils import format_hook_id
from executor.workspace.workspace import ExecutionWorkspace

EI_CAP_COLUMN = "Maximum annual employee premium"

EI_RULE = "YTD EI deductions should be within the annual limit if current EI deductions are 0."
CPP_RULE = "YTD CPP/CPP2/QPP deductions should be within the annual limit if current CPP/CPP2/QPP deductions are 0."

# Resource and source column for each cap kind, per pension regime.
PENSION_CAPS = {
    "CPP": {
        "base": ("CPP.csv", "Maximum annual employee and employer contribution"),
        "additional": ("CPP2.csv", "Maximum annual employee and employer contribution"),
        "pensionable": ("CPP.csv", "Maximum annual pensionable earnings"),
    },
    "QPP": {
        "base": ("QPP.csv", "Employee's maximum contribution"),
        "additional": ("QPP2.csv", "Employee's maximum second additional contribution"),
        "pensionable": ("QPP.csv", "Maximum pensionable earnings (salary or wages)"),
    },
}


class DecideEiPatternHook(NodeHook):
    """Preload ei_cap_reference (year's EI cap + a YTD-within-cap fact)
    and select ei_value_pattern_check's branch."""

    def attempt(self) -> HookResultWithDecision:
        document_fields = _document_fields(self.workspace)
        year = _payment_year(document_fields)
        cap = _cap(self.workspace, "EI.csv", EI_CAP_COLUMN, year) if year is not None else None
        reference = {
            "Year": year,
            "Base_Cap": cap,
            "Is_YTD_Base_Within_Cap": _within_cap(document_fields, "YTD_EI", cap),
        }
        return HookResultWithDecision(
            summary=f"Preloaded EI reference data for {self.node_id}.",
            memory=MemoryDocumentUpdate(
                predefined_variable_updates={
                    "ei_cap_reference": MemoryVariableUpdate(value=reference),
                }
            ),
            decision=_ei_value_pattern(document_fields),
        )


class ProcessEiCheckHook(NodeHook):
    """Emit the EI annual-limit check result for any of the three
    ei_check_* nodes, via the shared _cap_check_entry helper."""

    def attempt(self) -> HookResult:
        document_fields = _document_fields(self.workspace)
        reference = _ei_cap_reference(self.workspace)
        pay_date = _raw_field(document_fields, "Pay_Date")
        entry = _cap_check_entry(
            document_fields=document_fields,
            current_key="Current_EI",
            ytd_key="YTD_EI",
            cap=reference.get("Base_Cap"),
            reference=reference,
            within_cap_key="Is_YTD_Base_Within_Cap",
        )

        structured_result = {
            "verification": {
                "Pay_Date": pay_date,
                "EI": entry,
                "*sources": {
                    "Pay_Date": pay_date,
                    "Current_EI": entry["Current"],
                    "YTD_EI": entry["YTD"],
                },
            },
            "rule": EI_RULE,
        }
        result_model = build_hook_result_model(
            format_hook_id(self.phase, self.node_id),
            None,
            self.workspace.graph.output_schema(self.node_id),
        )
        return result_model(
            summary=f"Recorded the EI annual-limit check result for {self.node_id}.",
            structured_result=structured_result,
        )


class DecideCppPatternHook(NodeHook):
    """Preload cpp_qpp_cap_reference (year's CPP/QPP caps + YTD-vs-cap
    facts) and select cpp_value_pattern_check's branch."""

    def attempt(self) -> HookResultWithDecision:
        document_fields = _document_fields(self.workspace)
        year = _payment_year(document_fields)
        province = str(document_fields.get("Province", "")).strip()
        regime = "QPP" if province == "QC" else "CPP"
        caps = PENSION_CAPS[regime]
        base_cap = _cap(self.workspace, *caps["base"], year) if year is not None else None
        additional_cap = (
            _cap(self.workspace, *caps["additional"], year) if year is not None else None
        )
        pensionable_cap = (
            _cap(self.workspace, *caps["pensionable"], year) if year is not None else None
        )
        gross_exceeds_cap = _is_gross_exceeds_cap(document_fields, pensionable_cap)
        reference = {
            "Year": year,
            "Regime": regime,
            "Regime_Confirmed": bool(province),
            "Base_Cap": base_cap,
            "Additional_Cap": additional_cap,
            "Pensionable_Cap": pensionable_cap,
            "Is_YTD_Gross_Exceed_Pensionable_Cap": gross_exceeds_cap,
            "Is_YTD_Base_Within_Cap": _within_cap(document_fields, "YTD_CPP_QPP", base_cap),
            "Is_YTD_Additional_Within_Cap": _within_cap(
                document_fields, "YTD_CPP2_QPP2", additional_cap
            ),
            "Is_YTD_Combined_Within_Cap": _within_cap(
                document_fields, "YTD_CPP_QPP", _sum_caps(base_cap, additional_cap)
            ),
        }
        return HookResultWithDecision(
            summary=f"Preloaded CPP/QPP reference data for {self.node_id}.",
            memory=MemoryDocumentUpdate(
                predefined_variable_updates={
                    "cpp_qpp_cap_reference": MemoryVariableUpdate(value=reference),
                }
            ),
            decision=_cpp_value_pattern(document_fields, year, gross_exceeds_cap),
        )


# cpp_check_* node_id -> base entry kind (fixed_false/regular/combined) and,
# if any, additional CPP2/QPP2 entry kind (regular/fixed_not_required).
CPP_CHECK_SPECS = {
    "cpp_check_no_pension_row_b1": {"base": "fixed_false"},
    "cpp_check_pre_2024_b2": {"base": "regular"},
    "cpp_check_post_2024_separate_b3": {"base": "regular", "additional": "regular"},
    "cpp_check_post_2024_combined_b4": {"base": "combined"},
    "cpp_check_post_2024_cpp2_not_required_b5": {"base": "regular", "additional": "fixed_not_required"},
}


class ProcessCppCheckHook(NodeHook):
    """Emit the CPP/QPP annual-limit check result for any of the five
    cpp_check_* nodes, per CPP_CHECK_SPECS."""

    def attempt(self) -> HookResult:
        document_fields = _document_fields(self.workspace)
        reference = _cpp_qpp_cap_reference(self.workspace)
        regime = reference.get("Regime", "CPP")
        spec = CPP_CHECK_SPECS[self.node_id]

        province = _raw_field(document_fields, "Province")
        pay_date = _raw_field(document_fields, "Pay_Date")
        ytd_gross_pay = _raw_field(document_fields, "YTD_Gross_Pay")
        verification = {"Province": province, "Pay_Date": pay_date, "YTD_Gross_Pay": ytd_gross_pay}
        sources = {"Pay_Date": pay_date, "Province": province, "YTD_Gross_Pay": ytd_gross_pay}

        base_kind = spec["base"]
        if base_kind == "fixed_false":
            entry = {
                "Current": "",
                "YTD": "",
                "Cap": _format_cap(reference.get("Base_Cap")),
                "valid": False,
            }
        elif base_kind == "combined":
            combined_cap = _sum_caps(reference.get("Base_Cap"), reference.get("Additional_Cap"))
            entry = _cap_check_entry(
                document_fields=document_fields,
                current_key="Current_CPP_QPP",
                ytd_key="YTD_CPP_QPP",
                cap=combined_cap,
                reference=reference,
                within_cap_key="Is_YTD_Combined_Within_Cap",
            )
            sources["Current_CPP_QPP"] = entry["Current"]
            sources["YTD_CPP_QPP"] = entry["YTD"]
        else:  # "regular"
            entry = _cap_check_entry(
                document_fields=document_fields,
                current_key="Current_CPP_QPP",
                ytd_key="YTD_CPP_QPP",
                cap=reference.get("Base_Cap"),
                reference=reference,
                within_cap_key="Is_YTD_Base_Within_Cap",
            )
            sources["Current_CPP_QPP"] = entry["Current"]
            sources["YTD_CPP_QPP"] = entry["YTD"]
        verification[f"Combined_{regime}" if base_kind == "combined" else regime] = entry

        additional_kind = spec.get("additional")
        if additional_kind == "regular":
            additional_entry = _additional_cap_entry(document_fields, reference)
            verification[f"{regime}2"] = additional_entry
            sources["Current_CPP2_QPP2"] = additional_entry["Current"]
            sources["YTD_CPP2_QPP2"] = additional_entry["YTD"]
        elif additional_kind == "fixed_not_required":
            verification[f"{regime}2"] = _cpp2_not_required_entry(reference)

        verification["*sources"] = sources
        structured_result = {"verification": verification, "rule": CPP_RULE}
        result_model = build_hook_result_model(
            format_hook_id(self.phase, self.node_id),
            None,
            self.workspace.graph.output_schema(self.node_id),
        )
        return result_model(
            summary=f"Recorded the CPP/QPP annual-limit check result for {self.node_id}.",
            structured_result=structured_result,
        )


def _document_fields(workspace: ExecutionWorkspace) -> dict:
    """Return the pre-run hook's document_fields value, or {} when absent."""

    document = workspace.memory_store.read()
    variable = document.predefined_variables.get("document_fields")
    value = variable.value if variable else None
    return value if isinstance(value, dict) else {}


def _ei_cap_reference(workspace: ExecutionWorkspace) -> dict:
    """Return DecideEiPatternHook's ei_cap_reference value, or {} when absent."""

    document = workspace.memory_store.read()
    variable = document.predefined_variables.get("ei_cap_reference")
    value = variable.value if variable else None
    return value if isinstance(value, dict) else {}


def _cpp_qpp_cap_reference(workspace: ExecutionWorkspace) -> dict:
    """Return DecideCppPatternHook's cpp_qpp_cap_reference value, or {}
    when absent."""

    document = workspace.memory_store.read()
    variable = document.predefined_variables.get("cpp_qpp_cap_reference")
    value = variable.value if variable else None
    return value if isinstance(value, dict) else {}


def _payment_year(document_fields: dict) -> int | None:
    """Return the pay year from document_fields.Pay_Date, or None when absent."""

    value = str(document_fields.get("Pay_Date", "")).strip()
    if len(value) >= 4 and value[:4].isdigit():
        return int(value[:4])
    return None


def _ei_value_pattern(document_fields: dict) -> str:
    """Return ei_value_pattern_check's branch name for Current_EI/YTD_EI."""

    current = _parse_amount(document_fields.get("Current_EI", ""))
    ytd = _parse_amount(document_fields.get("YTD_EI", ""))
    if current not in (None, 0.0):
        return "current_nonzero"
    if ytd not in (None, 0.0):
        return "current_zero_and_ytd_nonzero"
    return "current_and_ytd_zero"


def _cpp_value_pattern(
    document_fields: dict, year: int | None, gross_exceeds_cap: bool | None
) -> str:
    """Return cpp_value_pattern_check's branch name."""

    current = str(document_fields.get("Current_CPP_QPP", "")).strip()
    ytd = str(document_fields.get("YTD_CPP_QPP", "")).strip()
    cpp2_label = str(document_fields.get("CPP2_QPP2_Label", "")).strip()
    if not current and not ytd and not cpp2_label:
        return "no_pension_row"
    if year is not None and year < 2024:
        return "pre_2024"
    if cpp2_label:
        return "post_2024_separate"
    if gross_exceeds_cap is not True:
        return "post_2024_cpp2_not_required"
    # Only a confirmed True (gross pay confirmed over the pensionable cap)
    # routes to the combined check; False or unknown assume not required.
    return "post_2024_combined"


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
    column_key: str,
    year: int,
) -> float | None:
    """Return one cap as a float, or None when the row is absent/unparseable."""

    row = _cra_row(workspace, resource, year)
    if row is None or column_key not in row:
        return None
    return _parse_amount(row[column_key])


def _parse_amount(value: object) -> float | None:
    """Parse a monetary value into a float, or None when not parseable."""

    text = str(value).replace("$", "").replace(",", "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _format_cap(value: float | None) -> str:
    """Return one cap as a bare-number string matching its CSV source:
    a whole number renders without a decimal point, otherwise with exactly
    two decimal places. Returns "" when value is None."""

    if value is None:
        return ""
    if value == int(value):
        return str(int(value))
    return f"{value:.2f}"


def _raw_field(document_fields: dict, key: str) -> str:
    """Return document_fields[key] verbatim as a string, or "" when
    absent/null. Preserves a present "0" or "0.00" rather than blanking it."""

    value = document_fields.get(key)
    if value is None:
        return ""
    return str(value).strip()


def _is_gross_exceeds_cap(document_fields: dict, pensionable_cap: float | None) -> bool | None:
    """Return whether YTD_Gross_Pay exceeds pensionable_cap, or None when
    either value is unavailable/unparseable."""

    ytd_gross = _parse_amount(document_fields.get("YTD_Gross_Pay", ""))
    if ytd_gross is None or pensionable_cap is None:
        return None
    return ytd_gross > pensionable_cap


def _within_cap(document_fields: dict, ytd_key: str, cap: float | None) -> bool | None:
    """Return whether document_fields[ytd_key] <= cap, or None when
    either value is unavailable/unparseable."""

    ytd = _parse_amount(document_fields.get(ytd_key, ""))
    if ytd is None or cap is None:
        return None
    return ytd <= cap


def _sum_caps(base_cap: float | None, additional_cap: float | None) -> float | None:
    """Return the combined base+CPP2/QPP2 cap, or None when either cap is
    unavailable."""

    if base_cap is None or additional_cap is None:
        return None
    return base_cap + additional_cap


def _cap_check_valid(
    document_fields: dict,
    current_key: str,
    ytd_key: str,
    reference: dict,
    within_cap_key: str,
) -> bool:
    """Return the YTD-vs-cap check: True if Current is non-zero; False if
    Current and YTD are both zero/blank; otherwise reference[within_cap_key]."""

    current = _parse_amount(document_fields.get(current_key, ""))
    ytd = _parse_amount(document_fields.get(ytd_key, ""))
    if current not in (None, 0.0):
        return True
    if ytd in (None, 0.0):
        return False
    return bool(reference.get(within_cap_key))


def _cap_check_entry(
    document_fields: dict,
    current_key: str,
    ytd_key: str,
    cap: float | None,
    reference: dict,
    within_cap_key: str,
) -> dict:
    """Return the full {Current, YTD, Cap, valid} entry built from
    _cap_check_valid plus the shared _raw_field/_format_cap formatting."""

    return {
        "Current": _raw_field(document_fields, current_key),
        "YTD": _raw_field(document_fields, ytd_key),
        "Cap": _format_cap(cap),
        "valid": _cap_check_valid(
            document_fields=document_fields,
            current_key=current_key,
            ytd_key=ytd_key,
            reference=reference,
            within_cap_key=within_cap_key,
        ),
    }


def _additional_cap_entry(document_fields: dict, reference: dict) -> dict:
    """Return the CPP2/QPP2 entry for cpp_check_post_2024_separate_b3: valid
    if Current is non-zero; if both are zero/blank, valid with a "not
    required" note unless gross pay is confirmed over the pensionable cap;
    otherwise reference["Is_YTD_Additional_Within_Cap"]."""

    current_amount = _parse_amount(document_fields.get("Current_CPP2_QPP2", ""))
    ytd_amount = _parse_amount(document_fields.get("YTD_CPP2_QPP2", ""))
    entry = {
        "Current": _raw_field(document_fields, "Current_CPP2_QPP2"),
        "YTD": _raw_field(document_fields, "YTD_CPP2_QPP2"),
        "Cap": _format_cap(reference.get("Additional_Cap")),
    }
    if current_amount not in (None, 0.0):
        entry["valid"] = True
    elif ytd_amount in (None, 0.0):
        if reference.get("Is_YTD_Gross_Exceed_Pensionable_Cap") is not True:
            entry["valid"] = True
            entry["note"] = "CPP2/QPP2 not required"
        else:
            entry["valid"] = False
    else:
        entry["valid"] = bool(reference.get("Is_YTD_Additional_Within_Cap"))
    return entry


def _cpp2_not_required_entry(reference: dict) -> dict:
    """Return the fixed "not required" CPP2/QPP2 entry for
    cpp_check_post_2024_cpp2_not_required_b5."""

    return {
        "Current": "0",
        "YTD": "0",
        "Cap": _format_cap(reference.get("Additional_Cap")),
        "valid": True,
        "note": "CPP2/QPP2 not required",
    }
