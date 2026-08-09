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
        '{"status": "ok"}'
    )
    assert read_document.invoke({"relative_path": "files/notes.txt"}) == (
        "path evidence"
    )
    assert read_document.invoke(
        {
            "relative_path": "files/notes.txt",
            "offset": 5,
            "limit": 8,
        }
    ) == "evidence"


def test_run_request_requires_content_and_unique_safe_names() -> None:
    with pytest.raises(ValueError, match="requires text or documents"):
        RunRequest(" ", (), False)
    document = RequestDocument(
        name="case.txt",
        media_type="text/plain",
        value=b"case",
    )
    with pytest.raises(ValueError, match="unique"):
        RunRequest(
            "Review",
            (document, document),
            False,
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
        "folder/case.txt",
        r"folder\case.txt",
        "/case.txt",
        r"C:\case.txt",
    ],
)
def test_request_document_name_must_be_one_portable_filename(
    name: str,
) -> None:
    with pytest.raises(ValueError, match="Unsafe filename"):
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
        True,
    )

    metadata = request.metadata()
    assert metadata["text"] == "Review."
    assert metadata["documents"][0]["path"] == "files/private.txt"
    assert str(path.resolve()) not in json.dumps(metadata)
