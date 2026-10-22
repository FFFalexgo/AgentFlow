"""Tests for the paystub_standard cap preload hooks.

Run from the repository root:
    python -m pytest benchmark/graph/paystub/package/hooks/test_cap_hooks.py -v

Note: a blank string value (e.g. Province="") does not round-trip through
the Markdown memory format back to "" — `MemoryDocument.from_markdown`
parses an empty bullet value as `None` (see `_parse_scalar` in
executor/middleware/memory.py). Tests that need an absent field omit the
keyword argument entirely instead of passing "".
"""

from pathlib import Path

import cap_hooks as m
from executor.middleware.memory import MemoryStore

RESOURCES = Path(__file__).resolve().parent.parent / "resources"


class _Workspace:
    """Stand-in exposing only the workspace API the cap hooks touch."""

    memory_format = "md"

    def __init__(self, memory_path: Path) -> None:
        self.memory_path = memory_path

    @property
    def memory_store(self):
        return MemoryStore(self.memory_path, format=self.memory_format)

    def list_resources(self) -> list[dict]:
        return [
            {"path": path.name, "size": path.stat().st_size}
            for path in sorted(RESOURCES.glob("*.csv"))
        ]

    def read_resource(self, path: str, limit: int) -> bytes:
        return (RESOURCES / path).read_bytes()[:limit]


def _note(tmp_path: Path, hook_class, node_id: str, heading: str, **fields) -> str:
    """Run one hook over a memory file carrying document_fields and return its note."""

    memory_path = tmp_path / "memory.md"
    values = "\n".join(f"- `{key}`: {value}" for key, value in sorted(fields.items()))
    memory_path.write_text(
        "# Runtime Memory\n\n"
        "## Metadata\n\n"
        "- Memory format: 1.0.0\n"
        "- Execution ID: test\n"
        "- Graph ID: paystub_standard\n\n"
        "## Predefined variables\n\n"
        "### `document_fields`\n\n"
        "Definition: Test fixture.\n\n"
        "Scope: The paystub under review\n\n"
        "Scope kind: Document\n\n"
        "Values:\n\n"
        f"{values}\n\n"
        "## Agent working memory\n",
        encoding="utf-8",
    )
    hook = hook_class(
        node_id=node_id,
        phase="pre_node",
        workspace=_Workspace(memory_path),
        attempt=1,
    )
    memory = hook.attempt().memory
    note_text = memory.append_notes if memory is not None else ""
    return note_text.split(f"### {heading}\n\n", 1)[1].strip()


def _ei_note(tmp_path: Path, **fields) -> str:
    return _note(tmp_path, m.LoadEiCap, "ei_value_pattern_check", "EI_Cap_Reference", **fields)


def _cpp_note(tmp_path: Path, **fields) -> str:
    return _note(tmp_path, m.LoadCppCap, "cpp_value_pattern_check", "CPP/QPP_Cap_Reference", **fields)


_CANNOT_DETERMINE_EI = (
    "Cannot_Be_Determined (re-derive YTD_EI from document_fields/html_table "
    "and compare it yourself against the cap above)"
)


def test_ei_note_carries_only_the_cap(tmp_path):
    assert _ei_note(tmp_path, Pay_Date="20250131") == (
        "CRA_EI_Record_For_2025:\n"
        "- EI_Cap: 1077.48\n"
        f"- Is_YTD_EI_Within_Cap: {_CANNOT_DETERMINE_EI}"
    )


def test_ei_note_without_a_fallback_to_period_start(tmp_path):
    """`_payment_year` only reads Pay_Date; Start_Date/End_Date don't apply."""

    note = _ei_note(tmp_path, Pay_Date="", Start_Date="20241230", End_Date="20250101")
    assert note == (
        "Payment year unavailable; no EI cap was preloaded.\n"
        f"- Is_YTD_EI_Within_Cap: {_CANNOT_DETERMINE_EI}"
    )


