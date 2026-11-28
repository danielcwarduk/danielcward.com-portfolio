"""Helpers for preparing public photo derivatives."""
from pathlib import Path

from PIL import Image, ImageOps


THUMBNAIL_SIZE = (720, 720)
THUMBNAIL_QUALITY = 80


def make_thumbnail(source: Path, destination: Path) -> None:
    """Write a sharp, aspect-preserving gallery thumbnail atomically."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    pending = destination.with_name(destination.stem + ".tmp.jpg")
    try:
        with Image.open(source) as original:
            image = ImageOps.exif_transpose(original).convert("RGB")
            image.thumbnail(THUMBNAIL_SIZE, Image.Resampling.LANCZOS)
            image.save(pending, "JPEG", quality=THUMBNAIL_QUALITY,
                       optimize=True, progressive=True)
        pending.replace(destination)
    except Exception:
        pending.unlink(missing_ok=True)
        raise
