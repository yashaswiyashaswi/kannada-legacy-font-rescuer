from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

pymupdf = pytest.importorskip("pymupdf")

from backend.app.ocr import process_pdf
from backend.app.ocr.exceptions import (
    OcrConfigurationError,
    OcrExecutionError,
    OcrInputError,
)
from backend.app.ocr.evaluation import evaluate_searchable_pdf
from backend.app.schemas.ocr import OcrRequest, OcrResult


_KANNADA_FONT = Path(r"C:\Windows\Fonts\Nirmala.ttc")


class _MockOcrEngine:
    def __init__(self, outputs: list[OcrResult]) -> None:
        self.outputs = outputs
        self.requests: list[OcrRequest] = []

    def process(self, request: OcrRequest) -> OcrResult:
        self.requests.append(request)
        return self.outputs[request.page_number - 1]


class _FailingOcrEngine:
    def process(self, request: OcrRequest) -> OcrResult:
        raise OcrExecutionError("Mock Tesseract failure.")


def _word(text: str, bbox: list[int], line_num: int, word_num: int) -> dict[str, Any]:
    return {
        "text": text,
        "bbox": bbox,
        "conf": 0.94,
        "block_num": 1,
        "par_num": 1,
        "line_num": line_num,
        "word_num": word_num,
    }


def _structured_words(words: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "text_blocks": [{"words": words}],
        "tables": [],
    }


def _create_scanned_pdf(path: Path) -> list[tuple[float, float, int]]:
    doc = pymupdf.open()
    geometries: list[tuple[float, float, int]] = []
    first = doc.new_page(width=360, height=240)
    first.draw_rect(pymupdf.Rect(20, 20, 340, 220), color=(0, 0, 0), width=1)
    first.draw_line((20, 120), (340, 120), color=(0, 0, 0), width=1)
    first.set_rotation(90)
    second = doc.new_page(width=420, height=300)
    second.draw_rect(pymupdf.Rect(30, 30, 390, 270), color=(0, 0, 0), width=1)
    second.set_rotation(180)
    for page in doc:
        geometries.append((page.rect.width, page.rect.height, page.rotation))
    doc.save(path)
    doc.close()
    return geometries


@pytest.mark.skipif(not _KANNADA_FONT.is_file(), reason="Nirmala Kannada font unavailable")
def test_searchable_pdf_preserves_pages_rotation_visuals_and_unicode(tmp_path: Path) -> None:
    source_path = tmp_path / "scanned-multipage.pdf"
    output_path = tmp_path / "converted-searchable.pdf"
    geometries = _create_scanned_pdf(source_path)
    outputs = [
        OcrResult(
            document_id="sample",
            page_number=1,
            ocr_text="ಕನ್ನಡ English 01-12-2026",
            mean_engine_score=0.92,
            structured_output=_structured_words(
                [
                    _word("ಕನ್ನಡ", [40, 50, 105, 75], 1, 1),
                    _word("English", [110, 50, 175, 75], 1, 2),
                    _word("01-12-2026", [180, 50, 235, 75], 1, 3),
                ]
            ),
        ),
        OcrResult(
            document_id="sample",
            page_number=2,
            ocr_text="ಪರೀಕ್ಷೆ page two",
            mean_engine_score=0.88,
            structured_output=_structured_words(
                [
                    _word("ಪರೀಕ್ಷೆ", [45, 80, 115, 105], 1, 1),
                    _word("page", [120, 80, 165, 105], 1, 2),
                    _word("two", [170, 80, 205, 105], 1, 3),
                ]
            ),
        ),
    ]
    engine = _MockOcrEngine(outputs)

    result = process_pdf(
        source_path,
        output_searchable_path=output_path,
        dpi=72,
        engine=engine,
        font_path=_KANNADA_FONT,
    )

    source = pymupdf.open(source_path)
    searchable = pymupdf.open(output_path)
    try:
        assert len(result.page_results) == 2
        assert [request.page_number for request in engine.requests] == [1, 2]
        assert [request.preserve_layout for request in engine.requests] == [True, True]
        assert searchable.page_count == source.page_count == 2
        for index, (width, height, rotation) in enumerate(geometries):
            source_page = source[index]
            searchable_page = searchable[index]
            assert (searchable_page.rect.width, searchable_page.rect.height) == (
                width,
                height,
            )
            assert searchable_page.rotation == rotation
            assert searchable_page.get_pixmap(dpi=72).samples == source_page.get_pixmap(
                dpi=72
            ).samples

        first_text = " ".join(
            searchable[0].get_text().replace("\u00a0", " ").split()
        )
        second_text = " ".join(
            searchable[1].get_text().replace("\u00a0", " ").split()
        )
        assert "ಕನ್ನಡ English" in first_text
        assert "01-12-2026" in first_text
        assert "ಪರೀಕ್ಷೆ page two" in second_text
        assert searchable[0].search_for("ಕನ್ನಡ")
        assert searchable[0].search_for("English")
        assert searchable[0].search_for("01-12-2026")
        assert searchable[1].search_for("ಪರೀಕ್ಷೆ")
        assert [page_result.searchable_word_count for page_result in result.page_results] == [
            3,
            3,
        ]
    finally:
        searchable.close()
        source.close()


