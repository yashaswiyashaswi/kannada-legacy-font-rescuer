from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from backend.app.ocr.layout import (
    analyze_page_layout,
    layout_to_dict,
    layout_to_html,
    layout_to_text,
)
from backend.app.ocr import OcrRequest, TesseractOcrConfig, TesseractOcrEngine
from backend.app.ocr.tesseract_runner import OcrWord, RawOcrOutput, TesseractRunner


def _draw_grid(
    image: Image.Image,
    x_bounds: list[int],
    y_bounds: list[int],
    *,
    header_fill: bool = False,
) -> None:
    draw = ImageDraw.Draw(image)
    if header_fill:
        draw.rectangle(
            (x_bounds[0] + 1, y_bounds[0] + 1, x_bounds[-1] - 1, y_bounds[1] - 1),
            fill=(225, 225, 225),
        )
    for y in y_bounds:
        draw.line((x_bounds[0], y, x_bounds[-1], y), fill=0, width=2)
    for x in x_bounds:
        draw.line((x, y_bounds[0], x, y_bounds[-1]), fill=0, width=2)


def _cell_word(text: str, x0: int, y0: int, x1: int, y1: int) -> OcrWord:
    return OcrWord(
        text=text,
        bbox=[x0 + 12, y0 + 12, min(x0 + 70, x1 - 8), min(y0 + 30, y1 - 5)],
        conf=0.9,
    )


def test_bordered_table_keeps_cells_empty_when_no_words_are_detected() -> None:
    image = Image.new("RGB", (500, 300), "white")
    x_bounds = [40, 220, 400]
    y_bounds = [40, 100, 160, 220]
    _draw_grid(image, x_bounds, y_bounds)
    words = [
        _cell_word("ಶೀರ್ಷಿಕೆ", 40, 40, 220, 100),
        _cell_word("English", 220, 40, 400, 100),
        _cell_word("ಕನ್ನಡ", 40, 100, 220, 160),
        _cell_word("2026", 220, 160, 400, 220),
    ]

    layout = analyze_page_layout(image, words)

    assert layout.layout_type == "table"
    assert len(layout.tables) == 1
    table = layout.tables[0]
    assert table.detection_method == "image_gridline_segments_and_tsv"
    assert table.row_count == 3
    assert table.col_count == 2
    assert [column.col_index for column in table.columns] == [0, 1]
    assert table.rows[1].cells[0].text == "ಕನ್ನಡ"
    assert table.rows[1].cells[1].text == ""
    assert table.rows[1].cells[1].is_empty is True
    assert table.rows[2].cells[1].text == "2026"
    assert table.rows[0].is_header is False


def test_thick_bordered_grid_detects_internal_column_rules() -> None:
    image = Image.new("RGB", (700, 420), "white")
    x_bounds = [40, 180, 350, 520, 660]
    y_bounds = [40, 120, 200, 280, 360]
    draw = ImageDraw.Draw(image)
    for y in y_bounds:
        draw.line((x_bounds[0], y, x_bounds[-1], y), fill=0, width=8)
    for x in x_bounds:
        draw.line((x, y_bounds[0], x, y_bounds[-1]), fill=0, width=8)
    words = [
        _cell_word(f"{row}-{column}", x_bounds[column], y_bounds[row],
                   x_bounds[column + 1], y_bounds[row + 1])
        for row in range(len(y_bounds) - 1)
        for column in range(len(x_bounds) - 1)
    ]

    layout = analyze_page_layout(image, words)

    assert len(layout.tables) == 1
    assert layout.tables[0].row_count == 4
    assert layout.tables[0].col_count == 4


def test_header_is_marked_only_with_distinct_row_shading() -> None:
    image = Image.new("RGB", (500, 240), "white")
    x_bounds = [40, 220, 400]
    y_bounds = [40, 100, 160, 220]
    _draw_grid(image, x_bounds, y_bounds, header_fill=True)
    words = [
        _cell_word("ಕನ್ನಡ", 40, 40, 220, 100),
        _cell_word("English", 220, 40, 400, 100),
        _cell_word("Row", 40, 100, 220, 160),
        _cell_word("Value", 220, 100, 400, 160),
    ]

    table = analyze_page_layout(image, words).tables[0]

    assert table.rows[0].is_header is True
    assert table.header_detection == "distinct_row_background_shading"
    assert table.columns[0].header_text == "ಕನ್ನಡ"


