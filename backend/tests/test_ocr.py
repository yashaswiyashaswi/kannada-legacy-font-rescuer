"""Unit and real Tesseract integration tests for backend.app.ocr."""

from __future__ import annotations

import base64
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image, ImageDraw

from backend.app.ocr import (
    DEFAULT_TESSERACT_CMD,
    OcrConfigurationError,
    OcrInputError,
    OcrPreprocessingConfig,
    OcrRequest,
    OcrResult,
    TesseractOcrConfig,
    TesseractOcrEngine,
    ocr_page,
    ocr_selected_pages,
)
from backend.app.ocr.layout import PageLayoutAnalysis
from backend.app.ocr.preprocessing import crop_region, load_page_image, preprocess_image
from backend.app.ocr.tesseract_runner import (
    OcrWord,
    RawOcrOutput,
    TesseractRunner,
    clean_tesseract_text,
    summarize_word_confidences,
)


def _render_shaped_kannada_image(
    lines: list[str],
    output_path: Path,
    *,
    width: int = 1100,
    height: int = 360,
    font_size: int = 28,
    bg_hex: str = "#FFFFFF",
    fg_hex: str = "#000000",
    line_positions: list[tuple[int, int]] | None = None,
) -> Path:
    """Render shaped Kannada + English Unicode text to PNG via Windows System.Drawing."""
    encoded_lines = [
        base64.b64encode(line.encode("utf-8")).decode("ascii") for line in lines
    ]
    positions = line_positions or [
        (40, 40 + idx * int(font_size * 2.3)) for idx in range(len(lines))
    ]
    draw_blocks = []
    for b64_text, (pos_x, pos_y) in zip(encoded_lines, positions):
        draw_blocks.append(
            f"$txt = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64_text}')); "
            f"$g.DrawString($txt, $font, $brush, {int(pos_x)}, {int(pos_y)});"
        )

    ps_script = (
        "Add-Type -AssemblyName System.Drawing; "
        f"$bmp = New-Object System.Drawing.Bitmap {width}, {height}; "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        f"$g.Clear([System.Drawing.ColorTranslator]::FromHtml('{bg_hex}')); "
        "$g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit; "
        f"$font = New-Object System.Drawing.Font('Nirmala UI', {font_size}); "
        f"$brush = New-Object System.Drawing.SolidBrush([System.Drawing.ColorTranslator]::FromHtml('{fg_hex}')); "
        + " ".join(draw_blocks)
        + f"$bmp.Save('{str(output_path)}', [System.Drawing.Imaging.ImageFormat]::Png); "
        "$brush.Dispose(); $font.Dispose(); $g.Dispose(); $bmp.Dispose();"
    )

    completed = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0 or not output_path.is_file():
        raise RuntimeError(
            f"Failed to render shaped test image: {completed.stderr or completed.stdout}"
        )
    return output_path


def _create_dummy_png(path: Path, size: tuple[int, int] = (200, 120), mode: str = "RGB") -> Path:
    color = (255, 255, 255, 0) if mode == "RGBA" else (255, 255, 255)
    img = Image.new(mode, size, color)
    draw = ImageDraw.Draw(img)
    fill = (0, 0, 0, 255) if mode == "RGBA" else (0, 0, 0)
    draw.rectangle([20, 20, 100, 60], fill=fill)
    img.save(path)
    return path


# ---------------------------------------------------------------------------
# Unit tests (schemas, config, preprocessing, runner, error handling)
# ---------------------------------------------------------------------------


def test_provisional_dataclasses_defaults() -> None:
    req = OcrRequest(
        document_id="doc-1",
        page_number=3,
        page_image_path="page_003.png",
    )
    assert req.languages == ["kan", "eng"]
    assert req.engine_preference == "tesseract"
    assert req.regions is None

    res = OcrResult(document_id="doc-1", page_number=3, ocr_text="ಕನ್ನಡ")
    assert res.mean_engine_score == 0.0
    assert res.engine_name == "tesseract"
    assert res.warnings == []
    assert res.ocr_failed is False


def test_explicit_config_resolves_without_mutating_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TESSERACT_CMD", raising=False)
    cfg = TesseractOcrConfig()
    assert cfg.resolve_tesseract_cmd() == DEFAULT_TESSERACT_CMD

    monkeypatch.setenv("TESSERACT_CMD", r"D:\custom\tesseract.exe")
    assert cfg.resolve_tesseract_cmd() == r"D:\custom\tesseract.exe"

    explicit = TesseractOcrConfig(tesseract_cmd=r"E:\bin\tesseract.exe")
    assert explicit.resolve_tesseract_cmd() == r"E:\bin\tesseract.exe"


