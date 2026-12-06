"""PDF extraction utilities for Kannada Legacy-Font Rescuer (Person 1).

Uses PyMuPDF (fitz) to extract page-level text, font metadata from the PDF
text dictionary, structural image/drawing indicators, and rendered page images.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pymupdf as fitz  # PyMuPDF
from PIL import Image


class PDFExtractionError(Exception):
    """Base exception for PDF extraction failures."""


class InvalidPDFError(PDFExtractionError):
    """Raised when the input file is missing, unreadable, or not a valid PDF."""


class PDFPasswordError(PDFExtractionError):
    """Raised when the PDF is encrypted and requires a password."""


class EmptyPDFError(PDFExtractionError):
    """Raised when the PDF contains zero pages."""


def _open_pdf(pdf_path: str | Path) -> fitz.Document:
    """Open a PDF file safely and validate that it is readable and unlocked."""
    path = Path(pdf_path)
    if not path.exists() or not path.is_file():
        raise InvalidPDFError(f"PDF file not found: {path}")

    if path.stat().st_size == 0:
        raise InvalidPDFError(f"The file '{path.name}' is empty (0 bytes).")

    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        raise InvalidPDFError(
            f"Could not open '{path.name}' as a valid PDF: {exc}"
        ) from exc

    if doc.needs_pass:
        doc.close()
        raise PDFPasswordError(
            f"'{path.name}' is password-protected. Please unlock the PDF before uploading."
        )

    if doc.page_count == 0:
        doc.close()
        raise EmptyPDFError(f"'{path.name}' contains no pages.")

    return doc


def get_pdf_page_count(pdf_path: str | Path) -> int:
    """Return the total number of pages in a PDF file."""
    doc = _open_pdf(pdf_path)
    try:
        return doc.page_count
    finally:
        doc.close()


def extract_page_text(page: fitz.Page) -> str:
    """Extract plain text from a single PyMuPDF page."""
    text = page.get_text("text")
    return text if isinstance(text, str) else ""


def extract_page_fonts(page: fitz.Page) -> list[str]:
    """Extract unique font names from a page using PyMuPDF's text dictionary."""
    text_dict = page.get_text("dict")
    fonts: list[str] = []
    seen: set[str] = set()

    for block in text_dict.get("blocks", []):
        if block.get("type") != 0:  # 0 indicates a text block
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                font_name = (span.get("font") or "").strip()
                if font_name and font_name not in seen:
                    seen.add(font_name)
                    fonts.append(font_name)

    return fonts


def render_page_image(page: fitz.Page, dpi: int = 150) -> Image.Image:
    """Render a PyMuPDF page to a PIL RGB Image for scanned-page or UI inspection."""
    if dpi <= 0:
        raise ValueError("dpi must be a positive integer.")
    pixmap = page.get_pixmap(dpi=dpi, alpha=False)
    png_bytes = pixmap.tobytes("png")
    with Image.open(io.BytesIO(png_bytes)) as img:
        return img.convert("RGB")


def extract_pdf_info(
    pdf_path: str | Path,
    render_images: str = "auto",
    image_dpi: int = 150,
    low_text_threshold: int = 20,
) -> dict[str, Any]:
    """Extract per-page text, fonts, counts, and optional images from a PDF.

    Args:
        pdf_path: Path to the PDF file.
        render_images: Controls page rendering:
            - "auto": render pages whose non-whitespace text length is below
              ``low_text_threshold`` (useful for scanned-page inspection/OCR).
            - "all": render every page.
            - "none": do not render page images during extraction.
        image_dpi: Resolution used when rendering page images.
        low_text_threshold: Non-whitespace character threshold for "auto" rendering.

    Returns:
        Dictionary with document metadata and a ``pages`` list of per-page dicts.
    """
    if render_images not in {"auto", "all", "none"}:
        raise ValueError("render_images must be one of 'auto', 'all', or 'none'.")

    doc = _open_pdf(pdf_path)
    path = Path(pdf_path)
    pages_data: list[dict[str, Any]] = []

    try:
        for index in range(doc.page_count):
            page = doc.load_page(index)
            text = extract_page_text(page)
            fonts = extract_page_fonts(page)

            stripped_text = "".join(text.split())
            char_count = len(text)
            non_whitespace_char_count = len(stripped_text)

            image_count = len(page.get_images(full=True))
            drawing_count = len(page.get_drawings())

            should_render = render_images == "all" or (
                render_images == "auto" and non_whitespace_char_count < low_text_threshold
            )
            page_image = render_page_image(page, dpi=image_dpi) if should_render else None

            pages_data.append(
                {
                    "page_number": index + 1,
                    "text": text,
                    "fonts": fonts,
                    "char_count": char_count,
                    "non_whitespace_char_count": non_whitespace_char_count,
                    "has_text": non_whitespace_char_count > 0,
                    "image_count": image_count,
                    "has_images": image_count > 0,
                    "drawing_count": drawing_count,
                    "has_drawings": drawing_count > 0,
                    "page_image": page_image,
                }
            )

        return {
            "file_name": path.name,
            "file_path": str(path),
            "page_count": doc.page_count,
            "pages": pages_data,
        }
    finally:
        doc.close()
