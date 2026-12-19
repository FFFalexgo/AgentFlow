"""Tests for the paystub_standard cap preload hooks.

Run from the repository root:
    python -m pytest benchmark/graph/paystub/package/hooks/test_cap_hooks.py -v

Note: a blank string value (e.g. Province="") does not round-trip through
the Markdown memory format back to "" — `MemoryDocument.from_markdown`
parses an empty bullet value as `None` (see `_parse_scalar` in
executor/middleware/memory.py). Tests that need an absent field omit the
keyword argument entirely instead of passing "".

A numeric-looking string with trailing zeros (e.g. "0.00") also does not
round-trip verbatim through the Markdown format — `_parse_scalar` coerces
it to a Python float (0.0), which loses the trailing zero when rendered
back to a string ("0.0"). This does not affect production, where
document_fields values live in the "json" memory format as plain strings,
never passed through `_parse_scalar` (confirmed by a full ExecutionWorkspace
run). Tests of the "present zero is preserved, not blanked" rule use a
whole-number string (e.g. "0") instead, which round-trips exactly.
"""


import json
from pathlib import Path

import cap_hooks as m
from executor.graph import PolicyGraph
from executor.hook import HookExecutor
from executor.middleware.memory import MemoryDocumentUpdate, MemoryStore, MemoryVariableUpdate
from executor.request import RunRequest
from executor.workspace import ExecutionWorkspace

PACKAGE_DIR = Path(__file__).resolve().parent.parent
RESOURCES = PACKAGE_DIR / "resources"
_OVERLAY = json.loads((PACKAGE_DIR / "overlay.json").read_text(encoding="utf-8"))


class _Graph:
    """Stand-in exposing only output_schema(), read from the real overlay.json
    so ProcessEiCheckHook tests stay in sync with each node's actual contract."""

    def output_schema(self, node_id: str) -> dict:
        return _OVERLAY["nodes"][node_id]["output_schema"]


class _Workspace:
    """Stand-in exposing only the workspace API the cap hooks touch."""

    memory_format = "md"
    graph = _Graph()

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


def _memory_path(tmp_path: Path, **fields) -> Path:
    """Write one memory.md fixture carrying document_fields and return its path."""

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
        "Type: dict\n\n"
        "Values:\n\n"
        f"{values}\n\n"
        "## Agent working memory\n",
        encoding="utf-8",
    )
    return memory_path


def _memory_path_with_ei_cap_reference(
    tmp_path: Path, document_fields: dict, ei_cap_reference: dict
) -> Path:
    """Write one memory.md fixture carrying both document_fields and
    ei_cap_reference (as ProcessEiCheckHook expects after DecideEiPatternHook
    has already run) and return its path."""

    def render(value: object) -> str:
        # `_parse_scalar` (executor/middleware/memory.py) only matches the
        # lowercase literals "true"/"false"/"null"; Python's str(True) ==
        # "True" and str(None) == "None" would otherwise silently round-trip
        # as unparsed strings — "None" in particular is truthy via bool(),
        # which would mask a real valid=False bug as valid=True.
        if value is None:
            return "null"
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    def bullets(fields: dict) -> str:
        return "\n".join(f"- `{key}`: {render(value)}" for key, value in sorted(fields.items()))

    memory_path = tmp_path / "memory.md"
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
        "Type: dict\n\n"
        "Values:\n\n"
        f"{bullets(document_fields)}\n\n"
        "### `ei_cap_reference`\n\n"
        "Definition: Test fixture.\n\n"
        "Scope: The paystub under review\n\n"
        "Scope kind: Document\n\n"
        "Type: dict\n\n"
        "Values:\n\n"
        f"{bullets(ei_cap_reference)}\n\n"
        "## Agent working memory\n",
        encoding="utf-8",
    )
    return memory_path


def _ei_check(tmp_path: Path, node_id: str, document_fields: dict, ei_cap_reference: dict) -> dict:
    """Run ProcessEiCheckHook for one node_id and return its structured_result."""

    memory_path = _memory_path_with_ei_cap_reference(tmp_path, document_fields, ei_cap_reference)
    hook = m.ProcessEiCheckHook(
        node_id=node_id,
        phase="pre_node",
        workspace=_Workspace(memory_path),
        attempt=1,
    )
    return hook.attempt().structured_result.model_dump()


