"""Per-request time and context reminder.

The model gets one short line before each request, so it always knows how much
wall-clock budget is left, how full its context is, and whether it should be
wrapping up. The line is appended to the request only: it is never persisted to
history, so it cannot grow the context it is warning about.

Sibling of codex: `codex-rs/core/src/context/token_budget_context.rs` and
`core/src/context/rollout_budget.rs`.
"""

from __future__ import annotations

from dataclasses import replace

from pydantic_ai.messages import ModelRequest, UserPromptPart

from ..prompts import instructions

_WRAP_PHASE_SEC = 30 * 60
_FINAL_PHASE_SEC = 10 * 60
_CONTEXT_TIGHT = 85


def advice(seconds_left: float | None, used_percent: int) -> str:
    """Returns the one-line instruction for the current phase."""
    if seconds_left is not None and seconds_left <= _FINAL_PHASE_SEC:
        return (
            "FINAL PHASE: stop calling tools for anything optional, finish the current deliverable,"
            " call set_summary, and answer with the deliverable paths."
        )
    if seconds_left is not None and seconds_left <= _WRAP_PHASE_SEC:
        return "Start wrapping up: finish the current deliverable and prepare the final summary."
    if used_percent >= _CONTEXT_TIGHT:
        return (
            "Context is nearly full. The harness compacts older history; put anything you must keep"
            " into set_summary and into files on disk now."
        )
    return "Keep going."


def budget_text(
    seconds_left: float | None,
    used_fraction: float | None,
    steps: int,
) -> str:
    """Renders the reminder line."""
    used_percent = int(round(max(0.0, min(1.0, used_fraction or 0.0)) * 100))
    minutes = "?" if seconds_left is None else str(max(0, int(seconds_left // 60)))
    return instructions.budget_note(
        minutes=minutes,
        used=used_percent,
        steps=steps,
        advice=advice(seconds_left, used_percent),
    )


def budget_message(
    seconds_left: float | None,
    used_fraction: float | None,
    steps: int,
) -> ModelRequest:
    """Wraps the reminder as a request-only user message."""
    return ModelRequest(
        parts=[UserPromptPart(content=budget_text(seconds_left, used_fraction, steps))]
    )


def attach_note(messages: list[object], text: str) -> list[object]:
    """Appends `text` to the request the model is about to receive.

    The note rides along inside the last request rather than as a request of its
    own, so the history the provider sees keeps alternating, and it is never
    persisted: it is added to the outgoing request only.

    Args:
      messages: The messages for this request.
      text: The note to append.

    Returns:
      A new list holding the note.
    """
    if not text:
        return list(messages)
    if messages and getattr(messages[-1], "kind", "") == "request":
        try:
            last = messages[-1]
            updated = replace(last, parts=[*last.parts, UserPromptPart(content=text)])
            return [*messages[:-1], updated]
        except Exception:  # noqa: BLE001 - fall back to a separate message
            pass
    return [*messages, ModelRequest(parts=[UserPromptPart(content=text)])]


def attach_budget(
    messages: list[object],
    seconds_left: float | None,
    used_fraction: float | None,
    steps: int,
) -> list[object]:
    """Appends the time/context reminder to this request."""
    return attach_note(
        messages, budget_text(seconds_left, used_fraction, steps)
    )
