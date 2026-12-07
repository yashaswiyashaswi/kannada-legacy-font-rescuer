"""Scanned-PDF OCR with an invisible Unicode text layer."""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any, Optional, Protocol, Sequence

from backend.app.ocr.config import TesseractOcrConfig
from backend.app.ocr.exceptions import (
    OcrConfigurationError,
    OcrExecutionError,
    OcrError,
    OcrInputError,
)
from backend.app.ocr.engine import TesseractOcrEngine
from backend.app.ocr.tesseract_runner import OcrWord
from backend.app.schemas.ocr import OcrRequest, OcrResult


_DEFAULT_KANNADA_FONT = Path(r"C:\Windows\Fonts\Nirmala.ttc")
_MAX_RENDERED_PAGE_PIXELS = 60_000_000
_MAX_RENDERED_PAGE_DIMENSION = 20_000


@dataclass(slots=True)
class PdfPageOcrResult:
    """OCR result and original geometry for one PDF page."""

    page_number: int
    page_size_points: tuple[float, float]
    rotation: int
    searchable_word_count: int
    ocr_result: OcrResult


@dataclass(slots=True)
class PdfOcrResult:
    """Output paths, page results, and warnings for a PDF OCR run."""

    document_id: str
    input_pdf_path: str
    searchable_pdf_path: str
    reconstructed_pdf_path: Optional[str]
    dpi: int
    page_results: list[PdfPageOcrResult]
    warnings: list[str]


class _PageOcrEngine(Protocol):
    def process(self, request: OcrRequest) -> OcrResult: ...


def _pymupdf() -> Any:
    try:
        import pymupdf
    except ImportError as exc:
        raise OcrConfigurationError(
            "PDF processing requires PyMuPDF. Install it with "
            "'python -m pip install PyMuPDF'."
        ) from exc
    return pymupdf


def _validate_dpi(dpi: int) -> None:
    if isinstance(dpi, bool) or not isinstance(dpi, int) or dpi < 1:
        raise OcrInputError(f"dpi must be a positive integer; got {dpi!r}.")


def _validate_render_size(page: Any, dpi: int, page_number: int) -> None:
    width = math.ceil(page.rect.width * dpi / 72.0)
    height = math.ceil(page.rect.height * dpi / 72.0)
    if (
        width <= 0
        or height <= 0
        or width > _MAX_RENDERED_PAGE_DIMENSION
        or height > _MAX_RENDERED_PAGE_DIMENSION
        or width * height > _MAX_RENDERED_PAGE_PIXELS
    ):
        raise OcrInputError(
            f"PDF page {page_number} would render at {width}x{height} pixels "
            f"({dpi} DPI), exceeding the safe rendering limit."
        )


def _words_from_layout(structured_output: Optional[dict[str, Any]]) -> list[OcrWord]:
    if not isinstance(structured_output, dict):
        return []

    found: list[OcrWord] = []
    seen: set[tuple[str, tuple[int, ...], int, int, int, int]] = set()

    def add_words(container: Any) -> None:
        if not isinstance(container, list):
            return
        for item in container:
            if not isinstance(item, dict):
                continue
            text = item.get("text")
            bbox = item.get("bbox")
            if (
                not isinstance(text, str)
                or not text.strip()
                or not isinstance(bbox, list)
                or len(bbox) != 4
                or any(not isinstance(value, int) for value in bbox)
            ):
                continue
            key = (
                text,
                tuple(bbox),
                int(item.get("block_num", 0)),
                int(item.get("par_num", 0)),
                int(item.get("line_num", 0)),
                int(item.get("word_num", 0)),
            )
            if key in seen:
                continue
            seen.add(key)
            found.append(
                OcrWord(
                    text=text,
                    bbox=list(bbox),
                    conf=item.get("conf"),
                    block_num=key[2],
                    par_num=key[3],
                    line_num=key[4],
                    word_num=key[5],
                )
            )

    text_blocks = structured_output.get("text_blocks", [])
    if isinstance(text_blocks, list):
        for block in text_blocks:
            if isinstance(block, dict):
                add_words(block.get("words"))

    tables = structured_output.get("tables", [])
    if isinstance(tables, list):
        for table in tables:
            if not isinstance(table, dict):
                continue
            rows = table.get("rows", [])
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                cells = row.get("cells", [])
                if not isinstance(cells, list):
                    continue
                for cell in cells:
                    if isinstance(cell, dict):
                        add_words(cell.get("words"))
    return found


