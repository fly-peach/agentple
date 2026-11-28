"""`save_checklist`: the requirements list the run is graded against.

The rubric tasks score the fraction of weighted criteria the deliverable
actually states, so the single most useful habit is to turn the instruction into
an explicit list of requirements and then answer every line of it. Keeping that
list in the harness means the verification phase can restate it after a context
compaction, when the model may no longer remember what it promised.
"""

from __future__ import annotations

from pydantic_ai import RunContext

from ..runtime import ToolRuntime

CHECKLIST_DESCRIPTION = (
    "Save the ordered list of requirements the deliverable must satisfy, one line each, taken from the "
    "task instruction and the records it names. Call this once after reading the instruction; the "
    "harness restates the list during the verify phase."
)

_MAX_ITEMS = 60
_MAX_ITEM_CHARS = 400


async def save_checklist(ctx: RunContext[ToolRuntime], items: list[str]) -> str:
    """Store the deliverable requirements for the rest of the run."""
    cleaned = [str(item).strip()[:_MAX_ITEM_CHARS] for item in (items or [])]
    cleaned = [item for item in cleaned if item][:_MAX_ITEMS]
    if not cleaned:
        return "error: give at least one requirement"
    ctx.deps.checklist = cleaned
    rendered = "\n".join(f"{index}. {item}" for index, item in enumerate(cleaned, start=1))
    return f"checklist saved ({len(cleaned)} requirements)\n{rendered}"
