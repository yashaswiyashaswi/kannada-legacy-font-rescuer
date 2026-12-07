"""Image loading, region cropping, and Pillow preprocessing for Kannada OCR."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Sequence
from typing import cast

from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError

from backend.app.ocr.config import OcrPreprocessingConfig
from backend.app.ocr.exceptions import OcrInputError


_MAX_IMAGE_DIMENSION_PX = 12000


def _flatten_alpha_to_white(image: Image.Image) -> Image.Image:
    """Composite images with alpha/transparency onto a solid white background."""
    if image.mode in ("RGBA", "LA") or (
        image.mode == "P" and "transparency" in image.info
    ):
        rgba = image.convert("RGBA")
        background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        composited = Image.alpha_composite(background, rgba)
        return composited.convert("RGB")
    if image.mode not in ("RGB", "L"):
        return image.convert("RGB")
    return image.copy()


def load_page_image(image_path: str) -> Image.Image:
    """Safely load a page image from disk, honoring EXIF orientation."""
    if not image_path or not isinstance(image_path, str):
        raise OcrInputError("page_image_path must be a non-empty string.")

    path = Path(image_path)
    if not path.exists():
        raise OcrInputError(f"Page image not found: {image_path}")
    if not path.is_file():
        raise OcrInputError(f"Page image path is not a file: {image_path}")

    try:
        with Image.open(path) as img:
            img.load()
            transposed = ImageOps.exif_transpose(img)
            return _flatten_alpha_to_white(transposed)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise OcrInputError(
            f"Unable to read page image '{image_path}': {exc}"
        ) from exc


def crop_region(
    image: Image.Image, bbox: Sequence[float]
) -> tuple[Image.Image, list[int], list[str]]:
    """Validate, clamp, and crop a pixel bounding box ``[x0, y0, x1, y1]``."""
    if len(bbox) != 4:
        raise OcrInputError(
            f"Region bbox must contain 4 coordinates [x0, y0, x1, y1]; got {len(bbox)}."
        )

    coords: list[float] = []
    for value in bbox:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise OcrInputError(f"Region bbox contains non-numeric value: {bbox!r}")
        if not math.isfinite(value):
            raise OcrInputError(f"Region bbox contains non-finite value: {bbox!r}")
        coords.append(float(value))

    raw_x0, raw_y0, raw_x1, raw_y1 = coords
    width, height = image.size
    warnings: list[str] = []

    x0 = max(0, min(width, int(math.floor(raw_x0))))
    y0 = max(0, min(height, int(math.floor(raw_y0))))
    x1 = max(0, min(width, int(math.ceil(raw_x1))))
    y1 = max(0, min(height, int(math.ceil(raw_y1))))

    if (
        raw_x0 < 0
        or raw_y0 < 0
        or raw_x1 > width
        or raw_y1 > height
    ):
        warnings.append(
            f"Region bbox {list(bbox)} clamped to image bounds [0, 0, {width}, {height}]."
        )

    if x1 <= x0 or y1 <= y0:
        raise OcrInputError(
            f"Region bbox {list(bbox)} has zero or negative area after clamping "
            f"to [{x0}, {y0}, {x1}, {y1}]."
        )

    return image.crop((x0, y0, x1, y1)), [x0, y0, x1, y1], warnings


def preprocess_image(
    image: Image.Image, config: OcrPreprocessingConfig
) -> tuple[Image.Image, list[str]]:
    """Apply conservative Pillow preprocessing suitable for Kannada diacritics."""
    working = _flatten_alpha_to_white(image)
    applied_steps: list[str] = []

    if not config.enabled:
        return working, applied_steps

    if config.grayscale and working.mode != "L":
        working = working.convert("L")
        applied_steps.append("grayscale")

    width, height = working.size
    if config.min_height_px > 0 and 0 < height < config.min_height_px:
        raw_scale = config.min_height_px / float(height)
        scale = min(raw_scale, config.max_upscale_factor)
        new_w = min(_MAX_IMAGE_DIMENSION_PX, max(1, int(round(width * scale))))
        new_h = min(_MAX_IMAGE_DIMENSION_PX, max(1, int(round(height * scale))))
        if new_w > width or new_h > height:
            working = working.resize((new_w, new_h), Image.Resampling.LANCZOS)
            applied_steps.append(f"upscale_lanczos({new_w}x{new_h})")

    if config.autocontrast:
        working = ImageOps.autocontrast(working, cutoff=config.autocontrast_cutoff)
        applied_steps.append(f"autocontrast(cutoff={config.autocontrast_cutoff})")

    if config.sharpen:
        working = working.filter(
            ImageFilter.UnsharpMask(radius=1.0, percent=120, threshold=3)
        )
        applied_steps.append("unsharp_mask")

    if config.binarize:
        if working.mode != "L":
            working = working.convert("L")
        threshold = max(0, min(255, int(config.binarize_threshold)))
        working = working.point(
            lambda px: 255 if cast(int, px) >= threshold else 0, mode="L")
        applied_steps.append(f"binarize(threshold={threshold})")

    return working, applied_steps
