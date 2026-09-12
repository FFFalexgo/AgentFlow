"""Deepagents backend that exposes only selected skill directory names."""

from collections.abc import Sequence

from deepagents.backends.protocol import BackendProtocol, FileInfo, LsResult


class SkillsIndex(BackendProtocol):
    """Expose only selected skill directory names."""

    def __init__(self, names: Sequence[str]) -> None:
        self.names = tuple(names)

    def ls(self, path: str) -> LsResult:
        if path not in {"", "/"}:
            return LsResult(error=f"Unselected skill path: {path}")
        entries = [
            FileInfo(
                path=f"/{name}/",
                is_dir=True,
                size=0,
                modified_at="",
            )
            for name in self.names
        ]
        return LsResult(entries=entries)
