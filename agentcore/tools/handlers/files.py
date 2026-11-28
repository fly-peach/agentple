"""`read_file`, `write_file` and `edit_file`.

`read_file` returns a raster image *as a picture*, not as "binary file": on a
drawing task the model must be able to see the sheet, and it should not have to
know to ask for that.

Sibling of codex: `codex-rs/core/src/tools/handlers/apply_patch.rs` (the
read/write half) — codex has no single-file `edit_file`, which is kept here
because a one-line replacement is far cheaper than a patch envelope.
"""

from __future__ import annotations

import taskbridge
from pydantic_ai import RunContext, ToolReturn

from ...imaging import magic_media
from ...truncation import clip_middle
from ..runtime import ToolRuntime
from .view_image import image_return

READ_DESCRIPTION = (
    "Read a file from the task container. A raster image (PNG/JPG/WEBP drawing, scan or "
    "screenshot) is returned as a picture you can see; text is returned as text."
)
WRITE_DESCRIPTION = (
    "Create or overwrite a file in the task container. Parent folders are created automatically. "
    "Set append=true to add to the end of an existing file."
)
EDIT_DESCRIPTION = (
    "Replace exactly one occurrence of `old` with `new` in a UTF-8 text file. `old` must match the "
    "file byte for byte and appear exactly once; read the file first and copy the text exactly."
)


async def read_file(ctx: RunContext[ToolRuntime], path: str) -> ToolReturn | str:
    """Read a file; a raster image comes back as a picture."""
    rt = ctx.deps
    try:
        data = await rt.session.read_file(path)
    except taskbridge.Cancelled:
        raise
    except taskbridge.TaskError as exc:
        return f"error: {exc}"
    if magic_media(data):
        return image_return(rt, path, data)
    if len(data) > rt.cfg.MAX_READ_BYTES:
        return (
            f"error: {path} is {len(data)} bytes, over the {rt.cfg.MAX_READ_BYTES}-byte read limit."
            " Read it in pieces with bash (head/tail/sed) or extract the part you need."
        )
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return (
            f"{path} is binary ({len(data)} bytes) and not a recognised image; inspect it with bash"
            " (pdfplumber, openpyxl, ifcopenshell) or convert it to PNG and call view_image."
        )
    return clip_middle(text, rt.cfg.TOOL_OUTPUT_CHARS)


async def write_file(
    ctx: RunContext[ToolRuntime],
    path: str,
    content: str,
    append: bool = False,
) -> str:
    """Create or overwrite a file in the task container."""
    rt = ctx.deps
    try:
        size = await rt.session.write_file(path, content, append)
    except taskbridge.Cancelled:
        raise
    except taskbridge.TaskError as exc:
        return f"error: {exc}"
    return f"wrote {size} bytes to {path}"


async def edit_file(
    ctx: RunContext[ToolRuntime],
    path: str,
    old: str,
    new: str,
) -> str:
    """Replace exactly one occurrence of `old` with `new`."""
    rt = ctx.deps
    try:
        data = await rt.session.read_file(path)
    except taskbridge.Cancelled:
        raise
    except taskbridge.TaskError as exc:
        return f"error: {exc}"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return f"error: {path} is not UTF-8 text; use bash to edit it"
    count = text.count(old)
    if count == 0:
        return (
            f"error: the text to replace was not found in {path}; read the file and copy it exactly"
        )
    if count > 1:
        return f"error: that text appears {count} times in {path}; include more surrounding context"
    try:
        size = await rt.session.write_file(path, text.replace(old, new, 1))
    except taskbridge.Cancelled:
        raise
    except taskbridge.TaskError as exc:
        return f"error: {exc}"
    return f"edited {path} ({size} bytes)"
