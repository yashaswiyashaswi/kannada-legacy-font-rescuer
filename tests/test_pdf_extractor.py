"""Unit tests for classifier.pdf_extractor."""

from __future__ import annotations

import io
from pathlib import Path

import pymupdf as fitz
import pytest
from PIL import Image

from classifier.pdf_extractor import (
    InvalidPDFError,
    PDFPasswordError,
    extract_page_fonts,
    extract_page_text,
    extract_pdf_info,
    get_pdf_page_count,
    render_page_image,
)


def _create_sample_pdf(path: Path) -> Path:
    """Create a 2-page synthetic PDF: page 1 has text, page 2 has an embedded image."""
    doc = fitz.open()

    page1 = doc.new_page()
    page1.insert_text((72, 72), "Sample Kannada PDF Page 1", fontname="helv", fontsize=14)

    page2 = doc.new_page()
    img = Image.new("RGB", (120, 80), color=(30, 64, 175))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    page2.insert_image(fitz.Rect(50, 50, 170, 130), stream=buf.getvalue())

    doc.save(str(path))
    doc.close()
    return path


def test_extract_text_and_fonts_from_pdf(tmp_path: Path) -> None:
    pdf_path = _create_sample_pdf(tmp_path / "sample.pdf")

    assert get_pdf_page_count(pdf_path) == 2

    info = extract_pdf_info(pdf_path, render_images="auto")
    assert info["page_count"] == 2
    assert len(info["pages"]) == 2

    page1 = info["pages"][0]
    assert "Sample Kannada PDF Page 1" in page1["text"]
    assert "Helvetica" in page1["fonts"]
    assert page1["has_text"] is True
    assert page1["non_whitespace_char_count"] > 0

    page2 = info["pages"][1]
    assert page2["text"].strip() == ""
    assert page2["has_text"] is False
    assert page2["has_images"] is True
    assert page2["page_image"] is not None
    assert isinstance(page2["page_image"], Image.Image)


def test_single_page_helpers(tmp_path: Path) -> None:
    pdf_path = _create_sample_pdf(tmp_path / "helpers.pdf")
    doc = fitz.open(str(pdf_path))
    try:
        page = doc.load_page(0)
        text = extract_page_text(page)
        fonts = extract_page_fonts(page)
        img = render_page_image(page, dpi=100)

        assert "Sample Kannada PDF Page 1" in text
        assert "Helvetica" in fonts
        assert isinstance(img, Image.Image)
        assert img.width > 0 and img.height > 0
    finally:
        doc.close()


def test_invalid_pdf_raises_error(tmp_path: Path) -> None:
    bad_file = tmp_path / "not_a_pdf.pdf"
    bad_file.write_text("This is plain text, not a PDF.", encoding="utf-8")

    with pytest.raises(InvalidPDFError):
        extract_pdf_info(bad_file)


def test_missing_pdf_raises_error(tmp_path: Path) -> None:
    missing_file = tmp_path / "missing.pdf"
    with pytest.raises(InvalidPDFError):
        get_pdf_page_count(missing_file)


def test_password_protected_pdf_raises_error(tmp_path: Path) -> None:
    locked_path = tmp_path / "locked.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Secret content")
    doc.save(
        str(locked_path),
        encryption=fitz.PDF_ENCRYPT_AES_256,
        owner_pw="owner123",
        user_pw="user123",
    )
    doc.close()

    with pytest.raises(PDFPasswordError):
        extract_pdf_info(locked_path)
