"""Minimal MCP client: discover tools, convert them to LangChain tools whose
arguments are validated by Pydantic models derived from their JSON Schemas, and
invoke one.

Start the server first (it is a separate process), then from the repo root:
    PYTHONPATH=src .venv/bin/python fixtures/mcp_test_example/server.py
    PYTHONPATH=src .venv/bin/python fixtures/mcp_test_example/client.py
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import mcp.client.session
import mcp.types
from langchain_core.tools import StructuredTool
from mcp.client.streamable_http import streamable_http_client

from executor.settings import load_mcp_servers
from executor.utils import json_schema_to_pydantic_type

SERVER_URL = load_mcp_servers(Path(__file__).with_name("mcp.toml"))["mcp_test"]


def to_langchain_tool(session: mcp.client.session.ClientSession, tool: mcp.types.Tool) -> StructuredTool:
    """Wrap one MCP tool as a LangChain tool; arguments and result are validated by Pydantic models."""
    input_model = json_schema_to_pydantic_type(tool.inputSchema, f"{tool.name}Input")
    output_model = json_schema_to_pydantic_type(tool.outputSchema, f"{tool.name}Output") if tool.outputSchema else None

    async def call(**kwargs: Any) -> str:
        # Drop None so the server applies its own defaults.
        arguments = {k: v for k, v in kwargs.items() if v is not None}
        result = await session.call_tool(tool.name, arguments)
        if result.isError:
            raise RuntimeError(f"tool {tool.name!r} failed: {result.content}")
        if output_model is None:
            return "\n".join(block.text for block in result.content if isinstance(block, mcp.types.TextContent))
        return output_model.model_validate(result.structuredContent).model_dump_json()

    return StructuredTool.from_function(
        coroutine=call,
        name=tool.name,
        description=tool.description or "",
        args_schema=input_model,
    )


async def main() -> None:
    async with streamable_http_client(SERVER_URL) as (read, write, _), mcp.client.session.ClientSession(read, write) as session:
        await session.initialize()

        # 1. Discover the tools the server advertises, following nextCursor until the server stops paginating.
        tools: list[mcp.types.Tool] = []
        cursor: str | None = None
        while True:
            print(f"Fetching tools page from MCP server with cursor: {cursor}")
            page = await session.list_tools(params=mcp.types.PaginatedRequestParams(cursor=cursor))
            tools.extend(page.tools)
            cursor = page.nextCursor
            if cursor is None:
                break
        for tool in tools:
            print(f"\n{tool.name}: {tool.description}")
            print(f"  input schema : {json.dumps(tool.inputSchema)}")
            print(f"  output schema: {json.dumps(tool.outputSchema)}")

        # 2. Load one MCP tool as a LangChain tool; its arguments are validated by the generated model.
        add = to_langchain_tool(session, next(t for t in tools if t.name == "add"))
        print(f"\n{add.name} args: {json.dumps(add.args)}")

        # 3. Invoke it the way an agent would: dict of arguments in, string out.
        response = await add.ainvoke({"a": 2, "b": 3})
        print(f"\n{add.name} -> {response}")


if __name__ == "__main__":
    asyncio.run(main())
