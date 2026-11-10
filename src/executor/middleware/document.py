"""Request/resource documents exposed to an agent as middleware.

Holds the typed document model (`RequestDocument`) and the
`list_request_documents`/`read_request_document` tools an agent uses to
discover and read them, bundled as a single `DocumentMiddleware`: it builds
the tools and can restrict which documents one node is allowed to see and
    read through `DocumentPermission` allow/deny rules.
"""


import base64
import fnmatch
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from langchain.agents.middleware.types import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.tools import BaseTool

from executor.tool.tool_utils import (
    ToolNonRecoverableException,
    ToolRecoverableException,
    enable_recoverable_arguments,
    robust_tool,
)
from executor.validation import validate_relative_path

from executor.request import RequestDocument

MAX_DOCUMENT_BYTES = 12_000_000
MAX_TEXT_CHUNK_BYTES = 64_000
DEFAULT_MAX_READS_PER_NODE = 3
DEFAULT_MAX_READS_PER_SESSION = 10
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


# -- Document middleware -------------------------------------------

@dataclass(frozen=True, slots=True)
class DocumentPermission:
    """One read allow/deny rule matched against a document's logical reference.

    `paths` are `fnmatch` patterns matched against a document's `files/<name>`
    reference (e.g. `"files/*.csv"`); unlike filesystem globs, a plain `*`
    already matches across `/`, so there is no separate `**` syntax.
    """

    paths: tuple[str, ...]
    mode: Literal["allow", "deny"] = "allow"


DEFAULT_PERMISSIONS: tuple[DocumentPermission, ...] = ()


