#!/usr/bin/env python3
"""Measure conversion behavior and separately sourced independent accuracy evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.converters import (
    CandidateGenerationConfig,
    ConversionEngine,
    ScoringConfig,
    SelectionConfig,
    SelectionOutcome,
    SelectionResult,
    SpanConversionRequest,
)
from backend.app.converters.schemas import (
    AdapterConversionStatus,
    AdapterDiagnostic,
    AdapterDiagnosticKind,
    CanonicalEncoding,
    ConverterRequest,
    ConverterResult,
    DiagnosticSource,
    InitializationResult,
    InitializationStatus,
)
from scripts.validate_conversion_fixtures import validate_manifest

DEFAULT_MANIFEST = ROOT / "data" / "manifests" / "conversion_fixtures.json"
MAX_FILE_BYTES = 2_097_152
MAX_RECORDS = 256
MAX_SPANS = 32
MAX_TEXT = 4096
MAX_EDIT_CELLS = 250_000
MAX_RUN_EDIT_CELLS = 8_000_000

METRIC_DEFINITIONS = {
    "routing_correctness": "Conforming observed route / spans with a routing assertion.",
    "encoding_identification": "Exact singleton encoding match / measured spans with an encoding label.",
    "candidate_coverage": "Spans with any generated candidate / spans with generation observed.",
    "selection_coverage": "Selected spans / measured spans.",
    "abstention_rate": "Unselected, non-preserved, non-invalid spans / measured spans.",
    "preservation_correctness": "Verbatim preservation / spans with an explicit preservation contract.",
    "manual_review_rate": "Manual-review recommendations / spans with observed advisories.",
    "ocr_recommendation_rate": "OCR recommendations / spans with observed advisories.",
    "diagnostic_availability": "Reported channels / two channels per observed generated candidate.",
    "exact_match": "Exact selected output matches / selected spans with independent references.",
    "incorrect_selection": "Incorrect selected outputs / measured spans with independent references.",
    "correct_recovery_coverage": "Correct selections / all eligible independent records (including missing predictions).",
    "cer": "Sum of raw Unicode code-point edits / reference code points across selected comparable records.",
    "wer": "Sum of whitespace-token edits / reference tokens across selected comparable records.",
}


def _read_json(path: Path) -> tuple[object, str]:
    with path.open("rb") as stream:
        raw = stream.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError("JSON input exceeds the file size limit")
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


def _eligible_independent(record: dict) -> bool:
    # validate_manifest is authoritative for review, provenance, and rights.
    return record["execution_status"] == "runnable" and record["accuracy_evaluation_eligible"]


def _fixture_exclusion(record: dict, mode: str) -> str | None:
    if record["execution_status"] != "runnable":
        return record["execution_status"]
    if mode == "development":
        if record["source"]["type"] != "project_authored":
            return "outside_project_authored_development_cases"
    elif not _eligible_independent(record):
        if record["expected_output_provenance"]["type"] == "upstream_source_documented":
            return "mapping_derived_reference"
        return "no_independent_ground_truth_eligibility"
    return None


def _layout_label(encoding: str | None) -> str | None:
    # Baraha is an alias, not independently established encoding identification.
    return None if encoding == "baraha" else encoding


@dataclass(frozen=True)
class _Case:
    fixture_id: str
    span_index: int
    source: str
    encoding: str | None
    request: SpanConversionRequest
    route: str | None = None
    reference: str | None = None


@dataclass(frozen=True)
class _Observation:
    case: _Case
    outcome: str
    selected_text: str | None = None
    identified: tuple[str, ...] = ()
    route_correct: bool | None = None
    preservation_correct: bool | None = None
    candidates: int | None = None
    manual_review: bool | None = None
    ocr: bool | None = None
    diagnostic_states: tuple[str, ...] = ()
    backend_warning_codes: tuple[str, ...] = ()
    review_flags: tuple[str, ...] = ()


def _cases(record: dict, development: bool) -> tuple[_Case, ...]:
    data = record["input"]
    route = record["expected_behavior"]["route"] if development else None
    identity = record["id"]
    source = record["source"]["type"]
    if data["spans"]:
        if not development:
            # The schema has a single record-level reference, not aligned span references.
            return ()
        return tuple(
            _Case(
                identity, index, source, _layout_label(span["encoding_id"]),
                SpanConversionRequest(span["raw_text"], span["original_font_name"], span["encoding_id"]),
                "preserve_verbatim" if span["skip_conversion"] else "manual_review_for_unmapped_input",
                span["raw_text"] if span["skip_conversion"] else None,
            )
            for index, span in enumerate(data["spans"])
        )
    raw = next(
        (data[key] for key in ("raw_legacy_text", "raw_unicode_text", "raw_english_text") if data[key] is not None),
        None,
    )
    if raw is None and data["raw_bytes_hex"] is not None:
        try:
            raw = bytes.fromhex(data["raw_bytes_hex"]).decode("cp1252", errors="strict")
        except UnicodeDecodeError:
            raw = bytes.fromhex(data["raw_bytes_hex"])
    reference = record["expected_unicode_text"]["value"]
    return (_Case(
        identity, 0, source,
        _layout_label(record["canonical_encoding"]) if isinstance(raw, str) else None,
        SpanConversionRequest(raw, record["original_font_name"], record["canonical_encoding"]),
        route, reference,
    ),)


def _route_correct(case: _Case, result: SelectionResult) -> bool | None:
    if case.route is None:
        return None
    outcome = result.outcome
    generation = result.scoring_result.generation_result
    if case.route == "reject_invalid_bytes":
        return outcome is SelectionOutcome.INVALID_INPUT
    if case.route in {"preserve_verbatim", "preserve_verbatim_and_flag_validation"}:
        return (
            outcome is SelectionOutcome.PRESERVED_INPUT
            and result.preserved_text == case.reference
            and (case.route != "preserve_verbatim_and_flag_validation" or result.advisory.validation_recommended)
        )
    if case.route in {"manual_review_for_unmapped_input", "manual_review_without_conversion"}:
        return (
            result.advisory.manual_review_required
            and result.selected_text is None
            and result.preserved_text == case.request.raw_text
            and (case.route != "manual_review_without_conversion" or not (generation.candidates or generation.failed_attempts))
        )
    return None


def _observe(case: _Case, result: SelectionResult) -> _Observation:
    scoring = result.scoring_result
    detection = scoring.generation_result.detection
    return _Observation(
        case, result.outcome.value, result.selected_text,
        tuple(item.encoding.value for item in detection.candidates),
        _route_correct(case, result),
        (
            result.outcome is SelectionOutcome.PRESERVED_INPUT and result.preserved_text == case.reference
            if case.route in {"preserve_verbatim", "preserve_verbatim_and_flag_validation"} else None
        ),
        len(scoring.candidate_scores), result.advisory.manual_review_required, result.advisory.ocr_recommended,
        tuple(
            state.value for score in scoring.candidate_scores
            for state in (score.metrics.unknown_glyphs_state, score.metrics.malformed_output_state)
        ),
        tuple(sorted({
            warning.code for score in scoring.candidate_scores for warning in score.candidate.result.warnings
        })),
        tuple(sorted({flag for score in scoring.candidate_scores for flag in score.review_flags})),
    )


class _UnmappedFixtureAdapter:
    """Simulate a reported unmapped glyph without supplying any mapping."""

    converter_id = "ce09-synthetic-unmapped"
    backend_version = "1"
    backend_revision = "unmapped-v1"
    supported_encodings = frozenset(CanonicalEncoding)

    def __init__(self) -> None:
        self.initialization_result = InitializationResult(
            self.converter_id, self.backend_version, self.backend_revision,
            InitializationStatus.UNINITIALIZED, None,
        )

    def initialize(self) -> InitializationResult:
        self.initialization_result = InitializationResult(
            self.converter_id, self.backend_version, self.backend_revision, InitializationStatus.READY, None,
        )
        return self.initialization_result

    def convert(self, request: ConverterRequest) -> ConverterResult:
        return ConverterResult(
            self.converter_id, self.backend_version, self.backend_revision,
            self.initialization_result.status, request.encoding, CanonicalEncoding(request.encoding),
            AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS, request.raw_text, request.raw_text, (),
            (AdapterDiagnostic(AdapterDiagnosticKind.UNKNOWN_GLYPH, DiagnosticSource.BACKEND),),
            (), (), (), None, None,
        )


def edit_distance(left: str | list[str], right: str | list[str]) -> int:
    """Unit-cost Levenshtein distance in O(min(m, n)) auxiliary memory."""
    if len(left) > len(right):
        left, right = right, left
    if not left:
        return len(right)
    if len(left) * len(right) > MAX_EDIT_CELLS:
        raise ValueError("edit-distance work limit exceeded")
    previous = list(range(len(left) + 1))
    for index, token in enumerate(right, 1):
        current = [index]
        for column, reference in enumerate(left, 1):
            current.append(min(current[-1] + 1, previous[column] + 1, previous[column - 1] + (token != reference)))
        previous = current
    return previous[-1]


def _rate(numerator: int, denominator: int) -> dict:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "value": numerator / denominator if denominator else None,
    }


def _aggregate(rows: list[_Observation], eligible: int | None = None) -> dict:
    selected = [row for row in rows if row.outcome == SelectionOutcome.SELECTED]
    routes = [row.route_correct for row in rows if row.route_correct is not None]
    preservation = [row.preservation_correct for row in rows if row.preservation_correct is not None]
    candidates = [row.candidates for row in rows if row.candidates is not None]
    labeled = [row for row in rows if row.case.encoding is not None]
    outcomes = Counter(row.outcome for row in rows)
    channels = Counter(state for row in rows for state in row.diagnostic_states)
    excluded_from_abstention = {SelectionOutcome.SELECTED, SelectionOutcome.PRESERVED_INPUT, SelectionOutcome.INVALID_INPUT}
    metrics = {
        "routing_correctness": _rate(sum(routes), len(routes)),
        "encoding_identification": _rate(sum(row.identified == (row.case.encoding,) for row in labeled), len(labeled)),
        "candidate_coverage": _rate(sum(count > 0 for count in candidates), len(candidates)),
        "selection_coverage": _rate(len(selected), len(rows)),
        "abstention_rate": _rate(sum(row.outcome not in excluded_from_abstention for row in rows), len(rows)),
        "preservation_correctness": _rate(sum(preservation), len(preservation)),
        "manual_review_rate": _rate(sum(row.manual_review is True for row in rows), sum(row.manual_review is not None for row in rows)),
        "ocr_recommendation_rate": _rate(sum(row.ocr is True for row in rows), sum(row.ocr is not None for row in rows)),
        "diagnostic_availability": _rate(channels["reported_empty"] + channels["reported_issues"], channels.total()),
    }
    if eligible is not None:
        comparable = [row for row in selected if row.case.reference is not None]
        correct = sum(row.selected_text == row.case.reference for row in comparable)
        metrics.update(
            exact_match=_rate(correct, len(comparable)),
            incorrect_selection=_rate(len(comparable) - correct, sum(row.case.reference is not None for row in rows)),
            correct_recovery_coverage=_rate(correct, eligible),
        )
    return {"outcomes": dict(outcomes), "diagnostic_states": dict(channels), "rates": metrics}


def _error_rates(rows: list[_Observation]) -> dict:
    report = {}
    for name in ("cer", "wer"):
        edits = units = 0
        remaining = MAX_RUN_EDIT_CELLS
        exclusions: Counter[str] = Counter()
        for row in rows:
            if row.selected_text is None or row.case.reference is None:
                continue
            result, reference = row.selected_text, row.case.reference
            if name == "wer":
                result, reference = result.split(), reference.split()
            cells = len(result) * len(reference)
            if not reference:
                exclusions["empty_reference"] += 1
            elif cells > MAX_EDIT_CELLS or cells > remaining:
                exclusions["edit_work_limit"] += 1
            else:
                edits += edit_distance(result, reference)
                units += len(reference)
                remaining -= cells
        report[name] = _rate(edits, units) | {"excluded_selected": dict(exclusions)}
    return report


def _breakdown(
    cases: list[_Case], rows: list[_Observation], field: str, development: bool,
) -> dict:
    counts = Counter(getattr(case, field) or "unlabeled" for case in cases)
    return {
        label: _aggregate(
            [row for row in rows if (getattr(row.case, field) or "unlabeled") == label],
            None if development else count,
        )
        for label, count in sorted(counts.items())
    }


def _prediction_rows(cases: dict[str, _Case], predictions: object) -> tuple[list[_Observation], dict, Counter]:
    metadata_keys = {"source_revision", "configuration", "backends", "records"}
    if not isinstance(predictions, dict) or predictions.keys() != metadata_keys:
        raise ValueError("predictions require source_revision, configuration, backends and records")
    if not (
        isinstance(predictions["records"], list)
        and isinstance(predictions["configuration"], dict)
        and isinstance(predictions["backends"], list)
        and isinstance(predictions["source_revision"], str)
        and predictions["source_revision"]
    ):
        raise ValueError("invalid prediction provenance or record list")
    if len(predictions["records"]) > MAX_RECORDS:
        raise ValueError("prediction inventory exceeds the record limit")
    rows = []
    seen: set[str] = set()
    excluded: Counter[str] = Counter()
    for prediction in predictions["records"]:
        if not isinstance(prediction, dict) or prediction.keys() != {"fixture_id", "selected_text", "encoding"}:
            raise ValueError("prediction records require fixture_id, selected_text and encoding")
        fixture_id = prediction["fixture_id"]
        if not isinstance(fixture_id, str) or fixture_id not in cases or fixture_id in seen:
            raise ValueError("prediction refers to an excluded, unknown, or duplicate fixture")
        seen.add(fixture_id)
        selected = prediction["selected_text"]
        encoding = prediction["encoding"]
        if selected is not None and not isinstance(selected, str):
            raise ValueError("selected_text must be Unicode text or null for abstention")
        if encoding is not None and not (
            isinstance(encoding, str) and encoding in {item.value for item in CanonicalEncoding}
        ):
            raise ValueError("prediction encoding must be a canonical layout or null")
        if selected is not None and len(selected) > MAX_TEXT:
            excluded["prediction_text_limit"] += 1
            continue
        outcome = SelectionOutcome.SELECTED.value if selected is not None else "abstained"
        rows.append(_Observation(cases[fixture_id], outcome, selected, (encoding,) if encoding else ()))
    excluded["missing_prediction"] = len(cases.keys() - seen)
    return sorted(rows, key=lambda row: row.case.fixture_id), {key: predictions[key] for key in sorted(metadata_keys - {"records"})}, +excluded


def benchmark(
    manifest: dict,
    *,
    mode: str = "development",
    predictions: object = None,
    allow_real_backend: bool = False,
    kle_bundle: Path | None = None,
    timing: bool = False,
) -> dict:
    if mode not in {"development", "independent", "real"}:
        raise ValueError("unsupported benchmark mode")
    if mode == "real" and (not allow_real_backend or kle_bundle is None):
        raise ValueError("real mode requires explicit authorization and an external KLE bundle path")
    if predictions is not None and mode != "independent":
        raise ValueError("prediction input is only supported in independent mode")
    fixtures = manifest.get("fixtures") if isinstance(manifest, dict) else None
    if isinstance(fixtures, list) and len(fixtures) > MAX_RECORDS:
        raise ValueError("fixture inventory exceeds the record limit")
    if errors := validate_manifest(manifest):
        raise ValueError(f"invalid fixture manifest ({len(errors)} schema errors)")
    development = mode == "development"
    exclusions: Counter[str] = Counter()
    cases: list[_Case] = []
    eligible = 0
    included_records = 0
    for fixture in sorted(fixtures, key=lambda item: item["id"]):
        if reason := _fixture_exclusion(fixture, mode):
            exclusions[reason] += 1
            continue
        eligible += 1
        if len(fixture["input"]["spans"]) > MAX_SPANS:
            exclusions["span_limit"] += 1
            continue
        current = _cases(fixture, development)
        if not current:
            exclusions["no_aligned_span_reference"] += 1
        elif any(
            isinstance(case.request.raw_text, (str, bytes)) and len(case.request.raw_text) > MAX_TEXT
            or case.reference is not None and len(case.reference) > MAX_TEXT for case in current
        ):
            exclusions["fixture_text_limit"] += 1
        else:
            cases.extend(current)
            included_records += 1

    observations: list[_Observation] = []
    prediction_exclusions: Counter[str] = Counter()
    provenance = None
    setup = conversion = 0.0
    if mode == "independent":
        if predictions is not None:
            observations, provenance, prediction_exclusions = _prediction_rows(
                {case.fixture_id: case for case in cases}, predictions
            )
        elif cases:
            prediction_exclusions["missing_prediction"] = len(cases)
    elif cases:
        started = perf_counter()
        if development:
            adapter = _UnmappedFixtureAdapter()
        else:
            from backend.app.converters.kle_adapter import KleAdapter

            adapter = KleAdapter(kle_bundle)
        initialized = adapter.initialize()
        if initialized.status is not InitializationStatus.READY:
            raise ValueError("requested benchmark backend is unavailable or failed verification")
        generation = CandidateGenerationConfig(frozenset({adapter.converter_id}))
        scoring, selection = ScoringConfig(), SelectionConfig()
        engine = ConversionEngine(
            (adapter,), generation_config=generation, scoring_config=scoring, selection_config=selection,
        )
        provenance = {
            "configuration": {
                "generation": {"enabled_converter_ids": sorted(generation.enabled_converter_ids),
                               "max_attempts_per_span": generation.max_attempts_per_span},
                "scoring": asdict(scoring), "selection": asdict(selection),
            },
            "backends": [{"id": initialized.converter_id, "version": initialized.backend_version,
                          "revision": initialized.backend_revision, "integrity_verified": initialized.integrity_verified}],
        }
        setup = perf_counter() - started
        for case in cases:
            started = perf_counter()
            result = engine.convert_span(case.request)
            conversion += perf_counter() - started
            if result.selected_text is not None and len(result.selected_text) > MAX_TEXT:
                prediction_exclusions["prediction_text_limit"] += 1
            else:
                observations.append(_observe(case, result))

    independent_eligible = None if development else eligible
    summary = _aggregate(observations, independent_eligible)
    measured_accuracy = not development and any(row.selected_text is not None for row in observations)
    if not development:
        summary["rates"].update(_error_rates(observations))
    return {
        "mode": mode,
        "evidence": "synthetic/software_behavior" if development else "independent_human_reference",
        "accuracy_status": "software_behavior_only" if development else (
            "measured_among_selected" if measured_accuracy else "unavailable"
        ),
        "score_is_calibrated": False,
        "inventory": {
            "records": len(fixtures), "execution_status": dict(Counter(f["execution_status"] for f in fixtures)),
            "independent_eligible": sum(_eligible_independent(f) for f in fixtures),
            "included_records": included_records, "included_spans": len(cases),
            "measured_spans": len(observations), "record_exclusions": dict(+exclusions),
            "prediction_exclusions": dict(+prediction_exclusions),
        },
        "provenance": provenance,
        "metrics": summary,
        "metric_definitions": METRIC_DEFINITIONS,
        "by_layout": _breakdown(cases, observations, "encoding", development),
        "by_source": _breakdown(cases, observations, "source", development),
        "observations": [
            {
                "fixture_id": row.case.fixture_id, "span_index": row.case.span_index, "outcome": row.outcome,
                "layout_label": row.case.encoding, "identified": row.identified, "route_correct": row.route_correct,
                "diagnostic_states": row.diagnostic_states, "backend_warning_codes": row.backend_warning_codes,
                "review_flags": row.review_flags,
            } for row in observations
        ],
        "timing": ({
            "environment_dependent": True, "setup_seconds": setup, "conversion_seconds": conversion,
            "conversion_seconds_per_span": conversion / len(cases) if cases else None,
            "spans_per_second": len(cases) / conversion if conversion else None,
            "fake_backend": development,
        } if timing and mode != "independent" and cases else None),
        "limits": {
            "max_text_code_points": MAX_TEXT, "max_edit_cells": MAX_EDIT_CELLS,
            "max_run_edit_cells_per_metric": MAX_RUN_EDIT_CELLS,
            "comparison": "exact raw code points; WER uses str.split(); no Unicode normalization",
            "correlated_backends": "Agreement and mapping-derived references are not independent ground truth.",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("development", "independent", "real"), default="development")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--predictions", type=Path)
    parser.add_argument("--allow-real-backend", action="store_true")
    parser.add_argument("--kle-bundle", type=Path)
    parser.add_argument("--timing", action="store_true")
    args = parser.parse_args()
    try:
        manifest, manifest_hash = _read_json(args.manifest)
        predictions, predictions_hash = _read_json(args.predictions) if args.predictions else (None, None)
        report = benchmark(
            manifest, mode=args.mode, predictions=predictions, allow_real_backend=args.allow_real_backend,
            kle_bundle=args.kle_bundle, timing=args.timing,
        )
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5,
        )
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, timeout=5,
        )
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"benchmark error: {exc}", file=sys.stderr)
        return 2
    report.update(
        source_revision=revision.stdout.strip() if revision.returncode == 0 else None,
        source_worktree_dirty=bool(status.stdout) if status.returncode == 0 else None,
        python_version=platform.python_version(), manifest_sha256=manifest_hash,
        predictions_sha256=predictions_hash,
    )
    print(json.dumps(report, ensure_ascii=True, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