def test_missing_tesseract_executable_returns_structured_failure(tmp_path: Path) -> None:
    img_path = _create_dummy_png(tmp_path / "page.png")
    cfg = TesseractOcrConfig(tesseract_cmd=str(tmp_path / "missing_tesseract.exe"))
    engine = TesseractOcrEngine(config=cfg)

    result = engine.process(
        OcrRequest(document_id="doc-1", page_number=1, page_image_path=str(img_path))
    )
    assert result.ocr_failed is True
    assert result.ocr_text == ""
    assert result.mean_engine_score == 0.0
    assert result.error is not None
    assert "not found" in result.error

    strict_cfg = TesseractOcrConfig(
        tesseract_cmd=str(tmp_path / "missing_tesseract.exe"),
        raise_on_error=True,
    )
    with pytest.raises(OcrConfigurationError):
        TesseractOcrEngine(config=strict_cfg).process(
            OcrRequest(document_id="doc-1", page_number=1, page_image_path=str(img_path))
        )


def test_missing_language_raises_configuration_error(tmp_path: Path) -> None:
    fake_exe = tmp_path / "tesseract.exe"
    fake_exe.write_text("stub", encoding="utf-8")
    img_path = _create_dummy_png(tmp_path / "page.png")

    cfg = TesseractOcrConfig(tesseract_cmd=str(fake_exe), raise_on_error=True)
    runner = TesseractRunner(cfg)

    with (
        patch("backend.app.ocr.tesseract_runner.pytesseract.get_tesseract_version", return_value="5.5.3"),
        patch("backend.app.ocr.tesseract_runner.pytesseract.get_languages", return_value=["eng"]),
    ):
        with pytest.raises(OcrConfigurationError, match="kan"):
            TesseractOcrEngine(config=cfg, runner=runner).process(
                OcrRequest(document_id="doc-1", page_number=1, page_image_path=str(img_path))
            )


def test_invalid_inputs_and_corrupted_image_handling(tmp_path: Path) -> None:
    bad_file = tmp_path / "corrupt.png"
    bad_file.write_bytes(b"not-an-image")

    cfg = TesseractOcrConfig(tesseract_cmd=str(tmp_path / "tesseract.exe"))
    (tmp_path / "tesseract.exe").write_text("stub", encoding="utf-8")

    with (
        patch("backend.app.ocr.tesseract_runner.pytesseract.get_tesseract_version", return_value="5.5.3"),
        patch("backend.app.ocr.tesseract_runner.pytesseract.get_languages", return_value=["kan", "eng"]),
    ):
        engine = TesseractOcrEngine(config=cfg)

        bad_page = engine.process(
            OcrRequest(document_id="doc-1", page_number=0, page_image_path=str(bad_file))
        )
        assert bad_page.ocr_failed is True
        assert "1-based" in (bad_page.error or "")

        missing_img = engine.process(
            OcrRequest(document_id="doc-1", page_number=1, page_image_path=str(tmp_path / "nope.png"))
        )
        assert missing_img.ocr_failed is True
        assert "not found" in (missing_img.error or "")

        corrupt_res = engine.process(
            OcrRequest(document_id="doc-1", page_number=1, page_image_path=str(bad_file))
        )
        assert corrupt_res.ocr_failed is True
        assert "Unable to read" in (corrupt_res.error or "")


def test_preprocessing_and_crop_region_behavior(tmp_path: Path) -> None:
    rgba_path = _create_dummy_png(tmp_path / "alpha.png", size=(160, 60), mode="RGBA")
    loaded = load_page_image(str(rgba_path))
    assert loaded.mode == "RGB"

    processed, steps = preprocess_image(
        loaded,
        OcrPreprocessingConfig(
            enabled=True,
            grayscale=True,
            autocontrast=True,
            min_height_px=120,
            binarize=True,
        ),
    )
    assert processed.mode == "L"
    assert processed.size[1] == 120
    assert any(step.startswith("upscale_lanczos") for step in steps)
    assert "grayscale" in steps
    assert any(step.startswith("binarize") for step in steps)

    cropped, clamped_bbox, warnings = crop_region(loaded, [-10, 10, 200, 50])
    assert clamped_bbox == [0, 10, 160, 50]
    assert cropped.size == (160, 40)
    assert len(warnings) == 1

    with pytest.raises(OcrInputError):
        crop_region(loaded, [50, 50, 10, 80])


