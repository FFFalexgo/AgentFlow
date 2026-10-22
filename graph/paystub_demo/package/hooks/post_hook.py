"""Post-run hook for paystub_standard: result assembly, validation, and persistence."""

import json
import logging
import re
from pathlib import Path

from executor.hook.hook import GraphHook, Hook, HookError, HookResult

logger = logging.getLogger(__name__)


# Full result schema: each rule maps to {"verification": {...}, "rule": str}.
# A field spec is either a Python type (leaf value) or a dict of nested specs.
# Use a tuple of types to allow multiple valid types for a field.

_EXPECTED_FIELD_SPEC = {"present": bool, "value": str, "valid": bool}

_CALCULATION_VERIFICATION = {
    "calculation": str,
    "stated": str,
    "valid": (bool, type(None)),
    "_sources": dict,
}

_DYNAMIC_RULE_FIXED_KEYS: dict[str, set[str]] = {
    "Numerical_Fields": {"_sources"},
    "CPP": {"Province", "Pay_Date", "YTD_Gross_Pay", "_sources"},
}

SCHEMA: dict[str, dict] = {
    "Expected_Fields": {
        "verification": {
            "Current_CPP_QPP": _EXPECTED_FIELD_SPEC,
            "Current_EI": _EXPECTED_FIELD_SPEC,
            "Current_Regular_Pay": _EXPECTED_FIELD_SPEC,
            "Employer_Name": _EXPECTED_FIELD_SPEC,
            "Pay_Date": _EXPECTED_FIELD_SPEC,
            "YTD_CPP_QPP": _EXPECTED_FIELD_SPEC,
            "YTD_EI": _EXPECTED_FIELD_SPEC,
            "YTD_Regular_Pay": _EXPECTED_FIELD_SPEC,
            "_sources": dict,
        },
        "rule": str,
    },
    "Numerical_Fields": {
        "verification": dict,
        "rule": str,
    },
    "Current_Base_Pay": {"verification": _CALCULATION_VERIFICATION, "rule": str},
    "Current_Gross_Pay": {"verification": _CALCULATION_VERIFICATION, "rule": str},
    "YTD_Gross_Pay": {"verification": _CALCULATION_VERIFICATION, "rule": str},
    "Current_Total_Deductions": {"verification": _CALCULATION_VERIFICATION, "rule": str},
    "YTD_Total_Deductions": {"verification": _CALCULATION_VERIFICATION, "rule": str},
    "Current_Net_Pay": {"verification": _CALCULATION_VERIFICATION, "rule": str},
    "YTD_Net_Pay": {"verification": _CALCULATION_VERIFICATION, "rule": str},
    "EI": {
        "verification": {
            "Pay_Date": str,
            "EI": {"Current": str, "YTD": str, "Cap": str, "valid": bool},
            "_sources": dict,
        },
        "rule": str,
    },
    "CPP": {
        "verification": {
            "Province": str,
            "Pay_Date": str,
            "YTD_Gross_Pay": str,
            "_sources": dict,
        },
        "rule": str,
    },
}

RULE_KEYS = tuple(SCHEMA)

# node_id → output key for assembling the final result from node history.
NODE_RESULT_KEYS: dict[str, str] = {
    "current_base_pay_check": "Current_Base_Pay",
    "current_gross_pay_check": "Current_Gross_Pay",
    "ytd_gross_pay_check": "YTD_Gross_Pay",
    # Only one of these two mutually-exclusive branch nodes runs per execution.
    "current_total_deductions_calc": "Current_Total_Deductions",
    "current_total_deductions_skip": "Current_Total_Deductions",
    # Only one of these two mutually-exclusive branch nodes runs per execution.
    "ytd_total_deductions_calc": "YTD_Total_Deductions",
    "ytd_total_deductions_skip": "YTD_Total_Deductions",
    "current_net_pay_check": "Current_Net_Pay",
    # Only one of these two mutually-exclusive branch nodes runs per execution.
    "ytd_net_pay_calc": "YTD_Net_Pay",
    "ytd_net_pay_skip": "YTD_Net_Pay",
    "expected_fields_check": "Expected_Fields",
    "numerical_fields_check": "Numerical_Fields",
    # Only one of these three mutually-exclusive EI branch nodes runs per execution.
    "ei_check_current_nonzero": "EI",
    "ei_check_current_and_ytd_zero": "EI",
    "ei_check_current_zero_and_ytd_nonzero": "EI",
    # Each EI branch has its own cpp_check copy; only one runs per execution.
    "cpp_check_current_nonzero": "CPP",
    "cpp_check_current_and_ytd_zero": "CPP",
    "cpp_check_current_zero_and_ytd_nonzero": "CPP",
}