def _group_words_into_lines(words: Sequence[OcrWord]) -> list[list[OcrWord]]:
    if not words:
        return []

    if any(word.block_num or word.par_num or word.line_num for word in words):
        grouped: dict[tuple[int, int, int], list[OcrWord]] = {}
        for word in words:
            grouped.setdefault(
                (word.block_num, word.par_num, word.line_num), []
            ).append(word)
        return [
            sorted(group, key=lambda word: (word.word_num, word.bbox[0]))
            for _, group in sorted(
                grouped.items(),
                key=lambda entry: (
                    min(word.bbox[1] for word in entry[1]),
                    min(word.bbox[0] for word in entry[1]),
                ),
            )
        ]

    sorted_words = sorted(
        words,
        key=lambda word: (
            0.5 * (word.bbox[1] + word.bbox[3]),
            word.bbox[0],
        ),
    )
    lines: list[list[OcrWord]] = []
    for word in sorted_words:
        y0, y1 = word.bbox[1], word.bbox[3]
        match = next(
            (
                line
                for line in reversed(lines)
                if min(y1, max(item.bbox[3] for item in line))
                - max(y0, min(item.bbox[1] for item in line))
                >= 0.4 * min(y1 - y0, max(item.bbox[3] - item.bbox[1] for item in line))
            ),
            None,
        )
        if match is None:
            lines.append([word])
        else:
            match.append(word)
    return [sorted(line, key=lambda word: word.bbox[0]) for line in lines]


def _insert_invisible_text(
    page: Any,
    words: Sequence[OcrWord],
    *,
    image_size: tuple[int, int],
    font_path: Path,
) -> int:
    if not words:
        return 0
    has_unicode_words = any(not word.text.isascii() for word in words)
    if has_unicode_words and not font_path.is_file():
        raise OcrConfigurationError(
            f"Kannada Unicode font not found: '{font_path}'. "
            "Pass font_path to select an installed font with Kannada coverage."
        )

    pymupdf = _pymupdf()
    image_width, image_height = image_size
    page_width, page_height = page.rect.width, page.rect.height
    scale_x = page_width / image_width
    scale_y = page_height / image_height
    unicode_font = (
        pymupdf.Font(fontfile=str(font_path)) if has_unicode_words else None
    )
    ascii_font = pymupdf.Font(fontname="helv")
    inserted = 0
    for line in _group_words_into_lines(words):
        for word_index, word in enumerate(line):
            x0, y0, x1, y1 = word.bbox
            text = word.text + (" " if word_index < len(line) - 1 else "")
            is_ascii = word.text.isascii()
            font = ascii_font if is_ascii else unicode_font
            display_point = pymupdf.Point(x0 * scale_x, y1 * scale_y)
            page_point = display_point * page.derotation_matrix
            line_height = max(1, y1 - y0)
            font_size = line_height * scale_y * 0.9
            if font is None:
                raise OcrConfigurationError(
                    f"Kannada Unicode font not found: '{font_path}'."
                )
            text_width = font.text_length(word.text, fontsize=1.0)
            if text_width > 0:
                bbox_width = max(0.0, (x1 - x0) * scale_x)
                font_size = min(font_size, bbox_width / text_width * 0.6)
            font_size = max(0.1, font_size)
            try:
                if is_ascii:
                    page.insert_text(
                        page_point,
                        text,
                        fontname="helv",
                        fontsize=font_size,
                        render_mode=3,
                        rotate=page.rotation,
                        overlay=True,
                    )
                else:
                    page.insert_text(
                        page_point,
                        text,
                        fontname="Nirmala",
                        fontfile=str(font_path),
                        fontsize=font_size,
                        render_mode=3,
                        rotate=page.rotation,
                        overlay=True,
                    )
            except (OSError, RuntimeError, ValueError) as exc:
                raise OcrExecutionError(
                    f"Unable to add Unicode text to PDF page {page.number + 1}: {exc}"
                ) from exc
            inserted += 1
    return inserted