def _reference(tmp_path: Path, hook_class, node_id: str, var_name: str, **fields) -> dict:
    """Run one hook over a memory file carrying document_fields and return the
    value it wrote to the named predefined variable."""

    hook = hook_class(
        node_id=node_id,
        phase="pre_node",
        workspace=_Workspace(_memory_path(tmp_path, **fields)),
        attempt=1,
    )
    return hook.attempt().memory.predefined_variable_updates[var_name].value


def _ei_reference(tmp_path: Path, **fields) -> dict:
    return _reference(
        tmp_path, m.DecideEiPatternHook, "ei_value_pattern_check", "ei_cap_reference", **fields
    )


def _ei_decision(tmp_path: Path, **fields) -> str | None:
    """Run DecideEiPatternHook and return the branch it selected for ei_value_pattern_check."""

    hook = m.DecideEiPatternHook(
        node_id="ei_value_pattern_check",
        phase="pre_node",
        workspace=_Workspace(_memory_path(tmp_path, **fields)),
        attempt=1,
    )
    return hook.attempt().decision


def test_ei_decision_is_current_nonzero(tmp_path):
    assert _ei_decision(tmp_path, Current_EI="67.54", YTD_EI="202.62") == "current_nonzero"


def test_ei_decision_is_current_and_ytd_zero_when_both_absent(tmp_path):
    assert _ei_decision(tmp_path) == "current_and_ytd_zero"


def test_ei_decision_is_current_and_ytd_zero_when_both_zero(tmp_path):
    assert _ei_decision(tmp_path, Current_EI="0.00", YTD_EI="0") == "current_and_ytd_zero"


def test_ei_decision_is_current_zero_and_ytd_nonzero(tmp_path):
    assert _ei_decision(tmp_path, YTD_EI="1049.12") == "current_zero_and_ytd_nonzero"


def _cpp_reference(tmp_path: Path, **fields) -> dict:
    return _reference(
        tmp_path,
        m.DecideCppPatternHook,
        "cpp_value_pattern_check",
        "cpp_qpp_cap_reference",
        **fields,
    )


def _cpp_decision(tmp_path: Path, **fields) -> str | None:
    """Run DecideCppPatternHook and return the branch it selected for cpp_value_pattern_check."""

    hook = m.DecideCppPatternHook(
        node_id="cpp_value_pattern_check",
        phase="pre_node",
        workspace=_Workspace(_memory_path(tmp_path, **fields)),
        attempt=1,
    )
    return hook.attempt().decision


def test_cpp_decision_is_no_pension_row_when_all_fields_are_absent(tmp_path):
    assert _cpp_decision(tmp_path, Pay_Date="20241130", Province="AB") == "no_pension_row"


def test_cpp_decision_is_pre_2024(tmp_path):
    assert (
        _cpp_decision(
            tmp_path, Pay_Date="20230101", Province="AB", Current_CPP_QPP="150.00", YTD_CPP_QPP="1500.00"
        )
        == "pre_2024"
    )


def test_cpp_decision_is_post_2024_separate_when_cpp2_label_is_present(tmp_path):
    assert (
        _cpp_decision(
            tmp_path,
            Pay_Date="20241130",
            Province="AB",
            Current_CPP_QPP="150.00",
            YTD_CPP_QPP="1500.00",
            CPP2_QPP2_Label="CPP Second Contrib. EE",
        )
        == "post_2024_separate"
    )


def test_cpp_decision_is_post_2024_combined_when_gross_pay_exceeds_cap(tmp_path):
    assert (
        _cpp_decision(
            tmp_path,
            Pay_Date="20241130",
            Province="AB",
            Current_CPP_QPP="150.00",
            YTD_CPP_QPP="1500.00",
            YTD_Gross_Pay="90,000.00",
        )
        == "post_2024_combined"
    )


def test_cpp_decision_is_post_2024_cpp2_not_required_when_gross_pay_does_not_exceed_cap(tmp_path):
    assert (
        _cpp_decision(
            tmp_path,
            Pay_Date="20241130",
            Province="AB",
            Current_CPP_QPP="150.00",
            YTD_CPP_QPP="1500.00",
            YTD_Gross_Pay="65000",
        )
        == "post_2024_cpp2_not_required"
    )


def test_cpp_decision_is_post_2024_cpp2_not_required_when_gross_pay_cannot_be_determined(tmp_path):
    assert (
        _cpp_decision(
            tmp_path,
            Pay_Date="20241130",
            Province="AB",
            Current_CPP_QPP="150.00",
            YTD_CPP_QPP="1500.00",
            YTD_Gross_Pay="N/A",
        )
        == "post_2024_cpp2_not_required"
    )


