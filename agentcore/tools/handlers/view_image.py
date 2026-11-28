"""`view_image`: show a raster drawing, sheet, scan or screenshot to the model.

Beyond returning the picture, this can crop and downsample server-side, which is
what makes fine print on an engineering sheet readable: one call reads a 1/16 of
the sheet at full resolution instead of a shell round trip plus a second call.

Sibling of codex: `codex-rs/core/src/tools/handlers/view_image{,_spec}.rs`
(codex exposes `detail`/`original`; the equivalent here is `crop_box` +
`max_side`, and `detail` is forwarded when a provider honours it).
"""

from __future__ import annotations

import taskbridge
from pydantic_ai import BinaryContent, RunContext, ToolReturn

from ...imaging import prepare_image
from ..runtime import ToolRuntime

VIEW_IMAGE_DESCRIPTION = (
    "Show a raster image (drawing, rendered sheet, scan, screenshot) to you visually. "
    "To read fine print at full resolution, crop with crop_box=\"left,top,right,bottom\" given as "
    "fractions of the image, e.g. \"0.5,0,1,0.4\" for the top-right quarter, and raise max_side."
)

_DETAIL_LEVELS = frozenset({"auto", "low", "high"})


def image_return(
    rt: ToolRuntime,
    path: str,
    data: bytes,
    crop_box: str | None = None,
    max_side: int | None = None,
    detail: str | None = None,
) -> ToolReturn | str:
    """Prepares `data` and wraps it as a tool return carrying the picture."""
    try:
        payload, media_type, note = prepare_image(data, crop_box, max_side)
    except ValueError as exc:
        return f"error: {path}: {exc}"
    summary = f"{path}: image, {len(payload)} bytes {media_type}"
    if note:
        summary += f" ({note})"
    metadata = {"detail": detail} if detail in _DETAIL_LEVELS else None
    return ToolReturn(
        return_value=summary,
        content=[
            BinaryContent(data=payload, media_type=media_type, vendor_metadata=metadata)
        ],
    )


async def view_image(
    ctx: RunContext[ToolRuntime],
    path: str,
    crop_box: str | None = None,
    max_side: int | None = None,
) -> ToolReturn | str:
    """Show a raster image to you visually, optionally cropped and resized."""
    rt = ctx.deps
    try:
        data = await rt.session.read_file(path)
    except taskbridge.Cancelled:
        raise
    except taskbridge.TaskError as exc:
        return f"error: {exc}"
    return image_return(rt, path, data, crop_box, max_side)
