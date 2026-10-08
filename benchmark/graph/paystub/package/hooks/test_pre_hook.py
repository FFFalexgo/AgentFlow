"""Tests for deterministic paystub pre-run field resolution."""

import pre_hook as m


def test_resolve_province_from_full_name_anywhere_in_html_tables():
    html = "<table><tr><th>TAX DATA</th><th>FEDERAL</th><th>ONTARIO</th></tr></table>"

    assert m._resolve_province({}, {}, html) == "ON"


def test_html_fallback_does_not_treat_abbreviation_as_province():
    html = "<table><tr><td>ON SALES TAX</td></tr></table>"

    assert m._resolve_province({}, {}, html) == ""


def test_conflicting_full_province_names_in_html_remain_ambiguous():
    html = "<table><tr><td>ONTARIO</td><td>ALBERTA</td></tr></table>"

    assert m._resolve_province({}, {}, html) == ""
