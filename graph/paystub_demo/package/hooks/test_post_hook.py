"""Tests for post-run result assembly warnings."""

import logging
import post_hook as m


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