def test_ei_reference_carries_only_the_cap(tmp_path):
    assert _ei_reference(tmp_path, Pay_Date="20250131") == {
        "Year": 2025,
        "Base_Cap": 1077.48,
        "Is_YTD_Base_Within_Cap": None,
    }


def test_ei_reference_without_a_fallback_to_period_start(tmp_path):
    """`_payment_year` only reads Pay_Date; Start_Date/End_Date don't apply."""

    reference = _ei_reference(tmp_path, Pay_Date="", Start_Date="20241230", End_Date="20250101")
    assert reference == {"Year": None, "Base_Cap": None, "Is_YTD_Base_Within_Cap": None}


def test_ei_reference_without_a_year(tmp_path):
    assert _ei_reference(tmp_path, Pay_Date="") == {
        "Year": None,
        "Base_Cap": None,
        "Is_YTD_Base_Within_Cap": None,
    }


def test_ei_reference_for_an_unlisted_year(tmp_path):
    assert _ei_reference(tmp_path, Pay_Date="21000131") == {
        "Year": 2100,
        "Base_Cap": None,
        "Is_YTD_Base_Within_Cap": None,
    }


def test_ei_within_cap_at_the_boundary_is_true(tmp_path):
    """Regression test: YTD equal to the cap must be valid, not invalid."""

    reference = _ei_reference(tmp_path, Pay_Date="20241130", YTD_EI="1049.12")
    assert reference["Is_YTD_Base_Within_Cap"] is True


def test_ei_within_cap_when_exceeding_is_false(tmp_path):
    reference = _ei_reference(tmp_path, Pay_Date="20241130", YTD_EI="2000")
    assert reference["Is_YTD_Base_Within_Cap"] is False


def test_pension_reference_outside_quebec_uses_cpp(tmp_path):
    assert _cpp_reference(tmp_path, Pay_Date="20241130", Province="AB") == {
        "Year": 2024,
        "Regime": "CPP",
        "Regime_Confirmed": True,
        "Base_Cap": 3867.5,
        "Additional_Cap": 188.0,
        "Pensionable_Cap": 68500.0,
        "Is_YTD_Gross_Exceed_Pensionable_Cap": None,
        "Is_YTD_Base_Within_Cap": None,
        "Is_YTD_Additional_Within_Cap": None,
        "Is_YTD_Combined_Within_Cap": None,
    }


def test_pension_reference_in_quebec_uses_qpp(tmp_path):
    assert _cpp_reference(tmp_path, Pay_Date="20241130", Province="QC") == {
        "Year": 2024,
        "Regime": "QPP",
        "Regime_Confirmed": True,
        "Base_Cap": 4160.0,
        "Additional_Cap": 188.0,
        "Pensionable_Cap": 68500.0,
        "Is_YTD_Gross_Exceed_Pensionable_Cap": None,
        "Is_YTD_Base_Within_Cap": None,
        "Is_YTD_Additional_Within_Cap": None,
        "Is_YTD_Combined_Within_Cap": None,
    }


def test_pension_reference_without_a_province_marks_the_regime_unconfirmed(tmp_path):
    # Province is omitted (not set to "") because a blank string value does
    # not round-trip through the Markdown memory format back to "" (see
    # module docstring note); omitting the key exercises the same
    # "no Province" code path document_fields.get("Province", "") would hit.
    reference = _cpp_reference(tmp_path, Pay_Date="20241130")
    assert reference["Regime"] == "CPP"
    assert reference["Regime_Confirmed"] is False


def test_pension_reference_without_a_year(tmp_path):
    assert _cpp_reference(tmp_path, Pay_Date="", Province="AB") == {
        "Year": None,
        "Regime": "CPP",
        "Regime_Confirmed": True,
        "Base_Cap": None,
        "Additional_Cap": None,
        "Pensionable_Cap": None,
        "Is_YTD_Gross_Exceed_Pensionable_Cap": None,
        "Is_YTD_Base_Within_Cap": None,
        "Is_YTD_Additional_Within_Cap": None,
        "Is_YTD_Combined_Within_Cap": None,
    }


def test_pension_reference_for_an_unlisted_year(tmp_path):
    assert _cpp_reference(tmp_path, Pay_Date="21001130", Province="AB") == {
        "Year": 2100,
        "Regime": "CPP",
        "Regime_Confirmed": True,
        "Base_Cap": None,
        "Additional_Cap": None,
        "Pensionable_Cap": None,
        "Is_YTD_Gross_Exceed_Pensionable_Cap": None,
        "Is_YTD_Base_Within_Cap": None,
        "Is_YTD_Additional_Within_Cap": None,
        "Is_YTD_Combined_Within_Cap": None,
    }


