"""Structured run log: one JSON line per step, on stderr and on the protocol.

Two channels carry the same line:

- `logging` to stderr, which the kit keeps in `~/.cache/plebench/<entry>/serve.log`
  and our local launcher in `serve.err`;
- a `log` frame through `session.log`, so the evaluator's own trial record holds
  the sequence a run took.

Without this a failed run only leaves the relay's raw request frames, which say
what the container was asked but not what the model decided, how big each result
was, or how long it took.

Sibling of codex: `codex-rs/core/src/rollout.rs` (the turn-by-turn rollout log).
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from . import config

logger = logging.getLogger("agentple.steps")


def clip(value: Any, limit: int) -> str:
    """Renders `value` as at most `limit` characters of text."""
    if isinstance(value, str):
        text = value
    else:
        text = json.dumps(value, ensure_ascii=False, default=str)
    if len(text) <= limit:
        return text
    return f"{text[:limit]}...[{len(text) - limit} chars]"


def describe_result(result: Any) -> dict[str, Any]:
    """Summarises a tool result: size, plus what media it carried."""
    summary: dict[str, Any] = {}
    content = getattr(result, "content", None)
    if content is not None:
        return_value = getattr(result, "return_value", "")
        summary["return"] = clip(return_value, config.LOG_RESULT_CHARS)
        parts = list(content) if isinstance(content, (list, tuple)) else []
        summary["attachments"] = [
            {
                "type": type(part).__name__,
                "media": getattr(part, "media_type", None),
                "bytes": len(getattr(part, "data", b"") or b""),
            }
            for part in parts
        ]
        return summary
    summary["bytes"] = len(result) if isinstance(result, str) else None
    summary["return"] = clip(result, config.LOG_RESULT_CHARS)
    return summary


def record(event: str, **fields: Any) -> str:
    """Writes one event to stderr and returns the line."""
    line = json.dumps(
        {"t": round(time.time(), 3), "event": event, **fields},
        ensure_ascii=False,
        default=str,
    )
    if config.LOG_STEPS:
        logger.info(line)
    return line


async def record_and_send(session: Any, event: str, **fields: Any) -> None:
    """Writes one event to stderr and to the evaluator's log; never raises."""
    line = record(event, **fields)
    if not config.LOG_STEPS or session is None:
        return
    try:
        await session.log(line)
    except Exception:  # noqa: BLE001 - logging must never break a task
        pass
