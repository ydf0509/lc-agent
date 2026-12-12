"""MCP persistent connections must not be bound to the task that happened to open them.

The MCP SDK transports run on anyio task groups, whose cancel scopes belong to the
task that entered them. A connection opened from a tool call (reconnect) used to
cancel that tool call when the server process died later.
"""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import anyio
import pytest

from lc_agent.mcp.manager import McpManager


class _FakeSession:
    def __init__(self, read, write) -> None:
        self.calls = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def initialize(self):
        return None

    async def list_tools(self):
        return SimpleNamespace(tools=[SimpleNamespace(name="probe", description="", inputSchema={})])

    async def call_tool(self, name, arguments):
        self.calls += 1
        return SimpleNamespace(content=[SimpleNamespace(text="ok")])


def _install_fake_stdio(monkeypatch, kill: asyncio.Event, entered_in: list):
    @asynccontextmanager
    async def fake_stdio_client(params):
        entered_in.append(asyncio.current_task())
        async with anyio.create_task_group() as tg:
            async def watch_process():
                await kill.wait()
                raise RuntimeError("server process died")

            tg.start_soon(watch_process)
            yield ("read", "write")
            tg.cancel_scope.cancel()

    monkeypatch.setattr("mcp.client.stdio.stdio_client", fake_stdio_client)
    monkeypatch.setattr("mcp.ClientSession", _FakeSession)


@pytest.mark.asyncio
async def test_server_death_does_not_cancel_the_task_that_connected(monkeypatch):
    kill = asyncio.Event()
    entered_in: list = []
    _install_fake_stdio(monkeypatch, kill, entered_in)
    manager = McpManager({"srv": {"type": "stdio", "command": "fake"}})

    async def tool_call_that_reconnects():
        await manager._connect_server("srv", manager._config["srv"])
        assert manager.get_server("srv").status == "connected"
        await asyncio.sleep(0.2)  # the tool call keeps working after reconnecting
        return "finished"

    caller = asyncio.create_task(tool_call_that_reconnects())
    await asyncio.sleep(0.05)
    kill.set()

    assert await caller == "finished"
    assert entered_in and entered_in[0] is not caller
    await manager.shutdown()


@pytest.mark.asyncio
async def test_shutdown_from_another_task_closes_connection(monkeypatch):
    kill = asyncio.Event()
    entered_in: list = []
    _install_fake_stdio(monkeypatch, kill, entered_in)
    manager = McpManager({"srv": {"type": "stdio", "command": "fake"}})

    await asyncio.create_task(manager.connect_all())
    assert await manager.call_tool("srv", "probe", {}) == "ok"

    await asyncio.create_task(manager.shutdown())

    assert manager._sessions == {}
    assert manager._server_contexts == {}


@pytest.mark.asyncio
async def test_call_after_server_death_reconnects_without_cancelling_caller(monkeypatch):
    kill = asyncio.Event()
    entered_in: list = []
    _install_fake_stdio(monkeypatch, kill, entered_in)
    manager = McpManager({"srv": {"type": "stdio", "command": "fake"}})
    await manager.connect_all()

    kill.set()
    await asyncio.sleep(0.05)
    kill.clear()

    dead_session = manager._sessions["srv"]

    async def failing_call(name, arguments):
        raise anyio.ClosedResourceError()

    dead_session.call_tool = failing_call

    assert await asyncio.create_task(manager.call_tool("srv", "probe", {})) == "ok"
    assert manager._sessions["srv"] is not dead_session
    await manager.shutdown()