def test_gross_pay_vs_cap_exceeds(tmp_path):
    reference = _cpp_reference(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_Gross_Pay="90,000.00"
    )
    assert reference["Is_YTD_Gross_Exceed_Pensionable_Cap"] is True


def test_gross_pay_vs_cap_does_not_exceed(tmp_path):
    reference = _cpp_reference(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_Gross_Pay="65000"
    )
    assert reference["Is_YTD_Gross_Exceed_Pensionable_Cap"] is False


def test_gross_pay_vs_cap_at_the_boundary_does_not_exceed(tmp_path):
    reference = _cpp_reference(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_Gross_Pay="68500"
    )
    assert reference["Is_YTD_Gross_Exceed_Pensionable_Cap"] is False


def test_gross_pay_vs_cap_non_numerical_cannot_be_determined(tmp_path):
    reference = _cpp_reference(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_Gross_Pay="N/A"
    )
    assert reference["Is_YTD_Gross_Exceed_Pensionable_Cap"] is None


# -- Regression tests for the YTD-vs-cap "within cap" facts -----------------
#
# These guard the bug this module was extended to fix: a weak model
# comparing "188.00" (YTD) against "188" (Cap) judged the boundary case
# (YTD == Cap, which should be valid) as invalid. Moving the comparison
# into Python removes that failure mode entirely. The EI equivalent is
# covered above by test_ei_within_cap_at_the_boundary_is_true.


def test_base_cpp_within_cap_at_the_boundary_is_true(tmp_path):
    reference = _cpp_reference(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_CPP_QPP="3867.50"
    )
    assert reference["Is_YTD_Base_Within_Cap"] is True


def test_base_cpp_within_cap_when_exceeding_is_false(tmp_path):
    reference = _cpp_reference(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_CPP_QPP="4000"
    )
    assert reference["Is_YTD_Base_Within_Cap"] is False


def test_base_qpp_within_cap_uses_the_qpp_cap_in_quebec(tmp_path):
    reference = _cpp_reference(
        tmp_path, Pay_Date="20241130", Province="QC", YTD_CPP_QPP="4160.00"
    )
    assert reference["Is_YTD_Base_Within_Cap"] is True


def test_additional_within_cap_at_the_boundary_is_true(tmp_path):
    """Exact regression case: YTD_CPP2_QPP2 "188.00" equal to Cap "188"."""

    reference = _cpp_reference(
        tmp_path, Pay_Date="20241130", Province="ON", YTD_CPP2_QPP2="188.00"
    )
    assert reference["Is_YTD_Additional_Within_Cap"] is True


def test_additional_within_cap_when_exceeding_is_false(tmp_path):
    reference = _cpp_reference(
        tmp_path, Pay_Date="20241130", Province="ON", YTD_CPP2_QPP2="200"
    )
    assert reference["Is_YTD_Additional_Within_Cap"] is False


def test_additional_within_cap_without_a_cap_is_none(tmp_path):
    reference = _cpp_reference(
        tmp_path, Pay_Date="21001130", Province="ON", YTD_CPP2_QPP2="188.00"
    )
    assert reference["Is_YTD_Additional_Within_Cap"] is None


def test_combined_within_cap_at_the_boundary_is_true(tmp_path):
    """Combined cap is Base_Cap (3867.50) + Additional_Cap (188) = 4055.50."""

    reference = _cpp_reference(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_CPP_QPP="4055.50"
    )
    assert reference["Is_YTD_Combined_Within_Cap"] is True


def test_combined_within_cap_when_exceeding_is_false(tmp_path):
    reference = _cpp_reference(
        tmp_path, Pay_Date="20241130", Province="AB", YTD_CPP_QPP="5000"
    )
    assert reference["Is_YTD_Combined_Within_Cap"] is False


# -- ProcessEiCheckHook: the 3 no_llm ei_check_* process nodes --------------


def test_ei_check_current_nonzero_is_always_valid(tmp_path):
    """ei_check_current_nonzero_b1: valid is always true, Cap is audit-only."""

    result = _ei_check(
        tmp_path,
        "ei_check_current_nonzero_b1",
        document_fields={"Pay_Date": "20250314", "Current_EI": "67.54", "YTD_EI": "202.62"},
        ei_cap_reference={"Year": 2025, "Base_Cap": 1077.48, "Is_YTD_Base_Within_Cap": None},
    )
    assert result == {
        "verification": {
            "Pay_Date": "20250314",
            "EI": {"Current": "67.54", "YTD": "202.62", "Cap": "1077.48", "valid": True},
            "sources": {"Pay_Date": "20250314", "Current_EI": "67.54", "YTD_EI": "202.62"},
        },
        "rule": m.EI_RULE,
    }


