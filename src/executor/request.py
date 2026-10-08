"""Typed one-time run requests and bounded document access."""

import base64
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from executor.tool.tool import (
    ToolNonRecoverableException,
    ToolRecoverableException,
    robust_tool,
)

from langchain_core.tools import BaseTool

from executor.validation import validate_relative_path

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
        validate_relative_path(self.name)
        media_type = self.media_type.strip()
        if len(media_type) > 255 or not _MEDIA_TYPE.fullmatch(media_type):
            raise ToolNonRecoverableException("media_type must be a valid non-empty media type")
        object.__setattr__(self, "media_type", media_type.lower())
        if isinstance(self.value, Path):
            if self.value.is_symlink():
                raise ToolNonRecoverableException(
                    "Request document paths must not be symbolic links"
                )
            if not self.value.is_file():
                raise ToolNonRecoverableException(
                    f"Request document path is not a file: {self.value}"
                )
        elif not isinstance(self.value, bytes):
            raise ToolNonRecoverableException("Request document value must be bytes or a Path")
        if self.size > MAX_DOCUMENT_BYTES:
            raise ToolNonRecoverableException("Request document exceeds the supported size")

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
        elif isinstance(self.value, Path):
            result["source_path"] = str(self.value)
        return result

    def read(self, offset: int, limit: int) -> bytes:
        """Read a bounded byte range without changing storage."""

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

    def __post_init__(self) -> None:
        text = self.text.strip()
        documents = tuple(self.documents)
        object.__setattr__(self, "text", text)
        object.__setattr__(self, "documents", documents)
        if not text and not documents:
            raise ToolNonRecoverableException("A run request requires text or documents")
        names = [document.name.casefold() for document in documents]
        if len(names) != len(set(names)):
            raise ToolNonRecoverableException("Request document names must be unique")

    def metadata(self, *, retained: bool = False) -> dict[str, Any]:
        """Return the sanitized durable request record."""

        return {
            "text": self.text,
            "retain_documents": retained,
            "documents": [
                document.metadata(retained=retained)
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


def _resolve_document(
    documents: tuple[RequestDocument, ...],
    relative_path: str,
) -> RequestDocument:
    """Look up one request document by logical path.

    Accepts a path with or without the "files/" prefix reported by
    list_request_documents.
    """

    reference = (
        relative_path
        if relative_path.startswith("files/")
        else f"files/{relative_path.lstrip('/')}"
    )
    document = None
    for item in documents:
        if item.reference == reference:
            document = item
            break
    if document is None:
        raise ToolRecoverableException(
            f"Unknown request document: {relative_path!r}. "
            "Call list_request_documents to see valid paths."
        )
    return document


def read_request_document(
    documents: tuple[RequestDocument, ...],
    relative_path: str,
    offset: int = 0,
    limit: int = MAX_DOCUMENT_BYTES,
) -> bytes:
    """Read a bounded byte range of one request document by logical path.

    Shared by ExecutionWorkspace.read_request_document() (plain bytes) and
    the read_request_document tool, which layers its own media-type
    branching, base64 encoding, and read-count cap on top of the bytes this
    function returns.
    """

    document = _resolve_document(documents, relative_path)
    return document.read(offset, limit)


def request_document_tools(
    documents: tuple[RequestDocument, ...],
    *,
    session_reads: dict[str, int] | None = None,
    max_per_node: int | None = None,
    max_per_session: int | None = None,
) -> list[BaseTool]:
    """Wrap request-document access for agent use.

    When ``max_per_node`` and/or ``max_per_session`` are set, the full bytes of
    a large image or document are returned only until the relevant cap is hit;
    subsequent reads of the same reference return a short redirect that tells the
    agent to reuse the content already provided and to follow the Response rules
    when the value still cannot be found. ``session_reads`` is a caller-owned
    counter shared across nodes so the session cap spans the whole graph run;
    pass a fresh empty dict per node to reset the per-node counter.
    """

    if not documents:
        return []
    node_reads: dict[str, int] = {}
    session_counter = session_reads if session_reads is not None else {}

    @robust_tool("list_request_documents")
    def list_request_documents_tool() -> str:
        """List the request documents available to this execution.

        Call this first to discover valid document names and media types
        before calling read_request_document.

        Args:
            none.

        Returns:
            A JSON string containing a list of objects, one per request
            document, each with `name`, `media_type`, `size` (bytes), and
            `path` (the logical path to pass to read_request_document).
        """

        return json.dumps(
            list_request_documents(documents),
            ensure_ascii=False,
        )

    @robust_tool("read_request_document")
    def read_request_document_tool(
        relative_path: str,
        offset: int = 0,
        limit: int = MAX_TEXT_CHUNK_BYTES,
    ) -> str | list[dict[str, Any]]:
        """Read one request document by the path from list_request_documents.

        Text-like documents are read in bounded chunks: call again with the
        `offset` shown in the trailing marker to continue reading. Images and
        office/PDF documents are always returned whole as one content block
        (`offset`/`limit` are ignored for them). Once this node or the run
        has read a document's full bytes, later reads of the same document
        return a short redirect instead of the content again.

        Args:
            relative_path: The document's `path` from list_request_documents,
                with or without the leading "files/".
            offset: Byte offset to resume a bounded text read from (ignored
                for images/documents).
            limit: Maximum bytes to return for a text read, up to
                MAX_TEXT_CHUNK_BYTES (ignored for images/documents).

        Returns:
            Decoded text for text-like documents, followed by a marker
            showing the byte range read and the offset to continue from; or
            a list of one image or file content block for images and
            office/PDF documents.
        """

        if offset < 0 or offset > MAX_DOCUMENT_BYTES:
            raise ToolRecoverableException(
                "offset is outside the supported range. it must be "
                "between 0 and MAX_DOCUMENT_BYTES"
            )
        if limit < 1 or limit > MAX_TEXT_CHUNK_BYTES:
            raise ToolRecoverableException(
                f"limit must be between 1 and {MAX_TEXT_CHUNK_BYTES} bytes"
            )
        document = _resolve_document(documents, relative_path)
        reference = document.reference

        is_image = document.media_type.startswith("image/")
        is_document = document.media_type in _DOCUMENT_TYPES

        if is_image or is_document:
            # Whole-file reads: cap by document, so re-sending the full
            # bytes again is blocked.
            _document_read_capped(
                reference,
                node_reads,
                session_counter,
                max_per_node,
                max_per_session,
            )

            data = read_request_document(documents, reference)
            encoded = base64.b64encode(data).decode("ascii")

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
                        "name": Path(document.name).stem or "request-document",
                    }
            ]
        else:
            # Paged text reads: cap by (document, offset) so re-reading an
            # already-shown chunk is blocked, but paging to a new offset
            # to continue reading is not.
            _document_read_capped(
                f"{reference}@{offset}",
                node_reads,
                session_counter,
                max_per_node,
                max_per_session,
            )

            data = read_request_document(documents, reference, offset, limit)

            if (
                document.media_type.startswith("text/")
                or document.media_type in _TEXT_TYPES
            ):
                text = data.decode("utf-8", errors="replace")
            else:
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError as error:
                    raise ToolNonRecoverableException(
                        f"Unsupported request document type: {document.media_type}"
                    ) from error
            end = offset + len(data)
            return (
                f"{text}\n\n"
                f"[Read bytes {offset}-{end} of {document.size} total "
                f"(offset={offset}, limit={limit}). Call again with "
                f"offset={end} to continue if more content is needed.]"
            )

    return [list_request_documents_tool, read_request_document_tool]