def test_ei_note_without_a_year(tmp_path):
    assert _ei_note(tmp_path, Pay_Date="") == (
        "Payment year unavailable; no EI cap was preloaded.\n"
        f"- Is_YTD_EI_Within_Cap: {_CANNOT_DETERMINE_EI}"
    )


def test_ei_note_for_an_unlisted_year(tmp_path):
    assert _ei_note(tmp_path, Pay_Date="21000131") == (
        "EI.csv has no row for 2100; no EI cap was preloaded.\n"
        f"- Is_YTD_EI_Within_Cap: {_CANNOT_DETERMINE_EI}"
    )


def test_ei_within_cap_at_the_boundary_is_true(tmp_path):
    """Regression test: YTD equal to the cap must be valid, not invalid."""

    note = _ei_note(tmp_path, Pay_Date="20241130", YTD_EI="1049.12")
    assert note.endswith("- Is_YTD_EI_Within_Cap: True")


def test_ei_within_cap_when_exceeding_is_false(tmp_path):
    note = _ei_note(tmp_path, Pay_Date="20241130", YTD_EI="2000")
    assert note.endswith("- Is_YTD_EI_Within_Cap: False")


def _cannot_determine(ytd_field: str, fact_key: str) -> str:
    return (
        f"- {fact_key}: Cannot_Be_Determined (re-derive {ytd_field} from "
        "document_fields/html_table and compare it yourself against the "
        "cap above)"
    )


def test_pension_note_outside_quebec_lists_only_cpp(tmp_path):
    assert _cpp_note(tmp_path, Pay_Date="20241130", Province="AB") == (
        "CRA/RQ_Pension_Record_For_2024:\n"
        "- Province: AB\n"
        "- Regime: CPP\n"
        "- CPP_Cap: 3867.50\n"
        "- CPP2_Cap: 188\n"
        "- CPP_Pensionable_Cap: 68500\n"
        "- YTD_Gross_Pay: unavailable\n"
        "- Is_YTD_Gross_Pay_Exceed_CPP_Pensionable_Cap: Cannot_Be_Determined "
        "(re-derive YTD_Gross_Pay from document_fields/html_table and compare "
        "it yourself against the pensionable cap above)\n"
        + _cannot_determine("YTD_CPP_QPP", "Is_YTD_CPP_Within_Cap") + "\n"
        + _cannot_determine("YTD_CPP2_QPP2", "Is_YTD_CPP2_Within_Cap") + "\n"
        + _cannot_determine("YTD_CPP_QPP", "Is_YTD_Combined_CPP_Within_Cap")
    )


def test_pension_note_in_quebec_lists_only_qpp(tmp_path):
    assert _cpp_note(tmp_path, Pay_Date="20241130", Province="QC") == (
        "CRA/RQ_Pension_Record_For_2024:\n"
        "- Province: QC\n"
        "- Regime: QPP\n"
        "- QPP_Cap: 4160.00\n"
        "- QPP2_Cap: 188\n"
        "- QPP_Pensionable_Cap: 68500\n"
        "- YTD_Gross_Pay: unavailable\n"
        "- Is_YTD_Gross_Pay_Exceed_QPP_Pensionable_Cap: Cannot_Be_Determined "
        "(re-derive YTD_Gross_Pay from document_fields/html_table and compare "
        "it yourself against the pensionable cap above)\n"
        + _cannot_determine("YTD_CPP_QPP", "Is_YTD_QPP_Within_Cap") + "\n"
        + _cannot_determine("YTD_CPP2_QPP2", "Is_YTD_QPP2_Within_Cap") + "\n"
        + _cannot_determine("YTD_CPP_QPP", "Is_YTD_Combined_QPP_Within_Cap")
    )


