"""`update_plan`: the checklist the model maintains while it works.

Codex's schema, including the status field, because a plan the model can mark
`completed` is what keeps a long run honest about what is left.

Sibling of codex: `codex-rs/core/src/tools/handlers/plan{,_spec}.rs`.
"""

from __future__ import annotations

from typing import Literal, TypedDict

from pydantic_ai import RunContext

from ..runtime import ToolRuntime

UPDATE_PLAN_DESCRIPTION = (
    "Updates the task plan. Provide an optional explanation and a list of plan items, each with a "
    "step and a status. At most one step can be in_progress at a time."
)

PlanStatus = Literal["pending", "in_progress", "completed"]

_STATUSES = frozenset({"pending", "in_progress", "completed"})
_MARK = {"completed": "[x]", "in_progress": "[~]", "pending": "[ ]"}


class PlanStep(TypedDict):
    """One step of the plan."""

    step: str
    status: PlanStatus


def render(plan: list[dict[str, str]]) -> str:
    """Renders a plan as a checklist."""
    lines = []
    for index, item in enumerate(plan, start=1):
        mark = _MARK.get(item.get("status", "pending"), "[ ]")
        lines.append(f"{mark} {index}. {item.get('step', '')}")
    return "\n".join(lines)


async def update_plan(
    ctx: RunContext[ToolRuntime],
    plan: list[PlanStep],
    explanation: str | None = None,
) -> str:
    """Replace the plan with `plan`."""
    rt = ctx.deps
    steps: list[dict[str, str]] = []
    for item in plan or []:
        step = str(item.get("step", "")).strip()
        status = str(item.get("status", "pending")).strip()
        if not step:
            return "error: every plan item needs a non-empty step"
        if status not in _STATUSES:
            return f"error: status must be one of pending/in_progress/completed, got {status!r}"
        steps.append({"step": step, "status": status})
    if sum(1 for item in steps if item["status"] == "in_progress") > 1:
        return "error: at most one step can be in_progress; mark the others pending or completed"
    rt.plan = steps
    header = f"plan updated ({len(steps)} steps)"
    if explanation:
        header += f": {explanation.strip()}"
    return f"{header}\n{render(steps)}" if steps else header