def test_text_cleaning_and_confidence_normalization() -> None:
    raw = "ಕನ್ನಡ ಭಾಷೆ  \r\nಶ್ರೀ ಕರ್ನಾಟಕ\t\r\n\x0c"
    assert clean_tesseract_text(raw) == "ಕನ್ನಡ ಭಾಷೆ\nಶ್ರೀ ಕರ್ನಾಟಕ"

    data = {
        "text": ["", "ಕನ್ನಡ", "English", "   ", "2026"],
        "conf": ["-1", "85", 95, "90", "50"],
    }
    mean_s, min_s, max_s, count, low_c = summarize_word_confidences(
        data, low_confidence_threshold=0.60
    )
    assert count == 3
    assert mean_s == pytest.approx(0.7667, abs=1e-4)
    assert min_s == 0.5
    assert max_s == 0.95
    assert low_c == 1


def test_higher_raw_confidence_does_not_override_original_image(tmp_path: Path) -> None:
    """Regression test: higher preprocessed raw score must not override non-empty original."""
    img_path = _create_dummy_png(tmp_path / "mixed.png", size=(400, 300))
    fake_exe = tmp_path / "tesseract.exe"
    fake_exe.write_text("stub", encoding="utf-8")

    cfg = TesseractOcrConfig(
        tesseract_cmd=str(fake_exe),
        low_confidence_threshold=0.70,
    )
    runner = TesseractRunner(cfg)

    mock_outputs = [
        # Original image pass (slightly lower raw confidence, e.g., 0.8886 vs 0.8920)
        MagicMock(
            text="ಕನ್ನಡ ೧೦:೩೦",
            mean_engine_score=0.8886,
            min_word_score=0.85,
            max_word_score=0.92,
            word_count=2,
            low_confidence_word_count=0,
        ),
        # Preprocessed image pass (higher raw confidence, but must NOT override original)
        MagicMock(
            text="ಕನ್ನಡ N0:H0",
            mean_engine_score=0.8920,
            min_word_score=0.86,
            max_word_score=0.93,
            word_count=2,
            low_confidence_word_count=0,
        ),
    ]

    with (
        patch.object(runner, "verify_installation", return_value="5.5.3"),
        patch.object(runner, "recognize_image", side_effect=mock_outputs),
    ):
        engine = TesseractOcrEngine(config=cfg, runner=runner)
        result = engine.process(
            OcrRequest(document_id="doc-cmp", page_number=2, page_image_path=str(img_path)),
            compare_preprocessing=True,
        )

    assert result.page_number == 2
    assert result.ocr_text == "ಕನ್ನಡ ೧೦:೩೦"
    assert result.mean_engine_score == 0.8886
    assert result.metadata["selected_variant"] == "original"
    assert result.metadata["preprocessing_steps"] == []
    assert result.metadata["confidence"]["is_calibrated_accuracy"] is False
    cmp_meta = result.metadata["preprocessing_comparison"]
    assert cmp_meta["selected_variant"] == "original"
    assert cmp_meta["higher_raw_score_variant"] == "preprocessed"
    assert cmp_meta["raw_score_delta"] == pytest.approx(0.0034, abs=1e-4)
    assert cmp_meta["original"]["mean_engine_score"] == 0.8886
    assert cmp_meta["preprocessed"]["mean_engine_score"] == 0.8920


def test_comparison_falls_back_to_preprocessed_only_when_original_empty(tmp_path: Path) -> None:
    """When original yields empty text but preprocessed has text, fallback safely."""
    img_path = _create_dummy_png(tmp_path / "faint.png", size=(400, 300))
    fake_exe = tmp_path / "tesseract.exe"
    fake_exe.write_text("stub", encoding="utf-8")

    cfg = TesseractOcrConfig(tesseract_cmd=str(fake_exe))
    runner = TesseractRunner(cfg)

    mock_outputs = [
        MagicMock(
            text="",
            mean_engine_score=0.0,
            min_word_score=0.0,
            max_word_score=0.0,
            word_count=0,
            low_confidence_word_count=0,
        ),
        MagicMock(
            text="ಕನ್ನಡ",
            mean_engine_score=0.81,
            min_word_score=0.81,
            max_word_score=0.81,
            word_count=1,
            low_confidence_word_count=0,
        ),
    ]

    with (
        patch.object(runner, "verify_installation", return_value="5.5.3"),
        patch.object(runner, "recognize_image", side_effect=mock_outputs),
    ):
        engine = TesseractOcrEngine(config=cfg, runner=runner)
        result = engine.process(
            OcrRequest(document_id="doc-empty", page_number=1, page_image_path=str(img_path)),
            compare_preprocessing=True,
        )

    assert result.ocr_text == "ಕನ್ನಡ"
    assert result.metadata["selected_variant"] == "preprocessed"
    assert result.metadata["preprocessing_comparison"]["selected_variant"] == "preprocessed"