def test_ei_check_current_nonzero_is_valid_even_without_a_cap_row(tmp_path):
    result = _ei_check(
        tmp_path,
        "ei_check_current_nonzero_b1",
        document_fields={"Pay_Date": "21001130", "Current_EI": "44.15", "YTD_EI": "44.15"},
        ei_cap_reference={"Year": 2100, "Base_Cap": None, "Is_YTD_Base_Within_Cap": None},
    )
    assert result["verification"]["EI"] == {
        "Current": "44.15",
        "YTD": "44.15",
        "Cap": "",
        "valid": True,
    }


def test_ei_check_current_and_ytd_zero_is_always_invalid(tmp_path):
    """ei_check_current_and_ytd_zero_b2: valid is always false, Cap is audit-only."""

    result = _ei_check(
        tmp_path,
        "ei_check_current_and_ytd_zero_b2",
        document_fields={"Pay_Date": "20250314"},
        ei_cap_reference={"Year": 2025, "Base_Cap": 1077.48, "Is_YTD_Base_Within_Cap": None},
    )
    assert result["verification"]["EI"] == {
        "Current": "",
        "YTD": "",
        "Cap": "1077.48",
        "valid": False,
    }


def test_ei_check_current_and_ytd_zero_preserves_a_present_zero(tmp_path):
    """A present zero is copied verbatim, never blanked, per the node's rule
    ("never substitute \"\" for a present \"0\""). Uses "0" rather than
    "0.00" to avoid the Markdown-fixture trailing-zero quirk noted in the
    module docstring; production's "json" memory format is unaffected."""

    result = _ei_check(
        tmp_path,
        "ei_check_current_and_ytd_zero_b2",
        document_fields={"Pay_Date": "20250314", "Current_EI": "0", "YTD_EI": "0"},
        ei_cap_reference={"Year": 2025, "Base_Cap": 1077.48, "Is_YTD_Base_Within_Cap": None},
    )
    assert result["verification"]["EI"]["Current"] == "0"
    assert result["verification"]["EI"]["YTD"] == "0"


def test_ei_check_zero_and_ytd_nonzero_reads_within_cap_fact_true(tmp_path):
    """ei_check_current_zero_and_ytd_nonzero_b3 reads the preloaded fact
    instead of comparing the numbers itself."""

    result = _ei_check(
        tmp_path,
        "ei_check_current_zero_and_ytd_nonzero_b3",
        document_fields={"Pay_Date": "20241130", "YTD_EI": "1049.12"},
        ei_cap_reference={"Year": 2024, "Base_Cap": 1049.12, "Is_YTD_Base_Within_Cap": True},
    )
    assert result == {
        "verification": {
            "Pay_Date": "20241130",
            "EI": {"Current": "", "YTD": "1049.12", "Cap": "1049.12", "valid": True},
            "sources": {"Pay_Date": "20241130", "Current_EI": "", "YTD_EI": "1049.12"},
        },
        "rule": m.EI_RULE,
    }


def test_ei_check_zero_and_ytd_nonzero_reads_within_cap_fact_false(tmp_path):
    result = _ei_check(
        tmp_path,
        "ei_check_current_zero_and_ytd_nonzero_b3",
        document_fields={"Pay_Date": "20241130", "YTD_EI": "1200.00"},
        ei_cap_reference={"Year": 2024, "Base_Cap": 1049.12, "Is_YTD_Base_Within_Cap": False},
    )
    assert result["verification"]["EI"]["valid"] is False


def test_ei_check_zero_and_ytd_nonzero_is_invalid_when_cap_is_blank(tmp_path):
    """No cap row for the year: Cap is blank and valid is false, per the
    node's own rule ("if Cap is blank, valid: false")."""

    result = _ei_check(
        tmp_path,
        "ei_check_current_zero_and_ytd_nonzero_b3",
        document_fields={"Pay_Date": "21001130", "YTD_EI": "1049.12"},
        ei_cap_reference={"Year": 2100, "Base_Cap": None, "Is_YTD_Base_Within_Cap": None},
    )
    assert result["verification"]["EI"] == {
        "Current": "",
        "YTD": "1049.12",
        "Cap": "",
        "valid": False,
    }


