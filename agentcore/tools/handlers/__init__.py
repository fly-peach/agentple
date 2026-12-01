"""`mcp_*`: reach the task's local applications.

Named in the model-facing surface as `mcp_list_servers`, `mcp_list_tools`,
`mcp_search` and `mcp_call`; see `mcp.py`.
"""

from __future__ import annotations

from . import (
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

__all__ = [
    "checklist",
    "files",
    "mcp",
    "patch",
    "plan",
    "selfcheck",
    "shell",
    "summary",
    "verify",
    "view_image",
    "window",
]
