"""DocumentMiddleware tool construction, caps, and permissions."""

import asyncio
import json

from langchain_core.messages import SystemMessage

from executor.middleware.document import DocumentMiddleware, DocumentPermission
from executor.request import RequestDocument


class _FakeRequest:
    """Minimal stand-in exposing the two attributes `_inject` touches."""

    def __init__(self, system_message: SystemMessage | None = None) -> None:
        self.system_message = system_message

    def override(self, *, system_message: SystemMessage) -> "_FakeRequest":
        return _FakeRequest(system_message)


def make_documents() -> tuple[RequestDocument, ...]:
    return (
        RequestDocument(
            name="case.json",
            media_type="application/json",
            value=b'{"status": "ok"}',
        ),
        RequestDocument(
            name="paystub.png",
            media_type="image/png",
            value=b"\x89PNG-bytes",
        ),
    )


def test_no_documents_registers_no_tools_and_injects_nothing() -> None:
    middleware = DocumentMiddleware(())

    assert middleware.tools == []
    request = _FakeRequest()
    assert middleware.wrap_model_call(request, lambda passed: passed) is request


def test_registers_list_and_read_tools() -> None:
    middleware = DocumentMiddleware(make_documents())

    assert [tool.name for tool in middleware.tools] == [
        "list_request_documents",
        "read_request_document",
    ]


def test_list_tool_reports_name_media_type_size_and_path() -> None:
    list_tool, _ = DocumentMiddleware(make_documents()).tools

    listed = json.loads(list_tool.invoke({}))

    assert [item["path"] for item in listed] == [
        "files/case.json",
        "files/paystub.png",
    ]
    assert listed[0]["media_type"] == "application/json"
    assert listed[0]["size"] == len(b'{"status": "ok"}')


def test_read_tool_returns_paginated_text_and_whole_images() -> None:
    _, read_tool = DocumentMiddleware(make_documents()).tools

    text = read_tool.invoke({"relative_path": "files/case.json"})
    assert text.startswith('{"status": "ok"}\n\n')
    assert "Call again with offset=16" in text

    image = read_tool.invoke({"relative_path": "files/paystub.png"})
    assert isinstance(image, list) and image[0]["type"] == "image"


def test_default_caps_apply_when_not_overridden() -> None:
    """The constructor's own defaults (3 per node, 10 per session) take effect
    when a caller builds a DocumentMiddleware without passing cap kwargs."""

    image = RequestDocument(
        name="paystub.png",
        media_type="image/png",
        value=b"\x89PNG-bytes",
    )
    _, read_tool = DocumentMiddleware((image,)).tools

    for _ in range(3):
        result = read_tool.invoke({"relative_path": "files/paystub.png"})
        assert isinstance(result, list)

    capped = read_tool.invoke({"relative_path": "files/paystub.png"})
    assert isinstance(capped, str)
    assert "already provided above" in capped


def test_explicit_caps_override_the_defaults() -> None:
    image = RequestDocument(
        name="paystub.png",
        media_type="image/png",
        value=b"\x89PNG-bytes",
    )
    session_reads: dict[str, int] = {}
    _, read_first = DocumentMiddleware(
        (image,),
        session_reads=session_reads,
        max_per_node=1,
        max_per_session=2,
    ).tools
    first = read_first.invoke({"relative_path": "files/paystub.png"})
    assert isinstance(first, list)
    capped = read_first.invoke({"relative_path": "files/paystub.png"})
    assert isinstance(capped, str) and "already provided above" in capped

    # A fresh node shares the session counter and is redirected once the
    # session budget (2 full reads) is exhausted.
    _, read_second = DocumentMiddleware(
        (image,),
        session_reads=session_reads,
        max_per_node=1,
        max_per_session=2,
    ).tools
    second = read_second.invoke({"relative_path": "files/paystub.png"})
    assert isinstance(second, list)
    _, read_third = DocumentMiddleware(
        (image,),
        session_reads=session_reads,
        max_per_node=1,
        max_per_session=2,
    ).tools
    exhausted = read_third.invoke({"relative_path": "files/paystub.png"})
    assert isinstance(exhausted, str) and "earlier in this run" in exhausted


def test_reads_are_uncapped_when_caps_are_none() -> None:
    image = RequestDocument(
        name="paystub.png",
        media_type="image/png",
        value=b"\x89PNG-bytes",
    )
    _, read_tool = DocumentMiddleware(
        (image,), max_per_node=None, max_per_session=None
    ).tools

    for _ in range(5):
        result = read_tool.invoke({"relative_path": "files/paystub.png"})
        assert isinstance(result, list)


def test_deny_permission_blocks_read_but_not_list() -> None:
    documents = make_documents()
    middleware = DocumentMiddleware(
        documents,
        permissions=(DocumentPermission(paths=("files/paystub.png",), mode="deny"),),
    )
    list_tool, read_tool = middleware.tools

    # Denied documents are omitted entirely from the listing.
    listed = json.loads(list_tool.invoke({}))
    assert [item["path"] for item in listed] == ["files/case.json"]

    denied = read_tool.invoke({"relative_path": "files/paystub.png"})
    assert "not permitted" in denied
    allowed = read_tool.invoke({"relative_path": "files/case.json"})
    assert allowed.startswith('{"status": "ok"}')


def test_allow_permission_matching_elsewhere_does_not_deny() -> None:
    documents = make_documents()
    middleware = DocumentMiddleware(
        documents,
        permissions=(DocumentPermission(paths=("files/*.pdf",), mode="deny"),),
    )
    _, read_tool = middleware.tools

    result = read_tool.invoke({"relative_path": "files/paystub.png"})
    assert isinstance(result, list)


def test_malformed_arguments_return_an_error_instead_of_raising() -> None:
    _, read_tool = DocumentMiddleware(make_documents()).tools

    result = read_tool.invoke({"relative_path": 123})
    assert isinstance(result, str) and result.startswith("ERROR: ")


def test_inject_returns_the_request_unchanged() -> None:
    middleware = DocumentMiddleware(make_documents())
    existing = SystemMessage(content_blocks=[{"type": "text", "text": "Base prompt."}])
    request = _FakeRequest(existing)

    assert middleware.wrap_model_call(request, lambda passed: passed) is request


def test_wrap_model_call_invokes_handler_with_the_unmodified_request() -> None:
    middleware = DocumentMiddleware(make_documents())
    request = _FakeRequest()

    result = middleware.wrap_model_call(request, lambda passed: passed)

    assert result is request


def test_awrap_model_call_invokes_handler_with_the_unmodified_request() -> None:
    middleware = DocumentMiddleware(make_documents())
    request = _FakeRequest()

    async def handler(passed: _FakeRequest) -> _FakeRequest:
        return passed

    result = asyncio.run(middleware.awrap_model_call(request, handler))

    assert result is request