class PostRunHook(GraphHook):
    """Validate the final result structure and persist it.

    One graph execution = one document = one result JSON.
    """

    def attempt(self) -> HookResult:
        output_dir = _parse_result_dir(self.workspace.request_record)

        result_json = _extract_results_from_history(self.workspace.history, self.workspace.graph)

        errors = _validate_result_structure(result_json)
        if errors:
            return HookResult(
                summary=(
                    f"Result validation FAILED: {'; '.join(errors)}"
                ),
            )

        output_path = _save_result(output_dir, self.workspace.request_record, result_json)

        return HookResult(
            summary=(
                f"Result validation PASSED. All {len(RULE_KEYS)} rule keys "
                f"present with correct structure. Saved to {output_path}"
            ),
        )


def _parse_result_dir(request_record: dict) -> Path:
    """Extract result_dir from request text JSON."""
    request_text = request_record.get("text", "").strip()
    if not request_text:
        raise HookError("Request text is empty; cannot determine result_dir.")
    try:
        parsed = json.loads(request_text)
    except json.JSONDecodeError as e:
        raise HookError(f"Cannot parse request text as JSON: {e}") from e
    result_dir = parsed.get("result_dir")
    if not isinstance(result_dir, str) or not result_dir.strip():
        raise HookError("result_dir is missing or empty in request text.")
    return Path(result_dir.strip())


def _extract_results_from_history(history, graph) -> dict:
    """Assemble rule results from completed node history entries.

    Each node's structured_result (guaranteed by output_schema) is used directly.
    Multiple node_ids may share a result_key when they are mutually-exclusive
    branch nodes (only one of them completes per execution).
    """
    node_ids_by_key: dict[str, list[str]] = {}
    for node_id, result_key in NODE_RESULT_KEYS.items():
        node_ids_by_key.setdefault(result_key, []).append(node_id)

    result: dict = {}
    for result_key, node_ids in node_ids_by_key.items():
        completed_node_id = None
        completed = []
        for node_id in node_ids:
            completed = [
                e for e in history.entries
                if e["node_id"] == node_id and e["status"] == "completed"
            ]
            if completed:
                completed_node_id = node_id
                break
        if not completed:
            logger.warning(
                "No completed entry for any of %s; skipping %s",
                node_ids,
                result_key,
            )
            continue

        node_result = completed[-1].get("result", {})
        structured = node_result.get("structured_result")
        if not isinstance(structured, dict):
            logger.warning(
                "No structured_result for node %s; skipping %s",
                completed_node_id,
                result_key,
            )
            continue

        _restore_nullable_fields(structured, graph.output_schema(completed_node_id))
        _restore_skip_verdict(structured, graph.output_schema(completed_node_id))
        result[result_key] = _normalize_sources(structured)
    return result


def _restore_nullable_fields(structured: dict, schema: dict | None) -> None:
    """Re-insert required verification fields dropped by the executor's exclude_none dump.

    A required field whose schema type includes "null" (e.g. `valid` on the
    calculation-check nodes) disappears entirely when the agent legitimately
    returns null, because runtime.py serializes results with exclude_none.
    """
    if not schema:
        return
    verification_schema = schema.get("properties", {}).get("verification")
    verification = structured.get("verification")
    if not isinstance(verification_schema, dict) or not isinstance(verification, dict):
        return
    props = verification_schema.get("properties", {})
    for name in verification_schema.get("required", []):
        prop_type = props.get(name, {}).get("type")
        if isinstance(prop_type, list) and "null" in prop_type:
            verification.setdefault(name, None)


def _restore_skip_verdict(structured: dict, schema: dict | None) -> None:
    """Supply the null verdict for a branch node whose schema omits `valid`.

    A skip branch declares no `valid` field precisely so the agent cannot return a
    verdict there; reaching the branch is itself the decision. The assembled result
    still carries the field, as `null`.
    """
    if not schema:
        return
    verification_schema = schema.get("properties", {}).get("verification")
    verification = structured.get("verification")
    if not isinstance(verification_schema, dict) or not isinstance(verification, dict):
        return
    if "valid" not in verification_schema.get("properties", {}):
        verification.setdefault("valid", None)


def _normalize_sources(entry: dict) -> dict:
    """Rename *sources → _sources inside verification (overlay uses * to avoid Pydantic _ restriction)."""
    verification = entry.get("verification")
    if isinstance(verification, dict) and "*sources" in verification:
        verification["_sources"] = verification.pop("*sources")
    return entry


