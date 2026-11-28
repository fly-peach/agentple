"""Cheap token estimates used when the provider reports no context usage.

Sibling of codex: `codex-rs/core/src/compact_token_budget.rs`, which sizes a
window before any response has been measured. The estimate only needs to be
good enough to decide *whether* to compact, never exact.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

# Rough per-part overhead so tool call/return framing is not free.
_FRAME_TOKENS = 8
# An image costs a fixed budget regardless of byte size; providers tile it.
_IMAGE_TOKENS = 800
_CHARS_PER_TOKEN = 4


def _content_tokens(content: Any) -> int:
    if content is None:
        return 0
    if isinstance(content, str):
        return len(content) // _CHARS_PER_TOKEN + _FRAME_TOKENS
    if isinstance(content, Sequence) and not isinstance(content, bytes | bytearray):
        total = _FRAME_TOKENS
        for item in content:
            if isinstance(item, str):
                total += len(item) // _CHARS_PER_TOKEN
            elif isinstance(item, bytes | bytearray):
                total += _IMAGE_TOKENS
            elif hasattr(item, "data") and hasattr(item, "media_type"):
                total += _IMAGE_TOKENS
            else:
                total += len(str(item)) // _CHARS_PER_TOKEN
        return total
    return len(str(content)) // _CHARS_PER_TOKEN + _FRAME_TOKENS


def estimate_tokens(messages: Sequence[Any]) -> int:
    """Estimates the tokens a message history occupies."""
    total = 0
    for message in messages:
        for part in getattr(message, "parts", ()):
            total += _content_tokens(getattr(part, "content", None))
            args = getattr(part, "args", None)
            if args is not None:
                total += len(str(args)) // _CHARS_PER_TOKEN
    return total


def window_fraction(messages: Sequence[Any], context_window: int | None) -> float | None:
    """Returns the estimated fraction of `context_window` in use, or None."""
    if not context_window or context_window <= 0:
        return None
    return estimate_tokens(messages) / float(context_window)
