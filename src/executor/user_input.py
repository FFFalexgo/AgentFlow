import base64
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.request import Request, urlopen

from langchain_core.tools import BaseTool, tool

MAX_SOURCE_BYTES = 12_000_000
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


@dataclass(frozen=True, slots=True)
class UserInputSource:
    """One read-only source owned by the active execution."""

    reference: str
    name: str
    media_type: str
    kind: Literal["memory", "path", "url"]
    value: bytes | Path | str

    def summary(self) -> dict[str, Any]:
        size = len(self.value) if isinstance(self.value, bytes) else None
        if isinstance(self.value, Path):
            size = self.value.stat().st_size
        return {
            "reference": self.reference,
            "name": self.name,
            "media_type": self.media_type,
            "kind": self.kind,
            "size": size,
        }

    def read(self, offset: int, limit: int) -> tuple[bytes, str]:
        if isinstance(self.value, bytes):
            return self.value[offset : offset + limit + 1], self.media_type
        if isinstance(self.value, Path):
            with self.value.open("rb") as stream:
                stream.seek(offset)
                return stream.read(limit + 1), self.media_type

        request = Request(
            self.value,
            headers={"Range": f"bytes={offset}-{offset + limit}"},
        )
        with urlopen(request, timeout=15) as response:
            media_type = response.headers.get_content_type()
            if getattr(response, "status", 200) == 206:
                return response.read(limit + 1), media_type
            return response.read(offset + limit + 1)[offset:], media_type


def user_input_tools(sources: list[UserInputSource]) -> list[BaseTool]:
    """Expose execution inputs without revealing their underlying locations."""

    if not sources:
        return []

    @tool
    def list_user_inputs() -> str:
        """List the read-only user inputs available to this execution."""

        return json.dumps(
            [source.summary() for source in sources],
            ensure_ascii=False,
        )

    @tool
    def read_user_input(
        reference: str,
        offset: int = 0,
        limit: int = 16_000,
    ) -> str | list[dict[str, Any]]:
        """Read a bounded text range or open one image/document by reference."""

        if offset < 0 or offset > MAX_SOURCE_BYTES:
            raise ValueError("offset is outside the supported range")
        if limit < 1 or limit > MAX_TEXT_CHUNK_BYTES:
            raise ValueError(
                f"limit must be between 1 and {MAX_TEXT_CHUNK_BYTES} bytes"
            )
        source = next(
            (item for item in sources if item.reference == reference),
            None,
        )
        if source is None:
            raise ValueError(f"Unknown user input reference: {reference}")

        media_type = source.media_type
        full_content = media_type.startswith("image/") or (
            media_type in _DOCUMENT_TYPES
        )
        read_limit = MAX_SOURCE_BYTES if full_content else limit
        data, media_type = source.read(0 if full_content else offset, read_limit)
        if not full_content and (
            media_type.startswith("image/") or media_type in _DOCUMENT_TYPES
        ):
            full_content = True
            read_limit = MAX_SOURCE_BYTES
            data, media_type = source.read(0, read_limit)
        if len(data) > read_limit:
            if full_content:
                raise ValueError("User input exceeds the supported size")
            data = data[:read_limit]

        encoded = base64.b64encode(data).decode("ascii")
        if media_type.startswith("image/"):
            return [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": encoded,
                    },
                }
            ]
        if media_type in _DOCUMENT_TYPES:
            return [
                {
                    "type": "file",
                    "base64": encoded,
                    "mime_type": media_type,
                    "name": Path(source.name).stem or "user-input",
                }
            ]
        if media_type.startswith("text/") or media_type in _TEXT_TYPES:
            return data.decode("utf-8", errors="replace")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError(
                f"Unsupported user input type: {media_type}"
            ) from error

    return [list_user_inputs, read_user_input]