def test_header_can_be_inferred_from_concise_labels_above_wrapped_rows() -> None:
    image = Image.new("RGB", (500, 220), "white")
    x_bounds = [40, 160, 280, 480]
    y_bounds = [20, 80, 140, 200]
    _draw_grid(image, x_bounds, y_bounds)
    words = [
        _cell_word("Name", 40, 20, 160, 80),
        _cell_word("Date", 160, 20, 280, 80),
        _cell_word("Details", 280, 20, 480, 80),
        _cell_word("A1", 40, 80, 160, 140),
        _cell_word("2026", 160, 80, 280, 140),
        OcrWord("Long content", [292, 92, 390, 105], conf=0.9),
        OcrWord("continued", [292, 112, 370, 125], conf=0.9),
        _cell_word("A2", 40, 140, 160, 200),
        _cell_word("2027", 160, 140, 280, 200),
        OcrWord("More details", [292, 152, 390, 165], conf=0.9),
        OcrWord("continued", [292, 172, 370, 185], conf=0.9),
    ]

    table = analyze_page_layout(image, words).tables[0]

    assert table.rows[0].is_header is True
    assert table.header_detection == "concise_first_row_labels"


def test_fully_empty_bordered_row_is_not_dropped() -> None:
    image = Image.new("RGB", (500, 300), "white")
    x_bounds = [40, 220, 400]
    y_bounds = [40, 100, 160, 220]
    _draw_grid(image, x_bounds, y_bounds)
    words = [
        _cell_word("ಮೊದಲ", 40, 40, 220, 100),
        _cell_word("row", 220, 40, 400, 100),
        _cell_word("ಕೊನೆಯ", 40, 160, 220, 220),
        _cell_word("row", 220, 160, 400, 220),
    ]

    layout = analyze_page_layout(image, words)

    assert len(layout.tables) == 1
    table = layout.tables[0]
    assert table.row_count == 3
    assert all(cell.is_empty for cell in table.rows[1].cells)
    assert all(cell.text == "" for cell in table.rows[1].cells)


def test_bordered_table_without_ocr_words_is_reported_as_uncertain() -> None:
    image = Image.new("RGB", (500, 300), "white")
    _draw_grid(image, [40, 220, 400], [40, 100, 160, 220])

    layout = analyze_page_layout(image, [])

    assert layout.layout_type == "uncertain"
    assert len(layout.tables) == 1
    assert all(
        cell.is_empty for row in layout.tables[0].rows for cell in row.cells
    )
    assert "no_words_detected_inside_table_bounds" in " ".join(
        layout.tables[0].uncertainty_reasons
    )


def test_bordered_table_continuing_to_page_edge_retains_last_row_with_warning() -> None:
    image = Image.new("RGB", (500, 300), "white")
    x_bounds = [40, 220, 400]
    draw = ImageDraw.Draw(image)
    for y in [40, 100, 160]:
        draw.line((x_bounds[0], y, x_bounds[-1], y), fill=0, width=2)
    for x in x_bounds:
        draw.line((x, 40, x, image.height - 1), fill=0, width=2)
    words = [
        _cell_word("ಶೀರ್ಷಿಕೆ", 40, 40, 220, 100),
        _cell_word("header", 220, 40, 400, 100),
        _cell_word("ಮೊದಲ", 40, 100, 220, 160),
        _cell_word("row", 220, 100, 400, 160),
        _cell_word("ಕೊನೆಯ", 40, 160, 220, 300),
        _cell_word("row", 220, 160, 400, 300),
    ]

    layout = analyze_page_layout(image, words)

    assert len(layout.tables) == 1
    table = layout.tables[0]
    assert table.row_count == 3
    assert table.rows[2].cells[0].text == "ಕೊನೆಯ"
    assert table.rows[2].cells[1].text == "row"
    assert table.uncertain is True
    assert "table_bottom_boundary_inferred_at_image_edge" in table.uncertainty_reasons
    assert "Uncertain table" in layout.warnings[0]


