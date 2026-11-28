"""Image preparation for the view_image tool.

Reads raw bytes from the task container and, when Pillow is available, downscales
and re-encodes so a large sheet does not blow up the request. Falls back to
passing recognised PNG/JPEG/WebP bytes through unchanged.
"""

from __future__ import annotations

import io

MAX_SIDE = 1568
MAX_BYTES = 6_000_000
SENDABLE = frozenset({"image/png", "image/jpeg", "image/webp"})


def _magic_media(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def prepare_image(data: bytes) -> tuple[bytes, str, str]:
    """Returns (payload, media_type, note) ready to hand to the model."""
    if not data:
        raise ValueError("the file is empty")
    media = _magic_media(data)
    try:
        from PIL import Image  # type: ignore
    except Exception:  # noqa: BLE001 - Pillow is optional
        if media is None:
            raise ValueError(
                "unrecognised image format; install Pillow or convert it to PNG with bash"
            ) from None
        if len(data) > MAX_BYTES:
            raise ValueError(
                f"image is {len(data)} bytes, over {MAX_BYTES}; shrink it with bash first"
            ) from None
        return data, media, ""

    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception as exc:  # noqa: BLE001
        if media and len(data) <= MAX_BYTES:
            return data, media, ""
        raise ValueError(f"cannot read image ({type(exc).__name__}: {exc})") from None

    width, height = image.size
    note = ""
    if max(width, height) > MAX_SIDE:
        scale = MAX_SIDE / float(max(width, height))
        image = image.resize((max(1, int(width * scale)), max(1, int(height * scale))))
        note = f"downscaled from {width}x{height} to {image.size[0]}x{image.size[1]}"

    buffer = io.BytesIO()
    if image.mode in ("RGBA", "LA", "P", "PA"):
        image.convert("RGB").save(buffer, format="PNG", optimize=True)
        media = "image/png"
    else:
        image.convert("RGB").save(buffer, format="JPEG", quality=90)
        media = "image/jpeg"
    payload = buffer.getvalue()
    if media not in SENDABLE:
        media = "image/png"
    return payload, media, note