"""Reusable OCR evaluation framework aligned with docs/EVALUATION_PROTOCOL.md."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional, Sequence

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
class WerMetrics:
    """Word Error Rate using whitespace-delimited tokens."""

    wer: float
    substitutions: int
    deletions: int
    insertions: int
    edit_distance: int
    reference_word_count: int
    hypothesis_word_count: int
    exact_match: bool
    empty_reference: bool


@dataclass(slots=True)
class StructuralMetrics:
    """Structural checks against an explicitly labeled page layout."""

    table_detection_correct: Optional[bool] = None
    row_count_correct: Optional[bool] = None
    column_count_correct: Optional[bool] = None
    cell_association_accuracy: Optional[float] = None
    reading_order_correct: Optional[bool] = None


@dataclass(slots=True)
class StructuralMetricSummary:
    """Mean structural outcomes over samples with corresponding reference labels."""

    labeled_sample_count: int
    table_detection_accuracy: Optional[float]
    row_count_accuracy: Optional[float]
    column_count_accuracy: Optional[float]
    cell_association_accuracy: Optional[float]
    reading_order_accuracy: Optional[float]


@dataclass(slots=True)
class PdfArtifactEvaluation:
    """Page preservation and optional reference CER for a searchable PDF."""

    source_pdf_path: str
    searchable_pdf_path: str
    source_page_count: int
    searchable_page_count: int
    page_count_matches: bool
    page_dimensions_match: bool
    page_rotations_match: bool
    visual_pages_identical: list[bool]
    page_order_preserved: bool
    extracted_text_by_page: list[str]
    unicode_text_matches_ocr_by_page: Optional[list[bool]]
    reference_status: Literal["draft", "verified"]
    verified_by: str = ""
    verified_at: str = ""
    verified_cer_by_page: Optional[list[CerMetrics]] = None
    provisional_cer_by_page: Optional[list[CerMetrics]] = None


@dataclass(slots=True)
class EvaluationSample:
    """An OCR sample whose reference status is explicit and defaults to draft."""

    sample_id: str
    image_path: str
    reference_text: str
    category: str = "unspecified"
    reference_provenance: str = ""
    notes: str = ""
    reference_status: Literal["draft", "verified"] = "draft"
    verified_by: str = ""
    verified_at: str = ""
    reference_structure: Optional[dict[str, Any]] = None

    def __post_init__(self) -> None:
        if self.reference_status not in ("draft", "verified"):
            raise ValueError(
                "reference_status must be either 'draft' or 'verified'."
            )
        if self.reference_status == "verified" and (
            not self.verified_by.strip() or not self.verified_at.strip()
        ):
            raise ValueError(
                "Verified references require non-empty verified_by and verified_at."
            )
        if self.reference_structure is not None and not isinstance(
            self.reference_structure, dict
        ):
            raise ValueError("reference_structure must be a JSON object.")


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
    metrics: Optional[CerMetrics]
    mean_engine_score: float
    duration_seconds: float
    ocr_failed: bool
    warnings: list[str] = field(default_factory=list)
    error: Optional[str] = None
    reference_status: Literal["draft", "verified"] = "draft"
    provisional_metrics: Optional[CerMetrics] = None
    wer: Optional[WerMetrics] = None
    provisional_wer: Optional[WerMetrics] = None
    structural_metrics: Optional[StructuralMetrics] = None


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
    verified_reference_count: int
    draft_reference_count: int
    evaluated_draft_non_empty_count: int
    micro_cer: Optional[float]
    macro_cer: Optional[float]
    micro_normalized_whitespace_cer: Optional[float]
    micro_wer: Optional[float]
    macro_wer: Optional[float]
    exact_match_rate: Optional[float]
    micro_provisional_cer: Optional[float]
    macro_provisional_cer: Optional[float]
    micro_provisional_wer: Optional[float]
    macro_provisional_wer: Optional[float]
    provisional_exact_match_rate: Optional[float]
    structural_metrics: StructuralMetricSummary
    provisional_structural_metrics: StructuralMetricSummary
    mean_engine_score: float
    total_duration_seconds: float
    total_reference_codepoints: int
    total_edit_distance: int
    total_reference_words: int
    total_word_edit_distance: int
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
            "wer_tokenization_note": (
                "WER uses text.split() whitespace-delimited tokens; punctuation is "
                "retained in tokens and Unicode is not normalized."
            ),
            "reference_status_note": (
                "Only references explicitly marked verified with reviewer and date "
                "contribute to verified CER. Draft-reference comparisons are provisional."
            ),
            "summaries": [asdict(summary) for summary in self.summaries],
        }


def levenshtein_edit_counts(
    reference: Sequence[str], hypothesis: Sequence[str]
) -> EditCounts:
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


def compute_wer(reference: str, hypothesis: str) -> WerMetrics:
    """Compute WER over whitespace-delimited tokens without Unicode normalization."""
    reference_tokens = reference.split()
    hypothesis_tokens = hypothesis.split()
    counts = levenshtein_edit_counts(reference_tokens, hypothesis_tokens)
    reference_count = len(reference_tokens)
    hypothesis_count = len(hypothesis_tokens)
    empty_reference = reference_count == 0
    if empty_reference:
        wer = 0.0 if hypothesis_count == 0 else 1.0
    else:
        wer = counts.edit_distance / float(reference_count)
    return WerMetrics(
        wer=round(wer, 6),
        substitutions=counts.substitutions,
        deletions=counts.deletions,
        insertions=counts.insertions,
        edit_distance=counts.edit_distance,
        reference_word_count=reference_count,
        hypothesis_word_count=hypothesis_count,
        exact_match=reference_tokens == hypothesis_tokens,
        empty_reference=empty_reference,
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


def evaluate_searchable_pdf(
    source_pdf_path: str | Path,
    searchable_pdf_path: str | Path,
    *,
    expected_ocr_texts: Optional[Sequence[str]] = None,
    reference_texts: Optional[Sequence[str]] = None,
    reference_status: Literal["draft", "verified"] = "draft",
    verified_by: str = "",
    verified_at: str = "",
) -> PdfArtifactEvaluation:
    """Compare PDF page preservation and optionally score extracted text.

    CER is calculated only against provided references. Draft references are
    reported provisionally and never populate ``verified_cer_by_page``.
    """
    if reference_status not in ("draft", "verified"):
        raise ValueError("reference_status must be either 'draft' or 'verified'.")
    if reference_status == "verified" and (
        not verified_by.strip() or not verified_at.strip()
    ):
        raise ValueError(
            "Verified references require non-empty verified_by and verified_at."
        )
    if reference_texts is not None and not all(
        isinstance(text, str) for text in reference_texts
    ):
        raise ValueError("reference_texts must contain only strings.")
    if expected_ocr_texts is not None and not all(
        isinstance(text, str) for text in expected_ocr_texts
    ):
        raise ValueError("expected_ocr_texts must contain only strings.")
    if reference_texts is None and reference_status == "verified":
        raise ValueError("Verified reference status requires reference_texts.")

    try:
        import pymupdf
    except ImportError as exc:
        raise RuntimeError(
            "PDF artifact evaluation requires PyMuPDF. Install it with "
            "'python -m pip install PyMuPDF'."
        ) from exc

    source_path = Path(source_pdf_path)
    searchable_path = Path(searchable_pdf_path)
    source = None
    searchable = None
    try:
        source = pymupdf.open(source_path)
        searchable = pymupdf.open(searchable_path)
        source_count = source.page_count
        searchable_count = searchable.page_count
        page_count_matches = source_count == searchable_count
        dimensions_match = page_count_matches
        rotations_match = page_count_matches
        visual_pages_identical: list[bool] = []
        extracted_text_by_page: list[str] = []

        for index in range(searchable_count):
            output_page = searchable[index]
            extracted_text_by_page.append(output_page.get_text())
            if index >= source_count:
                dimensions_match = False
                rotations_match = False
                visual_pages_identical.append(False)
                continue
            source_page = source[index]
            dimensions_match = dimensions_match and (
                source_page.rect.width == output_page.rect.width
                and source_page.rect.height == output_page.rect.height
            )
            rotations_match = rotations_match and (
                source_page.rotation == output_page.rotation
            )
            source_pixmap = source_page.get_pixmap(
                dpi=72,
                colorspace=pymupdf.csRGB,
                alpha=False,
                annots=True,
            )
            output_pixmap = output_page.get_pixmap(
                dpi=72,
                colorspace=pymupdf.csRGB,
                alpha=False,
                annots=True,
            )
            visual_pages_identical.append(
                source_pixmap.width == output_pixmap.width
                and source_pixmap.height == output_pixmap.height
                and source_pixmap.samples == output_pixmap.samples
            )

        page_order_preserved = (
            page_count_matches
            and dimensions_match
            and rotations_match
            and len(visual_pages_identical) == source_count
            and all(visual_pages_identical)
        )
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError(f"Unable to evaluate PDF artifacts: {exc}") from exc
    finally:
        if source is not None:
            source.close()
        if searchable is not None:
            searchable.close()

    verified_cer = None
    provisional_cer = None
    unicode_text_matches_ocr = None
    if expected_ocr_texts is not None:
        if len(expected_ocr_texts) != len(extracted_text_by_page):
            raise ValueError(
                "expected_ocr_texts must contain one entry per searchable PDF page."
            )

        def normalize_extracted(text: str) -> str:
            return " ".join(text.replace("\u00a0", " ").split())

        unicode_text_matches_ocr = [
            normalize_extracted(expected) == normalize_extracted(extracted)
            for expected, extracted in zip(
                expected_ocr_texts, extracted_text_by_page
            )
        ]
    if reference_texts is not None:
        if len(reference_texts) != len(extracted_text_by_page):
            raise ValueError(
                "reference_texts must contain one entry per searchable PDF page."
            )
        metrics = [
            compute_cer(reference, hypothesis)
            for reference, hypothesis in zip(reference_texts, extracted_text_by_page)
        ]
        if reference_status == "verified":
            verified_cer = metrics
        else:
            provisional_cer = metrics

    return PdfArtifactEvaluation(
        source_pdf_path=str(source_path),
        searchable_pdf_path=str(searchable_path),
        source_page_count=source_count,
        searchable_page_count=searchable_count,
        page_count_matches=page_count_matches,
        page_dimensions_match=dimensions_match,
        page_rotations_match=rotations_match,
        visual_pages_identical=visual_pages_identical,
        page_order_preserved=page_order_preserved,
        extracted_text_by_page=extracted_text_by_page,
        unicode_text_matches_ocr_by_page=unicode_text_matches_ocr,
        reference_status=reference_status,
        verified_by=verified_by if reference_status == "verified" else "",
        verified_at=verified_at if reference_status == "verified" else "",
        verified_cer_by_page=verified_cer,
        provisional_cer_by_page=provisional_cer,
    )


def compute_structural_metrics(
    reference: dict[str, Any],
    hypothesis: Optional[dict[str, Any]],
) -> StructuralMetrics:
    """Compare detected table/block structure with optional manifest annotations.

    The reference shape accepts ``has_table``, ``tables`` (with ``rows``/``cells``),
    and ``reading_order``. Cell association is scored by exact text at each
    annotated table/row/column position.
    """
    if not isinstance(reference, dict):
        raise ValueError("Structural reference must be a JSON object.")
    predicted = hypothesis if isinstance(hypothesis, dict) else {}
    expected_tables = reference.get("tables")
    if expected_tables is not None and not isinstance(expected_tables, list):
        raise ValueError("Structural reference 'tables' must be a list.")
    predicted_tables = predicted.get("tables", [])
    if not isinstance(predicted_tables, list):
        predicted_tables = []

    expected_has_table = reference.get(
        "has_table", bool(expected_tables) if expected_tables is not None else None
    )
    table_detection_correct = (
        bool(predicted_tables) == expected_has_table
        if isinstance(expected_has_table, bool)
        else None
    )

    row_count_correct: Optional[bool] = None
    column_count_correct: Optional[bool] = None
    cell_correct = 0
    cell_total = 0
    if expected_tables:
        row_comparisons: list[bool] = []
        column_comparisons: list[bool] = []
        for table_index, expected_table in enumerate(expected_tables):
            if not isinstance(expected_table, dict):
                raise ValueError("Each structural reference table must be an object.")
            actual_table = (
                predicted_tables[table_index]
                if table_index < len(predicted_tables)
                and isinstance(predicted_tables[table_index], dict)
                else {}
            )
            expected_rows = expected_table.get("rows", [])
            actual_rows = actual_table.get("rows", [])
            if not isinstance(expected_rows, list):
                raise ValueError("Structural reference table 'rows' must be a list.")
            if not isinstance(actual_rows, list):
                actual_rows = []
            expected_row_count = expected_table.get("row_count", len(expected_rows))
            actual_row_count = actual_table.get("row_count", len(actual_rows))
            row_comparisons.append(expected_row_count == actual_row_count)

            expected_col_count = expected_table.get("col_count")
            if expected_col_count is None and expected_rows:
                first_row = expected_rows[0]
                expected_cells = first_row.get("cells", []) if isinstance(first_row, dict) else []
                expected_col_count = len(expected_cells)
            actual_col_count = actual_table.get("col_count")
            if actual_col_count is None and actual_rows:
                first_row = actual_rows[0]
                actual_cells = first_row.get("cells", []) if isinstance(first_row, dict) else []
                actual_col_count = len(actual_cells)
            column_comparisons.append(
                expected_col_count is not None
                and expected_col_count == actual_col_count
            )

            for row_index, expected_row in enumerate(expected_rows):
                if not isinstance(expected_row, dict):
                    raise ValueError("Each structural reference row must be an object.")
                expected_cells = expected_row.get("cells", [])
                if not isinstance(expected_cells, list):
                    raise ValueError("Structural reference row 'cells' must be a list.")
                actual_row = (
                    actual_rows[row_index]
                    if row_index < len(actual_rows)
                    and isinstance(actual_rows[row_index], dict)
                    else {}
                )
                actual_cells = actual_row.get("cells", [])
                if not isinstance(actual_cells, list):
                    actual_cells = []
                for col_index, expected_cell in enumerate(expected_cells):
                    if isinstance(expected_cell, dict):
                        if "text" not in expected_cell:
                            continue
                        expected_text = str(expected_cell["text"])
                    else:
                        expected_text = str(expected_cell)
                    actual_cell = (
                        actual_cells[col_index]
                        if col_index < len(actual_cells)
                        and isinstance(actual_cells[col_index], dict)
                        else {}
                    )
                    cell_correct += actual_cell.get("text") == expected_text
                    cell_total += 1
        if len(expected_tables) == len(predicted_tables):
            row_count_correct = all(row_comparisons)
            column_count_correct = all(column_comparisons)
        else:
            row_count_correct = False
            column_count_correct = False

    cell_association_accuracy = (
        round(cell_correct / float(cell_total), 6) if cell_total else None
    )
    reading_order_correct: Optional[bool] = None
    if "reading_order" in reference:
        expected_order = reference["reading_order"]
        if not isinstance(expected_order, list):
            raise ValueError("Structural reference 'reading_order' must be a list.")
        actual_order = predicted.get("reading_order", [])
        if not isinstance(actual_order, list):
            actual_order = []
        text_blocks = predicted.get("text_blocks", [])
        if not isinstance(text_blocks, list):
            text_blocks = []
        reading_order_correct = len(expected_order) == len(actual_order)
        for index, expected_item in enumerate(expected_order):
            if index >= len(actual_order) or not isinstance(actual_order[index], dict):
                reading_order_correct = False
                break
            actual_item = actual_order[index]
            if isinstance(expected_item, str):
                reading_order_correct = (
                    reading_order_correct
                    and actual_item.get("block_type") == expected_item
                )
                continue
            if not isinstance(expected_item, dict):
                raise ValueError("Reading-order entries must be strings or objects.")
            for key in ("block_type", "table_index"):
                if key in expected_item and actual_item.get(key) != expected_item[key]:
                    reading_order_correct = False
            if "text" in expected_item:
                block_index = actual_item.get("text_block_index")
                actual_text = (
                    text_blocks[block_index].get("text")
                    if isinstance(block_index, int)
                    and 0 <= block_index < len(text_blocks)
                    and isinstance(text_blocks[block_index], dict)
                    else None
                )
                if actual_text != expected_item["text"]:
                    reading_order_correct = False

    return StructuralMetrics(
        table_detection_correct=table_detection_correct,
        row_count_correct=row_count_correct,
        column_count_correct=column_count_correct,
        cell_association_accuracy=cell_association_accuracy,
        reading_order_correct=reading_order_correct,
    )


def _parse_reference_status(value: Any, sample_id: str) -> Literal["draft", "verified"]:
    status = str(value).strip().lower()
    if status == "draft":
        return "draft"
    if status == "verified":
        return "verified"
    raise ValueError(
        f"Manifest sample '{sample_id}' has invalid reference_status '{status}'."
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
                reference_status=_parse_reference_status(
                    item.get("reference_status", "draft"), sample_id
                ),
                verified_by=str(item.get("verified_by", "")),
                verified_at=str(item.get("verified_at", "")),
                reference_structure=item.get("reference_structure"),
            )
        )
    return samples


def _structural_summary(
    results: Sequence[SampleEvaluationResult],
) -> StructuralMetricSummary:
    metrics = [
        result.structural_metrics
        for result in results
        if result.structural_metrics
        and any(
            getattr(result.structural_metrics, name) is not None
            for name in (
                "table_detection_correct",
                "row_count_correct",
                "column_count_correct",
                "cell_association_accuracy",
                "reading_order_correct",
            )
        )
    ]

    def average(attribute: str) -> Optional[float]:
        values = [
            getattr(metric, attribute)
            for metric in metrics
            if getattr(metric, attribute) is not None
        ]
        if not values:
            return None
        return round(sum(float(value) for value in values) / len(values), 6)

    return StructuralMetricSummary(
        labeled_sample_count=len(metrics),
        table_detection_accuracy=average("table_detection_correct"),
        row_count_accuracy=average("row_count_correct"),
        column_count_accuracy=average("column_count_correct"),
        cell_association_accuracy=average("cell_association_accuracy"),
        reading_order_accuracy=average("reading_order_correct"),
    )


def evaluate_configuration(
    samples: Sequence[EvaluationSample],
    config_spec: OcrConfigurationSpec,
    *,
    tesseract_cmd: Optional[str] = None,
) -> tuple[ConfigurationEvaluationSummary, str]:
    """Evaluate verified CER separately from draft-reference comparisons."""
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
    total_ref_words = 0
    total_word_edits = 0
    total_norm_ref_cp = 0
    total_norm_edits = 0
    non_empty_cers: list[float] = []
    non_empty_wers: list[float] = []
    empty_ref_count = 0
    failed_count = 0
    verified_count = 0
    draft_count = 0
    exact_matches = 0
    provisional_exact_matches = 0
    provisional_ref_cp = 0
    provisional_edits = 0
    provisional_ref_words = 0
    provisional_word_edits = 0
    provisional_non_empty_cers: list[float] = []
    provisional_non_empty_wers: list[float] = []
    engine_scores: list[float] = []

    for idx, sample in enumerate(samples, start=1):
        request = OcrRequest(
            document_id=sample.sample_id,
            page_number=idx,
            page_image_path=sample.image_path,
            languages=list(config_spec.languages),
            preserve_layout=sample.reference_structure is not None,
        )
        t0 = time.perf_counter()
        ocr_result = engine.process(request, preprocess=config_spec.preprocess)
        elapsed = time.perf_counter() - t0
        total_duration += elapsed

        if ocr_result.engine_version:
            engine_version = ocr_result.engine_version
        if ocr_result.ocr_failed:
            failed_count += 1

        computed_metrics = compute_cer(sample.reference_text, ocr_result.ocr_text)
        computed_wer = compute_wer(sample.reference_text, ocr_result.ocr_text)
        if sample.reference_status == "verified":
            verified_count += 1
            metrics: Optional[CerMetrics] = computed_metrics
            provisional_metrics = None
            wer: Optional[WerMetrics] = computed_wer
            provisional_wer = None
            if computed_metrics.exact_match:
                exact_matches += 1
            if computed_metrics.empty_reference:
                empty_ref_count += 1
            else:
                total_ref_cp += computed_metrics.reference_length
                total_edits += computed_metrics.edit_distance
                non_empty_cers.append(computed_metrics.cer)

                if not computed_wer.empty_reference:
                    total_ref_words += computed_wer.reference_word_count
                    total_word_edits += computed_wer.edit_distance
                    non_empty_wers.append(computed_wer.wer)
                norm_ref = _collapse_whitespace(sample.reference_text)
                norm_hyp = _collapse_whitespace(ocr_result.ocr_text)
                if norm_ref:
                    total_norm_ref_cp += len(norm_ref)
                    total_norm_edits += levenshtein_edit_counts(
                        norm_ref, norm_hyp
                    ).edit_distance
        else:
            draft_count += 1
            metrics = None
            provisional_metrics = computed_metrics
            wer = None
            provisional_wer = computed_wer
            if computed_metrics.exact_match:
                provisional_exact_matches += 1
            if not computed_metrics.empty_reference:
                provisional_ref_cp += computed_metrics.reference_length
                provisional_edits += computed_metrics.edit_distance
                provisional_non_empty_cers.append(computed_metrics.cer)
            if not computed_wer.empty_reference:
                provisional_ref_words += computed_wer.reference_word_count
                provisional_word_edits += computed_wer.edit_distance
                provisional_non_empty_wers.append(computed_wer.wer)

        structural_metrics = (
            compute_structural_metrics(
                sample.reference_structure,
                ocr_result.structured_output,
            )
            if sample.reference_structure is not None
            else None
        )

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
                reference_status=sample.reference_status,
                provisional_metrics=provisional_metrics,
                wer=wer,
                provisional_wer=provisional_wer,
                structural_metrics=structural_metrics,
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
    micro_wer = (
        round(total_word_edits / float(total_ref_words), 6)
        if total_ref_words > 0
        else None
    )
    macro_wer = (
        round(sum(non_empty_wers) / float(len(non_empty_wers)), 6)
        if non_empty_wers
        else None
    )
    micro_norm_cer = (
        round(total_norm_edits / float(total_norm_ref_cp), 6)
        if total_norm_ref_cp > 0
        else None
    )
    exact_rate = (
        round(exact_matches / float(verified_count), 6) if verified_count else None
    )
    provisional_micro_cer = (
        round(provisional_edits / float(provisional_ref_cp), 6)
        if provisional_ref_cp > 0
        else None
    )
    provisional_macro_cer = (
        round(
            sum(provisional_non_empty_cers) / float(len(provisional_non_empty_cers)),
            6,
        )
        if provisional_non_empty_cers
        else None
    )
    provisional_micro_wer = (
        round(provisional_word_edits / float(provisional_ref_words), 6)
        if provisional_ref_words > 0
        else None
    )
    provisional_macro_wer = (
        round(
            sum(provisional_non_empty_wers)
            / float(len(provisional_non_empty_wers)),
            6,
        )
        if provisional_non_empty_wers
        else None
    )
    provisional_exact_rate = (
        round(provisional_exact_matches / float(draft_count), 6)
        if draft_count
        else None
    )
    mean_score = (
        round(sum(engine_scores) / float(len(engine_scores)), 4)
        if engine_scores
        else 0.0
    )
    verified_structural = [
        result
        for result in sample_results
        if result.reference_status == "verified"
    ]
    draft_structural = [
        result for result in sample_results if result.reference_status == "draft"
    ]

    summary = ConfigurationEvaluationSummary(
        config_name=config_spec.name,
        psm=config_spec.psm,
        languages="+".join(config_spec.languages),
        preprocess=config_spec.preprocess,
        sample_count=sample_count,
        evaluated_non_empty_count=non_empty_count,
        empty_reference_count=empty_ref_count,
        failed_count=failed_count,
        verified_reference_count=verified_count,
        draft_reference_count=draft_count,
        evaluated_draft_non_empty_count=len(provisional_non_empty_cers),
        micro_cer=micro_cer,
        macro_cer=macro_cer,
        micro_normalized_whitespace_cer=micro_norm_cer,
        micro_wer=micro_wer,
        macro_wer=macro_wer,
        exact_match_rate=exact_rate,
        micro_provisional_cer=provisional_micro_cer,
        macro_provisional_cer=provisional_macro_cer,
        micro_provisional_wer=provisional_micro_wer,
        macro_provisional_wer=provisional_macro_wer,
        provisional_exact_match_rate=provisional_exact_rate,
        structural_metrics=_structural_summary(verified_structural),
        provisional_structural_metrics=_structural_summary(draft_structural),
        mean_engine_score=mean_score,
        total_duration_seconds=round(total_duration, 4),
        total_reference_codepoints=total_ref_cp,
        total_edit_distance=total_edits,
        total_reference_words=total_ref_words,
        total_word_edit_distance=total_word_edits,
        sample_results=sample_results,
    )
    return summary, engine_version


def compare_configurations(
    samples: Sequence[EvaluationSample],
    configs: Sequence[OcrConfigurationSpec],
    *,
    tesseract_cmd: Optional[str] = None,
) -> EvaluationBenchmarkReport:
    """Benchmark multiple OCR configurations against the same labeled sample set."""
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
