"""Provisional OCR module contracts aligned with docs/ARCHITECTURE.md."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass(slots=True)
class OcrRequest:
    """Provisional input contract for page- or region-level OCR.

    Attributes:
        document_id: Traceability identifier for the source document.
        page_number: 1-based page index from the PDF classifier/orchestrator.
        page_image_path: Path to the rendered scanned/mixed page image.
        regions: Optional bounding boxes ``[x0, y0, x1, y1]`` in image pixel
            coordinates for partial/mixed-page OCR.
        languages: Ordered list of Tesseract language codes (default ``["kan", "eng"]``).
        engine_preference: Preferred OCR engine identifier (default ``"tesseract"``).
    """

    document_id: str
    page_number: int
    page_image_path: str
    regions: Optional[list[list[float]]] = None
    languages: list[str] = field(default_factory=lambda: ["kan", "eng"])
    engine_preference: Optional[str] = "tesseract"
    preserve_layout: Optional[bool] = None


@dataclass(slots=True)
class OcrResult:
    """Provisional output contract for OCR results.

    Note:
        ``mean_engine_score`` is a raw OCR engine confidence signal in ``[0.0, 1.0]``
        and must never be interpreted as calibrated character accuracy.
    """

    document_id: str
    page_number: int
    ocr_text: str
    region_results: Optional[list[dict[str, Any]]] = None
    mean_engine_score: float = 0.0
    engine_name: str = "tesseract"
    engine_version: str = ""
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    ocr_failed: bool = False
    error: Optional[str] = None
    structured_output: Optional[dict[str, Any]] = None
    html_output: Optional[str] = None
