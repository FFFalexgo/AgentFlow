"""Tests for the paystub_standard pre-run knowledge extraction.

Run from the repository root:
    python -m pytest benchmark/graph/paystub/package/hooks/test_pre_hook.py -v
"""

from pathlib import Path

from langchain_core.messages import AIMessage

import pre_hook as m


class _Workspace:
    """Stand-in exposing only the workspace API PreRunHook touches."""

    def __init__(self) -> None:
        self.request_record: dict = {}
        self.memory_path = Path("unused")

    def require_request_documents(self) -> None:
        return None


def _hook(model: "_FakeModel | None" = None) -> m.PreRunHook:
    return m.PreRunHook(phase="pre_run", workspace=_Workspace(), attempt=1, model=model)


def _full_fields() -> dict:
    return {field["field_name"]: "" for field in m.PAYSTUB_FIELDS}


class _FakeModel:
    """Fake chat model returning one canned tool call per invoke()."""

    def __init__(self, responses: list[dict]) -> None:
        self._responses = list(responses)
        self.calls = 0

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        return self

    def invoke(self, messages, config=None) -> AIMessage:
        self.calls += 1
        fields = self._responses[min(self.calls, len(self._responses)) - 1]
        return AIMessage(
            content="",
            tool_calls=[{"name": m.EXTRACTION_TOOL_NAME, "args": fields, "id": "t1"}],
        )


def test_knowledge_extraction_fails_without_configured_model():
    try:
        _hook()._knowledge_extraction({}, "")
        assert False, "expected HookError"
    except m.HookError as exc:
        assert "model is not configured" in str(exc)


def test_knowledge_extraction_succeeds_without_console_noise(capsys):
    model = _FakeModel([_full_fields()])

    knowledge = _hook(model)._knowledge_extraction({}, "")

    assert capsys.readouterr() == ("", "")
    assert model.calls == 1
    for field in m.PAYSTUB_FIELDS:
        assert field["field_name"] in knowledge
    assert "Province" in knowledge


def test_knowledge_extraction_retries_on_missing_fields(monkeypatch):
    incomplete = _full_fields()
    del incomplete["Pay_Date"]
    del incomplete["Current_EI"]
    model = _FakeModel([incomplete, _full_fields()])
    monkeypatch.setattr(m.time, "sleep", lambda seconds: None)

    knowledge = _hook(model)._knowledge_extraction({}, "")

    assert model.calls == 2
    assert knowledge["Pay_Date"] == ""
    assert knowledge["Current_EI"] == ""


def test_knowledge_extraction_fills_missing_on_final_attempt(monkeypatch):
    incomplete = _full_fields()
    del incomplete["YTD_EI"]
    model = _FakeModel([incomplete] * m.MAX_EXTRACTION_ATTEMPTS)
    monkeypatch.setattr(m.time, "sleep", lambda seconds: None)

    knowledge = _hook(model)._knowledge_extraction({}, "")

    assert model.calls == m.MAX_EXTRACTION_ATTEMPTS
    assert knowledge["YTD_EI"] == ""


def test_knowledge_extraction_strips_negative_sign_from_monetary_fields():
    fields = _full_fields()
    fields["Current_CPP_QPP"] = "-53.19"
    fields["YTD_EI"] = "(17.26)"
    fields["Current_Total_Deductions"] = "-1,234.56"
    fields["Current_CPP2_QPP2"] = "-98.68"
    fields["Employer_Name"] = "-Acme Inc."
    model = _FakeModel([fields])

    knowledge = _hook(model)._knowledge_extraction({}, "")

    assert knowledge["Current_CPP_QPP"] == "53.19"
    assert knowledge["YTD_EI"] == "17.26"
    assert knowledge["Current_Total_Deductions"] == "1234.56"
    assert knowledge["Current_CPP2_QPP2"] == "98.68"
    # Non-monetary fields are left untouched even if they happen to start with "-".
    assert knowledge["Employer_Name"] == "-Acme Inc."


def test_knowledge_extraction_includes_cpp2_qpp2_label_field():
    fields = _full_fields()
    fields["CPP2_QPP2_Label"] = "CPP Second Contrib. EE"
    model = _FakeModel([fields])

    knowledge = _hook(model)._knowledge_extraction({}, "")

    assert knowledge["CPP2_QPP2_Label"] == "CPP Second Contrib. EE"