@pytest.mark.skipif(not _KANNADA_FONT.is_file(), reason="Nirmala Kannada font unavailable")
def test_searchable_pdf_preserves_table_cell_words_and_low_confidence(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "table.pdf"
    output_path = tmp_path / "table-searchable.pdf"
    reconstructed_path = tmp_path / "table-reconstructed.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.draw_rect(pymupdf.Rect(30, 30, 370, 270), color=(0, 0, 0), width=1)
    doc.save(source_path)
    doc.close()
    table_words = [
        _word("ಶೀರ್ಷಿಕೆ", [40, 45, 95, 65], 1, 1),
        _word("Name", [210, 45, 250, 65], 1, 2),
        _word("ಕನ್ನಡ", [40, 140, 90, 160], 2, 1),
        _word("value", [210, 140, 250, 160], 2, 2),
    ]
    output = OcrResult(
        document_id="table",
        page_number=1,
        ocr_text="ಶೀರ್ಷಿಕೆ Name\nಕನ್ನಡ value",
        mean_engine_score=0.42,
        warnings=["Low raw OCR confidence."],
        html_output=(
            '<!doctype html><html lang="kn"><head><meta charset="utf-8"></head>'
            "<body><table><thead><tr><th>ಶೀರ್ಷಿಕೆ</th><th>Name</th></tr></thead>"
            "<tbody><tr><td>ಕನ್ನಡ</td><td>value</td></tr></tbody></table></body></html>"
        ),
        structured_output={
            "text_blocks": [],
            "tables": [
                {
                    "rows": [
                        {"cells": [{"words": table_words[:2]}, {"words": []}]},
                        {"cells": [{"words": table_words[2:3]}, {"words": table_words[3:]}]},
                    ]
                }
            ],
        },
    )

    result = process_pdf(
        source_path,
        output_searchable_path=output_path,
        output_reconstructed_path=reconstructed_path,
        dpi=72,
        engine=_MockOcrEngine([output]),
        font_path=_KANNADA_FONT,
    )

    searchable = pymupdf.open(output_path)
    try:
        raw_extracted_text = searchable[0].get_text()
        text = raw_extracted_text.replace("\u00a0", " ")
        assert "ಶೀರ್ಷಿಕೆ" in text
        assert "ಕನ್ನಡ" in text
        assert searchable[0].search_for("value")
        assert result.page_results[0].searchable_word_count == 4
        assert result.reconstructed_pdf_path == str(reconstructed_path)
        assert reconstructed_path.is_file()
        assert any("Low raw OCR confidence" in warning for warning in result.warnings)
    finally:
        searchable.close()

    reconstructed = pymupdf.open(reconstructed_path)
    try:
        assert reconstructed.page_count == 1
        reconstructed_text = reconstructed[0].get_text().replace("\u00a0", " ")
        assert "ಶೀರ್ಷಿಕೆ" in reconstructed_text
        assert "ಕನ್ನಡ" in reconstructed_text
        assert reconstructed[0].search_for("ಶೀರ್ಷಿಕೆ")
        assert reconstructed[0].search_for("value")
        assert reconstructed[0].get_images() == []
        assert reconstructed[0].get_drawings()
        rendered = reconstructed[0].get_pixmap(dpi=72)
        assert any(value < 250 for value in rendered.samples[:: rendered.n])
    finally:
        reconstructed.close()

    draft_report = evaluate_searchable_pdf(
        source_path,
        output_path,
        expected_ocr_texts=[raw_extracted_text],
        reference_texts=[raw_extracted_text],
        reference_status="draft",
    )
    assert draft_report.page_order_preserved
    assert draft_report.visual_pages_identical == [True]
    assert draft_report.verified_cer_by_page is None
    assert draft_report.provisional_cer_by_page is not None
    assert draft_report.unicode_text_matches_ocr_by_page == [True]
    verified_report = evaluate_searchable_pdf(
        source_path,
        output_path,
        expected_ocr_texts=[raw_extracted_text],
        reference_texts=[raw_extracted_text],
        reference_status="verified",
        verified_by="OCR test reviewer",
        verified_at="2026-04-04",
    )
    assert verified_report.verified_cer_by_page is not None
    assert verified_report.provisional_cer_by_page is None


def test_searchable_pdf_without_ocr_words_keeps_original_page_and_reports_warning(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "empty-page.pdf"
    output_path = tmp_path / "empty-searchable.pdf"
    _create_scanned_pdf(source_path)
    engine = _MockOcrEngine(
        [
            OcrResult(
                document_id="empty",
                page_number=1,
                ocr_text="",
                ocr_failed=True,
                error="No OCR text.",
            ),
            OcrResult(
                document_id="empty",
                page_number=2,
                ocr_text="",
                ocr_failed=True,
                error="No OCR text.",
            ),
        ]
    )

    result = process_pdf(
        source_path,
        output_searchable_path=output_path,
        dpi=72,
        engine=engine,
    )

    source = pymupdf.open(source_path)
    searchable = pymupdf.open(output_path)
    try:
        assert searchable.page_count == 2
        assert all(page_result.searchable_word_count == 0 for page_result in result.page_results)
        assert not searchable[0].get_text().strip()
        assert searchable[0].get_pixmap(dpi=72).samples == source[0].get_pixmap(
            dpi=72
        ).samples
        assert all("No OCR text." in warning for warning in result.warnings)
    finally:
        searchable.close()
        source.close()


def test_reconstruction_failure_does_not_block_searchable_pdf(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "scanned.pdf"
    searchable_path = tmp_path / "searchable.pdf"
    reconstructed_path = tmp_path / "reconstructed.pdf"
    geometries = _create_scanned_pdf(source_path)
    font_path = tmp_path / "unused-font.ttf"
    font_path.write_bytes(b"unused test font")
    outputs = [
        OcrResult(
            document_id="fallback",
            page_number=page_number,
            ocr_text=f"page {page_number}",
            mean_engine_score=0.9,
            structured_output=_structured_words(
                [_word(f"page{page_number}", [40, 50, 80, 70], 1, 1)]
            ),
        )
        for page_number in (1, 2)
    ]

    with patch(
        "backend.app.ocr.pdf._browser_executable",
        side_effect=OcrConfigurationError("No browser available."),
    ):
        result = process_pdf(
            source_path,
            output_searchable_path=searchable_path,
            output_reconstructed_path=reconstructed_path,
            dpi=72,
            engine=_MockOcrEngine(outputs),
            font_path=font_path,
        )

    assert searchable_path.is_file()
    assert result.reconstructed_pdf_path is None
    assert not reconstructed_path.exists()
    assert any("searchable PDF processing continued" in warning for warning in result.warnings)
    source = pymupdf.open(source_path)
    searchable = pymupdf.open(searchable_path)
    try:
        assert searchable.page_count == source.page_count == len(geometries)
        assert searchable[0].get_pixmap(dpi=72).samples == source[0].get_pixmap(
            dpi=72
        ).samples
        assert searchable[0].search_for("page1")
    finally:
        searchable.close()
        source.close()


def test_pdf_input_and_output_cannot_be_same_path(tmp_path: Path) -> None:
    source_path = tmp_path / "source.pdf"
    _create_scanned_pdf(source_path)

    with pytest.raises(OcrInputError, match="must be different"):
        process_pdf(source_path, output_searchable_path=source_path)

    existing_output = tmp_path / "existing.pdf"
    existing_output.write_bytes(b"preserve existing file")
    with pytest.raises(OcrInputError, match="already exists"):
        process_pdf(source_path, output_searchable_path=existing_output)
    assert existing_output.read_bytes() == b"preserve existing file"


def test_pdf_page_ocr_exceptions_include_page_number(tmp_path: Path) -> None:
    source_path = tmp_path / "source.pdf"
    output_path = tmp_path / "searchable.pdf"
    _create_scanned_pdf(source_path)

    with pytest.raises(OcrExecutionError, match="PDF page 1"):
        process_pdf(
            source_path,
            output_searchable_path=output_path,
            dpi=72,
            engine=_FailingOcrEngine(),
        )
