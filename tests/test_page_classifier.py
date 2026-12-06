"""Unit tests for classifier.page_classifier and classifier.result_formatter."""

from __future__ import annotations

import io
from pathlib import Path

import pymupdf as fitz
from PIL import Image

from classifier.page_classifier import (
    LABEL_CLEAN,
    LABEL_CORRUPTED,
    LABEL_LEGACY,
    LABEL_SCANNED,
    classify_document,
    classify_page,
)
from classifier.result_formatter import (
    count_classifications,
    generate_document_summary,
    prepare_text_comparison,
    results_to_dataframe,
)


def test_classify_clean_unicode_page() -> None:
    page_data = {
        "page_number": 1,
        "text": "ಕರ್ನಾಟಕ ರಾಜ್ಯದ ಅಧಿಕೃತ ಭಾಷೆ ಕನ್ನಡವಾಗಿದೆ.",
        "fonts": ["NotoSansKannada-Regular"],
        "has_images": False,
        "image_count": 0,
        "has_drawings": False,
    }
    result = classify_page(page_data)
    assert result["classification"] == LABEL_CLEAN
    assert result["kannada_latin_ratio"]["kannada_percentage"] == 100.0
    assert result["suspicious_info"]["stray_vowel_sign_count"] == 0


def test_classify_legacy_page_with_font_and_ratio() -> None:
    page_data = {
        "page_number": 2,
        "text": "PÀ£ÀßqÀ ¨sÁµÉAiÀÄ zÁR¯ÉUÀ¼ÀÄ",
        "fonts": ["ABCDEF+Nudi01e"],
        "has_images": False,
        "image_count": 0,
        "has_drawings": False,
    }
    result = classify_page(page_data)
    assert result["classification"] == LABEL_LEGACY
    assert "ABCDEF+Nudi01e" in result["legacy_font_matches"]


def test_font_name_alone_does_not_force_legacy_classification() -> None:
    page_data = {
        "page_number": 3,
        "text": "ಕರ್ನಾಟಕದ ಸಾಹಿತ್ಯ ಮತ್ತು ಸಂಸ್ಕೃತಿ ಅತ್ಯಂತ ಶ್ರೀಮಂತವಾಗಿದೆ.",
        "fonts": ["Nudi01e"],
        "has_images": False,
        "image_count": 0,
        "has_drawings": False,
    }
    result = classify_page(page_data)
    assert result["classification"] == LABEL_CLEAN
    assert "font name alone" in result["reason"].lower()


def test_classify_corrupted_page() -> None:
    page_data = {
        "page_number": 4,
        "text": "ಾ ಕನ್ನಡ ಿ ಪಠ್ಯ ು ಹಾಳಾಗಿದೆ \uFFFD",
        "fonts": ["Tunga"],
        "has_images": False,
        "image_count": 0,
        "has_drawings": False,
    }
    result = classify_page(page_data)
    assert result["classification"] == LABEL_CORRUPTED
    assert result["suspicious_info"]["stray_vowel_sign_count"] >= 2


def test_classify_scanned_image_only_page(tmp_path: Path) -> None:
    pdf_path = tmp_path / "scanned.pdf"
    doc = fitz.open()
    page = doc.new_page()
    img = Image.new("RGB", (200, 200), color=(240, 240, 240))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    page.insert_image(fitz.Rect(20, 20, 220, 220), stream=buf.getvalue())
    doc.save(str(pdf_path))
    doc.close()

    doc_result = classify_document(pdf_path)
    assert doc_result["page_count"] == 1
    page_res = doc_result["pages"][0]
    assert page_res["classification"] == LABEL_SCANNED
    assert page_res["page_image"] is not None


def test_result_formatter_and_comparison_hook() -> None:
    pages = [
        classify_page(
            {
                "page_number": 1,
                "text": "ಕನ್ನಡ ಪಠ್ಯ",
                "fonts": ["Tunga"],
                "has_images": False,
                "image_count": 0,
            }
        ),
        classify_page(
            {
                "page_number": 2,
                "text": "PÀ£ÀßqÀ ¨sÁµÉ",
                "fonts": ["BRH Kannada"],
                "has_images": False,
                "image_count": 0,
            }
        ),
    ]
    counts = count_classifications(pages)
    assert counts == {"Clean": 1, "Legacy": 1, "Corrupted": 0, "Scanned": 0}

    df = results_to_dataframe(pages)
    assert len(df) == 2
    assert list(df["Classification"]) == ["Clean", "Legacy"]

    summary = generate_document_summary(pages, file_name="demo.pdf")
    assert summary["total_pages"] == 2
    assert summary["legacy_pages"] == 1

    def dummy_converter(text: str, font: str) -> str:
        return f"[{font}] {text}"

    comparisons = prepare_text_comparison(pages, converter=dummy_converter)
    assert comparisons[1]["recovered_text"] == "[BRH Kannada] PÀ£ÀßqÀ ¨sÁµÉ"
