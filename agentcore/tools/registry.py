"""The model-facing tool surface, defined in one place.

Sibling of codex: `codex-rs/core/src/tools/registry.rs` — a tool is a handler
plus a spec, and the registry is the single list of what the model is offered.
"""

from __future__ import annotations

from typing import Any

from pydantic_ai import Tool

from .handlers import (
    checklist,
    files,
    mcp,
    patch,
    plan,
    selfcheck,
    shell,
    summary,
    verify,
    view_image,
    window,
)
from .runtime import ToolRuntime

PLAN_TOOLS = (
    "bash",
    "read_file",
    "view_image",
    "write_file",
    "edit_file",
    "apply_patch",
    "update_plan",
    "save_checklist",
    "save_selfcheck",
    "set_summary",
    "verify_deliverable",
    "get_context_remaining",
    "new_context_window",
)

MCP_TOOLS = ("mcp_list_servers", "mcp_list_tools", "mcp_search", "mcp_call")


def build_tools(runtime: ToolRuntime) -> list[Any]:
    """Builds the tool list for one task session.

    Args:
      runtime: The per-task runtime every handler receives as `ctx.deps`.

    Returns:
      The tools to hand to the agent, in the order they are described.
    """
    tools: list[Any] = [
        Tool(shell.bash, takes_ctx=True, name="bash", description=shell.BASH_DESCRIPTION),
        Tool(
            files.read_file,
            takes_ctx=True,
            name="read_file",
            description=files.READ_DESCRIPTION,
        ),
        Tool(
            view_image.view_image,
            takes_ctx=True,
            name="view_image",
            description=view_image.VIEW_IMAGE_DESCRIPTION,
        ),
        Tool(
            files.write_file,
            takes_ctx=True,
            name="write_file",
            description=files.WRITE_DESCRIPTION,
        ),
        Tool(
            files.edit_file,
            takes_ctx=True,
            name="edit_file",
            description=files.EDIT_DESCRIPTION,
        ),
        Tool(
            patch.apply_patch,
            takes_ctx=True,
            name="apply_patch",
            description=patch.APPLY_PATCH_DESCRIPTION,
        ),
        Tool(
            plan.update_plan,
            takes_ctx=True,
            name="update_plan",
            description=plan.UPDATE_PLAN_DESCRIPTION,
        ),
        Tool(
            checklist.save_checklist,
            takes_ctx=True,
            name="save_checklist",
            description=checklist.CHECKLIST_DESCRIPTION,
        ),
        Tool(
            selfcheck.save_selfcheck,
            takes_ctx=True,
            name="save_selfcheck",
            description=selfcheck.SAVE_SELFCHECK_DESCRIPTION,
        ),
        Tool(
            summary.set_summary,
            takes_ctx=True,
            name="set_summary",
            description=summary.SET_SUMMARY_DESCRIPTION,
        ),
        Tool(
            verify.verify_deliverable,
            takes_ctx=True,
            name="verify_deliverable",
            description=verify.VERIFY_DESCRIPTION,
        ),
        Tool(
            window.get_context_remaining,
            takes_ctx=True,
            name="get_context_remaining",
            description=window.CONTEXT_REMAINING_DESCRIPTION,
        ),
        Tool(
            window.new_context_window,
            takes_ctx=True,
            name="new_context_window",
            description=window.NEW_CONTEXT_DESCRIPTION,
        ),
    ]
    if runtime.session.mcp_servers:
        tools.extend(
            [
                Tool(
                    mcp.mcp_list_servers,
                    takes_ctx=True,
                    name="mcp_list_servers",
                    description=mcp.LIST_SERVERS_DESCRIPTION,
                ),
                Tool(
                    mcp.mcp_list_tools,
                    takes_ctx=True,
                    name="mcp_list_tools",
                    description=mcp.LIST_TOOLS_DESCRIPTION,
                ),
                Tool(
                    mcp.mcp_search,
                    takes_ctx=True,
                    name="mcp_search",
                    description=mcp.SEARCH_DESCRIPTION,
                ),
                Tool(
                    mcp.mcp_call,
                    takes_ctx=True,
                    name="mcp_call",
                    description=mcp.CALL_DESCRIPTION,
                ),
            ]
        )
    return tools


def tool_names(runtime: ToolRuntime) -> list[str]:
    """Returns the names of the tools `build_tools` would offer."""
    return [tool.name for tool in build_tools(runtime)]