def _reconstruction_html(page_result: OcrResult) -> str:
    if page_result.html_output:
        return page_result.html_output
    text = escape(page_result.ocr_text).replace("\n", "<br>\n")
    return (
        '<!doctype html><html lang="kn"><head><meta charset="utf-8"></head>'
        f"<body><p>{text}</p></body></html>"
    )


def _browser_executable() -> Path:
    configured = os.environ.get("KANNADA_OCR_BROWSER", "").strip()
    if configured:
        candidate = Path(configured)
        if not candidate.is_file():
            resolved = shutil.which(configured)
            if resolved:
                candidate = Path(resolved)
        if candidate.is_file():
            return candidate
        raise OcrConfigurationError(
            "KANNADA_OCR_BROWSER does not point to an existing browser executable."
        )

    for command in ("msedge", "chrome", "chromium", "google-chrome"):
        resolved = shutil.which(command)
        if resolved:
            return Path(resolved)

    windows_roots = (
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
        Path(os.environ.get("LOCALAPPDATA", Path.home())),
    )
    relative_paths = (
        Path("Microsoft/Edge/Application/msedge.exe"),
        Path("Google/Chrome/Application/chrome.exe"),
        Path("Chromium/Application/chrome.exe"),
    )
    for root in windows_roots:
        for relative_path in relative_paths:
            candidate = root / relative_path
            if candidate.is_file():
                return candidate
    raise OcrConfigurationError(
        "Text-based reconstructed PDFs require a Chromium-based browser. "
        "Install Microsoft Edge or Chrome, or set KANNADA_OCR_BROWSER."
    )


