"""MCP tool loading against the mock servers, each run at its configured localhost address."""

import asyncio
import os
import socket
import subprocess
import sys
import time
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

import mcp.types
import pytest

import executor.tool.mcp_tool as mcp_tool_module
from executor.settings import ExecutorConfigurationError, load_mcp_servers
from executor.tool.mcp_tool import load_mcp_tools
from executor.tool.tool_utils import ToolLoadError

ROOT = Path(__file__).parents[3]
EXAMPLE_DIR = ROOT / "fixtures" / "mcp_test_example"
EXAMPLE_CONFIG = EXAMPLE_DIR / "mcp.toml"


@pytest.fixture(autouse=True)
def _block_live_provider_calls() -> None:
    """Allow HTTP here: these tests only talk to mock servers on localhost."""


def _is_listening(url: str) -> bool:
    parsed = urlparse(url)
    with socket.socket() as probe:
        probe.settimeout(0.2)
        return probe.connect_ex((parsed.hostname, parsed.port)) == 0


@contextmanager
def _serve(script: Path, url: str) -> Generator[None]:
    if _is_listening(url):
        pytest.skip(f"{url} is already in use")
    process = subprocess.Popen(
        [sys.executable, str(script)],
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 15
        while not _is_listening(url):
            if process.poll() is not None or time.monotonic() > deadline:
                pytest.fail(f"mock MCP server {script.name} did not start at {url}")
            time.sleep(0.1)
        yield
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.fixture(scope="module")
def example_servers() -> Generator[dict[str, str], None, None]:
    servers = load_mcp_servers(EXAMPLE_CONFIG)
    with _serve(EXAMPLE_DIR / "server.py", servers["mcp_test"]):
        yield servers


def test_load_mcp_tool_invokes_server_tool(example_servers: dict[str, str]) -> None:
    add = load_mcp_tools(["mcp_test:add"], example_servers)[0]
    assert add.name == "add"
    assert add.invoke({"a": 2, "b": 3}) == {"result": 5.0}


def test_load_mcp_tool_invokes_under_running_event_loop(example_servers: dict[str, str]) -> None:
    add = load_mcp_tools(["mcp_test:add"], example_servers)[0]

    async def call() -> dict[str, float]:
        return add.invoke({"a": 4, "b": 5})

    assert asyncio.run(call()) == {"result": 9.0}


def test_load_mcp_tool_rejects_unknown_tool_name(example_servers: dict[str, str]) -> None:
    with pytest.raises(ToolLoadError, match="no tool 'missing'"):
        load_mcp_tools(["mcp_test:missing"], example_servers)


def test_load_mcp_tools_lists_each_server_once(monkeypatch: pytest.MonkeyPatch) -> None:
    listed: list[str] = []
    schema = {"type": "object", "properties": {}}

    async def fake_list_tools(url: str) -> list[mcp.types.Tool]:
        listed.append(url)
        return [
            mcp.types.Tool(name="add", description="Add.", inputSchema=schema),
            mcp.types.Tool(name="sub", description="Subtract.", inputSchema=schema),
        ]

    monkeypatch.setattr(mcp_tool_module, "_list_tools", fake_list_tools)
    servers = {"a": "http://127.0.0.1:1/mcp", "b": "http://127.0.0.1:2/mcp"}

    tools = load_mcp_tools(["a:add", "a:sub", "b:add"], servers)

    assert [tool.name for tool in tools] == ["add", "sub", "add"]
    assert listed == [servers["a"], servers["b"]]


def test_mcp_tool_drops_null_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    schema = {
        "type": "object",
        "required": ["a"],
        "properties": {
            "a": {"type": "number"},
            "b": {"type": "number", "default": 0.0},
            "c": {"type": "string"},
        },
    }
    sent: list[dict] = []

    async def fake_list_tools(url: str) -> list[mcp.types.Tool]:
        return [mcp.types.Tool(name="add", description="Add.", inputSchema=schema)]

    async def fake_call_tool(url: str, name: str, arguments: dict) -> mcp.types.CallToolResult:
        sent.append(arguments)
        return mcp.types.CallToolResult(content=[mcp.types.TextContent(type="text", text="ok")])

    monkeypatch.setattr(mcp_tool_module, "_list_tools", fake_list_tools)
    monkeypatch.setattr(mcp_tool_module, "_call_tool", fake_call_tool)
    add = load_mcp_tools(["a:add"], {"a": "http://127.0.0.1:1/mcp"})[0]

    add.invoke({"a": 1})
    add.invoke({"a": 1, "b": None, "c": None})

    assert sent == [{"a": 1.0, "b": 0.0}, {"a": 1.0}]


def test_load_mcp_tool_rejects_unknown_server() -> None:
    with pytest.raises(ToolLoadError, match="Unknown MCP server 'nope'"):
        load_mcp_tools(["nope:add"], {"mcp_test": "http://127.0.0.1:1/mcp"})


def test_load_mcp_tool_reports_unreachable_server() -> None:
    with pytest.raises(ToolLoadError, match="Cannot list tools of MCP server 'down'"):
        load_mcp_tools(["down:add"], {"down": "http://127.0.0.1:1/mcp"})


def test_load_mcp_servers_reads_several_servers(tmp_path: Path) -> None:
    config = tmp_path / "mcp.toml"
    config.write_text(
        '[servers.a]\nurl = "http://127.0.0.1:1/mcp"\n[servers.b]\nurl = "http://h:2/mcp"\n',
        encoding="utf-8",
    )
    assert load_mcp_servers(config) == {"a": "http://127.0.0.1:1/mcp", "b": "http://h:2/mcp"}


def test_load_mcp_servers_requires_url(tmp_path: Path) -> None:
    config = tmp_path / "mcp.toml"
    config.write_text("[servers.a]\n", encoding="utf-8")
    with pytest.raises(ExecutorConfigurationError, match="needs a non-empty url"):
        load_mcp_servers(config)
