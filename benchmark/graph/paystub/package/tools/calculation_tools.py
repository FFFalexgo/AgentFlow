"""Deterministic arithmetic-verification tools for paystub calculation-check nodes.

Node agents have no shell/execute tool (excluded from the harness for
security reasons), so these tools expose the two checks directly as
callable functions rather than a CLI script.
"""

import json
import re
from itertools import combinations
from pathlib import Path

import pandas as pd
from langchain_core.tools import tool

__all__ = ["check_calculation_presence", "compare_calculation", "find_summing_subset"]

MAX_SUBSET_ITEMS = 20

VARIABLE_PRESENCE_TOLERANCE = 0
CALCULATION_TOLERANCE = 0.01

# Common OCR misreads: letter <-> digit substitution map
_CONF: dict[str, str] = {
    "O": "0", "o": "0",
    "l": "1", "I": "1",
    "S": "5", "s": "5",
    "B": "8",
}


def check_variables_presence(
    formula: str, ocr_paths: list[str], tolerance: int = VARIABLE_PRESENCE_TOLERANCE
) -> dict:
    """Check that all numeric variables in a formula appear in the document OCR text."""
    formula_clean = re.sub(r"\s*=.*$", "", formula).strip()

    if not formula_clean:
        return {"error": "Empty formula", "formula": formula}

    variables = re.findall(r"\d+(?:\.\d+)?", formula_clean)
    if not variables:
        return {"error": "No numeric variables found in formula", "formula": formula}

    digit_parts: list[str] = []
    for ocr_path in ocr_paths:
        path = Path(ocr_path)
        if not path.exists():
            return {"error": f"OCR file not found: {ocr_path}"}

        try:
            df = pd.read_csv(path, sep="\t", dtype=str, keep_default_na=False)
        except Exception as error:
            return {"error": f"Failed to parse OCR TSV file: {error}"}

        text_col = None
        for candidate in ("text", "Text", "TEXT", "word", "Word"):
            if candidate in df.columns:
                text_col = candidate
                break
        if text_col is None:
            return {"error": f"No text column found in OCR file. Available columns: {list(df.columns)}"}

        for token in df[text_col]:
            corrected = "".join(_CONF.get(c, c) for c in str(token))
            digits = re.sub(r"\D", "", corrected)
            if digits:
                digit_parts.append(digits)

    if not digit_parts:
        return {
            "all_present": False,
            "total_variables": len(variables),
            "missing_count": len(variables),
            "missing_variables": variables,
        }

    merged_digits = " ".join(digit_parts)
    missing: list[str] = []
    for var in variables:
        var_digits = re.sub(r"\D", "", var)
        if var_digits not in merged_digits:
            missing.append(var)

    all_present = len(missing) <= tolerance
    return {
        "all_present": all_present,
        "total_variables": len(variables),
        "missing_count": len(missing),
        "missing_variables": missing,
    }


def calculate_and_compare(formula: str, stated: float, tolerance: float = CALCULATION_TOLERANCE) -> dict:
    """Evaluate a formula and compare the computed result against the stated value."""
    formula_clean = re.sub(r"\s*=.*$", "", formula).strip()

    if not formula_clean:
        return {"calculation": "", "stated": stated, "valid": None}

    if not re.match(r"^[\d+\-*/().\s]+$", formula_clean):
        return {"calculation": formula_clean, "stated": stated, "valid": False}

    try:
        computed_value = round(eval(formula_clean, {"__builtins__": {}}, {}), 2)
    except (ValueError, TypeError, ZeroDivisionError, SyntaxError):
        return {"calculation": formula_clean, "stated": stated, "valid": False}

    # Ghost zero multiplication
    match = re.search(r"([\d.]+)\s*\*\s*([\d.]+)", formula_clean)
    if match:
        x, y = float(match.group(1)), float(match.group(2))
        if x == 0.0 or y == 0.0:
            return {"calculation": "", "stated": stated, "valid": None}

    # Round before comparing: raw float subtraction can put an exact-tolerance
    # gap (e.g. 638.94 - 638.93) a hair above `tolerance` due to binary float error.
    valid = round(abs(computed_value - stated), 2) <= tolerance
    return {
        "calculation": f"{formula_clean} = {computed_value}",
        "stated": stated,
        "valid": valid,
    }


