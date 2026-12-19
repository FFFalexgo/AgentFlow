"""Tests for the paystub_standard no_llm calc-rule hooks.

Run from the repository root:
    python -m pytest benchmark/graph/paystub/package/hooks/test_calc_hooks.py -v
"""

import json
from pathlib import Path

import calc_hooks as m
from executor.middleware.memory import MemoryStore

PACKAGE_DIR = Path(__file__).resolve().parent.parent
_OVERLAY = json.loads((PACKAGE_DIR / "overlay.json").read_text(encoding="utf-8"))


class _Graph:
    """Stand-in exposing only output_schema(), read from the real overlay.json
    so skip-hook tests stay in sync with each node's actual contract."""

    def output_schema(self, node_id: str) -> dict:
        return _OVERLAY["nodes"][node_id]["output_schema"]


class _Workspace:
    """Stand-in exposing only the workspace API the calc hooks touch."""

    memory_format = "md"
    graph = _Graph()

    def __init__(self, memory_path: Path) -> None:
        self.memory_path = memory_path

    @property
    def memory_store(self):
        return MemoryStore(self.memory_path, format=self.memory_format)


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


def _decision(tmp_path: Path, node_id: str, **fields) -> str | None:
    """Run DecideCalcPatternHook for one node_id and return its decision."""

    hook = m.DecideCalcPatternHook(
        node_id=node_id,
        phase="pre_node",
        workspace=_Workspace(_memory_path(tmp_path, **fields)),
        attempt=1,
    )
    return hook.attempt().decision


def _skip_structured_result(tmp_path: Path, node_id: str, **fields) -> dict:
    """Run ProcessCalcSkipHook for one node_id and return its structured_result."""

    hook = m.ProcessCalcSkipHook(
        node_id=node_id,
        phase="pre_node",
        workspace=_Workspace(_memory_path(tmp_path, **fields)),
        attempt=1,
    )
    return hook.attempt().structured_result.model_dump()


def test_current_gross_pay_decide_is_calculable_when_present(tmp_path):
    decision = _decision(tmp_path, "current_gross_pay_decide", Current_Gross_Pay="2028.00")
    assert decision == "calculable"


def test_current_gross_pay_decide_is_skip_when_absent(tmp_path):
    assert _decision(tmp_path, "current_gross_pay_decide") == "skip"


def test_current_gross_pay_decide_zero_is_calculable_not_blank(tmp_path):
    """A printed "0.00" is a value, not a blank, per the node's guidance."""

    decision = _decision(tmp_path, "current_gross_pay_decide", Current_Gross_Pay="0.00")
    assert decision == "calculable"


def test_ytd_gross_pay_decide_is_calculable_when_present(tmp_path):
    decision = _decision(tmp_path, "ytd_gross_pay_decide", YTD_Gross_Pay="109743.42")
    assert decision == "calculable"


def test_ytd_gross_pay_decide_is_skip_when_absent(tmp_path):
    assert _decision(tmp_path, "ytd_gross_pay_decide") == "skip"


def test_current_net_pay_decide_is_calculable_when_present(tmp_path):
    decision = _decision(tmp_path, "current_net_pay_decide", Current_Net_Pay="1314.26")
    assert decision == "calculable"


def test_current_net_pay_decide_is_skip_when_absent(tmp_path):
    assert _decision(tmp_path, "current_net_pay_decide") == "skip"


def test_ytd_net_pay_decide_is_calculable_when_present(tmp_path):
    decision = _decision(tmp_path, "ytd_net_pay_decide", YTD_Net_Pay="24231.57")
    assert decision == "calculable"


def test_ytd_net_pay_decide_is_skip_when_absent(tmp_path):
    assert _decision(tmp_path, "ytd_net_pay_decide") == "skip"


def test_skip_hook_blank_stated_node_emits_empty_stated(tmp_path):
    """Nodes with stated_field=None always emit stated: "" regardless of document_fields."""

    result = _skip_structured_result(
        tmp_path, "current_gross_pay_skip", Current_Gross_Pay="2028.00"
    )
    assert result == {
        "verification": {"calculation": "", "stated": "", "valid": None, "sources": {}},
        "rule": "The current gross pay should equal the sum of all current earnings items.",
    }


def test_skip_hook_verbatim_stated_node_copies_document_field(tmp_path):
    """Nodes with a stated_field copy that document_fields value verbatim into stated.

    Uses "3542.08" (no trailing zero) because, like the blank-string case
    documented at the top of test_cap_hooks.py, the "md" memory format used
    by this test fixture round-trips a value such as "1918.40" through
    `_parse_scalar`'s float() coercion and back as "1918.4" — a quirk of
    the test harness, not of the hook or of production's "json" memory
    format, where document_fields values are plain strings.
    """

    result = _skip_structured_result(
        tmp_path, "current_base_pay_skip_b", Current_Regular_Pay="3542.08"
    )
    assert result == {
        "verification": {
            "calculation": "",
            "stated": "3542.08",
            "valid": None,
            "sources": {},
        },
        "rule": "The current base pay should equal rate * hours.",
    }


def test_skip_hook_verbatim_stated_node_stays_blank_when_field_absent(tmp_path):
    """A verbatim stated_field that is absent from document_fields stays blank."""

    result = _skip_structured_result(tmp_path, "current_total_deductions_skip")
    assert result["verification"]["stated"] == ""


def test_skip_hook_ytd_net_pay_skip_includes_valid(tmp_path):
    """ytd_net_pay_skip's output_schema was fixed to include valid like every other skip node."""

    result = _skip_structured_result(tmp_path, "ytd_net_pay_skip")
    assert result == {
        "verification": {"calculation": "", "stated": "", "valid": None, "sources": {}},
        "rule": "The YTD net pay should equal YTD gross pay - YTD total deductions.",
    }

