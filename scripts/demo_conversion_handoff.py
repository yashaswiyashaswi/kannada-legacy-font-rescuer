#!/usr/bin/env python3
"""Run CE-10 reference handoffs with a project-authored synthetic adapter."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.converters import (
    CandidateGenerationConfig,
    ClassifiedPage,
    ClassifiedSpan,
    ConversionEngine,
    OrderedSpanInput,
    SpanConversionRequest,
    ValidationStatus,
    handoff_page,
)
from backend.app.converters.schemas import (
    AdapterConversionStatus,
    AdapterWarning,
    CanonicalEncoding,
    ConversionError,
    ConverterRequest,
    ConverterResult,
    InitializationResult,
    InitializationStatus,
    WarningScope,
)


class SyntheticAdapter:
    """Return fixed demonstration output, with no legacy mapping or external code."""

    converter_id = "synthetic-handoff-reference"
    backend_version = "1"
    backend_revision = "ce10-demo"
    supported_encodings = frozenset({CanonicalEncoding.NUDI})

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
        if self.initialization_result.status is not InitializationStatus.READY:
            raise RuntimeError("initialize the synthetic adapter explicitly before dispatch")
        failing = request.raw_text == "Synthetic failure"
        return ConverterResult(
            converter_id=self.converter_id,
            backend_version=self.backend_version,
            backend_revision=self.backend_revision,
            initialization_status=self.initialization_result.status,
            requested_encoding=request.encoding,
            resolved_encoding=CanonicalEncoding.NUDI,
            status=(
                AdapterConversionStatus.CONVERSION_FAILED
                if failing else AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE
            ),
            original_text=request.raw_text,
            recovered_text=None if failing else "ಕನ್ನಡ",
            effective_options=(),
            unknown_glyphs=None,
            malformed_output=None,
            adapter_diagnostics=(),
            warnings=(AdapterWarning("synthetic_only", "Synthetic reference adapter.", WarningScope.BACKEND_CAPABILITY),),
            error=ConversionError("synthetic_failure", "Deliberate demonstration failure.") if failing else None,
            integrity_verified=None,
        )


def _span(span_id: str, raw_text: object, span_class: str | None, *, font: str | None = None) -> ClassifiedSpan:
    return ClassifiedSpan(
        OrderedSpanInput(span_id, SpanConversionRequest(raw_text, font), (0, 10, 100, 25)),
        span_class,
        classification_metadata={"origin": "synthetic reference"},
    )


def main() -> None:
    adapter = SyntheticAdapter()
    adapter.initialize()
    engine = ConversionEngine(
        (adapter,), generation_config=CandidateGenerationConfig(frozenset({adapter.converter_id})),
    )
    clean = _span("unicode", " ಕನ್ನಡ\r\n", "clean_unicode")
    legacy = _span("legacy", "Synthetic legacy", "legacy_encoded", font="Nudi 01 e")
    cases = (
        ("unicode", ClassifiedPage((clean,), "clean_unicode", "demo", 1)),
        ("legacy", ClassifiedPage((legacy,), "legacy_encoded", "demo", 2)),
        ("mixed", ClassifiedPage((clean, legacy), "mixed", "demo", 3)),
        ("missing", ClassifiedPage((_span("missing", "AB", None),), "mixed", "demo", 4)),
        ("scanned", ClassifiedPage((), "scanned", "demo", 5)),
        ("uncertain", ClassifiedPage((_span("uncertain", "AB", "uncertain"),), "uncertain", "demo", 6)),
        ("invalid", ClassifiedPage((_span("invalid", None, "legacy_encoded"),), "legacy_encoded", "demo", 7)),
        ("failure", ClassifiedPage((
            _span("failure", "Synthetic failure", "legacy_encoded", font="Nudi 01 e"),
        ), "legacy_encoded", "demo", 8)),
    )
    for name, page in cases:
        result = handoff_page(engine, page)
        spans = []
        for span in result.spans:
            if span.provisional_text is not None:
                span = span.with_validation(ValidationStatus.UNAVAILABLE)
            selection = span.selection
            scoring = selection.scoring_result if selection is not None else None
            spans.append({
                "span_id": span.source.span.span_id,
                "bbox": span.source.span.bbox,
                "route": span.route,
                "original_text": span.original_text,
                "provisional_text": span.provisional_text,
                "validation_status": span.validation_status,
                "advisory": {
                    "validation": span.advisory.validation_recommended,
                    "ocr": span.advisory.ocr_recommended,
                    "manual_review": span.advisory.manual_review_required,
                    "reasons": span.advisory.reasons,
                },
                "engine_outcome": selection.outcome.value if selection is not None else None,
                "candidates": [
                    {
                        "id": item.candidate.converter_id,
                        "revision": item.candidate.result.backend_revision,
                        "layout": item.candidate.encoding.value,
                        "diagnostics": [item.metrics.unknown_glyphs_state.value, item.metrics.malformed_output_state.value],
                        "warning_codes": [warning.code for warning in item.candidate.result.warnings],
                    }
                    for item in scoring.candidate_scores
                ] if scoring is not None else [],
                "failures": [
                    {"id": item.converter_id, "reason": item.error.code}
                    for item in scoring.generation_result.failed_attempts
                ] if scoring is not None else [],
            })
        print(json.dumps({
            "synthetic": True, "case": name, "page_number": page.page_number,
            "ocr_recommended": result.ocr_recommended, "spans": spans,
        }))


if __name__ == "__main__":
    main()
