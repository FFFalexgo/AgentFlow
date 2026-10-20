import json
from pathlib import Path

import pytest

from executor.request import RequestDocument, RunRequest


def test_run_request_and_document_validation_errors() -> None:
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
        copy_user_docs=True,
    )

    metadata = request.metadata()
    assert metadata["text"] == "Review."
    assert metadata["documents"][0]["path"] == "files/private.txt"
    assert str(path.resolve()) not in json.dumps(metadata)