class DocumentMiddleware(AgentMiddleware):
    """Expose request/resource documents as capped, permission-checked tools.

    Builds the `list_request_documents`/`read_request_document` tools for a
    fixed set of documents, and adds reference-pattern allow/deny permission
    rules, so a caller can scope which documents one node may see and read
    without changing the documents passed in. Both tools are gated:
    `list_request_documents` omits denied documents and
    `read_request_document` refuses to read one.

    When `max_per_node`/`max_per_session` are set, the full bytes of a large
    image or document are returned only until the relevant cap is hit;
    subsequent reads of the same reference return a short redirect telling
    the agent to reuse the content already provided. `session_reads` is a
    caller-owned counter shared across nodes so the session cap spans the
    whole graph run; pass a fresh empty dict per node to reset the per-node
    counter.

    Usage: `create_deep_agent(..., middleware=[DocumentMiddleware(documents)])`.
    """

    def __init__(
        self,
        documents: tuple[RequestDocument, ...],
        *,
        session_reads: dict[str, int] | None = None,
        max_per_node: int | None = DEFAULT_MAX_READS_PER_NODE,
        max_per_session: int | None = DEFAULT_MAX_READS_PER_SESSION,
        permissions: Sequence[DocumentPermission] = DEFAULT_PERMISSIONS,
    ) -> None:
        self.documents = tuple(documents)
        self.permissions = tuple(permissions)
        self.tools = self._build_tools(session_reads, max_per_node, max_per_session)

    def _build_tools(
        self,
        session_reads: dict[str, int] | None,
        max_per_node: int | None,
        max_per_session: int | None,
    ) -> list[BaseTool]:
        if not self.documents:
            return []
        documents = self.documents
        permissions = self.permissions
        node_reads: dict[str, int] = {}
        session_counter = session_reads if session_reads is not None else {}

        @robust_tool("list_request_documents")
        def list_request_documents_tool() -> str:
            """List the request documents available to this execution.

            Call this first to discover valid document names and media types
            before calling read_request_document. Documents this node has no
            permission to read are omitted.

            Args:
                none.

            Returns:
                A JSON string containing a list of objects, one per readable
                request document, each with `name`, `media_type`, `size`
                (bytes), and `path` (the logical path to pass to
                read_request_document).
            """

            return json.dumps(
                list_request_documents(documents, permissions),
                ensure_ascii=False,
            )

        # Do not set parse_docstring=True: this tool's return value is
        # either text or a raw image/file content-block list with sensitive information,
        # not a schema `with_output_schema`/docstring parsing can describe.
        @robust_tool("read_request_document")
        def read_request_document_tool(
            relative_path: str,
            offset: int = 0,
        ) -> str | list[dict[str, Any]]:
            """Read one request document by the path from list_request_documents.

            Text-like documents are read in bounded chunks: call again with the
            `offset` shown in the trailing marker to continue reading. Images and
            office/PDF documents are always returned whole as one content block
            (`offset`/`limit` are ignored for them). Once this node or the run
            has read a document's full bytes, later reads of the same document
            return a short redirect instead of the content again. A document
            this node has no permission to read is refused instead of read.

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
                    f"offset is outside the supported range. it must be "
                    f"between 0 and {MAX_DOCUMENT_BYTES}"
                )
            document = _resolve_document(documents, relative_path)
            reference = document.reference
            if _is_denied(reference, permissions):
                raise ToolRecoverableException(
                    f"Access to {reference!r} is not permitted for this node. "
                    "Call list_request_documents to see the documents available "
                    "to this node."
                )
            if offset >= document.size:
                raise ToolRecoverableException(
                    f"offset {offset} is at or past the end of {reference}, "
                    f"which is {document.size} bytes. There is nothing further "
                    "to read; use the content already provided."
                )

            is_image = document.media_type.startswith("image/")
            is_document = document.media_type in _DOCUMENT_TYPES
            is_text = (
                document.media_type.startswith("text/")
                or document.media_type in _TEXT_TYPES
            )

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
                return [
                    {
                        "type": "file",
                        "base64": encoded,
                        "mime_type": document.media_type,
                        "name": Path(document.name).stem or "request-document",
                    }
                ]

            # Paged text reads: cap by (document, offset) so re-reading an
            # already-shown chunk is blocked, but paging to a new offset
            # to continue reading is not.
            elif is_text:
                _document_read_capped(
                    f"{reference}@{offset}",
                    node_reads,
                    session_counter,
                    max_per_node,
                    max_per_session,
                )

                data = read_request_document(documents, reference, offset, MAX_TEXT_CHUNK_BYTES)
                text = data.decode("utf-8", errors="replace")
                end = offset + len(data)
                return (
                    f"{text}\n\n"
                    f"[Read bytes {offset}-{end} of {document.size} total "
                    f"(offset={offset}, limit={MAX_TEXT_CHUNK_BYTES}). Call again with "
                    f"offset={end} to continue if more content is needed.]"
                )
            else:
                raise ToolNonRecoverableException(
                    f"{document.media_type} is an unsupported file type"
                )

        return enable_recoverable_arguments(
            [list_request_documents_tool, read_request_document_tool]
        )

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse:
        """Run the model call (available-documents block disabled)."""

        return handler(request)

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Any],
    ) -> ModelResponse:
        """Run the async model call (available-documents block disabled)."""

        return await handler(request)


# -- Helpers -------------------------------------------------------------


def list_request_documents(
    documents: tuple[RequestDocument, ...],
    permissions: tuple[DocumentPermission, ...] = DEFAULT_PERMISSIONS,
) -> list[dict[str, Any]]:
    """List request documents using their logical references.

    Documents denied by `permissions` are omitted entirely.
    """

    return [
        {**document.metadata(), "path": document.reference}
        for document in documents
        if not _is_denied(document.reference, permissions)
    ]


def _reference_for(relative_path: str) -> str:
    """Normalize a tool-call path to the `files/<name>` form documents use."""

    if relative_path.startswith("files/"):
        return relative_path
    return f"files/{relative_path.lstrip('/')}"


def _resolve_document(
    documents: tuple[RequestDocument, ...],
    relative_path: str,
) -> RequestDocument:
    """Look up one request document by logical path.

    Accepts a path with or without the "files/" prefix reported by
    list_request_documents.
    """

    reference = _reference_for(relative_path)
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


def _document_read_capped(
    reference: str,
    node_reads: dict[str, int],
    session_reads: dict[str, int],
    max_per_node: int | None,
    max_per_session: int | None,
) -> None:
    """Count one large read; raise a redirect message when a cap is exceeded.

    Records the read when allowed. When a cap is hit, the message points the
    agent at the content already provided above and to the Response rules, so
    a capped read fails through to the defined fallback instead of prompting
    more re-reads.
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


def _is_denied(reference: str, permissions: tuple[DocumentPermission, ...]) -> bool:
    """Return whether the first matching permission rule denies `reference`."""

    for rule in permissions:
        if any(fnmatch.fnmatchcase(reference, pattern) for pattern in rule.paths):
            return rule.mode == "deny"
    return False