def test_pension_note_without_a_province_marks_the_regime_unconfirmed(tmp_path):
    # Province is omitted (not set to "") because a blank string value does
    # not round-trip through the Markdown memory format back to "" (see
    # module docstring note); omitting the key exercises the same
    # "no Province" code path document_fields.get("Province", "") would hit.
    assert _cpp_note(tmp_path, Pay_Date="20241130") == (
        "CRA/RQ_Pension_Record_For_2024:\n"
        "- Province: Unresolved\n"
        "- Regime: CPP (unconfirmed; derive the regime from html_table "
        "before using these caps)\n"
        "- CPP_Cap: 3867.50\n"
        "- CPP2_Cap: 188\n"
        "- CPP_Pensionable_Cap: 68500\n"
        "- YTD_Gross_Pay: unavailable\n"
        "- Is_YTD_Gross_Pay_Exceed_CPP_Pensionable_Cap: Cannot_Be_Determined "
        "(re-derive YTD_Gross_Pay from document_fields/html_table and compare "
        "it yourself against the pensionable cap above)\n"
        + _cannot_determine("YTD_CPP_QPP", "Is_YTD_CPP_Within_Cap") + "\n"
        + _cannot_determine("YTD_CPP2_QPP2", "Is_YTD_CPP2_Within_Cap") + "\n"
        + _cannot_determine("YTD_CPP_QPP", "Is_YTD_Combined_CPP_Within_Cap")
    )


def test_pension_note_without_a_year(tmp_path):
    assert _cpp_note(tmp_path, Pay_Date="", Province="AB") == (
        "Payment year unavailable; no CPP/QPP caps were preloaded.\n"
        "- YTD_Gross_Pay: unavailable\n"
        "- Is_YTD_Gross_Pay_Exceed_CPP_Pensionable_Cap: Cannot_Be_Determined "
        "(re-derive YTD_Gross_Pay from document_fields/html_table and compare "
        "it yourself against the pensionable cap above)\n"
        + _cannot_determine("YTD_CPP_QPP", "Is_YTD_CPP_Within_Cap") + "\n"
        + _cannot_determine("YTD_CPP2_QPP2", "Is_YTD_CPP2_Within_Cap") + "\n"
        + _cannot_determine("YTD_CPP_QPP", "Is_YTD_Combined_CPP_Within_Cap")
    )


def test_pension_note_for_an_unlisted_year(tmp_path):
    assert _cpp_note(tmp_path, Pay_Date="21001130", Province="AB") == (
        "CRA/RQ_Pension_Record_For_2100:\n"
        "- Province: AB\n"
        "- Regime: CPP\n"
        "- CPP_Cap: not available (CPP.csv has no row for 2100)\n"
        "- CPP2_Cap: not available (CPP2.csv has no row for 2100)\n"
        "- CPP_Pensionable_Cap: not available (CPP.csv has no row for 2100)\n"
        "- YTD_Gross_Pay: unavailable\n"
        "- Is_YTD_Gross_Pay_Exceed_CPP_Pensionable_Cap: Cannot_Be_Determined "
        "(re-derive YTD_Gross_Pay from document_fields/html_table and compare "
        "it yourself against the pensionable cap above)\n"
        + _cannot_determine("YTD_CPP_QPP", "Is_YTD_CPP_Within_Cap") + "\n"
        + _cannot_determine("YTD_CPP2_QPP2", "Is_YTD_CPP2_Within_Cap") + "\n"
        + _cannot_determine("YTD_CPP_QPP", "Is_YTD_Combined_CPP_Within_Cap")
    )


def test_gross_pay_vs_cap_exceeds(tmp_path):
    note = _cpp_note(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_Gross_Pay="90,000.00"
    )
    assert "- YTD_Gross_Pay: 90000.00\n" in note
    assert "- Is_YTD_Gross_Pay_Exceed_CPP_Pensionable_Cap: True" in note


