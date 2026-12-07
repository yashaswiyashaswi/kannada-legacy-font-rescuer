"""High-level Tesseract OCR engine and simple integration API."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional, Sequence

from PIL import Image

from backend.app.ocr.config import OcrPreprocessingConfig, TesseractOcrConfig
from backend.app.ocr.exceptions import OcrConfigurationError, OcrError, OcrInputError
from backend.app.ocr.layout import (
    PageLayoutAnalysis,
    _group_words_into_visual_lines,
    analyze_page_layout,
    layout_regions_to_html,
    layout_to_dict,
    layout_to_html,
    layout_to_text,
)
from backend.app.ocr.preprocessing import (
    crop_region,
    load_page_image,
    preprocess_image,
)
from backend.app.ocr.tesseract_runner import OcrWord, RawOcrOutput, TesseractRunner
from backend.app.schemas.ocr import OcrRequest, OcrResult

_CONFIDENCE_DISCLAIMER = (
    "mean_engine_score reflects raw Tesseract word confidence only and must not "
    "be interpreted as calibrated or verified character accuracy."
)


@dataclass(slots=True)
class _PassOutcome:
    selected_output: RawOcrOutput
    selected_variant: str
    applied_steps: list[str]
    comparison: Optional[dict[str, Any]]
    word_image_size: tuple[int, int]


def _words_in_image_size(
    words: Sequence[OcrWord],
    source_size: tuple[int, int],
    target_size: tuple[int, int],
) -> list[OcrWord]:
    """Map OCR word boxes back to the source image when preprocessing resized it."""
    source_width, source_height = source_size
    target_width, target_height = target_size
    if source_size == target_size or source_width <= 0 or source_height <= 0:
        return list(words)

    scale_x = target_width / source_width
    scale_y = target_height / source_height
    return [
        OcrWord(
            text=word.text,
            bbox=[
                round(word.bbox[0] * scale_x),
                round(word.bbox[1] * scale_y),
                round(word.bbox[2] * scale_x),
                round(word.bbox[3] * scale_y),
            ],
            conf=word.conf,
            block_num=word.block_num,
            par_num=word.par_num,
            line_num=word.line_num,
            word_num=word.word_num,
        )
        for word in words
    ]


def _layout_payload(
    analysis: PageLayoutAnalysis,
    *,
    document_id: str,
    page_number: int,
    ocr_text: str,
    engine_name: str,
    engine_version: str,
    confidence: dict[str, Any],
) -> dict[str, Any]:
    """Build the structured page representation from layout analysis."""
    return layout_to_dict(
        analysis,
        document_id=document_id,
        page_number=page_number,
        ocr_text=ocr_text,
        engine_name=engine_name,
        engine_version=engine_version,
        confidence=confidence,
    )


def _select_comparison_output(
    original: RawOcrOutput, preprocessed: RawOcrOutput
) -> tuple[RawOcrOutput, str, str, str]:
    """Choose production output while keeping raw-score comparison diagnostic only.

    Raw Tesseract confidence is not calibrated character accuracy, so a higher
    preprocessed confidence score must not automatically override the original
    image. The original output is preserved whenever it contains text; the
    preprocessed output is selected automatically only as an empty-text fallback.
    """
    orig_has_text = bool(original.text.strip())
    prep_has_text = bool(preprocessed.text.strip())

    if preprocessed.mean_engine_score > original.mean_engine_score:
        higher_raw_score_variant = "preprocessed"
    elif original.mean_engine_score > preprocessed.mean_engine_score:
        higher_raw_score_variant = "original"
    else:
        higher_raw_score_variant = "tied"

    if not orig_has_text and prep_has_text:
        return (
            preprocessed,
            "preprocessed",
            "fallback_non_empty_preprocessed_when_original_empty",
            higher_raw_score_variant,
        )

    return (
        original,
        "original",
        "preserve_original_default_raw_confidence_not_accuracy",
        higher_raw_score_variant,
    )


def _cell_text_from_words(words: Sequence[OcrWord]) -> str:
    return "\n".join(
        " ".join(word.text for word in line)
        for line in _group_words_into_visual_lines(words)
    ).strip()


def _word_overlap_ratio(first: OcrWord, second: OcrWord) -> float:
    ax0, ay0, ax1, ay1 = first.bbox
    bx0, by0, bx1, by1 = second.bbox
    intersection = max(0, min(ax1, bx1) - max(ax0, bx0)) * max(
        0, min(ay1, by1) - max(ay0, by0)
    )
    first_area = max(0, ax1 - ax0) * max(0, ay1 - ay0)
    second_area = max(0, bx1 - bx0) * max(0, by1 - by0)
    smaller_area = min(first_area, second_area)
    return intersection / smaller_area if smaller_area else 0.0


def _merge_cell_words(
    page_words: Sequence[OcrWord],
    cell_words: Sequence[OcrWord],
    *,
    prefer_cell_on_conflict: bool = False,
) -> tuple[list[OcrWord], list[tuple[str, str]]]:
    merged = list(page_words)
    conflicts: list[tuple[str, str]] = []
    for candidate in cell_words:
        overlap_indices = [
            index
            for index, existing in enumerate(merged)
            if _word_overlap_ratio(existing, candidate) >= 0.35
        ]
        overlaps = [merged[index] for index in overlap_indices]
        if not overlaps:
            merged.append(candidate)
            continue
        matching = next(
            (
                existing
                for existing in overlaps
                if existing.text.casefold() == candidate.text.casefold()
            ),
            None,
        )
        if matching is not None:
            if (candidate.conf or 0.0) > (matching.conf or 0.0):
                merged[merged.index(matching)] = candidate
        elif (
            prefer_cell_on_conflict
            and (candidate.conf or 0.0)
            > max((word.conf or 0.0) for word in overlaps)
        ):
            conflicts.extend(
                (existing.text, candidate.text) for existing in overlaps
            )
            for index in reversed(overlap_indices):
                del merged[index]
            merged.append(candidate)
        else:
            conflicts.extend((existing.text, candidate.text) for existing in overlaps)
    return merged, conflicts


class TesseractOcrEngine:
    """OCR engine executing Kannada + English OCR via Tesseract."""

    engine_name = "tesseract"

    def __init__(
        self,
        config: Optional[TesseractOcrConfig] = None,
        runner: Optional[TesseractRunner] = None,
    ) -> None:
        self.config = config or TesseractOcrConfig()
        self.runner = runner or TesseractRunner(self.config)

    def _validate_request(self, request: OcrRequest) -> list[str]:
        if not request.document_id or not request.document_id.strip():
            raise OcrInputError("document_id must be a non-empty string.")
        if isinstance(request.page_number, bool) or request.page_number < 1:
            raise OcrInputError(
                f"page_number must be a 1-based positive integer; got {request.page_number!r}."
            )
        if (
            request.engine_preference is not None
            and request.engine_preference.strip().lower() != self.engine_name
        ):
            raise OcrConfigurationError(
                f"Unsupported engine_preference '{request.engine_preference}'. "
                f"Only '{self.engine_name}' is supported."
            )

        languages = [
            lang.strip()
            for lang in (request.languages or list(self.config.default_languages))
            if lang and lang.strip()
        ]
        if not languages:
            raise OcrInputError("At least one Tesseract language code is required.")
        return languages

    def _enabled_preprocessing_config(self) -> OcrPreprocessingConfig:
        base = self.config.preprocessing
        return OcrPreprocessingConfig(
            enabled=True,
            grayscale=base.grayscale,
            autocontrast=base.autocontrast,
            autocontrast_cutoff=base.autocontrast_cutoff,
            sharpen=base.sharpen,
            binarize=base.binarize,
            binarize_threshold=base.binarize_threshold,
            min_height_px=base.min_height_px,
            max_upscale_factor=base.max_upscale_factor,
        )

    def _recognize_image(
        self,
        image: Image.Image,
        *,
        languages: Sequence[str],
        psm: int,
        use_preprocess: bool,
        compare: bool,
    ) -> _PassOutcome:
        if compare:
            original_out = self.runner.recognize_image(
                image, languages=languages, psm=psm
            )
            prep_cfg = self._enabled_preprocessing_config()
            processed_img, steps = preprocess_image(image, prep_cfg)
            prep_out = self.runner.recognize_image(
                processed_img, languages=languages, psm=psm
            )
            selected, variant, selection_basis, higher_raw_variant = (
                _select_comparison_output(original_out, prep_out)
            )
            comparison = {
                "original": {
                    "text": original_out.text,
                    "mean_engine_score": original_out.mean_engine_score,
                    "word_count": original_out.word_count,
                },
                "preprocessed": {
                    "text": prep_out.text,
                    "mean_engine_score": prep_out.mean_engine_score,
                    "word_count": prep_out.word_count,
                    "steps": steps,
                },
                "selected_variant": variant,
                "selection_basis": selection_basis,
                "higher_raw_score_variant": higher_raw_variant,
                "raw_score_delta": round(
                    prep_out.mean_engine_score - original_out.mean_engine_score, 4
                ),
                "diagnostic_only_note": (
                    "Comparison reports raw Tesseract confidence for diagnostics only. "
                    "Higher raw confidence does not prove lower CER or higher accuracy."
                ),
            }
            return _PassOutcome(
                selected_output=selected,
                selected_variant=variant,
                applied_steps=steps if variant == "preprocessed" else [],
                comparison=comparison,
                word_image_size=(
                    processed_img.size if variant == "preprocessed" else image.size
                ),
            )

        if use_preprocess:
            processed_img, steps = preprocess_image(
                image, self._enabled_preprocessing_config()
            )
            out = self.runner.recognize_image(
                processed_img, languages=languages, psm=psm
            )
            return _PassOutcome(
                selected_output=out,
                selected_variant="preprocessed",
                applied_steps=steps,
                comparison=None,
                word_image_size=processed_img.size,
            )

        out = self.runner.recognize_image(image, languages=languages, psm=psm)
        return _PassOutcome(
            selected_output=out,
            selected_variant="original",
            applied_steps=[],
            comparison=None,
            word_image_size=image.size,
        )

    def _build_confidence_metadata(self, outputs: Sequence[RawOcrOutput]) -> dict[str, Any]:
        valid = [o for o in outputs if o.word_count > 0]
        if not valid:
            return {
                "mean_engine_score": 0.0,
                "min_word_score": 0.0,
                "max_word_score": 0.0,
                "word_count": 0,
                "low_confidence_word_count": 0,
                "is_calibrated_accuracy": False,
                "note": _CONFIDENCE_DISCLAIMER,
            }

        total_words = sum(o.word_count for o in valid)
        weighted_mean = sum(o.mean_engine_score * o.word_count for o in valid) / total_words
        return {
            "mean_engine_score": round(weighted_mean, 4),
            "min_word_score": min(o.min_word_score for o in valid),
            "max_word_score": max(o.max_word_score for o in valid),
            "word_count": total_words,
            "low_confidence_word_count": sum(
                o.low_confidence_word_count for o in valid
            ),
            "is_calibrated_accuracy": False,
            "note": _CONFIDENCE_DISCLAIMER,
        }

    def _append_quality_warnings(
        self,
        warnings: list[str],
        text: str,
        mean_score: float,
        context_label: str,
    ) -> None:
        if not text.strip():
            warnings.append(f"Empty OCR output produced for {context_label}.")
        elif mean_score < self.config.low_confidence_threshold:
            warnings.append(
                f"Low raw OCR engine confidence ({mean_score:.2f} < "
                f"{self.config.low_confidence_threshold:.2f}) for {context_label}."
            )

    def _recognize_table_cells(
        self,
        image: Image.Image,
        analysis: PageLayoutAnalysis,
        *,
        languages: Sequence[str],
        use_preprocess: bool,
    ) -> list[str]:
        warnings: list[str] = []
        for table in analysis.tables:
            for row in table.rows:
                for cell in row.cells:
                    x0, y0, x1, y1 = cell.bbox
                    padding = max(0, self.config.cell_padding_px)
                    padding = min(padding, max(0, (x1 - x0 - 1) // 4))
                    padding = min(padding, max(0, (y1 - y0 - 1) // 4))
                    crop_bbox = [
                        x0 + padding,
                        y0 + padding,
                        x1 - padding,
                        y1 - padding,
                    ]
                    if crop_bbox[2] <= crop_bbox[0] or crop_bbox[3] <= crop_bbox[1]:
                        cell.warnings.append("Cell is too small to crop safely.")
                        cell.uncertain = True
                        warnings.append(
                            f"Table {table.table_index} cell "
                            f"({cell.row_index}, {cell.col_index}) is too small "
                            "to crop safely; retaining page-level OCR."
                        )
                        continue

                    try:
                        cell_image, actual_bbox, crop_warnings = crop_region(
                            image, crop_bbox
                        )
                    except OcrInputError as exc:
                        cell.warnings.append(str(exc))
                        cell.uncertain = True
                        warnings.append(
                            f"Table {table.table_index} cell "
                            f"({cell.row_index}, {cell.col_index}) crop failed: {exc}"
                        )
                        continue
                    warnings.extend(crop_warnings)

                    gray = cell_image.convert("L")
                    histogram = gray.histogram()
                    ink_count = sum(histogram[:230])
                    has_ink = ink_count >= max(8, int(cell_image.width * cell_image.height * 0.001))
                    if not has_ink and not cell.words:
                        cell.words = []
                        cell.text = ""
                        cell.word_count = 0
                        cell.is_empty = True
                        cell.recognition_source = "cell"
                        continue

                    page_words = list(cell.words)
                    candidate_records: list[
                        tuple[int, RawOcrOutput, list[OcrWord]]
                    ] = []
                    processed_image = cell_image
                    if use_preprocess:
                        processed_image, _ = preprocess_image(
                            cell_image, self._enabled_preprocessing_config()
                        )

                    def map_candidate_words(
                        output: RawOcrOutput, source_size: tuple[int, int]
                    ) -> list[OcrWord]:
                        local_words = _words_in_image_size(
                            output.words, source_size, cell_image.size
                        )
                        return [
                            OcrWord(
                                text=word.text,
                                bbox=[
                                    word.bbox[0] + actual_bbox[0],
                                    word.bbox[1] + actual_bbox[1],
                                    word.bbox[2] + actual_bbox[0],
                                    word.bbox[3] + actual_bbox[1],
                                ],
                                conf=word.conf,
                                block_num=100_000
                                + table.table_index * 10_000
                                + cell.reading_order
                                + 1,
                                par_num=word.par_num,
                                line_num=word.line_num,
                                word_num=word.word_num,
                            )
                            for word in local_words
                        ]

                    try:
                        primary = self.runner.recognize_image(
                            processed_image,
                            languages=languages,
                            psm=self.config.region_psm,
                        )
                        candidate_records.append(
                            (
                                self.config.region_psm,
                                primary,
                                map_candidate_words(primary, processed_image.size),
                            )
                        )
                    except OcrError as exc:
                        cell.warnings.append(
                            f"Cell OCR failed with PSM {self.config.region_psm}: {exc}"
                        )
                        warnings.append(
                            f"Table {table.table_index} cell "
                            f"({cell.row_index}, {cell.col_index}) OCR failed "
                            f"with PSM {self.config.region_psm}: {exc}"
                        )

                    primary_words = (
                        candidate_records[0][2] if candidate_records else []
                    )
                    if has_ink and (
                        not primary_words
                        or not _merge_cell_words(page_words, primary_words)[0]
                        or len(_merge_cell_words(page_words, primary_words)[1])
                    ):
                        try:
                            alternate = self.runner.recognize_image(
                                processed_image,
                                languages=languages,
                                psm=self.config.cell_alternate_psm,
                            )
                            candidate_records.append(
                                (
                                    self.config.cell_alternate_psm,
                                    alternate,
                                    map_candidate_words(
                                        alternate, processed_image.size
                                    ),
                                )
                            )
                        except OcrError as exc:
                            cell.warnings.append(
                                f"Cell OCR failed with PSM "
                                f"{self.config.cell_alternate_psm}: {exc}"
                            )
                            warnings.append(
                                f"Table {table.table_index} cell "
                                f"({cell.row_index}, {cell.col_index}) OCR failed "
                                f"with PSM {self.config.cell_alternate_psm}: {exc}"
                            )

                    candidate_texts = [
                        output.text.strip() or _cell_text_from_words(words)
                        for _, output, words in candidate_records
                    ]
                    normalized_candidate_texts = {
                        " ".join(text.split()).casefold() for text in candidate_texts
                    }
                    candidate_consensus = (
                        len(candidate_records) > 1
                        and len(normalized_candidate_texts) == 1
                    )
                    viable = [
                        candidate
                        for candidate in candidate_records
                        if candidate[2] or candidate[1].text.strip()
                    ]
                    selected = max(
                        viable,
                        key=lambda candidate: (
                            len(
                                _merge_cell_words(
                                    page_words,
                                    candidate[2],
                                    prefer_cell_on_conflict=candidate_consensus,
                                )[0]
                            ),
                            candidate[1].mean_engine_score,
                            candidate[0] == self.config.region_psm,
                        ),
                        default=None,
                    )
                    if selected is not None:
                        _, selected_output, selected_words = selected
                        cell.words, conflicts = _merge_cell_words(
                            page_words,
                            selected_words,
                            prefer_cell_on_conflict=candidate_consensus,
                        )
                        cell.text = _cell_text_from_words(cell.words)
                        confidences = [
                            word.conf
                            for word in cell.words
                            if word.conf is not None
                        ]
                        cell.engine_score = (
                            round(sum(confidences) / len(confidences), 4)
                            if confidences
                            else 0.0
                        )
                        cell.ocr_confidence = cell.engine_score
                        cell.recognition_source = (
                            "page+cell"
                            if page_words and any(
                                word not in page_words for word in cell.words
                            )
                            else "page"
                            if page_words
                            else "cell"
                        )
                        if not cell.words and selected_output.text.strip():
                            cell.text = selected_output.text.strip()
                            cell.recognition_source = "cell_text_unboxed"
                            message = (
                                "Cell OCR returned text without word boxes; "
                                "searchable-PDF positioning is unavailable."
                            )
                            cell.warnings.append(message)
                            cell.uncertain = True
                            warnings.append(
                                f"Table {table.table_index} cell "
                                f"({cell.row_index}, {cell.col_index}): {message}"
                            )
                        cell.word_count = len(cell.words)
                        cell.is_empty = not bool(cell.text)
                        if conflicts:
                            message = (
                                "Cell OCR disagreed with overlapping full-page "
                                "words; one version was retained using confidence "
                                "and segmentation agreement."
                            )
                            cell.warnings.append(message)
                            cell.uncertain = True
                            warnings.append(
                                f"Table {table.table_index} cell "
                                f"({cell.row_index}, {cell.col_index}): {message}"
                            )
                    elif page_words:
                        cell.words = page_words
                        cell.text = _cell_text_from_words(page_words)
                        cell.word_count = len(page_words)
                        cell.is_empty = False
                        cell.recognition_source = "page"
                        if candidate_records:
                            message = (
                                "Cell OCR disagreed with full-page OCR; "
                                "kept full-page words conservatively."
                            )
                            cell.warnings.append(message)
                            cell.uncertain = True
                            warnings.append(
                                f"Table {table.table_index} cell "
                                f"({cell.row_index}, {cell.col_index}): {message}"
                            )
                    else:
                        cell.words = []
                        cell.text = ""
                        cell.word_count = 0
                        cell.is_empty = True
                        cell.recognition_source = "none"
                        if has_ink:
                            message = "Visible cell content was not recognized."
                            cell.warnings.append(message)
                            cell.uncertain = True
                            warnings.append(
                                f"Table {table.table_index} cell "
                                f"({cell.row_index}, {cell.col_index}): {message}"
                            )

                    cell.ocr_candidates = [
                        {
                            "psm": psm,
                            "text": text,
                            "mean_engine_score": output.mean_engine_score,
                            "word_count": len(words),
                            "selected": bool(
                                selected is not None
                                and selected[0] == psm
                                and selected[2] is words
                            ),
                        }
                        for (psm, output, words), text in zip(
                            candidate_records, candidate_texts
                        )
                    ]
                    if len(normalized_candidate_texts) > 1:
                        cell.uncertain = True
                        message = "Cell OCR page-segmentation variants disagree."
                        cell.warnings.append(message)
                        warnings.append(
                            f"Table {table.table_index} cell "
                            f"({cell.row_index}, {cell.col_index}): {message}"
                        )

        for table in analysis.tables:
            if any(cell.words for row in table.rows for cell in row.cells):
                table.uncertainty_reasons = [
                    reason
                    for reason in table.uncertainty_reasons
                    if reason != "no_words_detected_inside_table_bounds"
                ]
                table.uncertain = bool(table.uncertainty_reasons)
                for row in table.rows:
                    for cell in row.cells:
                        if "no_words_detected_inside_table_bounds" in (
                            cell.warnings
                        ):
                            cell.warnings.remove(
                                "no_words_detected_inside_table_bounds"
                            )
                        if not table.uncertain:
                            cell.assignment_confidence = 1.0
                            cell.assignment_uncertain = False
                        cell.uncertain = (
                            cell.assignment_uncertain or bool(cell.warnings)
                        )
            analysis.warnings = [
                warning
                for warning in analysis.warnings
                if not warning.startswith(
                    f"Uncertain table {table.table_index} boundaries:"
                )
            ]
            if table.uncertain:
                analysis.warnings.append(
                    f"Uncertain table {table.table_index} boundaries: "
                    + ", ".join(table.uncertainty_reasons)
                )
        return warnings

    def _process_regions(
        self,
        page_image: Image.Image,
        regions: Sequence[Sequence[float]],
        *,
        languages: Sequence[str],
        use_preprocess: bool,
        compare: bool,
        engine_version: str,
        request: OcrRequest,
        preserve_layout: bool,
    ) -> OcrResult:
        warnings: list[str] = []
        if len(regions) == 0:
            warnings.append("Empty regions list supplied; no regions processed.")
            return OcrResult(
                document_id=request.document_id,
                page_number=request.page_number,
                ocr_text="",
                region_results=[],
                mean_engine_score=0.0,
                engine_name=self.engine_name,
                engine_version=engine_version,
                warnings=warnings,
                metadata={
                    "languages": list(languages),
                    "mode": "regions",
                    "image_size": list(page_image.size),
                    "confidence": self._build_confidence_metadata([]),
                },
            )

        region_results: list[dict[str, Any]] = []
        outputs: list[RawOcrOutput] = []
        comparisons: list[dict[str, Any]] = []
        layout_regions: list[dict[str, Any]] = []
        layout_analyses: list[tuple[int, list[int], PageLayoutAnalysis]] = []
        assembled_parts: list[str] = []

        for idx, bbox in enumerate(regions):
            try:
                cropped, clamped_bbox, crop_warnings = crop_region(page_image, bbox)
                warnings.extend(crop_warnings)
            except OcrInputError as exc:
                warnings.append(f"Skipped invalid region {idx}: {exc}")
                region_results.append(
                    {
                        "region_index": idx,
                        "bbox": list(bbox) if isinstance(bbox, (list, tuple)) else [],
                        "text": "",
                        "engine_score": 0.0,
                        "word_count": 0,
                        "error": str(exc),
                    }
                )
                continue

            outcome = self._recognize_image(
                cropped,
                languages=languages,
                psm=self.config.region_psm,
                use_preprocess=use_preprocess,
                compare=compare,
            )
            out = outcome.selected_output
            outputs.append(out)
            region_text = out.text
            layout_payload = None
            if preserve_layout:
                region_words = _words_in_image_size(
                    out.words, outcome.word_image_size, cropped.size
                )
                layout_analysis = analyze_page_layout(cropped, region_words)
                if self.config.cell_ocr_enabled:
                    warnings.extend(
                        self._recognize_table_cells(
                            cropped,
                            layout_analysis,
                            languages=languages,
                            use_preprocess=use_preprocess,
                        )
                    )
                warnings.extend(layout_analysis.warnings)
                if layout_analysis.tables:
                    region_text = layout_to_text(layout_analysis) or out.text
                region_confidence = self._build_confidence_metadata([out])
                layout_payload = _layout_payload(
                    layout_analysis,
                    document_id=request.document_id,
                    page_number=request.page_number,
                    ocr_text=region_text,
                    engine_name=self.engine_name,
                    engine_version=engine_version,
                    confidence=region_confidence,
                )
                layout_payload["raw_ocr_text"] = out.text
                layout_payload["coordinate_space"] = "region_local"
                layout_analyses.append((idx, clamped_bbox, layout_analysis))
                layout_regions.append(
                    {
                        "region_index": idx,
                        "bbox": clamped_bbox,
                        "coordinate_space": "region_local",
                        "layout": layout_payload,
                    }
                )
            if region_text:
                assembled_parts.append(region_text)
            self._append_quality_warnings(
                warnings, region_text, out.mean_engine_score, f"region {idx}"
            )
            region_entry: dict[str, Any] = {
                "region_index": idx,
                "bbox": clamped_bbox,
                "text": region_text,
                "engine_score": out.mean_engine_score,
                "word_count": out.word_count,
                "selected_variant": outcome.selected_variant,
                "preprocessing_steps": outcome.applied_steps,
            }
            if layout_payload is not None:
                region_entry["layout"] = layout_payload
            region_results.append(region_entry)
            if outcome.comparison is not None:
                comparisons.append({"region_index": idx, **outcome.comparison})

        confidence_meta = self._build_confidence_metadata(outputs)
        metadata: dict[str, Any] = {
            "languages": list(languages),
            "mode": "regions",
            "psm": self.config.region_psm,
            "oem": self.config.oem,
            "image_size": list(page_image.size),
            "confidence": confidence_meta,
        }
        if comparisons:
            metadata["preprocessing_comparison"] = comparisons
        if preserve_layout:
            metadata["preserve_layout"] = True
            metadata["layout_regions"] = layout_regions

        structured_output = None
        html_output = None
        if preserve_layout:
            structured_output = {
                "schema_version": 1,
                "document_id": request.document_id,
                "page_number": request.page_number,
                "page_size": list(page_image.size),
                "layout_type": "regions",
                "ocr_text": "\n".join(assembled_parts),
                "text_blocks": [],
                "tables": [],
                "regions": layout_regions,
                "reading_order": [
                    {
                        "block_index": region["region_index"],
                        "block_type": "region",
                        "bbox": region["bbox"],
                    }
                    for region in layout_regions
                ],
                "warnings": list(warnings),
                "metadata": {
                    "languages": list(languages),
                    "engine_name": self.engine_name,
                    "engine_version": engine_version,
                    "confidence": confidence_meta,
                },
            }
            html_output = layout_regions_to_html(
                layout_analyses,
                document_id=request.document_id,
                page_number=request.page_number,
            )

        return OcrResult(
            document_id=request.document_id,
            page_number=request.page_number,
            ocr_text="\n".join(assembled_parts),
            region_results=region_results,
            mean_engine_score=confidence_meta["mean_engine_score"],
            engine_name=self.engine_name,
            engine_version=engine_version,
            warnings=warnings,
            metadata=metadata,
            structured_output=structured_output,
            html_output=html_output,
        )

    def process(
        self,
        request: OcrRequest,
        *,
        preprocess: Optional[bool] = None,
        compare_preprocessing: Optional[bool] = None,
    ) -> OcrResult:
        """Execute OCR for one scanned or mixed page image."""
        use_preprocess = (
            self.config.preprocessing.enabled if preprocess is None else preprocess
        )
        compare = (
            self.config.compare_preprocessing
            if compare_preprocessing is None
            else compare_preprocessing
        )
        preserve_layout = (
            self.config.preserve_layout
            if request.preserve_layout is None
            else request.preserve_layout
        )

        try:
            languages = self._validate_request(request)
            engine_version = self.runner.verify_installation(languages)
            page_image = load_page_image(request.page_image_path)

            if request.regions is not None:
                return self._process_regions(
                    page_image,
                    request.regions,
                    languages=languages,
                    use_preprocess=use_preprocess,
                    compare=compare,
                    engine_version=engine_version,
                    request=request,
                    preserve_layout=preserve_layout,
                )

            outcome = self._recognize_image(
                page_image,
                languages=languages,
                psm=self.config.page_psm,
                use_preprocess=use_preprocess,
                compare=compare,
            )
            out = outcome.selected_output
            warnings: list[str] = []
            confidence_meta = self._build_confidence_metadata([out])
            layout_analysis = None
            structured_output = None
            html_output = None
            final_text = out.text
            if preserve_layout:
                layout_words = _words_in_image_size(
                    out.words, outcome.word_image_size, page_image.size
                )
                layout_analysis = analyze_page_layout(page_image, layout_words)
                if self.config.cell_ocr_enabled:
                    warnings.extend(
                        self._recognize_table_cells(
                            page_image,
                            layout_analysis,
                            languages=languages,
                            use_preprocess=use_preprocess,
                        )
                    )
                warnings.extend(layout_analysis.warnings)
                if layout_analysis.tables:
                    final_text = layout_to_text(layout_analysis) or out.text
                structured_output = _layout_payload(
                    layout_analysis,
                    document_id=request.document_id,
                    page_number=request.page_number,
                    ocr_text=final_text,
                    engine_name=self.engine_name,
                    engine_version=engine_version,
                    confidence=confidence_meta,
                )
                structured_output["raw_ocr_text"] = out.text
                html_output = layout_to_html(
                    layout_analysis,
                    document_id=request.document_id,
                    page_number=request.page_number,
                )
            self._append_quality_warnings(
                warnings, final_text, out.mean_engine_score, f"page {request.page_number}"
            )
            metadata: dict[str, Any] = {
                "languages": list(languages),
                "mode": "full_page",
                "psm": self.config.page_psm,
                "oem": self.config.oem,
                "image_size": list(page_image.size),
                "selected_variant": outcome.selected_variant,
                "preprocessing_steps": outcome.applied_steps,
                "confidence": confidence_meta,
            }
            if preserve_layout and layout_analysis is not None:
                metadata["preserve_layout"] = True
                metadata["layout_type"] = layout_analysis.layout_type
                metadata["table_count"] = len(layout_analysis.tables)
            if outcome.comparison is not None:
                metadata["preprocessing_comparison"] = outcome.comparison

            return OcrResult(
                document_id=request.document_id,
                page_number=request.page_number,
                ocr_text=final_text,
                region_results=None,
                mean_engine_score=out.mean_engine_score,
                engine_name=self.engine_name,
                engine_version=engine_version,
                warnings=warnings,
                metadata=metadata,
                structured_output=structured_output,
                html_output=html_output,
            )
        except OcrError as exc:
            if self.config.raise_on_error:
                raise
            return OcrResult(
                document_id=request.document_id,
                page_number=request.page_number,
                ocr_text="",
                region_results=None,
                mean_engine_score=0.0,
                engine_name=self.engine_name,
                engine_version="",
                warnings=[str(exc)],
                metadata={
                    "confidence": {
                        "mean_engine_score": 0.0,
                        "is_calibrated_accuracy": False,
                        "note": _CONFIDENCE_DISCLAIMER,
                    }
                },
                ocr_failed=True,
                error=str(exc),
            )

    def process_pages(
        self,
        requests: Sequence[OcrRequest],
        *,
        preprocess: Optional[bool] = None,
        compare_preprocessing: Optional[bool] = None,
    ) -> list[OcrResult]:
        """Execute OCR sequentially across selected scanned/mixed pages."""
        return [
            self.process(
                req,
                preprocess=preprocess,
                compare_preprocessing=compare_preprocessing,
            )
            for req in requests
        ]


def ocr_page(
    page_image_path: str,
    page_number: int = 1,
    document_id: str = "document",
    *,
    regions: Optional[list[list[float]]] = None,
    languages: Optional[list[str]] = None,
    tesseract_cmd: Optional[str] = None,
    preprocess: bool = False,
    compare_preprocessing: bool = False,
    raise_on_error: bool = False,
) -> OcrResult:
    """Convenience function for Person 1's classifier/orchestrator to OCR one page."""
    config = TesseractOcrConfig(
        tesseract_cmd=tesseract_cmd,
        compare_preprocessing=compare_preprocessing,
        raise_on_error=raise_on_error,
    )
    config.preprocessing.enabled = preprocess
    engine = TesseractOcrEngine(config=config)
    request = OcrRequest(
        document_id=document_id,
        page_number=page_number,
        page_image_path=page_image_path,
        regions=regions,
        languages=languages if languages is not None else ["kan", "eng"],
    )
    return engine.process(
        request,
        preprocess=preprocess,
        compare_preprocessing=compare_preprocessing,
    )


def ocr_selected_pages(
    pages: Sequence[tuple[int, str] | OcrRequest],
    document_id: str = "document",
    *,
    languages: Optional[list[str]] = None,
    tesseract_cmd: Optional[str] = None,
    preprocess: bool = False,
    compare_preprocessing: bool = False,
    raise_on_error: bool = False,
) -> list[OcrResult]:
    """Convenience function to OCR multiple scanned pages selected by a classifier."""
    config = TesseractOcrConfig(
        tesseract_cmd=tesseract_cmd,
        compare_preprocessing=compare_preprocessing,
        raise_on_error=raise_on_error,
    )
    config.preprocessing.enabled = preprocess
    engine = TesseractOcrEngine(config=config)

    requests: list[OcrRequest] = []
    for item in pages:
        if isinstance(item, OcrRequest):
            requests.append(item)
        else:
            page_number, image_path = item
            requests.append(
                OcrRequest(
                    document_id=document_id,
                    page_number=page_number,
                    page_image_path=image_path,
                    languages=languages if languages is not None else ["kan", "eng"],
                )
            )
    return engine.process_pages(
        requests,
        preprocess=preprocess,
        compare_preprocessing=compare_preprocessing,
    )