def test_format_cap_renders_a_whole_number_cap_without_a_decimal(tmp_path):
    """A $396-style integer cap (e.g. CPP2's) renders as "396", not "396.0"."""

    assert m._format_cap(396.0) == "396"
    assert m._format_cap(188.0) == "188"


def test_format_cap_renders_a_fractional_cap_with_two_decimal_places(tmp_path):
    """A $4,034.10-style cap renders as "4034.10", matching its CSV source."""

    assert m._format_cap(4034.1) == "4034.10"
    assert m._format_cap(1077.48) == "1077.48"


def test_format_cap_of_none_is_blank(tmp_path):
    assert m._format_cap(None) == ""


# -- ProcessCppCheckHook: the 5 no_llm cpp_check_* process nodes ------------
#
# These tests run the real DecideCppPatternHook + ProcessCppCheckHook
# through the full ExecutionWorkspace/HookExecutor pipeline, not a
# lightweight stand-in: pydantic forces any omitted optional field to an
# explicit None before output_schema re-validates it, unless the converter
# can't build a nested model for that field at all. verification's schema
# is an object-level oneOf (one shape per regime) specifically because the
# converter doesn't understand oneOf and falls back to `Any` for it — so
# the non-applicable regime's key(s) never get defaulted to None, they're
# simply absent. "note" (a genuinely optional single field, not a
# mutually-exclusive pair) is still just a plain nullable type. A lighter
# "call hook.attempt() directly" helper (as EI's tests use) wouldn't
# exercise this round trip.

_PACKAGE_GRAPH = PolicyGraph.load(PACKAGE_DIR)


def _cpp_check(tmp_path: Path, node_id: str, **document_fields) -> dict:
    """Run DecideCppPatternHook then ProcessCppCheckHook for one node_id
    through the real hook pipeline and return the persisted structured_result."""

    workspace = ExecutionWorkspace.initialize(
        graph=_PACKAGE_GRAPH,
        request=RunRequest(text="Run the paystub test.", documents=()),
        workspace_store_root=tmp_path,
        copy_graph_files=True,
    )
    update = MemoryDocumentUpdate(
        predefined_variable_updates={"document_fields": MemoryVariableUpdate(value=document_fields)}
    )
    workspace.memory_store.update(update.apply_to)
    HookExecutor(workspace=workspace).pre_node("cpp_value_pattern_check")
    HookExecutor(workspace=workspace).pre_node(node_id)
    entries = [e for e in workspace.history.hook_entries if e["node_id"] == node_id]
    return entries[-1]["result"]["structured_result"]


def test_cpp_check_no_pension_row_outside_quebec(tmp_path):
    result = _cpp_check(tmp_path, "cpp_check_no_pension_row_b1", Pay_Date="20230101", Province="AB")
    assert result == {
        "verification": {
            "Province": "AB",
            "Pay_Date": "20230101",
            "YTD_Gross_Pay": "",
            "sources": {"Pay_Date": "20230101", "Province": "AB", "YTD_Gross_Pay": ""},
            "CPP": {"Current": "", "YTD": "", "Cap": "3754.45", "valid": False, "note": None},
        },
        "rule": m.CPP_RULE,
    }
    assert "QPP" not in result["verification"]


def test_cpp_check_no_pension_row_in_quebec(tmp_path):
    result = _cpp_check(tmp_path, "cpp_check_no_pension_row_b1", Pay_Date="20241128", Province="QC")
    assert result["verification"]["QPP"] == {
        "Current": "", "YTD": "", "Cap": "4160", "valid": False, "note": None,
    }
    assert "CPP" not in result["verification"]


def test_cpp_check_pre_2024_current_nonzero_is_valid(tmp_path):
    result = _cpp_check(
        tmp_path, "cpp_check_pre_2024_b2", Pay_Date="20230101", Province="AB",
        Current_CPP_QPP="150.00", YTD_CPP_QPP="600.00", YTD_Gross_Pay="50000.00",
    )
    assert result["verification"]["CPP"] == {
        "Current": "150.00", "YTD": "600.00", "Cap": "3754.45", "valid": True, "note": None,
    }
    assert result["verification"]["YTD_Gross_Pay"] == "50000.00"


def test_cpp_check_pre_2024_both_zero_is_invalid(tmp_path):
    result = _cpp_check(tmp_path, "cpp_check_pre_2024_b2", Pay_Date="20230101", Province="AB")
    assert result["verification"]["CPP"]["valid"] is False


