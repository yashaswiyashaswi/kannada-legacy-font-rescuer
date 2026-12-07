"""Tesseract OCR module for Kannada and English scanned/mixed PDF pages."""

from backend.app.ocr.config import (
    DEFAULT_LANGUAGES,
    DEFAULT_TESSERACT_CMD,
    OcrPreprocessingConfig,
    TesseractOcrConfig,
)
from backend.app.ocr.engine import TesseractOcrEngine, ocr_page, ocr_selected_pages
from backend.app.ocr.exceptions import (
    OcrConfigurationError,
    OcrError,
    OcrExecutionError,
    OcrInputError,
)
from backend.app.ocr.pdf import PdfOcrResult, PdfPageOcrResult, process_pdf
from backend.app.schemas.ocr import OcrRequest, OcrResult

__all__ = [
    "DEFAULT_LANGUAGES",
    "DEFAULT_TESSERACT_CMD",
    "OcrConfigurationError",
    "OcrError",
    "OcrExecutionError",
    "OcrInputError",
    "OcrPreprocessingConfig",
    "OcrRequest",
    "OcrResult",
    "PdfOcrResult",
    "PdfPageOcrResult",
    "TesseractOcrConfig",
    "TesseractOcrEngine",
    "ocr_page",
    "ocr_selected_pages",
    "process_pdf",
]
