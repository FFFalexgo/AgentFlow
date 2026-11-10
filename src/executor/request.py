"""Typed one-time run requests and bounded document access."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from executor.tool.tool_utils import ToolNonRecoverableException

from executor.validation import validate_relative_path

MAX_DOCUMENT_BYTES = 12_000_000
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
    copy_user_docs: bool = False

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

    def metadata(self) -> dict[str, Any]:
        """Return the sanitized durable request record."""

        return {
            "text": self.text,
            "copy_user_docs": self.copy_user_docs,
            "documents": [
                document.metadata(retained=self.copy_user_docs)
                for document in self.documents
            ],
        }
