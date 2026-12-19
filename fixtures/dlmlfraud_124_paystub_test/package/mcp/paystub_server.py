"""Mock MCP server for the dlmlfraud_124_paystub package, served over streamable HTTP.

The overlay calls it as `paystub:compute_net_pay`; it runs at the `paystub`
address in config/mcp.toml. Start it before running the package, from the repo root:
    PYTHONPATH=src .venv/bin/python fixtures/dlmlfraud_124_paystub_test/package/mcp/paystub_server.py
"""

import os
from typing import Annotated
from urllib.parse import urlparse

from mcp import types
from mcp.server.fastmcp import FastMCP
from mcp.shared.exceptions import McpError
from pydantic import BaseModel, Field

from executor.settings import load_mcp_servers

mcp = FastMCP("paystub-mcp")

PAGE_SIZE = 1  # tools per page; 
# PAGE_SIZE = 0  # disables pagination


class NetPay(BaseModel):
    """Net pay derived from gross pay and deductions."""

    net_pay: float = Field(description="Gross pay minus the sum of all deductions.")


@mcp.tool()
def compute_net_pay(
    gross: Annotated[float, Field(description="Printed gross pay for the period.")],
    deductions: Annotated[
        list[float],
        Field(description="Printed deduction section totals between gross and net pay."),
    ],
) -> NetPay:
    """Compute net pay as gross pay minus every deduction section total.

    Use this instead of subtracting by hand when checking a net pay line.
    """
    return NetPay(net_pay=round(gross - sum(deductions), 2))


@mcp._mcp_server.list_tools()
async def list_tools_paged(request: types.ListToolsRequest) -> types.ListToolsResult:
    # The cursor is the next offset. The SDK calls with None to refresh its tool cache.
    cursor = request.params.cursor if request is not None and request.params else None
    if cursor is not None and not cursor.isdigit():
        raise McpError(types.ErrorData(code=types.INVALID_PARAMS, message=f"Invalid cursor {cursor!r}"))
    start = int(cursor or 0)
    tools = await mcp.list_tools()
    end = start + PAGE_SIZE if PAGE_SIZE else len(tools)
    return types.ListToolsResult(tools=tools[start:end], nextCursor=str(end) if end < len(tools) else None)


if __name__ == "__main__":
    url = urlparse(load_mcp_servers()["paystub"])
    mcp.settings.host = url.hostname
    mcp.settings.port = url.port
    mcp.settings.streamable_http_path = url.path
    mcp.run(transport="streamable-http")
