"""High-level Tesseract OCR engine and simple integration API."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional, Sequence

from PIL import Image

from backend.app.ocr.config import OcrPreprocessingConfig, TesseractOcrConfig
from backend.app.ocr.exceptions import OcrConfigurationError, OcrError, OcrInputError
from backend.app.ocr.preprocessing import (
    crop_region,
    load_page_image,
    preprocess_image,
)
from backend.app.ocr.tesseract_runner import RawOcrOutput, TesseractRunner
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
            )

        out = self.runner.recognize_image(image, languages=languages, psm=psm)
        return _PassOutcome(
            selected_output=out,
            selected_variant="original",
            applied_steps=[],
            comparison=None,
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
            if out.text:
                assembled_parts.append(out.text)
            self._append_quality_warnings(
                warnings, out.text, out.mean_engine_score, f"region {idx}"
            )
            region_entry: dict[str, Any] = {
                "region_index": idx,
                "bbox": clamped_bbox,
                "text": out.text,
                "engine_score": out.mean_engine_score,
                "word_count": out.word_count,
                "selected_variant": outcome.selected_variant,
                "preprocessing_steps": outcome.applied_steps,
            }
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
            self._append_quality_warnings(
                warnings, out.text, out.mean_engine_score, f"page {request.page_number}"
            )
            confidence_meta = self._build_confidence_metadata([out])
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
            if outcome.comparison is not None:
                metadata["preprocessing_comparison"] = outcome.comparison

            return OcrResult(
                document_id=request.document_id,
                page_number=request.page_number,
                ocr_text=out.text,
                region_results=None,
                mean_engine_score=out.mean_engine_score,
                engine_name=self.engine_name,
                engine_version=engine_version,
                warnings=warnings,
                metadata=metadata,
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
