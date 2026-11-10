"""Mock MCP server for testing the MCP tool loader, served over streamable HTTP.

It runs at the `mcp_test` address in this folder's mcp.toml. From the repo root:
    PYTHONPATH=src .venv/bin/python fixtures/mcp_test_example/server.py
"""

import os
from enum import Enum
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

from mcp import types
from mcp.server.fastmcp import FastMCP
from mcp.shared.exceptions import McpError
from pydantic import BaseModel, Field

from executor.settings import load_mcp_servers

mcp = FastMCP("mcp-test")

PAGE_SIZE = int(os.environ.get("MCP_PAGE_SIZE", "1"))  # tools per page; 0 disables pagination


@mcp.tool()
def add(
    a: Annotated[float, Field(description="First number to add.")],
    b: Annotated[float, Field(description="Second number to add; null or omitted means 0.")] = 0.0,
) -> Annotated[float, Field(description="Sum of a and b.")]:
    """Return the sum of a and b."""
    return a + b


@mcp.tool()
def sum_list(
    a: Annotated[list[float], Field(description="Numbers to add together.")],
) -> Annotated[float, Field(description="Sum of all elements in a.")]:
    """Return the sum of all elements in the list a."""
    return sum(a)


class Trend(str, Enum):
    """Direction of a series, from its first value to its last."""

    UP = "up"
    DOWN = "down"
    FLAT = "flat"


class Bucket(BaseModel):
    """Number of values in one histogram bucket."""

    low: float = Field(description="Inclusive lower bound.")
    high: float = Field(description="Exclusive upper bound; the last bucket also includes the maximum.")
    count: int = Field(description="Number of values in the bucket.")


class NumberStats(BaseModel):
    """Summary statistics and histogram for a list of numbers."""

    count: int = Field(description="Number of values.")
    mean: float = Field(description="Arithmetic mean of values.")
    trend: Trend = Field(description="Direction from the first value to the last.")
    buckets: list[Bucket] = Field(
        min_length=1,
        max_length=20,
        description="Equal-width histogram over the value range, one entry per bucket.",
    )


@mcp.tool()
def describe_numbers(
    values: Annotated[
        list[float],
        Field(min_length=1, max_length=1000, description="Numbers to analyze; 1 to 1000 values."),
    ],
    bucket_count: Annotated[
        int, Field(ge=1, le=20, description="Number of equal-width buckets, 1 to 20; null or omitted means 3.")
    ] = 3,
) -> NumberStats:
    """Return count, mean, trend, and a histogram for values."""
    low, high = min(values), max(values)
    width = (high - low) / bucket_count
    if width == 0:
        width = 1.0

    counts = [0] * bucket_count
    for v in values:
        counts[min(int((v - low) / width), bucket_count - 1)] += 1

    if values[-1] > values[0]:
        trend = Trend.UP
    elif values[-1] < values[0]:
        trend = Trend.DOWN
    else:
        trend = Trend.FLAT

    return NumberStats(
        count=len(values),
        mean=sum(values) / len(values),
        trend=trend,
        buckets=[
            Bucket(low=low + i * width, high=low + (i + 1) * width, count=c)
            for i, c in enumerate(counts)
        ],
    )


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
    url = urlparse(load_mcp_servers(Path(__file__).with_name("mcp.toml"))["mcp_test"])
    mcp.settings.host = url.hostname
    mcp.settings.port = url.port
    mcp.settings.streamable_http_path = url.path
    mcp.run(transport="streamable-http")