def test_multiple_bordered_tables_and_paragraphs_are_in_reading_order() -> None:
    image = Image.new("RGB", (700, 600), "white")
    first_x = [40, 200, 360]
    first_y = [70, 120, 170]
    second_x = [300, 470, 640]
    second_y = [330, 380, 430]
    _draw_grid(image, first_x, first_y)
    _draw_grid(image, second_x, second_y)
    words = [
        OcrWord("ಪರಿಚಯ", [40, 20, 100, 40], 0.9),
        _cell_word("A", 40, 70, 200, 120),
        _cell_word("B", 200, 70, 360, 120),
        _cell_word("C", 40, 120, 200, 170),
        _cell_word("D", 200, 120, 360, 170),
        _cell_word("E", 300, 330, 470, 380),
        _cell_word("F", 470, 330, 640, 380),
        _cell_word("G", 300, 380, 470, 430),
        _cell_word("H", 470, 380, 640, 430),
        OcrWord("ಮುಕ್ತಾಯ", [40, 500, 130, 520], 0.9),
    ]

    layout = analyze_page_layout(image, words)

    assert layout.layout_type == "mixed"
    assert len(layout.tables) == 2
    assert [table.table_index for table in layout.tables] == [0, 1]
    assert [table.col_count for table in layout.tables] == [2, 2]
    assert [block.block_type for block in layout.blocks] == [
        "text",
        "table",
        "table",
        "text",
    ]
    assert layout.text_blocks[0].text == "ಪರಿಚಯ"
    assert layout.text_blocks[1].text == "ಮುಕ್ತಾಯ"


def test_borderless_tables_are_detected_independently() -> None:
    image = Image.new("RGB", (700, 500), "white")
    words = [
        OcrWord("ಮೇಲಿನ ಪಠ್ಯ", [30, 20, 125, 38], 0.9),
        OcrWord("ಕನ್ನಡ", [50, 90, 110, 108], 0.9),
        OcrWord("English", [350, 90, 425, 108], 0.9),
        OcrWord("ಒಂದು", [50, 130, 105, 148], 0.9),
        OcrWord("one", [350, 130, 390, 148], 0.9),
        OcrWord("ಮೂರು", [50, 170, 105, 188], 0.9),
        OcrWord("three", [350, 170, 400, 188], 0.9),
        OcrWord("ಕೋಷ್ಟಕ", [50, 300, 115, 318], 0.9),
        OcrWord("Table", [350, 300, 395, 318], 0.9),
        OcrWord("ನಾಲ್ಕು", [50, 340, 110, 358], 0.9),
        OcrWord("four", [350, 340, 390, 358], 0.9),
        OcrWord("ಐದು", [50, 380, 100, 398], 0.9),
        OcrWord("five", [350, 380, 390, 398], 0.9),
        OcrWord("ಕೆಳಗಿನ ಪಠ್ಯ", [30, 450, 130, 468], 0.9),
    ]

    layout = analyze_page_layout(image, words)

    assert layout.layout_type == "mixed"
    assert len(layout.tables) == 2
    assert all(table.detection_method == "aligned_word_boxes" for table in layout.tables)
    assert [table.col_count for table in layout.tables] == [2, 2]
    assert [table.row_count for table in layout.tables] == [3, 3]
    assert [block.block_type for block in layout.blocks] == [
        "text",
        "table",
        "table",
        "text",
    ]


def test_paragraph_only_page_does_not_invent_tables() -> None:
    image = Image.new("RGB", (500, 200), "white")
    words = [
        OcrWord("ಕನ್ನಡ", [30, 30, 90, 50], 0.9),
        OcrWord("ವಾಕ್ಯ", [100, 30, 155, 50], 0.9),
        OcrWord("English", [30, 90, 95, 110], 0.9),
        OcrWord("paragraph", [105, 90, 205, 110], 0.9),
    ]

    layout = analyze_page_layout(image, words)

    assert layout.layout_type == "paragraph"
    assert layout.tables == []
    assert len(layout.text_blocks) == 2
    assert [block.block_type for block in layout.blocks] == ["text", "text"]


