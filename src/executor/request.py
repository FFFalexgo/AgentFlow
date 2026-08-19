"""Typed one-time run requests and bounded document access."""

import base64
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool, tool

from executor.validation import validate_filename

MAX_DOCUMENT_BYTES = 12_000_000
MAX_TEXT_CHUNK_BYTES = 64_000
_DOCUMENT_TYPES = {
    "application/msword",
    "application/pdf",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
_TEXT_TYPES = {
    "application/json",
    "application/xml",
    "application/yaml",
}
_MEDIA_TYPE = re.compile(r"^[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+$")

@dataclass(frozen=True, slots=True)
class RequestDocument:
    """One validated request document with a unique logical filename."""

    name: str
    media_type: str
    value: bytes | Path

    def __post_init__(self) -> None:
        validate_filename(self.name)
        media_type = self.media_type.strip()
        if len(media_type) > 255 or not _MEDIA_TYPE.fullmatch(media_type):
            raise ValueError("media_type must be a valid non-empty media type")
        object.__setattr__(self, "media_type", media_type.lower())
        if isinstance(self.value, Path):
            if self.value.is_symlink():
                raise ValueError(
                    "Request document paths must not be symbolic links"
                )
            if not self.value.is_file():
                raise ValueError(
                    f"Request document path is not a file: {self.value}"
                )
        elif not isinstance(self.value, bytes):
            raise ValueError("Request document value must be bytes or a Path")
        if self.size > MAX_DOCUMENT_BYTES:
            raise ValueError("Request document exceeds the supported size")

    @property
    def reference(self) -> str:
        return f"files/{self.name}"

    @property
    def size(self) -> int:
        return len(self.value) if isinstance(self.value, bytes) else self.value.stat().st_size

    def metadata(self, *, retained: bool = False) -> dict[str, Any]:
        """Return sanitized persistence and tool metadata."""

        result: dict[str, Any] = {
            "name": self.name,
            "media_type": self.media_type,
            "size": self.size,
        }
        if retained:
            result["path"] = self.reference
        return result

    def read(self, offset: int, limit: int) -> bytes:
        """Read at most limit bytes from a zero-based offset."""

        if isinstance(self.value, bytes):
            return self.value[offset : offset + limit]
        with self.value.open("rb") as stream:
            stream.seek(offset)
            return stream.read(limit)


@dataclass(frozen=True, slots=True)
class RunRequest:
    """Validated text and documents supplied for one execution."""

    text: str
    documents: tuple[RequestDocument, ...]
    retain_documents: bool

    def __post_init__(self) -> None:
        text = self.text.strip()
        documents = tuple(self.documents)
        object.__setattr__(self, "text", text)
        object.__setattr__(self, "documents", documents)
        if not text and not documents:
            raise ValueError("A run request requires text or documents")
        names = [document.name.casefold() for document in documents]
        if len(names) != len(set(names)):
            raise ValueError("Request document names must be unique")

    def metadata(self) -> dict[str, Any]:
        """Return the sanitized durable request record."""

        return {
            "text": self.text,
            "retain_documents": self.retain_documents,
            "documents": [
                document.metadata(retained=self.retain_documents)
                for document in self.documents
            ],
        }


def list_request_documents(
    documents: tuple[RequestDocument, ...],
) -> list[dict[str, Any]]:
    """List request documents using their logical references."""

    return [
        {**document.metadata(), "path": document.reference}
        for document in documents
    ]


def read_request_document(
    documents: tuple[RequestDocument, ...],
    reference: str,
) -> bytes:
    """Read one complete request document by logical reference."""

    document = next(
        (item for item in documents if item.reference == reference),
        None,
    )
    if document is None:
        raise ValueError(f"Unknown request document: {reference}")
    return document.read(0, MAX_DOCUMENT_BYTES)


def request_document_tools(
    documents: tuple[RequestDocument, ...],
) -> list[BaseTool]:
    """Wrap request-document access for agent use."""

    if not documents:
        return []
    documents_by_reference = {
        document.reference: document for document in documents
    }

    @tool("list_request_documents")
    def list_request_documents_tool() -> str:
        """List request documents available to the current execution.

        Call this before read_request_document to discover each document's
        logical path, filename, media type, and byte size. The returned paths
        are stable references and do not expose local filesystem locations.

        Returns:
            A JSON array containing metadata for every request document.
        """

        return json.dumps(
            list_request_documents(documents),
            ensure_ascii=False,
        )

    @tool("read_request_document", parse_docstring=True)
    def read_request_document_tool(
        relative_path: str,
        offset: int = -1,
        limit: int = 16_000,
    ) -> str | list[dict[str, Any]]:
        """Read an entire request document or an optional byte chunk.

        By default, this returns the complete document up to the executor's
        12 MB maximum. Text-like documents return decoded text. Images and
        supported office or PDF documents return model-compatible content
        blocks. Use chunked reading only when a smaller text range is useful.

        Args:
            relative_path: Logical path returned by list_request_documents.
            offset: Use -1 to read the entire file, or a nonnegative value to
                start a chunked read at that zero-based byte position.
            limit: Maximum bytes to return for a chunked read. Used only when
                offset is nonnegative.
        """

        if offset < -1 or offset > MAX_DOCUMENT_BYTES:
            raise ValueError("offset must be -1 or within the supported range")
        if offset >= 0 and (limit < 1 or limit > MAX_TEXT_CHUNK_BYTES):
            raise ValueError(
                f"limit must be between 1 and {MAX_TEXT_CHUNK_BYTES} bytes"
            )
        document = documents_by_reference.get(relative_path)
        if document is None:
            raise ValueError(f"Unknown request document: {relative_path}")

        is_image = document.media_type.startswith("image/")
        is_document = document.media_type in _DOCUMENT_TYPES
        if is_image or is_document:
            data = document.read(0, MAX_DOCUMENT_BYTES)
            encoded = base64.b64encode(data).decode("ascii")
        else:
            read_offset = 0 if offset == -1 else offset
            read_limit = MAX_DOCUMENT_BYTES if offset == -1 else limit
            data = document.read(read_offset, read_limit)

        if is_image:
            return [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": document.media_type,
                        "data": encoded,
                    },
                }
            ]
        if is_document:
            return [
                {
                    "type": "file",
                    "base64": encoded,
                    "mime_type": document.media_type,
                    "filename": document.name,
                }
            ]
        if (
            document.media_type.startswith("text/")
            or document.media_type in _TEXT_TYPES
        ):
            return data.decode("utf-8", errors="replace")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError(
                f"Unsupported request document type: {document.media_type}"
            ) from error

    return [list_request_documents_tool, read_request_document_tool]
