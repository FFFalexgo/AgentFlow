"""Offline tests for the AgentFlow request conversion.

A full AgentFlow.run requires a model-backed executor; that is covered by opt-in
tests. This deterministic test exercises the pure conversion, which needs no
model or workspace.
"""

from evaluator.agentflow import AgentFlow
from evaluator.contracts import AgentRequest, RequestDocumentSpec


def test_to_run_request_converts_text_and_documents():
    request = AgentRequest(
        run_id="r0",
        text="review paystub",
        documents=(
            RequestDocumentSpec(
                name="paystub.pdf",
                media_type="application/pdf",
                content=b"%PDF-1.4 fake",
            ),
        ),
    )
    run_request = AgentFlow._to_run_request(request)
    assert run_request.text == "review paystub"
    assert run_request.retain_documents is True
    assert len(run_request.documents) == 1
    document = run_request.documents[0]
    assert document.name == "paystub.pdf"
    assert document.media_type == "application/pdf"


def test_to_run_request_without_documents():
    request = AgentRequest(run_id="r0", text="just text")
    run_request = AgentFlow._to_run_request(request)
    assert run_request.documents == ()
    assert run_request.retain_documents is False