def test_crossing_word_marks_bordered_structure_uncertain() -> None:
    image = Image.new("RGB", (500, 300), "white")
    x_bounds = [40, 220, 400]
    y_bounds = [40, 100, 160, 220]
    _draw_grid(image, x_bounds, y_bounds)
    words = [
        _cell_word("A", 40, 40, 220, 100),
        _cell_word("B", 220, 40, 400, 100),
        _cell_word("spanning", 180, 110, 260, 145),
        _cell_word("D", 220, 160, 400, 220),
    ]

    layout = analyze_page_layout(image, words)

    assert layout.layout_type == "uncertain"
    assert layout.tables[0].uncertain is True
    assert "words_cross_column_separators" in " ".join(
        layout.tables[0].uncertainty_reasons
    )


def test_layout_text_and_json_keep_reading_order_and_structure() -> None:
    image = Image.new("RGB", (500, 300), "white")
    x_bounds = [40, 220, 400]
    y_bounds = [40, 100, 160]
    _draw_grid(image, x_bounds, y_bounds)
    words = [
        OcrWord("ಪರಿಚಯ", [40, 10, 105, 28], 0.9),
        _cell_word("ಕನ್ನಡ", 40, 40, 220, 100),
        _cell_word("English", 220, 40, 400, 100),
        _cell_word("ಸಾಲು", 40, 100, 220, 160),
        _cell_word("Two", 220, 100, 400, 160),
        OcrWord("ಮುಕ್ತಾಯ", [40, 200, 125, 218], 0.8),
    ]

    layout = analyze_page_layout(image, words)
    rendered_text = layout_to_text(layout)
    structured = layout_to_dict(
        layout,
        document_id="doc-structure",
        page_number=7,
        ocr_text=rendered_text,
        engine_name="tesseract",
        engine_version="5.5.3",
        confidence={"mean_engine_score": 0.87},
    )

    assert layout.layout_type == "mixed"
    assert rendered_text.startswith("ಪರಿಚಯ\n\nಕನ್ನಡ | English")
    assert rendered_text.endswith("ಮುಕ್ತಾಯ")
    assert structured["document_id"] == "doc-structure"
    assert structured["page_number"] == 7
    assert structured["tables"][0]["columns"][0]["col_index"] == 0
    assert structured["tables"][0]["rows"][0]["cells"][0]["text"] == "ಕನ್ನಡ"
    assert structured["tables"][0]["rows"][0]["cells"][0]["engine_score"] == 0.9
    assert [block["block_type"] for block in structured["reading_order"]] == [
        "text",
        "table",
        "text",
    ]


def test_semantic_html_escapes_ocr_text_and_uses_detected_headers() -> None:
    image = Image.new("RGB", (500, 240), "white")
    x_bounds = [40, 220, 400]
    y_bounds = [40, 100, 160, 220]
    _draw_grid(image, x_bounds, y_bounds, header_fill=True)
    words = [
        _cell_word("<script>& ಕನ್ನಡ", 40, 40, 220, 100),
        _cell_word("English", 220, 40, 400, 100),
        _cell_word("ಕೋಶ", 40, 100, 220, 160),
        _cell_word("Value", 220, 100, 400, 160),
    ]

    layout = analyze_page_layout(image, words)
    html_output = layout_to_html(
        layout,
        document_id="html-doc",
        page_number=2,
    )

    assert "<table " in html_output
    assert "<thead>" in html_output
    assert "<tbody>" in html_output
    assert "<th>&lt;script&gt;&amp; ಕನ್ನಡ</th>" in html_output
    assert "<script>" not in html_output
    assert "<td>Value</td>" in html_output
    assert "href=" not in html_output