def test_default_ocr_preserves_original_and_explicit_preprocess_opt_in(tmp_path: Path) -> None:
    """Default OCR uses original image; preprocess=True remains explicitly selectable."""
    img_path = _create_dummy_png(tmp_path / "page.png", size=(300, 200))
    fake_exe = tmp_path / "tesseract.exe"
    fake_exe.write_text("stub", encoding="utf-8")

    cfg = TesseractOcrConfig(tesseract_cmd=str(fake_exe))
    assert cfg.preprocessing.enabled is False
    runner = TesseractRunner(cfg)

    mock_out = MagicMock(
        text="ಕನ್ನಡ",
        mean_engine_score=0.90,
        min_word_score=0.90,
        max_word_score=0.90,
        word_count=1,
        low_confidence_word_count=0,
    )

    with (
        patch.object(runner, "verify_installation", return_value="5.5.3"),
        patch.object(runner, "recognize_image", return_value=mock_out) as rec_mock,
    ):
        engine = TesseractOcrEngine(config=cfg, runner=runner)
        default_res = engine.process(
            OcrRequest(document_id="d1", page_number=1, page_image_path=str(img_path))
        )
        assert default_res.metadata["selected_variant"] == "original"
        assert default_res.metadata["preprocessing_steps"] == []
        assert rec_mock.call_args.args[0].mode == "RGB"

        opt_in_res = engine.process(
            OcrRequest(document_id="d1", page_number=1, page_image_path=str(img_path)),
            preprocess=True,
        )
        assert opt_in_res.metadata["selected_variant"] == "preprocessed"
        assert "grayscale" in opt_in_res.metadata["preprocessing_steps"]
        assert rec_mock.call_args.args[0].mode == "L"


@pytest.mark.parametrize(
    ("config_value", "request_value", "expected_layout"),
    [(False, True, True), (True, False, False), (True, None, True)],
)
def test_layout_preservation_request_override_and_word_retention(
    tmp_path: Path,
    config_value: bool,
    request_value: bool | None,
    expected_layout: bool,
) -> None:
    img_path = _create_dummy_png(tmp_path / "layout.png", size=(400, 300))
    fake_exe = tmp_path / "tesseract.exe"
    fake_exe.write_text("stub", encoding="utf-8")
    cfg = TesseractOcrConfig(
        tesseract_cmd=str(fake_exe),
        preserve_layout=config_value,
    )
    runner = TesseractRunner(cfg)
    word = OcrWord("ಕನ್ನಡ", [20, 30, 80, 55], 0.91, 1, 1, 1, 1)
    raw_output = RawOcrOutput(
        text="ಕನ್ನಡ",
        mean_engine_score=0.91,
        min_word_score=0.91,
        max_word_score=0.91,
        word_count=1,
        low_confidence_word_count=0,
        words=[word],
    )
    analysis = PageLayoutAnalysis(
        layout_type="paragraph",
        page_size=[400, 300],
        outside_words=[word],
    )

    with (
        patch.object(runner, "verify_installation", return_value="5.5.3"),
        patch.object(runner, "recognize_image", return_value=raw_output),
        patch(
            "backend.app.ocr.engine.analyze_page_layout",
            return_value=analysis,
        ) as analyze_mock,
    ):
        result = TesseractOcrEngine(config=cfg, runner=runner).process(
            OcrRequest(
                document_id="layout-doc",
                page_number=4,
                page_image_path=str(img_path),
                preserve_layout=request_value,
            )
        )

    assert analyze_mock.called is expected_layout
    assert result.document_id == "layout-doc"
    assert result.page_number == 4
    if expected_layout:
        assert result.structured_output is not None
        assert analyze_mock.call_args.args[1] == [word]
        assert result.metadata["preserve_layout"] is True
    else:
        assert result.structured_output is None
        assert "preserve_layout" not in result.metadata