def _validate_result_structure(result: dict) -> list[str]:
    """Check that the result matches SCHEMA: rule keys, verification, and shape."""
    errors: list[str] = []

    for rule_key, rule_spec in SCHEMA.items():
        if rule_key not in result:
            errors.append(f"Missing rule key: {rule_key}")
            continue
        entry = result[rule_key]
        if not isinstance(entry, dict):
            errors.append(f"{rule_key} must be a dict")
            continue

        if not isinstance(entry.get("rule"), str):
            errors.append(f"{rule_key}.rule must be a str")

        verification = entry.get("verification")
        verification_spec = rule_spec["verification"]

        # When spec is a bare type, only check isinstance (no field iteration).
        if isinstance(verification_spec, type):
            if not isinstance(verification, verification_spec):
                errors.append(f"{rule_key}.verification must be a {verification_spec.__name__}")
            continue

        if not isinstance(verification, dict):
            errors.append(f"{rule_key}.verification must be a dict")
            continue

        for field, field_spec in verification_spec.items():
            if field not in verification:
                errors.append(f"{rule_key}.verification missing key: {field}")
                continue
            errors.extend(
                _check_field(
                    f"{rule_key}.verification.{field}",
                    verification[field],
                    field_spec,
                )
            )

    extra = set(result.keys()) - set(SCHEMA.keys())
    if extra:
        errors.append(f"Unexpected keys: {', '.join(sorted(extra))}")

    # Custom validation for Numerical_Fields dynamic key-value pairs.
    numerical_entry = result.get("Numerical_Fields")
    if isinstance(numerical_entry, dict) and isinstance(numerical_entry.get("verification"), dict):
        errors.extend(_validate_numerical_dynamic_fields(numerical_entry["verification"]))

    # Custom validation for CPP dynamic pension plan fields.
    cpp_entry = result.get("CPP")
    if isinstance(cpp_entry, dict) and isinstance(cpp_entry.get("verification"), dict):
        errors.extend(_validate_cpp_dynamic_fields(cpp_entry["verification"]))

    return errors

def _validate_numerical_dynamic_fields(verification: dict) -> list[str]:
    """Validate dynamic key-value pairs in Numerical_Fields.verification.

    Keys not in the fixed set (_sources) are field entries. Each value must be str.
    Zero dynamic keys is valid. _sources is optional but must be dict if present.
    """
    errors: list[str] = []
    if "_sources" in verification and not isinstance(verification["_sources"], dict):
        errors.append("Numerical_Fields.verification._sources must be dict")
    for key in verification:
        if key in _DYNAMIC_RULE_FIXED_KEYS["Numerical_Fields"]:
            continue
        if not isinstance(verification[key], str):
            errors.append(f"Numerical_Fields.verification.{key} must be str")
    return errors


def _validate_cpp_dynamic_fields(verification: dict) -> list[str]:
    """Validate dynamic pension plan fields in CPP.verification.

    Fields not in the fixed set (Province, Pay_Date, YTD_Gross_Pay, _sources)
    are pension plan entries (CPP, CPP2, QPP, QPP2, etc.). Each must be a dict
    with {Current: str, YTD: str, Cap: str, valid: bool}; note: str is optional.
    """
    errors: list[str] = []
    dynamic_keys = [k for k in verification if k not in _DYNAMIC_RULE_FIXED_KEYS["CPP"]]

    if not dynamic_keys:
        errors.append("CPP.verification must have at least one pension plan field")
        return errors

    for key in dynamic_keys:
        path = f"CPP.verification.{key}"
        val = verification[key]
        if not isinstance(val, dict):
            errors.append(f"{path} must be a dict")
            continue
        for req_field, req_type in (("Current", str), ("YTD", str), ("Cap", str), ("valid", bool)):
            if req_field not in val:
                errors.append(f"{path} missing key: {req_field}")
            elif not isinstance(val[req_field], req_type):
                errors.append(f"{path}.{req_field} must be {req_type.__name__}")
        if "note" in val and not isinstance(val["note"], str):
            errors.append(f"{path}.note must be str")

    return errors


def _check_field(path: str, value: object, spec: dict | type | tuple) -> list[str]:
    """A dict spec validates nested keys and their specs; a type or tuple of types
    validates the value's Python type."""
    if isinstance(spec, dict):
        if not isinstance(value, dict):
            return [f"{path} must be a dict"]
        errors: list[str] = []
        for key, sub_spec in spec.items():
            if key not in value:
                errors.append(f"{path} missing key: {key}")
                continue
            errors.extend(_check_field(f"{path}.{key}", value[key], sub_spec))
        return errors
    if isinstance(spec, tuple):
        if not isinstance(value, spec):
            names = "/".join(t.__name__ for t in spec)
            return [f"{path} must be {names}"]
        return []
    if not isinstance(value, spec):
        return [f"{path} must be {spec.__name__}"]
    return []


def _save_result(output_dir: Path, request: dict, result: dict) -> Path:
    """Persist validated result to the standard output location."""
    documents = request.get("documents", [])
    if not documents:
        raise ValueError("Cannot save result: no documents in request.")
    first_name = documents[0]["name"]
    base_name = re.sub(r"_masked$", "", Path(first_name).stem)
    output_path = output_dir / f"{base_name}_ver.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return output_path
