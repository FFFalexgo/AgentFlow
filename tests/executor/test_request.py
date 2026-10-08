import json
from pathlib import Path

import pytest

from executor.request import (
    RequestDocument,
    RunRequest,
    list_request_documents,
    read_request_document,
    request_document_tools,
)


def test_request_document_tools_list_and_read_upload_and_path(
    tmp_path: Path,
) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("path evidence", encoding="utf-8")
    documents = (
        RequestDocument(
            name="case.json",
            media_type="application/json",
            value=b'{"status": "ok"}',
        ),
        RequestDocument(
            name="notes.txt",
            media_type="text/plain",
            value=path,
        ),
    )
    listed = list_request_documents(documents)

    assert [item["path"] for item in listed] == [
        "files/case.json",
        "files/notes.txt",
    ]
    assert read_request_document(documents, "files/case.json") == (
        b'{"status": "ok"}'
    )
    assert read_request_document(documents, "files/notes.txt") == (
        b"path evidence"
    )

    list_documents, read_document = request_document_tools(documents)

    tool_listing = json.loads(list_documents.invoke({}))
    assert [item["name"] for item in tool_listing] == [
        "case.json",
        "notes.txt",
    ]
    assert [item["path"] for item in tool_listing] == [
        "files/case.json",
        "files/notes.txt",
    ]
    assert read_document.invoke({"relative_path": "files/case.json"}) == (
        '{"status": "ok"}\n\n'
        "[Read bytes 0-16 of 16 total (offset=0, limit=64000). Call again "
        "with offset=16 to continue if more content is needed.]"
    )
    assert read_document.invoke({"relative_path": "files/notes.txt"}) == (
        "path evidence\n\n"
        "[Read bytes 0-13 of 13 total (offset=0, limit=64000). Call again "
        "with offset=13 to continue if more content is needed.]"
    )
    assert read_document.invoke(
        {
            "relative_path": "files/notes.txt",
            "offset": 5,
            "limit": 8,
        }
    ) == (
        "evidence\n\n"
        "[Read bytes 5-13 of 13 total (offset=5, limit=8). Call again "
        "with offset=13 to continue if more content is needed.]"
    )


def test_large_document_reads_are_capped_per_node_and_session() -> None:
    image = RequestDocument(
        name="paystub.png",
        media_type="image/png",
        value=b"\x89PNG-bytes",
    )
    documents = (image,)
    session_reads: dict[str, int] = {}

    # First node: one full image read allowed, the second is redirected.
    _, read_first = request_document_tools(
        documents,
        session_reads=session_reads,
        max_per_node=1,
        max_per_session=3,
    )
    first = read_first.invoke({"relative_path": "files/paystub.png"})
    assert isinstance(first, list) and first[0]["type"] == "image"
    capped = read_first.invoke({"relative_path": "files/paystub.png"})
    assert isinstance(capped, str)
    assert "already provided above" in capped
    assert "Response rules" in capped

    # Second and third nodes each get one full read (fresh per-node counter),
    # sharing the session counter.
    for _ in range(2):
        _, read_next = request_document_tools(
            documents,
            session_reads=session_reads,
            max_per_node=1,
            max_per_session=3,
        )
        result = read_next.invoke({"relative_path": "files/paystub.png"})
        assert isinstance(result, list) and result[0]["type"] == "image"

    # Session budget (3 full reads) is now exhausted; a fourth node is
    # redirected even on its first read.
    _, read_fourth = request_document_tools(
        documents,
        session_reads=session_reads,
        max_per_node=1,
        max_per_session=3,
    )
    exhausted = read_fourth.invoke({"relative_path": "files/paystub.png"})
    assert isinstance(exhausted, str)
    assert "earlier in this run" in exhausted


def test_text_document_reads_are_capped_per_offset_not_per_document() -> None:
    document = RequestDocument(
        name="page.tsv",
        media_type="text/tab-separated-values",
        value=b"0123456789ABCDEFGHIJ",
    )
    _, read_document = request_document_tools(
        (document,),
        max_per_node=1,
        max_per_session=3,
    )

    # Paging to a new offset is not blocked, even though max_per_node is 1.
    first = read_document.invoke(
        {"relative_path": "files/page.tsv", "offset": 0, "limit": 10}
    )
    assert first.startswith("0123456789")
    second = read_document.invoke(
        {"relative_path": "files/page.tsv", "offset": 10, "limit": 10}
    )
    assert second.startswith("ABCDEFGHIJ")

    # Re-reading an already-shown offset is still capped.
    capped = read_document.invoke(
        {"relative_path": "files/page.tsv", "offset": 0, "limit": 10}
    )
    assert isinstance(capped, str)
    assert "already provided above" in capped
    assert "Response rules" in capped


def test_reads_are_uncapped_by_default() -> None:
    image = RequestDocument(
        name="paystub.png",
        media_type="image/png",
        value=b"\x89PNG-bytes",
    )
    _, read_document = request_document_tools((image,))
    for _ in range(5):
        result = read_document.invoke({"relative_path": "files/paystub.png"})
        assert isinstance(result, list) and result[0]["type"] == "image"
    with pytest.raises(ValueError, match="requires text or documents"):
        RunRequest(" ", ())
    document = RequestDocument(
        name="case.txt",
        media_type="text/plain",
        value=b"case",
    )
    with pytest.raises(ValueError, match="unique"):
        RunRequest(
            "Review",
            (document, document),
        )
    with pytest.raises(ValueError, match="Unsafe"):
        RequestDocument(
            name="../case.txt",
            media_type="text/plain",
            value=b"case",
        )


@pytest.mark.parametrize(
    "name",
    [
        "../case.txt",
        r"..\case.txt",
        r"folder\case.txt",
        "/case.txt",
        r"C:\case.txt",
    ],
)
def test_request_document_name_must_be_one_portable_filename(
    name: str,
) -> None:
    with pytest.raises(ValueError, match="Unsafe relative path"):
        RequestDocument(
            name=name,
            media_type="text/plain",
            value=b"case",
        )


def test_path_source_must_be_regular_existing_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not a file"):
        RequestDocument(
            name="missing.txt",
            media_type="text/plain",
            value=tmp_path / "missing.txt",
        )


def test_request_metadata_never_contains_bytes_or_absolute_paths(
    tmp_path: Path,
) -> None:
    path = tmp_path / "private.txt"
    path.write_text("private", encoding="utf-8")
    request = RunRequest(
        " Review. ",
        (
            RequestDocument(
                name="private.txt",
                media_type="text/plain",
                value=path,
            ),
        ),
    )

    metadata = request.metadata(retained=True)
    assert metadata["text"] == "Review."
    assert metadata["documents"][0]["path"] == "files/private.txt"
    assert str(path.resolve()) not in json.dumps(metadata)
