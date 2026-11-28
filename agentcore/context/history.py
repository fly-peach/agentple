"""Deterministic history trimming and transcript rendering.

This is the cheap first stage of compaction: it never calls a model, so it can
run on every step once the context starts filling. It keeps the task
instruction and the most recent turns intact and squeezes everything older:
tool returns get clipped, images become text placeholders, and reasoning is
dropped.

Sibling of codex: `codex-rs/core/src/context_manager/normalize.rs` plus the
`compact_retained_tool_outputs` behaviour in `core/src/compact.rs`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from .estimate import estimate_tokens
from ..truncation import clip_middle, image_placeholder

# Split a too-long transcript one third head / two thirds tail: the tail holds
# the most recent work, the head holds the task statement.
_HEAD_SHARE = 3


def _part_text(part: Any, tool_chars: int, args_chars: int) -> str:
    """Renders one part as the transcript line a summarizer would read."""
    kind = getattr(part, "part_kind", "")
    content = getattr(part, "content", None)
    if kind == "tool-return":
        return f"[tool {getattr(part, 'tool_name', '?')}] {_content_text(content, tool_chars)}"
    if kind in ("tool-call", "builtin-tool-call"):
        args = getattr(part, "args", None)
        return f"[call {getattr(part, 'tool_name', '?')}] {clip_middle(str(args), args_chars)}"
    if kind == "thinking":
        return ""
    return _content_text(content, tool_chars)


def _content_text(content: Any, limit: int) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return clip_middle(content, limit)
    if isinstance(content, Sequence) and not isinstance(content, bytes | bytearray):
        pieces: list[str] = []
        for item in content:
            if isinstance(item, str):
                pieces.append(item)
            elif hasattr(item, "media_type") and hasattr(item, "data"):
                pieces.append(image_placeholder(item.media_type, len(item.data)))
            else:
                pieces.append(clip_middle(str(item), limit))
        return clip_middle(" ".join(pieces), limit)
    return clip_middle(str(content), limit)


def _clip_part(part: Any, tool_chars: int, args_chars: int) -> Any:
    """Returns `part` with its bulk squeezed, or the part unchanged."""
    kind = getattr(part, "part_kind", "")
    try:
        if kind == "tool-return":
            content = getattr(part, "content", None)
            if isinstance(content, str) and len(content) > tool_chars:
                suffix = " [clipped from history]"
                return replace(part, content=clip_middle(content, tool_chars) + suffix)
            if isinstance(content, Sequence) and not isinstance(content, bytes | bytearray):
                if any(hasattr(item, "media_type") for item in content):
                    return replace(part, content=_content_text(content, tool_chars))
            return part
        if kind in ("tool-call", "builtin-tool-call"):
            args = getattr(part, "args", None)
            rendered = str(args) if args is not None else ""
            if len(rendered) > args_chars:
                return replace(part, args={"_clipped": clip_middle(rendered, args_chars)})
            return part
        if kind == "thinking":
            return None
    except Exception:  # noqa: BLE001 - a part we cannot rebuild is kept as is
        return part
    return part


def _clip_message(message: Any, tool_chars: int, args_chars: int) -> Any:
    parts = getattr(message, "parts", ())
    clipped: list[Any] = []
    changed = False
    for part in parts:
        new_part = _clip_part(part, tool_chars, args_chars)
        if new_part is None:
            changed = True
            continue
        changed = changed or new_part is not part
        clipped.append(new_part)
    if not changed:
        return message
    try:
        return replace(message, parts=clipped)
    except Exception:  # noqa: BLE001
        return message


def _has_tool_return(message: Any) -> bool:
    """True when the message carries tool returns for calls outside itself."""
    return any(
        getattr(part, "part_kind", "") == "tool-return"
        for part in getattr(message, "parts", ())
    )


def tail_start(messages: Sequence[Any], turns: int) -> int:
    """Index where the last `turns` model requests begin.

    Starting on a request keeps tool calls and their returns together, which the
    provider rejects otherwise. A request that carries tool returns is left where
    it is and the boundary is walked back until no dangling return remains.

    Args:
      messages: The history to slice.
      turns: How many trailing requests to keep.

    Returns:
      The index of the first message of the kept tail.
    """
    if turns <= 0:
        return len(messages)
    seen = 0
    index = len(messages)
    while index > 0:
        index -= 1
        if getattr(messages[index], "kind", "") == "request":
            seen += 1
            if seen >= turns:
                break
    while index > 0 and _has_tool_return(messages[index]):
        index -= 1
    return index


def trim_history(
    messages: Sequence[Any],
    *,
    keep_turns: int,
    tool_chars: int,
    args_chars: int,
) -> tuple[list[Any], bool]:
    """Clips everything before the most recent `keep_turns` requests.

    The first message (the task instruction) is always kept as is.

    Args:
      messages: The full history.
      keep_turns: Requests to keep verbatim, counting back from the end.
      tool_chars: Character budget per clipped tool return.
      args_chars: Character budget per clipped tool call.

    Returns:
      The trimmed history and whether anything actually changed.
    """
    if len(messages) <= 1:
        return list(messages), False
    start = tail_start(messages, keep_turns)
    if start <= 1:
        return list(messages), False
    trimmed: list[Any] = [messages[0]]
    for message in messages[1:start]:
        trimmed.append(_clip_message(message, tool_chars, args_chars))
    trimmed.extend(messages[start:])
    changed = any(new is not old for new, old in zip(trimmed[1:], messages[1:], strict=False))
    return trimmed, changed


def transcript(
    messages: Sequence[Any],
    *,
    tool_chars: int = 1500,
    args_chars: int = 400,
    limit: int = 60000,
) -> str:
    """Renders a text transcript of `messages` for a summarizer to read."""
    lines: list[str] = []
    step = 0
    for message in messages:
        kind = getattr(message, "kind", "")
        if kind == "request":
            step += 1
            lines.append(f"\n## step {step} — request")
        elif kind == "response":
            lines.append(f"\n## step {step} — response")
        else:
            lines.append(f"\n## {kind}")
        for part in getattr(message, "parts", ()):
            rendered = _part_text(part, tool_chars, args_chars).strip()
            if rendered:
                lines.append(rendered)
    text = "\n".join(lines).strip()
    if len(text) > limit:
        head = text[: limit // _HEAD_SHARE]
        tail = text[-(limit - len(head)) :]
        text = f"{head}\n\n[... {len(text) - limit} chars of transcript cut ...]\n\n{tail}"
    return text


def uncompacted_tokens(messages: Sequence[Any]) -> int:
    """Convenience wrapper so callers do not import `estimate` directly."""
    return estimate_tokens(messages)