def _to_cents(value: float) -> int:
    """Convert a monetary amount to integer cents, avoiding float drift."""
    return int(round(float(value) * 100))


def find_matching_subset(
    items: list[dict], stated: float, tolerance: float = CALCULATION_TOLERANCE
) -> dict:
    """Find which subset of line items sums to a stated total.

    Deterministic subset search over integer cents. ``items`` is a list of
    ``{"label": str, "value": float}`` candidates. The correct answer for a
    printed total is almost always "all genuine line items summed", so the
    search runs *backward*: it first checks whether the full sum of every item
    matches, then whether dropping exactly one item matches, then two, and so
    on. It returns the first (largest) matching subset -- the intended rows minus
    the few spurious/duplicate/subtotal rows that should be excluded. Working
    from the full sum downward avoids returning a smaller coincidental subset and
    terminates immediately in the common case where the total is every row added.

    The problem reduces to choosing a set of rows to DROP whose values sum to
    ``gap = full_total - target``. Non-zero values are sorted descending so the
    search can prune whole drop-count levels: at level ``k``, the ``k`` largest
    values bound the most that can be dropped and the ``k`` smallest bound the
    least, so levels that cannot possibly reach ``gap`` are skipped. Zero-valued
    items never change a sum, so they are always retained and never dropped.
    """
    if not items:
        return {"found": False, "reason": "No candidate items provided.", "stated": stated}

    non_zero = [it for it in items if _to_cents(it.get("value", 0)) != 0]
    zero = [it for it in items if _to_cents(it.get("value", 0)) == 0]
    if len(non_zero) > MAX_SUBSET_ITEMS:
        return {
            "found": False,
            "reason": f"Too many non-zero items ({len(non_zero)}); max supported is {MAX_SUBSET_ITEMS}.",
            "stated": stated,
        }

    target = _to_cents(stated)
    tol = _to_cents(tolerance)
    # Sort non-zero items by absolute cents descending for effective pruning.
    order = sorted(range(len(non_zero)), key=lambda i: -abs(_to_cents(non_zero[i]["value"])))
    non_zero = [non_zero[i] for i in order]
    values = [_to_cents(it["value"]) for it in non_zero]
    n = len(non_zero)
    full_total = sum(values)
    gap = full_total - target  # cents that must be removed by dropping items

    def _result(dropped_idx: set[int]) -> dict:
        chosen = [non_zero[i] for i in range(n) if i not in dropped_idx] + zero
        return {
            "found": True,
            "subset": [it["label"] for it in chosen],
            "values": [it["value"] for it in chosen],
            "dropped": [non_zero[i]["label"] for i in sorted(dropped_idx)],
            "computed": round(sum(it["value"] for it in chosen), 2),
            "stated": stated,
        }

    # Prefix sums of the sorted-descending magnitudes for level bounds.
    for drop_count in range(n + 1):
        if drop_count == 0:
            if abs(gap) <= tol:
                return _result(set())
            continue
        # Largest possible drop with `drop_count` items = sum of the top `drop_count`;
        # smallest possible = sum of the bottom `drop_count`. If gap is outside both, skip level.
        max_drop = sum(values[:drop_count])
        min_drop = sum(values[n - drop_count:])
        if gap - tol > max_drop or gap + tol < min_drop:
            continue
        for drop in combinations(range(n), drop_count):
            if abs(sum(values[i] for i in drop) - gap) <= tol:
                return _result(set(drop))

    # No non-zero subset matched; the empty subset is valid only for a zero target.
    if abs(target) <= tol:
        return {
            "found": True,
            "subset": [it["label"] for it in zero],
            "values": [it["value"] for it in zero],
            "dropped": [it["label"] for it in non_zero],
            "computed": 0.0,
            "stated": stated,
        }
    return {
        "found": False,
        "reason": "No subset of the provided items sums to the stated total.",
        "stated": stated,
        "non_zero_items": [{"label": it["label"], "value": it["value"]} for it in non_zero],
    }


