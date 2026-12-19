"""Load each overlay tool reference once and reuse the built tool."""

from collections.abc import Sequence
from pathlib import Path

from langchain_core.tools import BaseTool

from executor.settings import DEFAULT_MCP_CONFIG, load_mcp_servers
from executor.tool.local_tool import load_local_tools
from executor.tool.mcp_tool import load_mcp_tools


class ToolCache:
    """Cache built local and MCP tools by reference for one snapshot.

    Cached tools are shared and carry no node config; copy them per node before
    attaching one. Loaders raise `ToolLoadError` or `ExecutorConfigurationError`;
    failed loads are not cached.
    """

    def __init__(self, snapshot_root: Path, mcp_config: Path = DEFAULT_MCP_CONFIG) -> None:
        self._snapshot_root = snapshot_root
        self._mcp_config = mcp_config
        self._cached_local_tools: dict[str, BaseTool] = {}
        self._cached_mcp_tools: dict[str, BaseTool] = {}

    def local_tools(self, references: Sequence[str]) -> list[BaseTool]:
        """Return `<path>.py:<symbol>` tools in order, loading only uncached references."""

        missing = tuple(r for r in references if r not in self._cached_local_tools)
        if missing:
            split = [reference.rpartition(":") for reference in missing]
            loaded = load_local_tools(
                [f"{self._snapshot_root / path}:{symbol}" for path, _, symbol in split]
            )
            self._cached_local_tools.update(zip(missing, loaded, strict=True))
        return [self._cached_local_tools[r] for r in references]

    def mcp_tools(self, references: Sequence[str]) -> list[BaseTool]:
        """Return `<server>:<tool>` tools in order, loading only uncached references."""

        missing = tuple(r for r in references if r not in self._cached_mcp_tools)
        if missing:
            mcp_config = load_mcp_servers(self._mcp_config)
            loaded = load_mcp_tools(missing, mcp_config)
            self._cached_mcp_tools.update(zip(missing, loaded, strict=True))
        return [self._cached_mcp_tools[r] for r in references]
