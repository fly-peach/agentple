"""MCP bridge: expose a task's Streamable-HTTP MCP servers as three meta-tools.

A task can expose hundreds of tools (~500 KB of schema); registering them all as
function tools would blow up every prompt, so the model discovers and calls them
on demand, mirroring custom-openai's mcp_find / mcp_call pattern.
"""

from __future__ import annotations

import json
from typing import Any

import taskbridge

from . import config


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n[... cut ...]\n{text[-half:]}"


class MCPManager:
    """Lazily connects to the task's MCP servers over the Session.http frames."""

    def __init__(self, session: taskbridge.Session):
        self.session = session
        self._clients: dict[str, taskbridge.MCPClient] = {}

    def _servers(self) -> list[dict[str, Any]]:
        return [s for s in self.session.mcp_servers if isinstance(s, dict)]

    async def _client(self, server: str) -> taskbridge.MCPClient:
        match = None
        for entry in self._servers():
            if entry.get("name") == server or entry.get("url") == server:
                match = entry
                break
        if match is None:
            names = [s.get("name") for s in self._servers()]
            raise ValueError(f"no MCP server named {server!r}; servers: {names}")
        url = str(match.get("url"))
        client = self._clients.get(url)
        if client is None:
            client = taskbridge.MCPClient(self.session, url)
            await client.initialize()
            self._clients[url] = client
        return client

    async def list_servers(self) -> str:
        """List the task's MCP servers (name and url)."""
        return json.dumps(
            [{"name": s.get("name"), "url": s.get("url")} for s in self._servers()],
            ensure_ascii=False,
        )

    async def list_tools(self, server: str) -> str:
        """List one MCP server's tools as name plus a short description."""
        try:
            client = await self._client(server)
            tools = await client.list_tools()
        except (taskbridge.TaskError, taskbridge.MCPError, ValueError) as exc:
            return f"error: {exc}"
        brief = [
            {
                "name": tool.get("name"),
                "description": (tool.get("description") or "")[:200],
            }
            for tool in tools
        ]
        return _clip(json.dumps(brief, ensure_ascii=False), config.TOOL_OUTPUT_CHARS)

    async def call_tool(self, server: str, tool: str, arguments_json: str = "{}") -> str:
        """Call a tool on an MCP server; arguments_json is a JSON object string."""
        try:
            arguments = json.loads(arguments_json or "{}")
            if not isinstance(arguments, dict):
                raise ValueError("arguments_json must be a JSON object")
            client = await self._client(server)
        except (taskbridge.TaskError, taskbridge.MCPError, ValueError) as exc:
            return f"error: {exc}"
        try:
            result = await client.call_tool(tool, arguments)
        except (taskbridge.TaskError, taskbridge.MCPError) as exc:
            return f"error: {exc}"
        return _clip(json.dumps(result, ensure_ascii=False), config.TOOL_OUTPUT_CHARS)