"""Custom exceptions for the Tesseract OCR module."""

from __future__ import annotations


class OcrError(Exception):
    """Base exception for OCR failures."""


class OcrConfigurationError(OcrError):
    """Raised when Tesseract binary, tessdata, or engine config is invalid."""


class OcrInputError(OcrError):
    """Raised when OCR request parameters, image files, or regions are invalid."""


class OcrExecutionError(OcrError):
    """Raised when Tesseract fails during execution or times out."""