def test_engine_uses_reconstructed_text_only_for_certain_tables(tmp_path: Path) -> None:
    image = Image.new("RGB", (500, 300), "white")
    x_bounds = [40, 220, 400]
    y_bounds = [40, 100, 160]
    _draw_grid(image, x_bounds, y_bounds)
    image_path = tmp_path / "engine-table.png"
    image.save(image_path)
    words = [
        _cell_word("ಕನ್ನಡ", 40, 40, 220, 100),
        _cell_word("English", 220, 40, 400, 100),
        _cell_word("ಒಂದು", 40, 100, 220, 160),
        _cell_word("one", 220, 100, 400, 160),
    ]
    config = TesseractOcrConfig(preserve_layout=True, cell_ocr_enabled=False)
    runner = TesseractRunner(config)
    raw_output = RawOcrOutput(
        text="ಕನ್ನಡ English\nಒಂದು one",
        mean_engine_score=0.9,
        min_word_score=0.8,
        max_word_score=1.0,
        word_count=len(words),
        low_confidence_word_count=0,
        words=words,
    )

    with (
        patch.object(runner, "verify_installation", return_value="5.5.3"),
        patch.object(runner, "recognize_image", return_value=raw_output),
    ):
        result = TesseractOcrEngine(config=config, runner=runner).process(
            OcrRequest(
                document_id="engine-table",
                page_number=3,
                page_image_path=str(image_path),
            )
        )

    assert result.ocr_text == "ಕನ್ನಡ | English\nಒಂದು | one"
    assert result.structured_output is not None
    assert result.structured_output["page_number"] == 3
    assert result.structured_output["tables"][0]["row_count"] == 2
    assert result.structured_output["raw_ocr_text"] == raw_output.text
    assert result.html_output is not None
    assert "<table " in result.html_output


def test_engine_ocr_recovers_text_inside_table_cells(tmp_path: Path) -> None:
    image = Image.new("RGB", (500, 300), "white")
    x_bounds = [40, 240, 460]
    y_bounds = [40, 120, 200]
    _draw_grid(image, x_bounds, y_bounds)
    draw = ImageDraw.Draw(image)
    for row in range(2):
        for column in range(2):
            draw.text((x_bounds[column] + 20, y_bounds[row] + 20), "x", fill="black")
    image_path = tmp_path / "cell-ocr.png"
    image.save(image_path)

    page_word = OcrWord("3", [55, 55, 70, 72], conf=0.37)
    page_output = RawOcrOutput(
        text="3",
        mean_engine_score=0.37,
        min_word_score=0.37,
        max_word_score=0.37,
        word_count=1,
        low_confidence_word_count=1,
        words=[page_word],
    )
    cell_texts = ["3", "ಶೀರ್ಷಿಕೆ", "ಒಂದು", "value"]
    cell_outputs = [
        RawOcrOutput(
            text=text,
            mean_engine_score=0.8,
            min_word_score=0.8,
            max_word_score=0.8,
            word_count=1,
            low_confidence_word_count=0,
            words=[OcrWord(text, [10, 10, 40, 28], conf=0.8)],
        )
        for text in cell_texts
    ]
    config = TesseractOcrConfig(preserve_layout=True)
    runner = TesseractRunner(config)
    with (
        patch.object(runner, "verify_installation", return_value="5.5.3"),
        patch.object(
            runner,
            "recognize_image",
            side_effect=[page_output, *cell_outputs],
        ),
    ):
        result = TesseractOcrEngine(config=config, runner=runner).process(
            OcrRequest(
                document_id="cell-ocr",
                page_number=1,
                page_image_path=str(image_path),
            )
        )

    assert result.structured_output is not None
    table = result.structured_output["tables"][0]
    assert [[cell["text"] for cell in row["cells"]] for row in table["rows"]] == [
        ["3", "ಶೀರ್ಷಿಕೆ"],
        ["ಒಂದು", "value"],
    ]
    assert result.ocr_text == "3 | ಶೀರ್ಷಿಕೆ\nಒಂದು | value"
    assert sum(
        word["text"] == "3"
        for row in table["rows"]
        for cell in row["cells"]
        for word in cell["words"]
    ) == 1
    assert table["rows"][0]["cells"][0]["ocr_confidence"] == 0.8
    assert table["rows"][0]["cells"][0]["assignment_confidence"] == 1.0
    assert table["rows"][0]["cells"][0]["reading_order"] == 0


