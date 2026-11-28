"""`set_summary`: the final message that survives a timeout.

The PLE protocol sends `session.final_message` when the task is cut off, so the
agent must be able to set it as it goes. Codex has no equivalent because its
turns are not killed mid-flight.

Sibling of codex: none; this is PLE-specific.
"""

from __future__ import annotations

from pydantic_ai import RunContext

from ..runtime import ToolRuntime

SET_SUMMARY_DESCRIPTION = (
    "Save the current best final summary. It is sent to the evaluator if the task is cut off by the "
    "time limit, so keep it current: name every deliverable, its absolute path, and the key results."
)

_MAX_CHARS = 1_000_000


async def set_summary(ctx: RunContext[ToolRuntime], summary: str) -> str:
    """Save the current best final summary."""
    text = (summary or "")[:_MAX_CHARS]
    ctx.deps.session.final_message = text
    return f"summary saved ({len(text)} chars)"


__all__ = ["set_summary", "SET_SUMMARY_DESCRIPTION"]
