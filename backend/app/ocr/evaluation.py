"""Reusable OCR evaluation framework aligned with docs/EVALUATION_PROTOCOL.md."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

from backend.app.ocr.config import OcrPreprocessingConfig, TesseractOcrConfig
from backend.app.ocr.engine import TesseractOcrEngine
from backend.app.schemas.ocr import OcrRequest


@dataclass(slots=True)
class EditCounts:
    """Exact Levenshtein alignment operation counts over Unicode code points."""

    substitutions: int
    deletions: int
    insertions: int
    edit_distance: int


@dataclass(slots=True)
class CerMetrics:
    """Character Error Rate metrics for one (reference, hypothesis) pair."""

    cer: float
    substitutions: int
    deletions: int
    insertions: int
    edit_distance: int
    reference_length: int
    hypothesis_length: int
    exact_match: bool
    empty_reference: bool
    normalized_whitespace_cer: Optional[float] = None


@dataclass(slots=True)
class EvaluationSample:
    """One verified evaluation sample linking an image to exact reference text."""

    sample_id: str
    image_path: str
    reference_text: str
    category: str = "unspecified"
    reference_provenance: str = ""
    notes: str = ""


@dataclass(slots=True)
class OcrConfigurationSpec:
    """Named OCR configuration to benchmark across evaluation samples."""

    name: str
    psm: int = 3
    languages: tuple[str, ...] = ("kan", "eng")
    preprocess: bool = True
    preprocessing_config: Optional[OcrPreprocessingConfig] = None


@dataclass(slots=True)
class SampleEvaluationResult:
    """Per-sample OCR output and CER metrics under one configuration."""

    sample_id: str
    category: str
    config_name: str
    extracted_text: str
    metrics: CerMetrics
    mean_engine_score: float
    duration_seconds: float
    ocr_failed: bool
    warnings: list[str] = field(default_factory=list)
    error: Optional[str] = None


@dataclass(slots=True)
class ConfigurationEvaluationSummary:
    """Aggregate benchmark metrics for one OCR configuration."""

    config_name: str
    psm: int
    languages: str
    preprocess: bool
    sample_count: int
    evaluated_non_empty_count: int
    empty_reference_count: int
    failed_count: int
    micro_cer: Optional[float]
    macro_cer: Optional[float]
    micro_normalized_whitespace_cer: Optional[float]
    exact_match_rate: float
    mean_engine_score: float
    total_duration_seconds: float
    total_reference_codepoints: int
    total_edit_distance: int
    sample_results: list[SampleEvaluationResult] = field(default_factory=list)


@dataclass(slots=True)
class EvaluationBenchmarkReport:
    """Complete multi-configuration benchmark report."""

    engine_name: str
    engine_version: str
    sample_count: int
    summaries: list[ConfigurationEvaluationSummary]

    def to_dict(self) -> dict[str, Any]:
        """Convert report to a JSON-serializable dictionary."""
        return {
            "engine_name": self.engine_name,
            "engine_version": self.engine_version,
            "sample_count": self.sample_count,
            "confidence_note": (
                "mean_engine_score is raw Tesseract word confidence only, not "
                "calibrated character accuracy; use CER against verified references."
            ),
            "summaries": [asdict(summary) for summary in self.summaries],
        }


def levenshtein_edit_counts(reference: str, hypothesis: str) -> EditCounts:
    """Compute exact (substitutions, deletions, insertions, distance) over code points."""
    ref_len = len(reference)
    hyp_len = len(hypothesis)

    if ref_len == 0:
        return EditCounts(
            substitutions=0,
            deletions=0,
            insertions=hyp_len,
            edit_distance=hyp_len,
        )
    if hyp_len == 0:
        return EditCounts(
            substitutions=0,
            deletions=ref_len,
            insertions=0,
            edit_distance=ref_len,
        )

    # Op codes: 0=match, 1=substitute, 2=delete (from ref), 3=insert (into hyp)
    width = hyp_len + 1
    ops = bytearray((ref_len + 1) * width)
    prev = list(range(width))
    for j in range(1, width):
        ops[j] = 3

    for i in range(1, ref_len + 1):
        ref_ch = reference[i - 1]
        row_offset = i * width
        curr = [0] * width
        curr[0] = i
        ops[row_offset] = 2

        for j in range(1, width):
            if ref_ch == hypothesis[j - 1]:
                curr[j] = prev[j - 1]
                ops[row_offset + j] = 0
            else:
                sub_cost = prev[j - 1] + 1
                del_cost = prev[j] + 1
                ins_cost = curr[j - 1] + 1

                if sub_cost <= del_cost and sub_cost <= ins_cost:
                    curr[j] = sub_cost
                    ops[row_offset + j] = 1
                elif del_cost <= ins_cost:
                    curr[j] = del_cost
                    ops[row_offset + j] = 2
                else:
                    curr[j] = ins_cost
                    ops[row_offset + j] = 3
        prev = curr

    subs = 0
    dels = 0
    ins = 0
    i, j = ref_len, hyp_len
    while i > 0 or j > 0:
        op = ops[i * width + j]
        if op == 0:
            i -= 1
            j -= 1
        elif op == 1:
            subs += 1
            i -= 1
            j -= 1
        elif op == 2:
            dels += 1
            i -= 1
        else:
            ins += 1
            j -= 1

    return EditCounts(
        substitutions=subs,
        deletions=dels,
        insertions=ins,
        edit_distance=prev[hyp_len],
    )


def _collapse_whitespace(text: str) -> str:
    return " ".join(text.split())


def compute_cer(
    reference: str,
    hypothesis: str,
    *,
    include_normalized_whitespace: bool = True,
) -> CerMetrics:
    """Compute exact Unicode code-point CER per docs/EVALUATION_PROTOCOL.md."""
    counts = levenshtein_edit_counts(reference, hypothesis)
    ref_len = len(reference)
    hyp_len = len(hypothesis)
    empty_ref = ref_len == 0

    if empty_ref:
        cer = 0.0 if hyp_len == 0 else 1.0
    else:
        cer = counts.edit_distance / float(ref_len)

    norm_ws_cer: Optional[float] = None
    if include_normalized_whitespace:
        norm_ref = _collapse_whitespace(reference)
        norm_hyp = _collapse_whitespace(hypothesis)
        if len(norm_ref) == 0:
            norm_ws_cer = 0.0 if len(norm_hyp) == 0 else 1.0
        else:
            norm_counts = levenshtein_edit_counts(norm_ref, norm_hyp)
            norm_ws_cer = round(norm_counts.edit_distance / float(len(norm_ref)), 6)

    return CerMetrics(
        cer=round(cer, 6),
        substitutions=counts.substitutions,
        deletions=counts.deletions,
        insertions=counts.insertions,
        edit_distance=counts.edit_distance,
        reference_length=ref_len,
        hypothesis_length=hyp_len,
        exact_match=(reference == hypothesis),
        empty_reference=empty_ref,
        normalized_whitespace_cer=norm_ws_cer,
    )


def load_evaluation_manifest(manifest_path: str | Path) -> list[EvaluationSample]:
    """Load evaluation samples from a JSON manifest file."""
    path = Path(manifest_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    raw_samples = payload["samples"] if isinstance(payload, dict) else payload
    base_dir = path.parent

    samples: list[EvaluationSample] = []
    for idx, item in enumerate(raw_samples):
        sample_id = str(item.get("sample_id") or f"sample-{idx + 1}")
        raw_img = Path(item["image_path"])
        image_path = raw_img if raw_img.is_absolute() else (base_dir / raw_img)

        if "reference_text" in item and item["reference_text"] is not None:
            ref_text = str(item["reference_text"])
        elif "reference_path" in item and item["reference_path"]:
            raw_ref = Path(item["reference_path"])
            ref_path = raw_ref if raw_ref.is_absolute() else (base_dir / raw_ref)
            ref_text = ref_path.read_text(encoding="utf-8")
        else:
            raise ValueError(
                f"Manifest sample '{sample_id}' must define 'reference_text' or 'reference_path'."
            )

        samples.append(
            EvaluationSample(
                sample_id=sample_id,
                image_path=str(image_path),
                reference_text=ref_text,
                category=str(item.get("category", "unspecified")),
                reference_provenance=str(item.get("reference_provenance", "")),
                notes=str(item.get("notes", "")),
            )
        )
    return samples


def evaluate_configuration(
    samples: Sequence[EvaluationSample],
    config_spec: OcrConfigurationSpec,
    *,
    tesseract_cmd: Optional[str] = None,
) -> tuple[ConfigurationEvaluationSummary, str]:
    """Evaluate one OCR configuration across all supplied verified samples."""
    prep_cfg = (
        config_spec.preprocessing_config
        if config_spec.preprocessing_config is not None
        else OcrPreprocessingConfig(enabled=config_spec.preprocess)
    )
    ocr_cfg = TesseractOcrConfig(
        tesseract_cmd=tesseract_cmd,
        default_languages=config_spec.languages,
        page_psm=config_spec.psm,
        preprocessing=prep_cfg,
    )
    engine = TesseractOcrEngine(config=ocr_cfg)

    sample_results: list[SampleEvaluationResult] = []
    engine_version = ""
    total_duration = 0.0
    total_ref_cp = 0
    total_edits = 0
    total_norm_ref_cp = 0
    total_norm_edits = 0
    non_empty_cers: list[float] = []
    empty_ref_count = 0
    failed_count = 0
    exact_matches = 0
    engine_scores: list[float] = []

    for idx, sample in enumerate(samples, start=1):
        request = OcrRequest(
            document_id=sample.sample_id,
            page_number=idx,
            page_image_path=sample.image_path,
            languages=list(config_spec.languages),
        )
        t0 = time.perf_counter()
        ocr_result = engine.process(request, preprocess=config_spec.preprocess)
        elapsed = time.perf_counter() - t0
        total_duration += elapsed

        if ocr_result.engine_version:
            engine_version = ocr_result.engine_version
        if ocr_result.ocr_failed:
            failed_count += 1

        metrics = compute_cer(sample.reference_text, ocr_result.ocr_text)
        if metrics.exact_match:
            exact_matches += 1
        if metrics.empty_reference:
            empty_ref_count += 1
        else:
            total_ref_cp += metrics.reference_length
            total_edits += metrics.edit_distance
            non_empty_cers.append(metrics.cer)

            norm_ref = _collapse_whitespace(sample.reference_text)
            norm_hyp = _collapse_whitespace(ocr_result.ocr_text)
            if norm_ref:
                total_norm_ref_cp += len(norm_ref)
                total_norm_edits += levenshtein_edit_counts(
                    norm_ref, norm_hyp
                ).edit_distance

        engine_scores.append(ocr_result.mean_engine_score)
        sample_results.append(
            SampleEvaluationResult(
                sample_id=sample.sample_id,
                category=sample.category,
                config_name=config_spec.name,
                extracted_text=ocr_result.ocr_text,
                metrics=metrics,
                mean_engine_score=ocr_result.mean_engine_score,
                duration_seconds=round(elapsed, 4),
                ocr_failed=ocr_result.ocr_failed,
                warnings=list(ocr_result.warnings),
                error=ocr_result.error,
            )
        )

    sample_count = len(samples)
    non_empty_count = len(non_empty_cers)
    micro_cer = (
        round(total_edits / float(total_ref_cp), 6) if total_ref_cp > 0 else None
    )
    macro_cer = (
        round(sum(non_empty_cers) / float(non_empty_count), 6)
        if non_empty_count > 0
        else None
    )
    micro_norm_cer = (
        round(total_norm_edits / float(total_norm_ref_cp), 6)
        if total_norm_ref_cp > 0
        else None
    )
    exact_rate = round(exact_matches / float(sample_count), 6) if sample_count else 0.0
    mean_score = (
        round(sum(engine_scores) / float(len(engine_scores)), 4)
        if engine_scores
        else 0.0
    )

    summary = ConfigurationEvaluationSummary(
        config_name=config_spec.name,
        psm=config_spec.psm,
        languages="+".join(config_spec.languages),
        preprocess=config_spec.preprocess,
        sample_count=sample_count,
        evaluated_non_empty_count=non_empty_count,
        empty_reference_count=empty_ref_count,
        failed_count=failed_count,
        micro_cer=micro_cer,
        macro_cer=macro_cer,
        micro_normalized_whitespace_cer=micro_norm_cer,
        exact_match_rate=exact_rate,
        mean_engine_score=mean_score,
        total_duration_seconds=round(total_duration, 4),
        total_reference_codepoints=total_ref_cp,
        total_edit_distance=total_edits,
        sample_results=sample_results,
    )
    return summary, engine_version


def compare_configurations(
    samples: Sequence[EvaluationSample],
    configs: Sequence[OcrConfigurationSpec],
    *,
    tesseract_cmd: Optional[str] = None,
) -> EvaluationBenchmarkReport:
    """Benchmark multiple OCR configurations against the same verified sample set."""
    summaries: list[ConfigurationEvaluationSummary] = []
    detected_version = ""
    for spec in configs:
        summary, ver = evaluate_configuration(
            samples, spec, tesseract_cmd=tesseract_cmd
        )
        if ver:
            detected_version = ver
        summaries.append(summary)

    return EvaluationBenchmarkReport(
        engine_name="tesseract",
        engine_version=detected_version,
        sample_count=len(samples),
        summaries=summaries,
    )