def test_cpp_check_pre_2024_boundary_is_valid(tmp_path):
    """YTD == Cap (3754.45, the 2023 CPP cap) must be valid, not invalid."""

    result = _cpp_check(
        tmp_path, "cpp_check_pre_2024_b2", Pay_Date="20230115", Province="AB",
        Current_CPP_QPP="0", YTD_CPP_QPP="3754.45",
    )
    assert result["verification"]["CPP"]["valid"] is True


def test_cpp_check_pre_2024_exceeds_is_invalid_in_quebec(tmp_path):
    """Covers QPP key selection: Quebec, 2024 cap 4160.00, YTD exceeds it."""

    result = _cpp_check(
        tmp_path, "cpp_check_pre_2024_b2", Pay_Date="20241128", Province="QC",
        Current_CPP_QPP="0", YTD_CPP_QPP="4200.00",
    )
    assert result["verification"]["QPP"] == {
        "Current": "0", "YTD": "4200.00", "Cap": "4160", "valid": False, "note": None,
    }


def test_cpp_check_combined_boundary_is_valid(tmp_path):
    """Combined cap is Base_Cap (3867.50) + Additional_Cap (188) = 4055.50
    for 2024 CPP."""

    result = _cpp_check(
        tmp_path, "cpp_check_post_2024_combined_b4", Pay_Date="20241130", Province="ON",
        Current_CPP_QPP="0", YTD_CPP_QPP="4055.50", YTD_Gross_Pay="70000.00",
    )
    assert result["verification"]["Combined_CPP"] == {
        "Current": "0", "YTD": "4055.50", "Cap": "4055.50", "valid": True, "note": None,
    }
    assert "Combined_QPP" not in result["verification"]
    assert result["verification"]["YTD_Gross_Pay"] == "70000.00"


def test_cpp_check_combined_exceeds_is_invalid_in_quebec(tmp_path):
    result = _cpp_check(
        tmp_path, "cpp_check_post_2024_combined_b4", Pay_Date="20241130", Province="QC",
        Current_CPP_QPP="0", YTD_CPP_QPP="5000",
    )
    assert result["verification"]["Combined_QPP"]["valid"] is False


def test_cpp_check_cpp2_not_required_fixed_entry(tmp_path):
    result = _cpp_check(
        tmp_path, "cpp_check_post_2024_cpp2_not_required_b5", Pay_Date="20241130", Province="ON",
        Current_CPP_QPP="0", YTD_CPP_QPP="3867.50", YTD_Gross_Pay="65000.00",
    )
    assert result["verification"]["CPP"] == {
        "Current": "0", "YTD": "3867.50", "Cap": "3867.50", "valid": True, "note": None,
    }
    assert result["verification"]["CPP2"] == {
        "Current": "0", "YTD": "0", "Cap": "188", "valid": True, "note": "CPP2/QPP2 not required",
    }
    assert "QPP" not in result["verification"]
    assert "QPP2" not in result["verification"]
    assert result["verification"]["YTD_Gross_Pay"] == "65000.00"


def test_cpp_check_separate_both_entries_valid(tmp_path):
    result = _cpp_check(
        tmp_path, "cpp_check_post_2024_separate_b3", Pay_Date="20241130", Province="ON",
        Current_CPP_QPP="0", YTD_CPP_QPP="3867.50",
        Current_CPP2_QPP2="0", YTD_CPP2_QPP2="10", YTD_Gross_Pay="60000",
    )
    assert result["verification"]["CPP"]["valid"] is True
    assert result["verification"]["CPP2"] == {
        "Current": "0", "YTD": "10", "Cap": "188", "valid": True, "note": None,
    }
    assert result["verification"]["YTD_Gross_Pay"] == "60000"


def test_cpp_check_separate_additional_not_required_when_gross_pay_below_cap(tmp_path):
    """Both CPP2 amounts zero/blank; YTD_Gross_Pay (60000) does not exceed
    the 2024 pensionable cap (68500) -> valid with the "not required" note."""

    result = _cpp_check(
        tmp_path, "cpp_check_post_2024_separate_b3", Pay_Date="20241130", Province="ON",
        Current_CPP_QPP="150", YTD_CPP_QPP="1500", YTD_Gross_Pay="60000",
    )
    assert result["verification"]["CPP2"] == {
        "Current": "", "YTD": "", "Cap": "188", "valid": True, "note": "CPP2/QPP2 not required",
    }