def _document_read_capped(
    reference: str,
    node_reads: dict[str, int],
    session_reads: dict[str, int],
    max_per_node: int | None,
    max_per_session: int | None,
) -> str | None:
    """Count one large read; return a redirect message when a cap is exceeded.

    Returns None when the read is allowed (and records it). When a cap is hit,
    the message points the agent at the content already provided above and to
    the Response rules, so a capped read fails through to the defined fallback
    instead of prompting more re-reads.
    """

    node_count = node_reads.get(reference, 0)
    session_count = session_reads.get(reference, 0)
    if max_per_node is not None and node_count >= max_per_node:
        raise ToolRecoverableException(
            f"{reference} was already provided above {node_count} time(s) in "
            "this node; reuse that content instead of re-reading. If the value "
            "you need is still not present in the material already provided, "
            "stop reading and follow the Response rules in your instructions."
        )
    if max_per_session is not None and session_count >= max_per_session:
        raise ToolRecoverableException(
            f"{reference} was already provided earlier in this run "
            f"{session_count} time(s); reuse that content instead of "
            "re-reading. If the value you need is still not present in the "
            "material already provided, stop reading and follow the Response "
            "rules in your instructions."
        )
    node_reads[reference] = node_count + 1
    session_reads[reference] = session_count + 1
    return None