def test_layout_word_boxes_map_back_from_preprocessed_image(tmp_path: Path) -> None:
    img_path = _create_dummy_png(tmp_path / "small.png", size=(100, 40))
    fake_exe = tmp_path / "tesseract.exe"
    fake_exe.write_text("stub", encoding="utf-8")
    cfg = TesseractOcrConfig(tesseract_cmd=str(fake_exe), preserve_layout=True)
    runner = TesseractRunner(cfg)
    raw_output = RawOcrOutput(
        text="English ಕನ್ನಡ",
        mean_engine_score=0.9,
        min_word_score=0.8,
        max_word_score=1.0,
        word_count=1,
        low_confidence_word_count=0,
        words=[OcrWord("ಕನ್ನಡ", [30, 30, 60, 60], 0.9)],
    )

    with (
        patch.object(runner, "verify_installation", return_value="5.5.3"),
        patch.object(runner, "recognize_image", return_value=raw_output),
        patch(
            "backend.app.ocr.engine.analyze_page_layout",
            return_value=PageLayoutAnalysis(
                layout_type="paragraph",
                page_size=[100, 40],
            ),
        ) as analyze_mock,
    ):
        TesseractOcrEngine(config=cfg, runner=runner).process(
            OcrRequest(
                document_id="resized-layout",
                page_number=1,
                page_image_path=str(img_path),
            ),
            preprocess=True,
        )

    assert analyze_mock.call_args.args[0].size == (100, 40)
    assert analyze_mock.call_args.args[1][0].bbox == [10, 10, 20, 20]


def test_region_comparison_preserves_original_when_preprocessed_scores_higher(tmp_path: Path) -> None:
    """Region OCR with compare_preprocessing=True also preserves original per region."""
    img_path = _create_dummy_png(tmp_path / "regions.png", size=(400, 300))
    fake_exe = tmp_path / "tesseract.exe"
    fake_exe.write_text("stub", encoding="utf-8")

    cfg = TesseractOcrConfig(tesseract_cmd=str(fake_exe))
    runner = TesseractRunner(cfg)

    mock_outputs = [
        MagicMock(
            text="ವಿಭಾಗ ೧",
            mean_engine_score=0.80,
            min_word_score=0.78,
            max_word_score=0.82,
            word_count=2,
            low_confidence_word_count=0,
        ),
        MagicMock(
            text="ವಿಭಾಗ 9",
            mean_engine_score=0.85,
            min_word_score=0.84,
            max_word_score=0.86,
            word_count=2,
            low_confidence_word_count=0,
        ),
    ]

    with (
        patch.object(runner, "verify_installation", return_value="5.5.3"),
        patch.object(runner, "recognize_image", side_effect=mock_outputs),
    ):
        engine = TesseractOcrEngine(config=cfg, runner=runner)
        result = engine.process(
            OcrRequest(
                document_id="doc-reg",
                page_number=1,
                page_image_path=str(img_path),
                regions=[[10, 10, 200, 100]],
            ),
            compare_preprocessing=True,
        )

    assert result.ocr_text == "ವಿಭಾಗ ೧"
    assert result.region_results is not None
    assert result.region_results[0]["selected_variant"] == "original"
    assert result.metadata["preprocessing_comparison"][0]["higher_raw_score_variant"] == "preprocessed"


def test_mocked_timeout_handled_cleanly(tmp_path: Path) -> None:
    img_path = _create_dummy_png(tmp_path / "page.png")
    fake_exe = tmp_path / "tesseract.exe"
    fake_exe.write_text("stub", encoding="utf-8")

    cfg = TesseractOcrConfig(tesseract_cmd=str(fake_exe), timeout_seconds=0.5)
    with (
        patch("backend.app.ocr.tesseract_runner.pytesseract.get_tesseract_version", return_value="5.5.3"),
        patch("backend.app.ocr.tesseract_runner.pytesseract.get_languages", return_value=["kan", "eng"]),
        patch(
            "backend.app.ocr.tesseract_runner.pytesseract.image_to_string",
            side_effect=RuntimeError("Tesseract process timeout"),
        ),
    ):
        result = TesseractOcrEngine(config=cfg).process(
            OcrRequest(document_id="doc-to", page_number=1, page_image_path=str(img_path))
        )

    assert result.ocr_failed is True
    assert "timeout" in (result.error or "").lower()


def test_person1_convenience_api_with_mocked_engine(tmp_path: Path) -> None:
    p1 = _create_dummy_png(tmp_path / "p1.png")
    p2 = _create_dummy_png(tmp_path / "p2.png")

    with patch(
        "backend.app.ocr.engine.TesseractOcrEngine.process",
        side_effect=[
            OcrResult(document_id="d1", page_number=4, ocr_text="ಪುಟ 4"),
            OcrResult(document_id="d1", page_number=7, ocr_text="Page 7 ಕನ್ನಡ"),
        ],
    ):
        results = ocr_selected_pages(
            [(4, str(p1)), (7, str(p2))],
            document_id="d1",
        )
    assert [(r.page_number, r.ocr_text) for r in results] == [
        (4, "ಪುಟ 4"),
        (7, "Page 7 ಕನ್ನಡ"),
    ]