def test_cpp_check_separate_additional_required_when_gross_pay_exceeds_cap(tmp_path):
    """YTD_Gross_Pay (90000) exceeds the pensionable cap -> invalid, no note."""

    result = _cpp_check(
        tmp_path, "cpp_check_post_2024_separate_b3", Pay_Date="20241130", Province="ON",
        Current_CPP_QPP="150", YTD_CPP_QPP="1500", YTD_Gross_Pay="90000",
    )
    assert result["verification"]["CPP2"] == {
        "Current": "", "YTD": "", "Cap": "188", "valid": False, "note": None,
    }


def test_cpp_check_separate_additional_compares_ytd_against_its_own_cap(tmp_path):
    """Current zero/blank, YTD non-zero -> reads Is_YTD_Additional_Within_Cap."""

    result = _cpp_check(
        tmp_path, "cpp_check_post_2024_separate_b3", Pay_Date="20241130", Province="ON",
        Current_CPP_QPP="150", YTD_CPP_QPP="1500", YTD_CPP2_QPP2="200", YTD_Gross_Pay="60000",
    )
    # 2024 Additional_Cap (CPP2) is 188; 200 > 188 -> invalid.
    assert result["verification"]["CPP2"]["valid"] is False
    assert result["verification"]["CPP2"]["note"] is None


def test_cpp_check_separate_assumes_not_required_when_gross_pay_is_unparseable(tmp_path):
    """Both CPP2 amounts zero/blank, and YTD_Gross_Pay itself is
    unparseable in document_fields, so Is_YTD_Gross_Exceed_Pensionable_Cap
    is null. Unconfirmed is treated the same as confirmed-not-exceeding:
    assume CPP2/QPP2 isn't required (valid: True, with the note), matching
    the same policy used to route to post_2024_cpp2_not_required."""

    result = _cpp_check(
        tmp_path, "cpp_check_post_2024_separate_b3", Pay_Date="20241130", Province="ON",
        Current_CPP_QPP="150", YTD_CPP_QPP="1500", YTD_Gross_Pay="N/A",
    )
    assert result["verification"]["CPP2"] == {
        "Current": "", "YTD": "", "Cap": "188", "valid": True, "note": "CPP2/QPP2 not required",
    }


def test_cpp_check_separate_in_quebec_uses_qpp_keys(tmp_path):
    result = _cpp_check(
        tmp_path, "cpp_check_post_2024_separate_b3", Pay_Date="20241130", Province="QC",
        Current_CPP_QPP="150.92", YTD_CPP_QPP="829.85", YTD_Gross_Pay="40000",
    )
    assert result["verification"]["QPP"]["valid"] is True
    assert result["verification"]["QPP2"] == {
        "Current": "", "YTD": "", "Cap": "188", "valid": True, "note": "CPP2/QPP2 not required",
    }
    assert "CPP" not in result["verification"]
    assert "CPP2" not in result["verification"]


# -- Direct unit tests for the shared _cap_check_valid/_cap_check_entry core


def test_cap_check_valid_current_nonzero_is_always_true():
    reference = {"Is_YTD_Base_Within_Cap": False}  # should be ignored
    assert m._cap_check_valid(
        {"Current": "50.00", "YTD": "0"}, "Current", "YTD", reference, "Is_YTD_Base_Within_Cap",
    ) is True


def test_cap_check_valid_both_zero_is_always_false():
    reference = {"Is_YTD_Base_Within_Cap": True}  # should be ignored
    assert m._cap_check_valid(
        {}, "Current", "YTD", reference, "Is_YTD_Base_Within_Cap",
    ) is False


def test_cap_check_valid_reads_the_within_cap_fact():
    document_fields = {"YTD": "100.00"}
    assert m._cap_check_valid(document_fields, "Current", "YTD", {"Is_YTD_Base_Within_Cap": True}, "Is_YTD_Base_Within_Cap") is True
    assert m._cap_check_valid(document_fields, "Current", "YTD", {"Is_YTD_Base_Within_Cap": False}, "Is_YTD_Base_Within_Cap") is False
    assert m._cap_check_valid(document_fields, "Current", "YTD", {"Is_YTD_Base_Within_Cap": None}, "Is_YTD_Base_Within_Cap") is False


def test_cap_check_entry_builds_the_full_dict():
    entry = m._cap_check_entry(
        {"Current": "67.54", "YTD": "202.62"}, "Current", "YTD", 1077.48,
        {"Is_YTD_Base_Within_Cap": None}, "Is_YTD_Base_Within_Cap",
    )
    assert entry == {"Current": "67.54", "YTD": "202.62", "Cap": "1077.48", "valid": True}
