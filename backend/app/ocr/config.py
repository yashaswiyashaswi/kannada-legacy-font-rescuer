"""Configuration dataclasses for Tesseract Kannada + English OCR."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional

DEFAULT_TESSERACT_CMD = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
DEFAULT_LANGUAGES: tuple[str, ...] = ("kan", "eng")


@dataclass(slots=True)
class OcrPreprocessingConfig:
    """Image preprocessing options applied before Tesseract OCR.

    Disabled by default so original images are preserved unless a
    preprocessing pipeline has been explicitly opted into or validated.
    """

    enabled: bool = False
    grayscale: bool = True
    autocontrast: bool = True
    autocontrast_cutoff: int = 1
    sharpen: bool = False
    binarize: bool = False
    binarize_threshold: int = 160
    min_height_px: int = 120
    max_upscale_factor: float = 3.0


@dataclass(slots=True)
class TesseractOcrConfig:
    """Explicit configuration for Tesseract OCR execution.

    Uses an explicit executable path rather than relying on Windows system PATH.
    """

    tesseract_cmd: Optional[str] = None
    tessdata_dir: Optional[str] = None
    default_languages: tuple[str, ...] = DEFAULT_LANGUAGES
    page_psm: int = 3
    region_psm: int = 6
    oem: int = 3
    timeout_seconds: float = 30.0
    low_confidence_threshold: float = 0.60
    compare_preprocessing: bool = False
    preserve_layout: bool = False
    cell_ocr_enabled: bool = True
    cell_padding_px: int = 5
    cell_alternate_psm: int = 11
    preprocessing: OcrPreprocessingConfig = field(
        default_factory=OcrPreprocessingConfig
    )
    raise_on_error: bool = False

    def resolve_tesseract_cmd(self) -> str:
        """Resolve explicit Tesseract executable path without modifying PATH."""
        if self.tesseract_cmd and self.tesseract_cmd.strip():
            return self.tesseract_cmd.strip()
        env_cmd = os.environ.get("TESSERACT_CMD", "").strip()
        if env_cmd:
            return env_cmd
        return DEFAULT_TESSERACT_CMD
