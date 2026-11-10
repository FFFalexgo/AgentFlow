"""Load overlay `mcp_tools` references into LangChain tools.

A reference is `<server>:<tool-name>`: `<server>` names an entry of the MCP
server registry (`config/mcp.toml`) and `<tool-name>` a tool that server
advertises. The server is a separate, already-running process reached over
streamable HTTP. A session is opened once at load time to read the tool's
schemas, then once per call.
"""

import asyncio
from collections.abc import AsyncGenerator, Coroutine, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Any

import mcp.client.session
import mcp.types
from langchain_core.tools import BaseTool
from mcp.client.streamable_http import streamable_http_client
from pydantic_core import to_jsonable_python

from executor.tool.tool_utils import (
    ToolLoadError,
    ToolRecoverableException,
    robust_tool,
    with_output_schema,
)
from executor.utils import json_schema_to_pydantic_type


def _run(coroutine: Coroutine[Any, Any, Any]) -> Any:
    # A worker thread keeps this usable from sync code under a running event loop.
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coroutine).result()


@asynccontextmanager
async def _session(url: str) -> AsyncGenerator[mcp.client.session.ClientSession]:
    async with streamable_http_client(url) as (read, write, _), mcp.client.session.ClientSession(read, write) as session:
        await session.initialize()
        yield session


async def _list_tools(url: str) -> list[mcp.types.Tool]:
    async with _session(url) as session:
        tools: list[mcp.types.Tool] = []
        cursor: str | None = None
        while True:
            page = await session.list_tools(params=mcp.types.PaginatedRequestParams(cursor=cursor))
            tools.extend(page.tools)
            cursor = page.nextCursor
            if cursor is None:
                return tools


async def _call_tool(url: str, name: str, arguments: dict[str, Any]) -> mcp.types.CallToolResult:
    async with _session(url) as session:
        return await session.call_tool(name, arguments)


def load_mcp_tools(references: Sequence[str], servers: Mapping[str, str]) -> list[BaseTool]:
    """Load `<server>:<tool-name>` references in order, listing each server's tools once.

    `servers` maps server names to their streamable-HTTP URLs.
    """

    listings: dict[str, dict[str, mcp.types.Tool]] = {}
    tools: list[BaseTool] = []
    for reference in references:
        server, _, name = reference.rpartition(":")
        url = servers.get(server)
        if url is None:
            raise ToolLoadError(
                f"Unknown MCP server {server!r} in {reference!r}; "
                f"configured: {', '.join(servers) or 'none'}"
            )
        if server not in listings:
            try:
                listed = _run(_list_tools(url))
            except Exception as error:
                raise ToolLoadError(f"Cannot list tools of MCP server {server!r} at {url}: {error}") from error
            listings[server] = {tool.name: tool for tool in listed}
        spec = listings[server].get(name)
        if spec is None:
            raise ToolLoadError(
                f"MCP server {server!r} has no tool {name!r}; available: {', '.join(listings[server])}"
            )
        tools.append(_build_tool(reference, url, spec))
    return tools


def _build_tool(reference: str, url: str, spec: mcp.types.Tool) -> BaseTool:
    name = spec.name
    try:
        input_model = json_schema_to_pydantic_type(spec.inputSchema, f"{name}Input")
        output_model = (
            json_schema_to_pydantic_type(spec.outputSchema, f"{name}Output")
            if spec.outputSchema
            else None
        )
    except ValueError as error:
        raise ToolLoadError(f"Unsupported schema for MCP tool {reference}: {error}") from error

    def call(**kwargs: Any) -> Any:
        # Drop None so the server applies its own defaults.
        arguments = {k: v for k, v in to_jsonable_python(kwargs).items() if v is not None}
        result = _run(_call_tool(url, name, arguments))
        text = "\n".join(
            block.text for block in result.content if isinstance(block, mcp.types.TextContent)
        )
        if result.isError:
            raise ToolRecoverableException(text)
        return result.structuredContent if output_model is not None else text

    tool_instance = robust_tool(
        name, args_schema=input_model, description=spec.description or ""
    )(call)
    if output_model is not None:
        tool_instance = with_output_schema(output_model)(tool_instance)
    return tool_instance
