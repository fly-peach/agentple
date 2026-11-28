"""Image detection and preparation for the image-reading tools.

Reads raw bytes out of the task container and, when Pillow is available,
crops, downscales and re-encodes so a large engineering sheet does not blow up
the request budget. Falls back to passing recognised PNG/JPEG/WebP bytes
through unchanged.

Sibling of codex: `codex-rs/utils/image` and `core/src/image_preparation.rs`.
"""

from __future__ import annotations

import io

from . import config

SENDABLE = frozenset({"image/png", "image/jpeg", "image/webp"})

MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)


def magic_media(data: bytes) -> str | None:
    """Returns the image media type of `data` from its magic bytes, or None."""
    for prefix, media in MAGIC:
        if data.startswith(prefix):
            return media
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def parse_crop_box(spec: str, size: tuple[int, int]) -> tuple[int, int, int, int]:
    """Parses `"left,top,right,bottom"` into a pixel box.

    Fractions in 0..1 are taken as fractions of the image, anything larger as
    pixels, so both `"0,0,0.5,1"` and `"0,0,2000,1500"` work.

    Args:
      spec: Four comma-separated numbers.
      size: Image `(width, height)` in pixels.

    Returns:
      The `(left, top, right, bottom)` box in pixels.

    Raises:
      ValueError: If the spec is malformed or the box is empty.
    """
    try:
        values = [float(part) for part in spec.replace(" ", "").split(",")]
    except (AttributeError, ValueError):
        raise ValueError(
            f"crop_box must be four numbers 'left,top,right,bottom', got {spec!r}"
        ) from None
    if len(values) != 4:
        raise ValueError(
            f"crop_box must be four numbers 'left,top,right,bottom', got {spec!r}"
        )
    if any(value < 0 for value in values):
        raise ValueError("crop_box values must not be negative")
    width, height = size
    if all(value <= 1.0 for value in values):
        left, top, right, bottom = (
            values[0] * width,
            values[1] * height,
            values[2] * width,
            values[3] * height,
        )
    else:
        left, top, right, bottom = values
    box = (int(left), int(top), int(right), int(bottom))
    if box[2] <= box[0] or box[3] <= box[1]:
        raise ValueError(
            f"crop_box {spec!r} selects an empty region of a {width}x{height} image"
        )
    return (
        max(0, box[0]),
        max(0, box[1]),
        min(width, box[2]),
        min(height, box[3]),
    )


def prepare_image(
    data: bytes,
    crop_box: str | None = None,
    max_side: int | None = None,
) -> tuple[bytes, str, str]:
    """Returns `(payload, media_type, note)` ready to hand to the model.

    Args:
      data: Raw file bytes from the task container.
      crop_box: Optional `"left,top,right,bottom"` region to keep.
      max_side: Optional override for the longest side, in pixels.

    Returns:
      The encoded image, its media type, and a human-readable note about what was
      done to it (empty when nothing was).

    Raises:
      ValueError: If the bytes are not an image, or are too large to send.
    """
    if not data:
        raise ValueError("the file is empty")
    media = magic_media(data)
    limit_side = max(256, min(int(max_side or config.IMAGE_MAX_SIDE), 4096))
    try:
        from PIL import Image  # type: ignore
    except Exception:  # noqa: BLE001 - Pillow is optional
        if media is None:
            raise ValueError(
                "unrecognised image format; install Pillow or convert it to PNG with bash"
            ) from None
        if crop_box:
            raise ValueError("cropping needs Pillow; convert the file with bash first") from None
        if len(data) > config.IMAGE_MAX_BYTES:
            raise ValueError(
                f"image is {len(data)} bytes, over {config.IMAGE_MAX_BYTES}; shrink it with bash first"
            ) from None
        return data, media, ""

    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception as exc:  # noqa: BLE001
        if media and not crop_box and len(data) <= config.IMAGE_MAX_BYTES:
            return data, media, ""
        raise ValueError(f"cannot read image ({type(exc).__name__}: {exc})") from None

    notes: list[str] = []
    if crop_box:
        box = parse_crop_box(crop_box, image.size)
        image = image.crop(box)
        notes.append(f"cropped to {box[2] - box[0]}x{box[3] - box[1]} at {box[0]},{box[1]}")

    width, height = image.size
    if max(width, height) > limit_side:
        scale = limit_side / float(max(width, height))
        image = image.resize((max(1, int(width * scale)), max(1, int(height * scale))))
        notes.append(f"downscaled from {width}x{height} to {image.size[0]}x{image.size[1]}")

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
    return payload, media, "; ".join(notes)
