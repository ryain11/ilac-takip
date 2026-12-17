"""Lightweight image quality checks before OCR (optional convenience)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ImageQuality:
    ok: bool
    width: int = 0
    height: int = 0
    mean_brightness: float = 0.0
    sharpness: float = 0.0
    reasons: tuple[str, ...] = ()


def assess_image(
    image_path: str | Path,
    *,
    min_dimension: int = 320,
    min_brightness: float = 15.0,
    max_brightness: float = 245.0,
    min_sharpness: float = 10.0,
) -> ImageQuality:
    """Check size, brightness and gradient sharpness of a medication image.

    Returns a structured result instead of raising for unreadable files. If
    Pillow/numpy are unavailable the check is skipped (``ok=True``).
    """
    try:
        from PIL import Image
        import numpy as np
    except ImportError:
        return ImageQuality(ok=True, reasons=("image_quality_check_unavailable",))

    path = Path(image_path)
    if not path.is_file():
        return ImageQuality(ok=False, reasons=("image_unreadable",))
    try:
        with Image.open(path) as raw:
            gray = raw.convert("L")
            width, height = gray.size
            array = np.asarray(gray, dtype=np.float32)
    except Exception:
        return ImageQuality(ok=False, reasons=("image_unreadable",))

    reasons: list[str] = []
    if width < min_dimension or height < min_dimension:
        reasons.append("image_too_small")

    mean_brightness = float(array.mean()) if array.size else 0.0
    if mean_brightness < min_brightness:
        reasons.append("image_too_dark")
    elif mean_brightness > max_brightness:
        reasons.append("image_too_bright")

    sharpness = 0.0
    if array.shape[0] > 1 and array.shape[1] > 1:
        gx = np.diff(array, axis=1)
        gy = np.diff(array, axis=0)
        sharpness = float(gx.var() + gy.var())
    if sharpness < min_sharpness:
        reasons.append("image_too_blurry")

    return ImageQuality(
        ok=not reasons,
        width=width,
        height=height,
        mean_brightness=mean_brightness,
        sharpness=sharpness,
        reasons=tuple(reasons),
    )
