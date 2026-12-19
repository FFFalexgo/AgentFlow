"""Tests for post-run result assembly warnings."""

import json
import logging
from pathlib import Path

import post_hook as m
import pytest
from executor.node.node import build_node_result_model

PACKAGE_DIR = Path(__file__).resolve().parent.parent


class _History:
    entries: list[dict] = []


class _Graph:
    def output_schema(self, node_id):
        raise AssertionError("No schema should be requested without a completed node.")


def test_missing_results_are_logged_and_reported_by_validation(caplog, capsys):
    caplog.set_level(logging.WARNING)

    result = m._extract_results_from_history(_History(), _Graph())

    assert result == {}
    assert m._validate_result_structure(result)
    assert any("No completed entry" in record.message for record in caplog.records)
    assert capsys.readouterr() == ("", "")


# -- _save_result: output path derives from page_map's real masked-image
# path, not the request's documents (whose "name" is always the literal
# "page.jpg"/"page.tsv", never the real filename, in the only real caller).


class _FakeVariable:
    def __init__(self, value):
        self.value = value


class _FakeMemoryDocument:
    def __init__(self, page_map):
        self.predefined_variables = {"page_map": _FakeVariable(page_map)} if page_map is not None else {}


class _FakeMemoryStore:
    def __init__(self, page_map):
        self._document = _FakeMemoryDocument(page_map)

    def read(self):
        return self._document


class _FakeWorkspace:
    def __init__(self, page_map):
        self.memory_store = _FakeMemoryStore(page_map)


def test_save_result_writes_beside_the_real_masked_image(tmp_path):
    img_path = tmp_path / "page_2218895_masked.jpg"
    workspace = _FakeWorkspace({"page_0": {"img": str(img_path), "ocr": str(tmp_path / "page_2218895_masked.tsv")}})

    output_path = m._save_result(workspace, {"EI": {"rule": "x"}})

    assert output_path == tmp_path / "page_2218895_ver.json"
    assert json.loads(output_path.read_text(encoding="utf-8")) == {"EI": {"rule": "x"}}


def test_save_result_raises_when_page_map_is_missing():
    workspace = _FakeWorkspace(None)

    with pytest.raises(m.HookError):
        m._save_result(workspace, {})


def test_save_result_raises_when_the_first_page_has_no_img():
    workspace = _FakeWorkspace({"page_0": {"img": None, "ocr": "some.tsv"}})

    with pytest.raises(m.HookError):
        m._save_result(workspace, {})


# -- NODE_RESULT_KEYS: guard against node_ids drifting out of sync with the
# graph (e.g. a rename in graph.json/overlay.json not mirrored here, which
# would silently make _extract_results_from_history never find that rule's
# result and fail validation on every real run).


def test_node_result_keys_reference_real_graph_node_ids():
    graph = json.loads((PACKAGE_DIR / "graph.json").read_text(encoding="utf-8"))
    graph_node_ids = set(graph["nodes"])
    missing = [node_id for node_id in m.NODE_RESULT_KEYS if node_id not in graph_node_ids]
    assert missing == []


class _FakeHistory:
    def __init__(self, entries):
        self.entries = entries


class _GraphNoSchema:
    def output_schema(self, node_id):
        return None


def test_cpp_result_is_found_under_its_real_b1_node_id():
    """Regression test: NODE_RESULT_KEYS previously listed node_ids from an
    older graph shape, so a completed cpp_check_* node (e.g. this real
    no_llm b1 node) was never found and "CPP" was always reported missing."""

    entries = [
        {
            "node_id": "cpp_check_no_pension_row_b1",
            "status": "completed",
            "result": {
                "structured_result": {
                    "verification": {"Province": "AB", "sources": {}},
                    "rule": "some rule",
                }
            },
        }
    ]

    result = m._extract_results_from_history(_FakeHistory(entries), _GraphNoSchema())

    assert "CPP" in result
    assert result["CPP"]["verification"]["Province"] == "AB"
    assert result["CPP"]["verification"]["_sources"] == {}


# -- _validate_cpp_dynamic_fields: None-valued mutually-exclusive entries --
# A non-applicable regime key (e.g. QPP outside Quebec) is explicitly null
# rather than omitted; it must be skipped, not validated as a pension entry.


def test_cpp_dynamic_fields_skips_a_none_valued_entry():
    verification = {
        "Province": "AB",
        "Pay_Date": "20230101",
        "YTD_Gross_Pay": "",
        "_sources": {},
        "CPP": {"Current": "", "YTD": "", "Cap": "3754.45", "valid": False},
        "QPP": None,
    }
    assert m._validate_cpp_dynamic_fields(verification) == []


def test_cpp_dynamic_fields_treats_a_none_note_as_absent():
    verification = {
        "CPP": {"Current": "0", "YTD": "0", "Cap": "188", "valid": True, "note": None},
    }
    assert m._validate_cpp_dynamic_fields(verification) == []


def test_cpp_dynamic_fields_still_rejects_a_malformed_present_entry():
    verification = {
        "CPP": {"Current": "0", "YTD": "0", "valid": True},
        "QPP": None,
    }
    errors = m._validate_cpp_dynamic_fields(verification)
    assert errors == ["CPP.verification.CPP missing key: Cap"]


def test_cpp_dynamic_fields_requires_at_least_one_non_none_entry():
    verification = {"CPP": None, "QPP": None}
    errors = m._validate_cpp_dynamic_fields(verification)
    assert errors == ["CPP.verification must have at least one pension plan field"]


def test_cpp_validation_treats_null_pension_entries_as_absent():
    verification = {
        "Province": "ON",
        "Pay_Date": "2026-01-15",
        "_sources": {},
        "CPP": {"Current": "0.00", "YTD": "0.00", "Cap": "3500.00", "valid": True, "note": None},
        "QPP": None,
    }

    assert m._validate_cpp_dynamic_fields(verification) == []
    assert m._validate_cpp_dynamic_fields({**verification, "QPP": "bad"}) == [
        "CPP.verification.QPP must be a dict"
    ]


def test_numerical_validation_treats_null_sources_as_absent():
    assert m._validate_numerical_dynamic_fields({"Current_Gross_Pay": "1000.00", "_sources": None}) == []
    assert m._validate_numerical_dynamic_fields({"_sources": "bad"}) == [
        "Numerical_Fields.verification._sources must be dict"
    ]


def test_numerical_tolerated_cells_stay_outside_verification():
    overlay = json.loads((PACKAGE_DIR / "overlay.json").read_text(encoding="utf-8"))
    model = build_node_result_model(
        "numerical_fields_check", overlay["nodes"]["numerical_fields_check"]["output_schema"]
    )
    tolerated = [{"field": "Overtime_Adjustment", "value": "(45.00)", "reason": "Negative amount."}]
    structured = {"verification": {"sources": {}}, "tolerated_cells": tolerated, "rule": "r"}
    model(structured_result=structured)
    with pytest.raises(ValueError):
        model(structured_result={"verification": {"sources": {}}, "rule": "r"})

    entries = [{"node_id": "numerical_fields_check", "status": "completed", "result": {"structured_result": structured}}]
    result = m._extract_results_from_history(_FakeHistory(entries), _GraphNoSchema())

    assert result["Numerical_Fields"]["verification"] == {"_sources": {}}
    assert result["Numerical_Fields"]["tolerated_cells"] == tolerated
