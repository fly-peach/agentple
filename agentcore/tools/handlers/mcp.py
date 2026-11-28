"""MCP bridge: a task's Streamable-HTTP MCP servers as four meta-tools.

A task can expose hundreds of tools (hundreds of KB of schema); registering them
all as function tools would flood every prompt, so the model discovers them on
demand. `mcp_search` is the keyword search codex gives deferred tools; the
listing tools remain for small catalogs.

Sibling of codex: `codex-rs/core/src/tools/handlers/mcp.rs` and
`tool_search{,_spec}.rs`.
"""

from __future__ import annotations

import json
from typing import Any

import taskbridge
from pydantic_ai import RunContext

from ...truncation import clip_middle
from ..runtime import ToolRuntime

LIST_SERVERS_DESCRIPTION = "List the task's MCP servers (name and url)."
LIST_TOOLS_DESCRIPTION = "List one MCP server's tools as name plus a short description."
SEARCH_DESCRIPTION = (
    "Search the task's MCP tools by keyword. Use this first when you need an application's "
    "functionality but do not know the exact tool name."
)
CALL_DESCRIPTION = (
    "Call a tool on an MCP server. arguments_json is a JSON object string, e.g. '{\"query\": \"pump\"}'."
)

_DESCRIPTION_CHARS = 200


class MCPManager:
    """Lazily connects to the task's MCP servers over the Session.http frames."""

    def __init__(self, session: Any):
        self.session = session
        self._clients: dict[str, taskbridge.MCPClient] = {}

    def _servers(self) -> list[dict[str, Any]]:
        return [server for server in self.session.mcp_servers if isinstance(server, dict)]

    async def client(self, server: str) -> taskbridge.MCPClient:
        """Returns (and initialises) the client for `server`."""
        match = None
        for entry in self._servers():
            if entry.get("name") == server or entry.get("url") == server:
                match = entry
                break
        if match is None:
            names = [entry.get("name") for entry in self._servers()]
            raise ValueError(f"no MCP server named {server!r}; servers: {names}")
        url = str(match.get("url"))
        client = self._clients.get(url)
        if client is None:
            client = taskbridge.MCPClient(self.session, url)
            await client.initialize()
            self._clients[url] = client
        return client

    async def tools(self, server: str) -> list[dict[str, Any]]:
        """Returns the tool list of one server."""
        client = await self.client(server)
        return await client.list_tools()


def _brief(tool: dict[str, Any]) -> dict[str, str]:
    """Reduces an MCP tool schema to name plus a short description."""
    return {
        "name": str(tool.get("name", "")),
        "description": (tool.get("description") or "")[:_DESCRIPTION_CHARS],
    }


def _score(query: str, tool: dict[str, Any]) -> int:
    """Scores a tool against a query: name hits weigh more than description hits."""
    name = str(tool.get("name", "")).lower()
    description = (tool.get("description") or "").lower()
    score = 0
    for token in {part for part in query.lower().replace("_", " ").split() if part}:
        if token in name:
            score += 3
        if token in description:
            score += 1
    return score


async def mcp_list_servers(ctx: RunContext[ToolRuntime]) -> str:
    """List the task's MCP servers."""
    manager = ctx.deps.mcp()
    servers = [{"name": s.get("name"), "url": s.get("url")} for s in manager._servers()]
    return json.dumps(servers, ensure_ascii=False)


async def mcp_list_tools(ctx: RunContext[ToolRuntime], server: str) -> str:
    """List one MCP server's tools."""
    try:
        tools = await ctx.deps.mcp().tools(server)
    except (taskbridge.TaskError, taskbridge.MCPError, ValueError) as exc:
        return f"error: {exc}"
    payload = json.dumps([_brief(tool) for tool in tools], ensure_ascii=False)
    return clip_middle(payload, ctx.deps.cfg.TOOL_OUTPUT_CHARS)


async def mcp_search(
    ctx: RunContext[ToolRuntime],
    query: str,
    limit: int = 10,
) -> str:
    """Search the task's MCP tools by keyword."""
    manager = ctx.deps.mcp()
    wanted = max(1, min(int(limit or 10), 50))
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for entry in manager._servers():
        server = str(entry.get("name") or entry.get("url"))
        try:
            tools = await manager.tools(server)
        except (taskbridge.TaskError, taskbridge.MCPError, ValueError) as exc:
            scored.append((0, server, {"name": f"<server unavailable: {exc}>", "description": ""}))
            continue
        for tool in tools:
            hits = _score(query, tool)
            if hits:
                scored.append((hits, server, _brief(tool)))
    scored.sort(key=lambda item: item[0], reverse=True)
    if not scored:
        servers = [entry.get("name") for entry in manager._servers()]
        return f"no MCP tool matched {query!r} (servers: {servers})"
    payload = [
        {"server": server, "name": tool["name"], "description": tool["description"]}
        for _, server, tool in scored[:wanted]
    ]
    return json.dumps(payload, ensure_ascii=False)


async def mcp_call(
    ctx: RunContext[ToolRuntime],
    server: str,
    tool: str,
    arguments_json: str = "{}",
) -> str:
    """Call a tool on an MCP server."""
    try:
        arguments = json.loads(arguments_json or "{}")
        if not isinstance(arguments, dict):
            raise ValueError("arguments_json must be a JSON object")
        client = await ctx.deps.mcp().client(server)
    except (taskbridge.TaskError, taskbridge.MCPError, ValueError) as exc:
        return f"error: {exc}"
    try:
        result = await client.call_tool(tool, arguments)
    except (taskbridge.TaskError, taskbridge.MCPError) as exc:
        return f"error: {exc}"
    return clip_middle(json.dumps(result, ensure_ascii=False), ctx.deps.cfg.TOOL_OUTPUT_CHARS)