@tool("check_calculation_presence", parse_docstring=True)
def check_calculation_presence(
    formula: str, ocr_paths: list[str], tolerance: int = VARIABLE_PRESENCE_TOLERANCE
) -> str:
    """Confirm a formula's numeric literals actually appear in the document's OCR text.

    Use this before `compare_calculation` whenever OCR text is available
    for the page(s) being checked. It catches cases where a number in your formula was
    mis-transcribed or never actually printed in the source document.
    Skip calling this tool entirely if no OCR paths are available for the
    relevant page(s).

    Args:
        formula: Arithmetic expression whose numeric literals will be
            checked for OCR presence, e.g. "18.43 * 62.89". Only digits are
            inspected; do not include an "= result" suffix.
        ocr_paths: Absolute OCR TSV file paths for the relevant page(s),
            taken from `page_map` in memory. Pass an empty list if no OCR
            is available (every variable will be reported missing).
        tolerance: Maximum number of formula variables allowed to be
            absent from OCR text and still be considered "all present".
            Defaults to 0 (every variable must be found).

    Returns:
        JSON string with `all_present` (bool), `total_variables`,
        `missing_count`, and `missing_variables`, or an `error` key if the
        OCR files could not be read.
    """

    return json.dumps(
        check_variables_presence(formula, ocr_paths, tolerance),
        ensure_ascii=False,
    )


@tool("compare_calculation", parse_docstring=True)
def compare_calculation(
    formula: str, stated: float, tolerance: float = CALCULATION_TOLERANCE
) -> str:
    """Deterministically evaluate an arithmetic formula and compare it to a stated total.

    Use this instead of doing mental arithmetic whenever you need to
    verify that a document's printed total equals the sum/product of its
    component line items — equality checks only.

    Do NOT use this tool for inequality or cap checks (e.g. "is
    YTD_CPP <= annual cap?"). It only understands `+`, `-`, `*`, `/`,
    parentheses, and decimals; passing `<=`, `>=`, `<`, `>`, or any other
    comparison operator silently truncates the formula at that operator
    and always returns `valid: false`, which can trap you in a retry
    loop. For inequality/cap checks, compare the two numeric values
    directly yourself instead of calling this tool.

    Args:
        formula: Python-style arithmetic expression with no "= result"
            suffix and no thousands-separator commas, e.g. "18.43 * 62.89"
            or "1159.06 + 62.85 + 0.00". Must contain only digits, `+`,
            `-`, `*`, `/`, parentheses, decimals, and whitespace.
        stated: The document's printed total to compare the computed
            result against, as a float.
        tolerance: Maximum allowed absolute difference between the
            computed value and `stated` for the result to be considered
            valid. Defaults to 0.01.

    Returns:
        JSON string with `calculation` (the cleaned formula plus computed
        result), `stated`, and `valid` (true/false, or null for an empty
        formula or a "ghost zero" multiplication).
    """

    return json.dumps(
        calculate_and_compare(formula, stated, tolerance),
        ensure_ascii=False,
    )


@tool("find_summing_subset", parse_docstring=True)
def find_summing_subset(items: list[dict], stated: float, tolerance: float = CALCULATION_TOLERANCE) -> str:
    """Deterministically find which line items sum to a stated total.

    Use this instead of guessing which rows to add together by hand. When a
    document prints a total (e.g. YTD Gross Pay, Total Deductions) and you have a
    list of candidate line items but are unsure which subset the total covers,
    call this tool ONCE with every candidate item; it searches all combinations
    for you and returns the matching subset. Do not call `compare_calculation`
    repeatedly with different hand-built formulas to reverse-engineer the total.

    Args:
        items: Candidate line items, each an object with `label` (str) and
            `value` (number). Include every plausible row from the relevant
            section; zero-valued rows are handled automatically. Strip
            thousands-separator commas from values.
        stated: The document's printed total to match, as a number.
        tolerance: Maximum allowed absolute difference between a subset sum and
            `stated`. Defaults to 0.01.

    Returns:
        JSON string. On success: `found` true, `subset` (matching labels),
        `values`, `computed`, and `stated`. On failure: `found` false with a
        `reason` and the `non_zero_items` considered, so you can re-check which
        rows you passed rather than retrying blindly.
    """

    return json.dumps(
        find_matching_subset(items, stated, tolerance),
        ensure_ascii=False,
    )
