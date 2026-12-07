"""Deterministic reference contract tests with the real conversion pipeline."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path

from backend.app.converters import (
    CandidateGenerationConfig,
    ClassifiedPage,
    ClassifiedSpan,
    ConversionEngine,
    HandoffRoute,
    OrderedSpanInput,
    PageHandoff,
    ScoringConfig,
    SelectionConfig,
    SelectionOutcome,
    SpanConversionRequest,
    ValidationStatus,
    handoff_page,
)
from backend.app.converters.schemas import (
    AdapterConversionStatus,
    AdapterDiagnostic,
    AdapterDiagnosticKind,
    AdapterWarning,
    ConversionError,
    DiagnosticSource,
    InitializationStatus,
    WarningScope,
)
from backend.tests.test_candidate_generator import FakeSpanConverter


def _source(
    span_id: str, text: object, span_class: object, *, recommendation: object = None,
    metadata: object = None, font: object = None, hints: object = None,
    context_hints: object = None, bbox=None, options=None,
) -> ClassifiedSpan:
    request = SpanConversionRequest(text, font, hints, context_hints, options)
    return ClassifiedSpan(OrderedSpanInput(span_id, request, bbox), span_class, recommendation, metadata)


def _legacy(span_id: str = "legacy", text: object = "LegacyA", **kwargs) -> ClassifiedSpan:
    return _source(span_id, text, "legacy_encoded", font="Nudi 01 e", **kwargs)


def _engine(*converters, budget: int = 8, scoring=None, selection=None) -> ConversionEngine:
    return ConversionEngine(
        converters,
        generation_config=CandidateGenerationConfig(
            frozenset(converter.converter_id for converter in converters), budget,
        ),
        scoring_config=scoring, selection_config=selection,
    )


class ClassificationHandoffTests(unittest.TestCase):
    def test_mixed_page_preserves_exact_order_coordinates_and_evidence(self) -> None:
        fake = FakeSpanConverter("fake")
        fake.initialize()
        bbox = (10, 40.25, 0, 1)
        font = {"font_name": "ABCDEF+Nudi 01 e", "has_tounicode": False, "vendor": "raw metadata"}
        classification = {"reason": "per-span legacy evidence"}
        raw_legacy = " LegacyA "
        raw_kannada = "\tಕನ್ನಡ\r\n"
        english = " Café 2025, 1,203.50. "
        another_script = "\u6f22\u5b57"
        original = (
            _source(" z ", raw_kannada, "clean_unicode", recommendation="preserve_and_validate"),
            _source("a", raw_legacy, "legacy_encoded", recommendation="convert",
                    font=font, metadata=classification, bbox=bbox),
            _source("b", english, "non_kannada", font="UnknownFamily"),
            _source("c", another_script, "non_kannada"),
            _source("d", "Unicode Latin", "clean_unicode"),
        )
        page = ClassifiedPage(original, "mixed", "document-1", 7, {"page_evidence": "mixed scripts"})
        engine = _engine(fake)
        result = handoff_page(engine, page)
        self.assertEqual(result, handoff_page(engine, page))
        self.assertIs(result.source, page)
        self.assertEqual((result.source.document_id, result.source.page_number), ("document-1", 7))
        self.assertEqual(tuple(span.source.span.span_id for span in result.spans), (" z ", "a", "b", "c", "d"))
        self.assertEqual(
            tuple(span.route for span in result.spans),
            (HandoffRoute.PRESERVE, HandoffRoute.ENGINE, HandoffRoute.PRESERVE, HandoffRoute.PRESERVE,
             HandoffRoute.PRESERVE),
        )
        for original_span, handoff in zip(original, result.spans, strict=True):
            self.assertIs(handoff.source, original_span)
            self.assertIs(handoff.original_text, original_span.span.request.raw_text)
        selected = result.spans[1]
        self.assertIs(selected.source.span.bbox, bbox)
        self.assertIs(selected.source.span.request.font_metadata, font)
        self.assertIs(selected.source.classification_metadata, classification)
        self.assertEqual([request.raw_text for request in fake.requests], [raw_legacy, raw_legacy])
        self.assertEqual(fake.initialize_calls, 1)
        self.assertTrue(result.spans[0].advisory.validation_recommended)
        self.assertFalse(result.spans[2].advisory.validation_recommended)
        self.assertFalse(result.spans[4].advisory.validation_recommended)
        self.assertEqual(selected.provisional_text, "ಕನ್ನಡ")
        self.assertIs(selected.selection.outcome, SelectionOutcome.SELECTED)
        self.assertIs(
            selected.selection.selected_group.representative.candidate,
            selected.selection.scoring_result.generation_result.candidates[0],
        )
        self.assertIsNone(selected.validation_status)
        self.assertFalse(result.ocr_recommended)

    def test_missing_uncertain_conflicting_and_malformed_routes_never_call_adapter(self) -> None:
        fake = FakeSpanConverter("fake")
        engine = _engine(fake)
        cases = (
            (None, _legacy(), "missing_or_invalid_classification"),
            ({"page": "legacy_encoded"}, _legacy(), "missing_or_invalid_classification"),
            ("mixed", _source("missing", "AB", None, font="Nudi 01 e"), "missing_or_invalid_classification"),
            ("mixed", _source("bad", "AB", [], hints="nudi"), "missing_or_invalid_classification"),
            ("uncertain", _legacy(), "uncertain_classification"),
            ("mixed", _source("uncertain", "AB", "uncertain", hints="nudi"), "uncertain_classification"),
            ("clean_unicode", _legacy(), "conflicting_or_invalid_classification_routing"),
            ("legacy_encoded", _legacy(recommendation="preserve_and_validate"), "conflicting_or_invalid_classification_routing"),
            ("mixed", _legacy(recommendation={}), "conflicting_or_invalid_classification_routing"),
            ("mixed", _source("contradiction", "English", "non_kannada", recommendation="convert"),
             "conflicting_or_invalid_classification_routing"),
            ("mixed", _source("hint-conflict", "English", "non_kannada", hints="nudi"),
             "classification_conflicts_with_text_or_font_evidence"),
            ("clean_unicode", _source("font-conflict", "ಕನ್ನಡ", "clean_unicode", font="Nudi 01 e"),
             "classification_conflicts_with_text_or_font_evidence"),
            ("mixed", _source("script-conflict", "ಕನ್ನಡ", "non_kannada"),
             "kannada_text_conflicts_with_non_kannada_classification"),
            ("mixed", _source("malformed-font", "English", "non_kannada", font=[]),
             "classification_conflicts_with_text_or_font_evidence"),
            ("mixed", _source("native-map", "Legacy", "legacy_encoded",
                              font={"font_name": "Nudi 01 e", "has_tounicode": True}),
             "tounicode_conflicts_with_legacy_classification"),
            ("mixed", _source("invalid-map", "Legacy", "legacy_encoded",
                              font={"font_name": "Nudi 01 e", "has_tounicode": "yes"}),
             "malformed_tounicode_flag"),
            ("mixed", _legacy(recommendation="manual_review"), "manual_review"),
        )
        for page_class, source, reason in cases:
            with self.subTest(reason=reason):
                result = handoff_page(engine, ClassifiedPage((source,), page_class)).spans[0]
                self.assertIs(result.route, HandoffRoute.REVIEW)
                self.assertIsNone(result.selection)
                self.assertIs(result.original_text, source.span.request.raw_text)
                self.assertTrue(result.advisory.manual_review_required)
                self.assertIn(reason, result.advisory.reasons)
        self.assertEqual(fake.requests, [])
        self.assertEqual(fake.initialize_calls, 0)

    def test_engine_abstention_distinguishes_unknown_unsupported_and_malformed_encoding(self) -> None:
        fake = FakeSpanConverter("fake")
        sources = (
            _source("missing-evidence", "AB", "legacy_encoded"),
            _source("unknown-layout", "café", "legacy_encoded"),
            _source("unsupported-layout", "AB", "legacy_encoded", font="Shree-Kan-0851"),
            _legacy("conflicting-hints", hints="akruti"),
            _legacy("bad-font-form", hints=[42]),
            _legacy("malformed-non-ascii-hint", context_hints="nudi\u2603"),
            _legacy("incompatible-cp1252", "AB\u2603"),
            _legacy("mixed-single-span", "ಕನ್ನಡ Legacy"),
            _source("baraha-alias", "Legacy", "legacy_encoded", hints="baraha"),
        )
        results = handoff_page(_engine(fake), ClassifiedPage(sources, "legacy_encoded")).spans
        self.assertEqual(
            [item.selection.outcome for item in results],
            [
                SelectionOutcome.PRESERVED_INPUT, SelectionOutcome.ABSTAINED_UNKNOWN_LAYOUT,
                SelectionOutcome.ABSTAINED_UNSUPPORTED_LAYOUT,
                *([SelectionOutcome.ABSTAINED_DETECTION_UNCERTAIN] * 6),
            ],
        )
        self.assertIn("legacy_layout_not_established", results[0].advisory.reasons)
        self.assertIn("malformed_or_unrecognized_metadata", results[5].advisory.reasons)
        self.assertIn("text_incompatible_with_cp1252_adapters", results[6].advisory.reasons)
        self.assertTrue(all(item.advisory.manual_review_required and item.provisional_text is None for item in results))
        self.assertEqual(fake.requests, [])

    def test_scanned_corrupted_and_invalid_spans_are_advisory_only(self) -> None:
        fake = FakeSpanConverter("fake")
        engine = _engine(fake)
        empty_scan = handoff_page(engine, ClassifiedPage((), "scanned", "scan", 1))
        self.assertTrue(empty_scan.ocr_recommended)
        self.assertTrue(empty_scan.manual_review_required)
        self.assertEqual(empty_scan.spans, ())
        for page_class, source in (
            ("scanned", _legacy()),
            ("corrupted_unicode", _legacy()),
            ("mixed", _source("corrupted", "\ufffd", "corrupted_unicode")),
            ("mixed", _source("raster", "", "scanned")),
            ("mixed", _legacy(recommendation="ocr_fallback")),
            ("mixed", _legacy(recommendation="validate_or_ocr")),
            ("clean_unicode", _source("replacement", "ಕನ್ನಡ\ufffd", "clean_unicode")),
        ):
            with self.subTest(page_class=page_class, source=source):
                page = handoff_page(engine, ClassifiedPage((source,), page_class))
                self.assertIs(page.spans[0].route, HandoffRoute.OCR)
                self.assertTrue(page.ocr_recommended)
                self.assertIs(page.spans[0].original_text, source.span.request.raw_text)
                self.assertIsNone(page.spans[0].selection)
        invalid = _legacy(text=b"bytes")
        result = handoff_page(engine, ClassifiedPage((invalid,), "legacy_encoded")).spans[0]
        self.assertIs(result.route, HandoffRoute.INVALID_INPUT)
        self.assertIsNone(result.original_text)
        self.assertIs(result.source.span.request.raw_text, invalid.span.request.raw_text)
        self.assertTrue(result.advisory.manual_review_required)
        self.assertFalse(result.advisory.ocr_recommended)
        self.assertEqual(fake.requests, [])

    def test_validation_is_explicit_and_never_approves_or_replaces_source(self) -> None:
        fake = FakeSpanConverter("fake")
        source = _legacy()
        engine = _engine(fake)
        page = ClassifiedPage((source,), "legacy_encoded")
        selected = handoff_page(engine, page).spans[0]
        self.assertTrue(selected.advisory.validation_recommended)
        self.assertIsNone(selected.validation_status)
        for status in ValidationStatus:
            with self.subTest(status=status):
                forwarded = selected.with_validation(status)
                self.assertIs(forwarded.validation_status, status)
                self.assertIs(forwarded.selection, selected.selection)
                self.assertIs(forwarded.original_text, selected.original_text)
                self.assertEqual(forwarded.provisional_text, selected.provisional_text)
                self.assertEqual(forwarded.advisory.manual_review_required, status is not ValidationStatus.PASSED)
                self.assertFalse(forwarded.advisory.ocr_recommended)
        disabled = handoff_page(ConversionEngine((fake,)), page).spans[0]
        self.assertIs(disabled.selection.outcome, SelectionOutcome.NO_CANDIDATES)
        with self.assertRaises(ValueError):
            disabled.with_validation(ValidationStatus.PASSED)
        with self.assertRaises(TypeError):
            selected.with_validation("passed")
        self.assertEqual(len(fake.requests), 1)

    def test_ready_default_allowlist_and_batch_preflight_remain_engine_owned(self) -> None:
        ready = FakeSpanConverter("ready")
        not_ready = FakeSpanConverter(
            "not-ready", init_status=InitializationStatus.UNINITIALIZED, integrity_verified=None,
        )
        source = _legacy()
        page = ClassifiedPage((source,), "legacy_encoded")
        for engine, reason in (
            (ConversionEngine((ready,)), "converter_not_enabled"),
            (_engine(not_ready), "converter_not_initialized"),
        ):
            result = handoff_page(engine, page).spans[0]
            self.assertIs(result.selection.outcome, SelectionOutcome.NO_CANDIDATES)
            self.assertEqual(result.selection.scoring_result.generation_result.skipped_attempts[0].reason_code, reason)
            self.assertTrue(result.advisory.ocr_recommended)
        late = _legacy("malformed-options", options={"unknown-id": {}})
        with self.assertRaises(ValueError):
            handoff_page(_engine(ready), ClassifiedPage((source, late), "mixed"))
        with self.assertRaises(ValueError):
            ClassifiedPage((source, source), "mixed")
        self.assertEqual(ready.requests + not_ready.requests, [])
        self.assertEqual(ready.initialize_calls + not_ready.initialize_calls, 0)

    def test_candidate_alternatives_and_review_provenance_survive_handoff(self) -> None:
        warning = AdapterWarning("synthetic_limit", "Synthetic capability.", WarningScope.BACKEND_CAPABILITY)
        malformed = AdapterDiagnostic(AdapterDiagnosticKind.MALFORMED_OUTPUT, DiagnosticSource.BACKEND)
        adapter_calls = []

        def reply(fake, request):
            adapter_calls.append(fake.converter_id)
            base = reply_base.convert(request)
            if fake.converter_id == "failed":
                return replace(
                    base, converter_id=fake.converter_id, recovered_text=None,
                    status=AdapterConversionStatus.CONVERSION_FAILED, error=ConversionError("fake_failure", "failed"),
                )
            if fake.converter_id == "empty":
                diagnostic = AdapterDiagnostic(AdapterDiagnosticKind.EMPTY_OUTPUT_FOR_NONEMPTY_INPUT, DiagnosticSource.ADAPTER)
                return replace(
                    base, converter_id=fake.converter_id, recovered_text="",
                    status=AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS, adapter_diagnostics=(diagnostic,),
                )
            if fake.converter_id == "partial":
                return replace(
                    base, converter_id=fake.converter_id, status=AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS,
                    unknown_glyphs=None, malformed_output=(malformed,), warnings=(warning,),
                )
            return replace(
                base, converter_id=fake.converter_id,
                recovered_text="ಗಣಕ" if fake.converter_id == "alternative" else "ಕನ್ನಡ",
            )

        reply_base = FakeSpanConverter("base")
        ids = ("failed", "empty", "full", "partial", "alternative", "over-budget")
        engine = _engine(
            *(FakeSpanConverter(name, response_factory=reply) for name in ids),
            budget=5,
            scoring=ScoringConfig(
                kannada_composition_weight=1.0, structural_validity_weight=0, residual_legacy_weight=0,
                adapter_diagnostics_weight=0, length_ratio_weight=0, content_preservation_weight=0,
                evidence_consistency_weight=0,
            ),
            selection=SelectionConfig(ambiguity_margin=0),
        )
        source = _legacy()
        result = handoff_page(engine, ClassifiedPage((source,), "legacy_encoded")).spans[0]
        selection = result.selection
        self.assertEqual(adapter_calls, list(ids[:-1]))
        self.assertIs(selection.outcome, SelectionOutcome.ABSTAINED_AMBIGUOUS_CANDIDATES)
        self.assertEqual([group.recovered_text for group in selection.ranked_groups], ["ಕನ್ನಡ", "ಗಣಕ"])
        group = selection.ranked_groups[0]
        self.assertEqual([score.candidate.converter_id for score in group.members], ["full", "partial"])
        self.assertEqual(group.group_score, 1.0)
        self.assertIs(group.representative, group.members[0])
        partial = group.members[1]
        self.assertEqual(partial.metrics.unknown_glyphs_state.value, "unavailable")
        self.assertEqual(partial.metrics.malformed_output_state.value, "reported_issues")
        self.assertIs(partial.candidate.result.warnings[0], warning)
        self.assertEqual(group.members[0].metrics.unknown_glyphs_state.value, "reported_empty")
        self.assertIn("empty_recovery_for_substantive_input", selection.ineligible_candidates[0].ineligibility_reasons)
        generation = selection.scoring_result.generation_result
        failure = generation.failed_attempts[0]
        self.assertIs(failure.error, failure.result.error)
        self.assertEqual(generation.skipped_attempts[0].reason_code, "attempt_budget_exceeded")
        self.assertTrue(result.advisory.manual_review_required)
        self.assertIn("exact_tie_distinct_outputs", result.advisory.reasons)
        self.assertIs(result.original_text, source.span.request.raw_text)
        self.assertIsNone(result.provisional_text)
        self.assertFalse(selection.score_is_calibrated)

    def test_metadata_envelopes_reject_mismatched_handoffs(self) -> None:
        source = _source("id", "English", "non_kannada")
        page = ClassifiedPage((source,), "clean_unicode")
        result = handoff_page(ConversionEngine(), page)
        with self.assertRaises(ValueError):
            PageHandoff(page, ())
        with self.assertRaises(ValueError):
            ClassifiedPage((source,), "clean_unicode", page_number=0)
        with self.assertRaises(TypeError):
            ClassifiedPage([source])
        with self.assertRaises(TypeError):
            handoff_page(ConversionEngine(), None)
        self.assertIs(result.spans[0].source, source)

    def test_reference_examples_execute_and_report_synthetic_results(self) -> None:
        root = Path(__file__).resolve().parents[2]
        run = subprocess.run(
            [sys.executable, "-B", "scripts/demo_conversion_handoff.py"], cwd=root,
            capture_output=True, check=True, timeout=15,
        )
        rows = {row["case"]: row for row in map(json.loads, run.stdout.decode("utf-8").splitlines())}
        self.assertEqual(set(rows), {"unicode", "legacy", "mixed", "missing", "scanned", "uncertain", "invalid", "failure"})
        self.assertTrue(all(row["synthetic"] for row in rows.values()))
        self.assertTrue(rows["scanned"]["ocr_recommended"])
        self.assertEqual(rows["unicode"]["spans"][0]["original_text"], " ಕನ್ನಡ\r\n")
        self.assertEqual(rows["legacy"]["spans"][0]["engine_outcome"], "selected")
        self.assertEqual(rows["legacy"]["spans"][0]["validation_status"], "unavailable")
        self.assertEqual(rows["failure"]["spans"][0]["failures"][0]["reason"], "synthetic_failure")
