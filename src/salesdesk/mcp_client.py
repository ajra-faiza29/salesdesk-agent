"""Connects the agent to an MCP tool server and adapts its tools to the
Claude Messages API tool format."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import Any, Protocol

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


@dataclass
class ToolOutcome:
    text: str
    is_error: bool = False
    data: dict | None = None  # structured result, when the tool returned one


class ToolProvider(Protocol):
    def tool_definitions(self) -> list[dict]: ...

    async def call(self, name: str, arguments: dict) -> ToolOutcome: ...


class MCPToolProvider:
    """A live MCP client session. Create with `MCPToolProvider.connect()`."""

    def __init__(self, session: ClientSession, tools: list[Any]):
        self._session = session
        self._tools = tools

    def tool_definitions(self) -> list[dict]:
        return [
            {
                "name": t.name,
                "description": t.description or "",
                "input_schema": t.input_schema,
            }
            for t in self._tools
        ]

    async def call(self, name: str, arguments: dict) -> ToolOutcome:
        try:
            result = await self._session.call_tool(name, arguments, read_timeout_seconds=120)
        except Exception as exc:  # transport or protocol failure: report it to the model
            return ToolOutcome(text=f"Tool {name} failed: {exc}", is_error=True)
        text = "\n".join(
            block.text for block in (result.content or []) if getattr(block, "type", "") == "text"
        )
        data = result.structured_content
        if data is None and text:
            try:
                parsed = json.loads(text)
                data = parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                pass
        if data is not None and "result" in data and len(data) == 1 and isinstance(data["result"], dict):
            data = data["result"]
        return ToolOutcome(text=text or json.dumps(data), is_error=bool(result.is_error), data=data)

    @classmethod
    @asynccontextmanager
    async def connect(
        cls, command: str | None = None, args: list[str] | None = None
    ) -> AsyncIterator[MCPToolProvider]:
        """Spawn the tool server (default: this package's server) over stdio."""
        params = StdioServerParameters(
            command=command or sys.executable,
            args=args if args is not None else ["-m", "salesdesk.tool_server"],
            env={**os.environ},
        )
        async with AsyncExitStack() as stack:
            read, write = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            listed = await session.list_tools()
            yield cls(session, list(listed.tools))
