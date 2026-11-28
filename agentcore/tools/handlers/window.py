"""`get_context_remaining` and `new_context_window`.

Both let the model manage its own context instead of being surprised by a
compaction or a rejection. `new_context_window` resets deliberately, but unlike
codex it re-seeds the new window with the task statement and the current
`set_summary`, because a PLE task that forgets its own instruction cannot
recover.

Sibling of codex: `codex-rs/core/src/tools/handlers/get_context_remaining*.rs`
and `new_context_window*.rs`; the reset itself happens in
`agentcore/context/compaction.py` so history is never left with tool returns
whose calls were dropped.
"""

from __future__ import annotations

from pydantic_ai import RunContext

from ...context import estimate
from ..runtime import ToolRuntime

CONTEXT_REMAINING_DESCRIPTION = (
    "Get the remaining tokens in the current context window, and how much of it is used."
)
NEW_CONTEXT_DESCRIPTION = (
    "Start a new context window. Older conversation is dropped; the task statement and your current "
    "set_summary are kept, so write anything you must not lose into set_summary or into a file first."
)

_SUMMARY_KEEP = 8000


def remaining_tokens(ctx: RunContext[ToolRuntime]) -> int | None:
    """Tokens left in the context window, or None when it cannot be known."""
    window = getattr(ctx.model, "context_window", None) or ctx.deps.cfg.CONTEXT_WINDOW
    if not window:
        return None
    fraction = ctx.context_window_used
    if fraction is None:
        fraction = estimate.window_fraction(ctx.messages, window) or 0.0
    return max(0, int(window - fraction * window))


async def get_context_remaining(ctx: RunContext[ToolRuntime]) -> str:
    """Report the remaining context tokens."""
    window = getattr(ctx.model, "context_window", None) or ctx.deps.cfg.CONTEXT_WINDOW
    left = remaining_tokens(ctx)
    if left is None:
        return "context tokens remaining: unknown (the model reports no context window)"
    used_percent = 100 - int(round(left / window * 100)) if window else 0
    advice = (
        "Write what matters into set_summary and files now; the harness will compact history soon."
        if used_percent >= 70
        else "Plenty of context left."
    )
    return f"context tokens remaining: {left} of {window} ({used_percent}% used). {advice}"


async def new_context_window(ctx: RunContext[ToolRuntime]) -> str:
    """Request a fresh context window seeded with the task and the summary."""
    rt = ctx.deps
    summary = (rt.session.final_message or "").strip()
    if len(summary) > _SUMMARY_KEEP:
        summary = summary[:_SUMMARY_KEEP] + "\n[... summary truncated ...]"
    rt.notes["reset_requested"] = True
    rt.notes["reset_summary"] = summary
    return (
        "A new context window will start on the next step: the task statement and your current"
        " summary are kept, everything else is dropped."
    )