def _render_reconstructed_page(
    pymupdf: Any,
    output_document: Any,
    *,
    source_page: Any,
    page_result: OcrResult,
    font_path: Path,
) -> list[str]:
    if not font_path.is_file():
        raise OcrConfigurationError(
            f"Kannada Unicode font not found: '{font_path}'. "
            "Pass font_path to select an installed font with Kannada coverage."
        )

    browser = _browser_executable()
    width, height = source_page.rect.width, source_page.rect.height
    if font_path.suffix.lower() in {".ttc", ".otc"}:
        font_face_css = ""
        font_families = "'Nirmala UI', sans-serif"
    else:
        font_uri = escape(font_path.resolve().as_uri(), quote=True)
        font_face_css = (
            "@font-face { font-family: 'Kannada OCR'; src: url('"
            + font_uri
            + "'); } "
        )
        font_families = "'Kannada OCR', 'Nirmala UI', sans-serif"
    css = (
        f"@page {{ size: {width:.4f}pt {height:.4f}pt; margin: 0; }} "
        + font_face_css
        + "html, body { box-sizing: border-box; margin: 0; padding: 0; } "
        f"body {{ font-family: {font_families}; "
        "font-size: 10pt; line-height: 1.35; color: #111; "
        "padding: 20pt; } "
        "table { border-collapse: collapse; width: 100%; table-layout: fixed; "
        "margin: 4pt 0 8pt; } "
        "th, td { border: 0.75pt solid #444; padding: 3pt; "
        "vertical-align: top; overflow-wrap: anywhere; white-space: pre-wrap; } "
        "p { margin: 0 0 7pt; } "
        ".ocr-warning { color: #8a4b00; }"
    )
    html = _reconstruction_html(page_result)
    if "</head>" in html:
        html = html.replace("</head>", f"<style>{css}</style></head>", 1)
    else:
        text = escape(page_result.ocr_text).replace("\n", "<br>\n")
        html = (
            '<!doctype html><html lang="kn"><head><meta charset="utf-8">'
            f"<style>{css}</style></head><body>{text}</body></html>"
        )

    with tempfile.TemporaryDirectory(prefix="kannada_pdf_reconstruction_") as temp_dir:
        temp_root = Path(temp_dir)
        html_path = temp_root / "page.html"
        pdf_path = temp_root / "page.pdf"
        profile_path = temp_root / "browser-profile"
        html_path.write_text(html, encoding="utf-8")
        try:
            completed = subprocess.run(
                [
                    str(browser),
                    "--headless",
                    "--disable-gpu",
                    "--no-first-run",
                    "--no-default-browser-check",
                    f"--user-data-dir={profile_path}",
                    f"--print-to-pdf={pdf_path}",
                    "--no-pdf-header-footer",
                    html_path.resolve().as_uri(),
                ],
                capture_output=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise OcrExecutionError(
                f"Unable to render reconstructed PDF page "
                f"{source_page.number + 1}: {exc}"
            ) from exc
        if completed.returncode != 0 or not pdf_path.is_file():
            detail = completed.stderr.decode("utf-8", errors="replace").strip()
            raise OcrExecutionError(
                f"Browser failed to render reconstructed PDF page "
                f"{source_page.number + 1}: {detail or completed.returncode}"
            )

        try:
            layout_document = pymupdf.open(pdf_path)
        except (OSError, RuntimeError, ValueError) as exc:
            raise OcrExecutionError(
                f"Unable to open reconstructed PDF page "
                f"{source_page.number + 1}: {exc}"
            ) from exc

        try:
            if layout_document.page_count != 1:
                raise OcrExecutionError(
                    f"Reconstructed PDF page {source_page.number + 1} overflowed "
                    f"into {layout_document.page_count} pages."
                )
            layout_page = layout_document[0]
            if (
                abs(layout_page.rect.width - width) > 0.1
                or abs(layout_page.rect.height - height) > 0.1
            ):
                raise OcrExecutionError(
                    f"Reconstructed page {source_page.number + 1} has unexpected "
                    f"dimensions {layout_page.rect.width:.2f}x"
                    f"{layout_page.rect.height:.2f} pt."
                )
            expected_tokens = [
                token.strip("|.,:;!?()[]{}\"'")
                for token in page_result.ocr_text.split()
                if token != "|"
                and token.strip("|.,:;!?()[]{}\"'")
            ]
            extracted_text = " ".join(
                layout_page.get_text().replace("\u00a0", " ").split()
            ).casefold()
            missing_tokens = [
                token
                for token in expected_tokens
                if token.casefold() not in extracted_text
            ]
            if missing_tokens:
                missing_sample = ", ".join(missing_tokens[:5])
                raise OcrExecutionError(
                    f"Reconstructed page {source_page.number + 1} omitted "
                    f"{len(missing_tokens)} OCR token(s) from Unicode extraction: "
                    f"{missing_sample}."
                )
            search_misses = [
                token
                for token in expected_tokens
                if not layout_page.search_for(token)
            ]
            if search_misses:
                missing_sample = ", ".join(search_misses[:5])
                warnings = [
                    f"Reconstructed page {source_page.number + 1}: Unicode text "
                    f"extraction contains all OCR tokens, but exact PDF search "
                    f"missed {len(search_misses)} token(s): {missing_sample}."
                ]
            else:
                warnings = []
            if layout_page.get_images():
                raise OcrExecutionError(
                    f"Reconstructed PDF page {source_page.number + 1} contains "
                    "raster images instead of text-only content."
                )
            try:
                output_document.insert_pdf(layout_document)
            except (OSError, RuntimeError, ValueError) as exc:
                raise OcrExecutionError(
                    f"Unable to append reconstructed PDF page "
                    f"{source_page.number + 1}: {exc}"
                ) from exc
            return warnings
        finally:
            layout_document.close()


def _validate_searchable_words(
    pymupdf: Any,
    output_path: Path,
    page_results: Sequence[PdfPageOcrResult],
) -> list[str]:
    try:
        searchable_document = pymupdf.open(output_path)
    except (OSError, RuntimeError, ValueError) as exc:
        raise OcrExecutionError(
            f"Unable to validate searchable PDF '{output_path}': {exc}"
        ) from exc

    warnings: list[str] = []
    try:
        for index, page_result in enumerate(page_results):
            page = searchable_document[index]
            words = _words_from_layout(page_result.ocr_result.structured_output)
            unmatched_count = sum(
                not bool(page.search_for(word.text)) for word in words
            )
            page_result.searchable_word_count = len(words) - unmatched_count
            if unmatched_count:
                warnings.append(
                    f"Page {page_result.page_number}: exact PDF text search could "
                    f"not match {unmatched_count} of {len(words)} OCR words; "
                    "inspect complex Kannada word extraction manually."
                )
    except (OSError, RuntimeError, ValueError) as exc:
        raise OcrExecutionError(
            f"Unable to validate searchable text in '{output_path}': {exc}"
        ) from exc
    finally:
        searchable_document.close()
    return warnings


def process_pdf(
    pdf_path: str | Path,
    *,
    output_searchable_path: str | Path,
    output_reconstructed_path: Optional[str | Path] = None,
    dpi: int = 300,
    document_id: Optional[str] = None,
    languages: Optional[Sequence[str]] = None,
    config: Optional[TesseractOcrConfig] = None,
    engine: Optional[_PageOcrEngine] = None,
    font_path: Optional[str | Path] = None,
) -> PdfOcrResult:
    """OCR scanned PDF pages and add an invisible searchable Unicode layer.

    The source PDF is edited only by adding invisible text. Its existing page
    content, dimensions, rotation, and order remain intact.
    """
    _validate_dpi(dpi)
    if engine is not None and config is not None:
        raise ValueError("Pass either engine or config, not both.")

    source_path = Path(pdf_path)
    output_path = Path(output_searchable_path)
    reconstructed_path = (
        Path(output_reconstructed_path)
        if output_reconstructed_path is not None
        else None
    )
    if not source_path.exists() or not source_path.is_file():
        raise OcrInputError(f"PDF file not found: '{source_path}'.")
    if source_path.resolve() == output_path.resolve():
        raise OcrInputError("Input and searchable output PDF paths must be different.")
    if output_path.exists():
        raise OcrInputError(f"Searchable output PDF already exists: '{output_path}'.")
    if reconstructed_path is not None and (
        reconstructed_path.resolve() == source_path.resolve()
        or reconstructed_path.resolve() == output_path.resolve()
    ):
        raise OcrInputError(
            "Reconstructed PDF path must differ from input and searchable output paths."
        )
    if reconstructed_path is not None and reconstructed_path.exists():
        raise OcrInputError(
            f"Reconstructed output PDF already exists: '{reconstructed_path}'."
        )

    pymupdf = _pymupdf()
    if engine is None:
        engine = TesseractOcrEngine(config=config or TesseractOcrConfig())
    selected_font = Path(font_path) if font_path is not None else _DEFAULT_KANNADA_FONT
    doc_id = document_id or source_path.stem
    language_list = list(languages) if languages is not None else ["kan", "eng"]

    try:
        document = pymupdf.open(source_path)
    except (OSError, RuntimeError, ValueError) as exc:
        raise OcrInputError(f"Unable to open PDF '{source_path}': {exc}") from exc
    reconstructed_document = None
    try:
        reconstructed_document = (
            pymupdf.open() if reconstructed_path is not None else None
        )
        if document.is_encrypted:
            raise OcrInputError(
                f"PDF is encrypted and cannot be processed without a password: '{source_path}'."
            )
        if document.page_count < 1:
            raise OcrInputError(f"PDF contains no pages: '{source_path}'.")

        page_results: list[PdfPageOcrResult] = []
        warnings: list[str] = []
        reconstruction_output_written = False
        with tempfile.TemporaryDirectory(prefix="kannada_pdf_ocr_") as temp_dir:
            temp_root = Path(temp_dir)
            for index in range(document.page_count):
                page = document[index]
                page_number = index + 1
                _validate_render_size(page, dpi, page_number)
                try:
                    pixmap = page.get_pixmap(
                        dpi=dpi,
                        colorspace=pymupdf.csRGB,
                        alpha=False,
                        annots=True,
                    )
                except (OSError, RuntimeError, ValueError) as exc:
                    raise OcrExecutionError(
                        f"Unable to render PDF page {page_number} at {dpi} DPI: {exc}"
                    ) from exc
                page_image_path = temp_root / f"page_{page_number:06d}.png"
                try:
                    pixmap.save(page_image_path)
                except (OSError, RuntimeError, ValueError) as exc:
                    raise OcrExecutionError(
                        f"Unable to save rendered image for PDF page "
                        f"{page_number}: {exc}"
                    ) from exc
                request = OcrRequest(
                    document_id=doc_id,
                    page_number=page_number,
                    page_image_path=str(page_image_path),
                    languages=language_list,
                    preserve_layout=True,
                )
                try:
                    page_result = engine.process(request)
                except OcrError as exc:
                    raise OcrExecutionError(
                        f"OCR failed on PDF page {page_number}: {exc}"
                    ) from exc
                page_words = _words_from_layout(page_result.structured_output)
                searchable_word_count = _insert_invisible_text(
                    page,
                    page_words,
                    image_size=(pixmap.width, pixmap.height),
                    font_path=selected_font,
                )
                if reconstructed_document is not None:
                    try:
                        warnings.extend(
                            _render_reconstructed_page(
                                pymupdf,
                                reconstructed_document,
                                source_page=page,
                                page_result=page_result,
                                font_path=selected_font,
                            )
                        )
                    except OcrError as exc:
                        reconstructed_document.close()
                        reconstructed_document = None
                        warnings.append(
                            "Experimental reconstructed PDF was not generated; "
                            f"searchable PDF processing continued: {exc}"
                        )
                if not page_words and page_result.ocr_text.strip():
                    warnings.append(
                        f"Page {page_number}: OCR text was returned without word "
                        "bounding boxes; no searchable overlay was added."
                    )
                for warning in page_result.warnings:
                    warnings.append(f"Page {page_number}: {warning}")
                if page_result.ocr_failed and page_result.error not in page_result.warnings:
                    warnings.append(
                        f"Page {page_number}: {page_result.error or 'OCR failed.'}"
                    )
                page_results.append(
                    PdfPageOcrResult(
                        page_number=page_number,
                        page_size_points=(page.rect.width, page.rect.height),
                        rotation=page.rotation,
                        searchable_word_count=searchable_word_count,
                        ocr_result=page_result,
                    )
                )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            document.save(output_path, garbage=4, deflate=True)
        except (OSError, RuntimeError, ValueError) as exc:
            raise OcrExecutionError(
                f"Unable to save searchable PDF to '{output_path}': {exc}"
            ) from exc
        warnings.extend(
            _validate_searchable_words(pymupdf, output_path, page_results)
        )
        if reconstructed_document is not None and reconstructed_path is not None:
            reconstructed_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                reconstructed_document.save(
                    reconstructed_path, garbage=4, deflate=True
                )
                reconstruction_output_written = True
            except (OSError, RuntimeError, ValueError) as exc:
                warnings.append(
                    "Experimental reconstructed PDF was not saved; searchable "
                    f"PDF output is available: {exc}"
                )
    finally:
        document.close()
        if reconstructed_document is not None:
            reconstructed_document.close()

    return PdfOcrResult(
        document_id=doc_id,
        input_pdf_path=str(source_path),
        searchable_pdf_path=str(output_path),
        reconstructed_pdf_path=(
            str(reconstructed_path) if reconstruction_output_written else None
        ),
        dpi=dpi,
        page_results=page_results,
        warnings=warnings,
    )
