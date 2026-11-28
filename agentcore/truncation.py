"""Output clipping shared by tools and history compaction.

Sibling of codex: `codex-rs/utils/output-truncation` and
`codex-rs/utils/head-tail-buffer`. Tool output is clipped in the middle so the
model keeps both the command echo and the tail of an error message.
"""

from __future__ import annotations


def clip_middle(text: str, limit: int) -> str:
    """Clips `text` to `limit` characters, keeping its head and tail."""
    if limit <= 0 or len(text) <= limit:
        return text
    half = limit // 2
    dropped = len(text) - limit
    return f"{text[:half]}\n[... {dropped} chars cut ...]\n{text[-half:]}"


def clip_tail(text: str, limit: int) -> str:
    """Keeps the last `limit` characters of `text`."""
    if limit <= 0 or len(text) <= limit:
        return text
    return f"[... {len(text) - limit} chars cut ...]\n{text[-limit:]}"


def image_placeholder(media_type: str | None, size: int | None) -> str:
    """Returns the text that stands in for an image dropped from history."""
    kind = media_type or "image"
    return f"[image omitted from history: {kind}, {size or 'unknown'} bytes]"