# ---------------------------------------------------------------------------
# Real Tesseract integration tests (non-mocked; requires local Tesseract + kan/eng)
# ---------------------------------------------------------------------------

_HAS_REAL_TESSERACT = (
    sys.platform == "win32" and Path(DEFAULT_TESSERACT_CMD).is_file()
)


@pytest.mark.skipif(
    not _HAS_REAL_TESSERACT,
    reason="Real Windows Tesseract executable not available at DEFAULT_TESSERACT_CMD.",
)
def test_real_tesseract_kannada_english_full_page(tmp_path: Path) -> None:
    """Real integration test verifying Kannada vowel signs, conjuncts, English & line breaks."""
    image_path = _render_shaped_kannada_image(
        [
            "ಕನ್ನಡ ಭಾಷೆ ಮತ್ತು English OCR 2026.",
            "ಶ್ರೀ ಕರ್ನಾಟಕ ರಾಜ್ಯ, ಬೆಂಗಳೂರು!",
        ],
        tmp_path / "real_kan_eng_page.png",
        width=1100,
        height=280,
        font_size=28,
    )

    result = ocr_page(
        page_image_path=str(image_path),
        page_number=5,
        document_id="real-doc-01",
        tesseract_cmd=DEFAULT_TESSERACT_CMD,
    )

    assert result.ocr_failed is False
    assert result.page_number == 5
    assert result.engine_name == "tesseract"
    assert result.engine_version.startswith("5.")
    assert result.mean_engine_score > 0.5
    assert result.metadata["confidence"]["is_calibrated_accuracy"] is False

    # Verify Kannada vowel signs, conjuncts, English words, digits, punctuation, and line break
    assert "ಕನ್ನಡ" in result.ocr_text
    assert "ಭಾಷೆ" in result.ocr_text
    assert "ಮತ್ತು" in result.ocr_text
    assert "English" in result.ocr_text
    assert "2026" in result.ocr_text
    assert "ಶ್ರೀ" in result.ocr_text
    assert "ಕರ್ನಾಟಕ" in result.ocr_text
    assert "ರಾಜ್ಯ" in result.ocr_text
    assert "\n" in result.ocr_text


@pytest.mark.skipif(
    not _HAS_REAL_TESSERACT,
    reason="Real Windows Tesseract executable not available at DEFAULT_TESSERACT_CMD.",
)
def test_real_tesseract_region_ocr_for_mixed_page(tmp_path: Path) -> None:
    """Real integration test verifying partial-page region OCR for mixed pages."""
    image_path = _render_shaped_kannada_image(
        [
            "ಕನ್ನಡ ವಿಭಾಗ ೧",
            "Section Two English 42",
        ],
        tmp_path / "real_regions.png",
        width=1000,
        height=320,
        font_size=28,
        line_positions=[(40, 30), (40, 180)],
    )

    result = ocr_page(
        page_image_path=str(image_path),
        page_number=2,
        document_id="mixed-doc-01",
        regions=[[20, 15, 700, 120], [20, 165, 750, 270]],
        tesseract_cmd=DEFAULT_TESSERACT_CMD,
    )

    assert result.ocr_failed is False
    assert result.region_results is not None
    assert len(result.region_results) == 2
    assert "ಕನ್ನಡ" in result.region_results[0]["text"]
    assert "English" in result.region_results[1]["text"]
    assert "42" in result.region_results[1]["text"]
    assert "ಕನ್ನಡ" in result.ocr_text
    assert "English" in result.ocr_text


@pytest.mark.skipif(
    not _HAS_REAL_TESSERACT,
    reason="Real Windows Tesseract executable not available at DEFAULT_TESSERACT_CMD.",
)
def test_real_tesseract_preprocessing_comparison(tmp_path: Path) -> None:
    """Real integration test comparing original vs. preprocessed low-contrast image."""
    image_path = _render_shaped_kannada_image(
        ["ಕನ್ನಡ ಮತ್ತು English Test"],
        tmp_path / "low_contrast.png",
        width=900,
        height=180,
        font_size=26,
        bg_hex="#DCDCDC",
        fg_hex="#555555",
    )

    result = ocr_page(
        page_image_path=str(image_path),
        page_number=1,
        document_id="cmp-doc-01",
        compare_preprocessing=True,
        tesseract_cmd=DEFAULT_TESSERACT_CMD,
    )

    assert result.ocr_failed is False
    assert "preprocessing_comparison" in result.metadata
    comparison = result.metadata["preprocessing_comparison"]
    assert comparison["selected_variant"] in ("original", "preprocessed")
    assert "ಕನ್ನಡ" in result.ocr_text
    assert "English" in result.ocr_text