def test_consensus_cell_ocr_replaces_low_confidence_overlapping_page_fragment(
    tmp_path: Path,
) -> None:
    image = Image.new("RGB", (500, 300), "white")
    x_bounds = [40, 240, 460]
    y_bounds = [40, 120, 200]
    _draw_grid(image, x_bounds, y_bounds)
    ImageDraw.Draw(image).text((60, 60), "x", fill="black")
    image_path = tmp_path / "cell-conflict.png"
    image.save(image_path)

    page_output = RawOcrOutput(
        text="ey",
        mean_engine_score=0.28,
        min_word_score=0.28,
        max_word_score=0.28,
        word_count=1,
        low_confidence_word_count=1,
        words=[OcrWord("ey", [55, 55, 85, 75], conf=0.28)],
    )
    cell_outputs = [
        RawOcrOutput(
            text="ಶಿಕ್ಷಣ",
            mean_engine_score=0.96,
            min_word_score=0.96,
            max_word_score=0.96,
            word_count=1,
            low_confidence_word_count=0,
            words=[OcrWord("ಶಿಕ್ಷಣ", [10, 10, 75, 30], conf=0.96)],
        )
        for _ in range(2)
    ]
    config = TesseractOcrConfig(preserve_layout=True)
    runner = TesseractRunner(config)
    with (
        patch.object(runner, "verify_installation", return_value="5.5.3"),
        patch.object(
            runner,
            "recognize_image",
            side_effect=[page_output, *cell_outputs],
        ),
    ):
        result = TesseractOcrEngine(config=config, runner=runner).process(
            OcrRequest(
                document_id="cell-conflict",
                page_number=1,
                page_image_path=str(image_path),
            )
        )

    assert result.structured_output is not None
    cell = result.structured_output["tables"][0]["rows"][0]["cells"][0]
    assert cell["text"] == "ಶಿಕ್ಷಣ"
    assert len(cell["words"]) == 1
    assert cell["ocr_confidence"] == 0.96
    assert cell["uncertain"] is True
    assert "overlapping full-page words" in " ".join(cell["warnings"])


def test_engine_keeps_layout_text_and_raw_ocr_for_uncertain_edge_table(
    tmp_path: Path,
) -> None:
    image = Image.new("RGB", (500, 300), "white")
    x_bounds = [40, 220, 400]
    draw = ImageDraw.Draw(image)
    for y in [40, 100, 160]:
        draw.line((x_bounds[0], y, x_bounds[-1], y), fill=0, width=2)
    for x in x_bounds:
        draw.line((x, 40, x, image.height - 1), fill=0, width=2)
    image_path = tmp_path / "edge-table.png"
    image.save(image_path)
    words = [
        _cell_word("ಶೀರ್ಷಿಕೆ", 40, 40, 220, 100),
        _cell_word("header", 220, 40, 400, 100),
        _cell_word("ಮೊದಲ", 40, 100, 220, 160),
        _cell_word("row", 220, 100, 400, 160),
        _cell_word("ಕೊನೆಯ", 40, 160, 220, 300),
        _cell_word("row", 220, 160, 400, 300),
    ]
    config = TesseractOcrConfig(preserve_layout=True, cell_ocr_enabled=False)
    runner = TesseractRunner(config)
    raw_output = RawOcrOutput(
        text="original recognized text",
        mean_engine_score=0.9,
        min_word_score=0.8,
        max_word_score=1.0,
        word_count=len(words),
        low_confidence_word_count=0,
        words=words,
    )

    with (
        patch.object(runner, "verify_installation", return_value="5.5.3"),
        patch.object(runner, "recognize_image", return_value=raw_output),
    ):
        result = TesseractOcrEngine(config=config, runner=runner).process(
            OcrRequest(
                document_id="edge-table",
                page_number=1,
                page_image_path=str(image_path),
            )
        )

    assert "ಕೊನೆಯ | row" in result.ocr_text
    assert any("table_bottom_boundary_inferred_at_image_edge" in w for w in result.warnings)
    assert result.structured_output is not None
    assert result.structured_output["raw_ocr_text"] == raw_output.text