def test_gross_pay_vs_cap_does_not_exceed(tmp_path):
    note = _cpp_note(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_Gross_Pay="65000"
    )
    assert "- YTD_Gross_Pay: 65000.00\n" in note
    assert "- Is_YTD_Gross_Pay_Exceed_CPP_Pensionable_Cap: False" in note


def test_gross_pay_vs_cap_at_the_boundary_does_not_exceed(tmp_path):
    note = _cpp_note(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_Gross_Pay="68500"
    )
    assert "- YTD_Gross_Pay: 68500.00\n" in note
    assert "- Is_YTD_Gross_Pay_Exceed_CPP_Pensionable_Cap: False" in note


def test_gross_pay_vs_cap_non_numerical_cannot_be_determined(tmp_path):
    note = _cpp_note(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_Gross_Pay="N/A"
    )
    assert "- YTD_Gross_Pay: unavailable\n" in note
    assert (
        "- Is_YTD_Gross_Pay_Exceed_CPP_Pensionable_Cap: Cannot_Be_Determined "
        "(re-derive YTD_Gross_Pay from document_fields/html_table and compare "
        "it yourself against the pensionable cap above)"
    ) in note


# -- Regression tests for the YTD-vs-cap "within cap" facts -----------------
#
# These guard the bug this module was extended to fix: a weak model
# comparing "188.00" (YTD) against "188" (Cap) judged the boundary case
# (YTD == Cap, which should be valid) as invalid. Moving the comparison
# into Python removes that failure mode entirely. The EI equivalent is
# covered above by test_ei_within_cap_at_the_boundary_is_true.


def test_base_cpp_within_cap_at_the_boundary_is_true(tmp_path):
    note = _cpp_note(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_CPP_QPP="3867.50"
    )
    assert "- Is_YTD_CPP_Within_Cap: True" in note


def test_base_cpp_within_cap_when_exceeding_is_false(tmp_path):
    note = _cpp_note(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_CPP_QPP="4000"
    )
    assert "- Is_YTD_CPP_Within_Cap: False" in note


def test_base_qpp_within_cap_uses_the_qpp_cap_in_quebec(tmp_path):
    note = _cpp_note(
        tmp_path, Pay_Date="20241130", Province="QC", YTD_CPP_QPP="4160.00"
    )
    assert "- Is_YTD_QPP_Within_Cap: True" in note


def test_cpp2_within_cap_at_the_boundary_is_true(tmp_path):
    """Exact regression case: YTD_CPP2_QPP2 "188.00" equal to Cap "188"."""

    note = _cpp_note(
        tmp_path, Pay_Date="20241130", Province="ON", YTD_CPP2_QPP2="188.00"
    )
    assert "- Is_YTD_CPP2_Within_Cap: True" in note


def test_cpp2_within_cap_when_exceeding_is_false(tmp_path):
    note = _cpp_note(
        tmp_path, Pay_Date="20241130", Province="ON", YTD_CPP2_QPP2="200"
    )
    assert "- Is_YTD_CPP2_Within_Cap: False" in note


def test_cpp2_within_cap_without_a_cap_is_cannot_be_determined(tmp_path):
    note = _cpp_note(
        tmp_path, Pay_Date="21001130", Province="ON", YTD_CPP2_QPP2="188.00"
    )
    assert _cannot_determine("YTD_CPP2_QPP2", "Is_YTD_CPP2_Within_Cap") in note


def test_combined_cpp_within_cap_at_the_boundary_is_true(tmp_path):
    """Combined cap is Cap_CPP (3867.50) + Cap_CPP2 (188) = 4055.50."""

    note = _cpp_note(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_CPP_QPP="4055.50"
    )
    assert "- Is_YTD_Combined_CPP_Within_Cap: True" in note


def test_combined_cpp_within_cap_when_exceeding_is_false(tmp_path):
    note = _cpp_note(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_CPP_QPP="5000"
    )
    assert "- Is_YTD_Combined_CPP_Within_Cap: False" in note