def test_utf8_file_roundtrip_preserves_kannada_anusvara_and_zero_via_demo_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Kannada text including ಂ (U+0C82) and ೦ (U+0CE6) survives demo --output."""
    from scripts import demo_ocr

    img_path = _create_dummy_png(tmp_path / "kan_page.png")
    out_path = tmp_path / "nested" / "kannada_output.txt"
    expected_text = (
        "ಬೆಂಗಳೂರು (U+0C82: ಂ) ಮತ್ತು ಬೆ೦ಗಳೂರು (U+0CE6: ೦)\n"
        "ಸಂಖ್ಯೆ ೨೦೨೬ — English OCR 2026!"
    )
    assert "\u0c82" in expected_text
    assert "\u0ce6" in expected_text

    mock_result = OcrResult(
        document_id="utf8-test",
        page_number=1,
        ocr_text=expected_text,
        mean_engine_score=0.95,
        engine_name="tesseract",
        engine_version="5.5.3",
        metadata={"note": "metadata-must-not-be-written-to-output-file"},
    )

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "demo_ocr.py",
            "--image",
            str(img_path),
            "--output",
            str(out_path),
        ],
    )
    with patch(
        "backend.app.ocr.engine.TesseractOcrEngine.process",
        return_value=mock_result,
    ):
        exit_code = demo_ocr.main()

    assert exit_code == 0
    assert out_path.is_file()

    raw_bytes = out_path.read_bytes()
    assert not raw_bytes.startswith(b"\xef\xbb\xbf")  # Pure UTF-8 without BOM

    loaded_text = out_path.read_text(encoding="utf-8")
    assert loaded_text == expected_text
    assert "\u0c82" in loaded_text
    assert "\u0ce6" in loaded_text
    assert "metadata-must-not-be-written-to-output-file" not in loaded_text


def test_demo_exports_layout_txt_json_and_html_as_utf8(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import demo_ocr

    image_path = _create_dummy_png(tmp_path / "layout.png")
    text_path = tmp_path / "layout.txt"
    json_path = tmp_path / "layout.json"
    html_path = tmp_path / "layout.html"
    expected_text = "ಕನ್ನಡ | English"
    result = OcrResult(
        document_id="layout-export",
        page_number=1,
        ocr_text=expected_text,
        mean_engine_score=0.9,
        structured_output={
            "document_id": "layout-export",
            "tables": [{"rows": [{"cells": [{"text": "ಕನ್ನಡ"}]}]}],
        },
        html_output="<table><td>ಕನ್ನಡ</td></table>\n",
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "demo_ocr.py",
            "--image",
            str(image_path),
            "--output",
            str(text_path),
            "--output-json",
            str(json_path),
            "--output-html",
            str(html_path),
        ],
    )
    with patch(
        "backend.app.ocr.engine.TesseractOcrEngine.process",
        return_value=result,
    ) as process_mock:
        exit_code = demo_ocr.main()

    assert exit_code == 0
    assert process_mock.call_args.args[0].preserve_layout is True
    assert text_path.read_text(encoding="utf-8") == expected_text
    assert "ಕನ್ನಡ" in json_path.read_text(encoding="utf-8")
    assert "ಕನ್ನಡ" in html_path.read_text(encoding="utf-8")


def test_cer_computation_and_evaluation_manifest(tmp_path: Path) -> None:
    """Verify exact code-point CER calculation and reusable evaluation runner."""
    from backend.app.ocr.evaluation import (
        EvaluationSample,
        OcrConfigurationSpec,
        compare_configurations,
        compute_cer,
        compute_wer,
        compute_structural_metrics,
        levenshtein_edit_counts,
        load_evaluation_manifest,
    )

    counts = levenshtein_edit_counts("ಕನ್ನಡ", "ಕನ್ನಡ")
    assert (counts.substitutions, counts.deletions, counts.insertions, counts.edit_distance) == (0, 0, 0, 0)

    metrics = compute_cer("ಅಂ 10", "ಅ೦ 1O")
    assert metrics.substitutions == 2  # ಂ->೦ and 0->O
    assert metrics.deletions == 0
    assert metrics.insertions == 0
    assert metrics.edit_distance == 2
    assert metrics.reference_length == 5
    assert metrics.cer == pytest.approx(0.4, abs=1e-6)
    assert metrics.exact_match is False

    empty_metrics = compute_cer("", "abc")
    assert empty_metrics.empty_reference is True
    assert empty_metrics.cer == 1.0

    wer_metrics = compute_wer("ಕನ್ನಡ hello, world!", "ಕನ್ನಡ hello world!")
    assert wer_metrics.substitutions == 1
    assert wer_metrics.deletions == 0
    assert wer_metrics.insertions == 0
    assert wer_metrics.reference_word_count == 3
    assert wer_metrics.wer == pytest.approx(1 / 3, abs=1e-6)
    assert wer_metrics.exact_match is False
    assert compute_wer("", "word").wer == 1.0

    img_path = _create_dummy_png(tmp_path / "sample.png")
    ref_path = tmp_path / "ref.txt"
    ref_path.write_text("ಕನ್ನಡ OCR", encoding="utf-8")
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        '{"samples": [{"sample_id": "s1", "image_path": "sample.png", "reference_path": "ref.txt", "category": "mixed"}]}',
        encoding="utf-8",
    )
    samples = load_evaluation_manifest(manifest_path)
    assert len(samples) == 1
    assert samples[0].image_path == str(img_path)
    assert samples[0].reference_text == "ಕನ್ನಡ OCR"
    assert samples[0].reference_status == "draft"

    with patch(
        "backend.app.ocr.engine.TesseractOcrEngine.process",
        return_value=OcrResult(
            document_id="s1",
            page_number=1,
            ocr_text="ಕನ್ನಡ OCR",
            mean_engine_score=0.92,
            engine_version="5.5.3",
        ),
    ):
        report = compare_configurations(
            samples,
            [OcrConfigurationSpec(name="psm=6|lang=kan+eng|original", psm=6, preprocess=False)],
        )

    assert report.sample_count == 1
    assert report.summaries[0].micro_cer is None
    assert report.summaries[0].exact_match_rate is None
    assert report.summaries[0].micro_provisional_cer == 0.0
    assert report.summaries[0].micro_provisional_wer == 0.0
    assert report.summaries[0].provisional_exact_match_rate == 1.0

    with pytest.raises(ValueError, match="verified_by and verified_at"):
        EvaluationSample(
            sample_id="unverified",
            image_path=str(img_path),
            reference_text="ಕನ್ನಡ OCR",
            reference_status="verified",
        )

    verified_sample = EvaluationSample(
        sample_id="reviewed",
        image_path=str(img_path),
        reference_text="ಕನ್ನಡ OCR",
        reference_status="verified",
        verified_by="reviewer",
        verified_at="2026-12-01",
    )
    with patch(
        "backend.app.ocr.engine.TesseractOcrEngine.process",
        return_value=OcrResult(
            document_id="reviewed",
            page_number=1,
            ocr_text="ಕನ್ನಡ OCR",
            mean_engine_score=0.92,
            engine_version="5.5.3",
        ),
    ):
        verified_report = compare_configurations(
            [verified_sample],
            [OcrConfigurationSpec(name="verified", preprocess=False)],
        )
    verified_summary = verified_report.summaries[0]
    assert verified_summary.verified_reference_count == 1
    assert verified_summary.draft_reference_count == 0
    assert verified_summary.micro_cer == 0.0
    assert verified_summary.micro_wer == 0.0
    assert verified_summary.micro_provisional_cer is None


def test_structural_evaluation_keeps_unlabeled_metrics_separate() -> None:
    """Compare only explicitly annotated structure and cell associations."""
    from backend.app.ocr.evaluation import compute_structural_metrics

    metrics = compute_structural_metrics(
        {
            "tables": [
                {
                    "rows": [
                        {"cells": ["ಅ", "ಆ"]},
                        {"cells": ["ಇ", "ಈ"]},
                    ]
                }
            ],
            "reading_order": ["text", "table"],
        },
        {
            "tables": [
                {
                    "rows": [
                        {"cells": [{"text": "ಅ"}, {"text": "ಆ"}]},
                        {"cells": [{"text": "ಈ"}, {"text": "ಇ"}]},
                    ]
                }
            ],
            "reading_order": [
                {"block_type": "text"},
                {"block_type": "table", "table_index": 0},
            ],
        },
    )

    assert metrics.table_detection_correct is True
    assert metrics.row_count_correct is True
    assert metrics.column_count_correct is True
    assert metrics.cell_association_accuracy == 0.5
    assert metrics.reading_order_correct is True


