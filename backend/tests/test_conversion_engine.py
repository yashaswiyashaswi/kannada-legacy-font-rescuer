"""Exercise the unified engine through the real generation, scoring and selection stages."""

from __future__ import annotations

import unittest
from dataclasses import FrozenInstanceError, replace
from unittest.mock import patch

from backend.app.converters import (
    AdvisoryRecommendations,
    BoundingBox,
    CandidateGenerationConfig,
    CandidateScorer,
    ConversionEngine,
    GenerationDisposition,
    OrderedSpanInput,
    OrderedSpanResult,
    ScoringConfig,
    SelectionConfig,
    SelectionOutcome,
    SpanConversionRequest,
)
from backend.app.converters.schemas import (
    AdapterConversionStatus,
    AdapterWarning,
    ConversionError,
    InitializationError,
    InitializationStatus,
    WarningScope,
)
from backend.tests.test_candidate_generator import FakeSpanConverter


def _legacy(text: str = "LegacyA", **kwargs) -> SpanConversionRequest:
    return SpanConversionRequest(text, font_metadata="Nudi 01 e", **kwargs)


def _engine(*converters, enabled=None, budget=8, scoring=None, selection=None) -> ConversionEngine:
    ids = tuple(converter.converter_id for converter in converters) if enabled is None else enabled
    return ConversionEngine(
        converters,
        generation_config=CandidateGenerationConfig(frozenset(ids), budget),
        scoring_config=scoring,
        selection_config=selection,
    )


def _weights(**overrides) -> ScoringConfig:
    return ScoringConfig(**(dict.fromkeys(ScoringConfig.__dataclass_fields__, 0.0) | overrides))


class RecordingConverter(FakeSpanConverter):
    def __init__(self, converter_id, transform=None, **kwargs):
        super().__init__(converter_id, **kwargs)
        self.transform = transform
        self.responses = []

    def convert(self, request):
        result = super().convert(request)
        if self.transform is not None:
            result = self.transform(request, result)
        self.responses.append(result)
        return result


class SpanConversionEngineTests(unittest.TestCase):
    def test_defaults_and_caller_owned_lifecycle(self):
        empty = ConversionEngine().convert_span(_legacy())
        self.assertIs(empty.outcome, SelectionOutcome.NO_CANDIDATES)
        self.assertEqual(
            empty.scoring_result.generation_result.skipped_attempts[0].reason_code,
            "no_supporting_registered_converter",
        )
        disabled = FakeSpanConverter("ascii2unicode-knconverter")
        default = ConversionEngine((disabled,)).convert_span(_legacy())
        self.assertIs(default.outcome, SelectionOutcome.NO_CANDIDATES)
        uninitialized = FakeSpanConverter(
            "uninitialized", init_status=InitializationStatus.UNINITIALIZED, integrity_verified=None
        )
        unavailable_error = InitializationError("unavailable", "Fake backend unavailable")
        unavailable = FakeSpanConverter(
            "unavailable",
            init_status=InitializationStatus.UNAVAILABLE,
            init_error=unavailable_error,
            integrity_verified=None,
        )
        engine = _engine(uninitialized, unavailable, disabled, enabled=("uninitialized", "unavailable"))
        generation = engine.convert_span(_legacy()).scoring_result.generation_result
        self.assertEqual(
            tuple(item.reason_code for item in generation.skipped_attempts),
            ("converter_not_initialized", "converter_unavailable", "converter_not_enabled"),
        )
        self.assertIs(generation.skipped_attempts[1].initialization_error, unavailable_error)
        for converter in (disabled, uninitialized, unavailable):
            self.assertEqual(converter.initialize_calls, 0)
            self.assertEqual(converter.requests, [])

    def test_forwarding_borrowed_metadata_and_option_snapshot(self):
        metadata = {"font_name": "Unknown", "encoding_name": ["akruti"]}
        explicit = ["akruti"]
        inherited = ["akruti"]
        options = {"nested": {"values": ["initial"]}, "flag": False}

        def mutate_original(request, result):
            options["nested"]["values"].append("during callback")
            options["flag"] = False
            self.assertEqual(request.options["nested"]["values"], ("initial", "before call"))
            self.assertIs(request.options["flag"], True)
            with self.assertRaises(TypeError):
                request.options["nested"]["values"] = ()
            return result

        fake = RecordingConverter("fake", mutate_original)
        request = SpanConversionRequest(" \tLegacy\r\n", metadata, explicit, inherited, {"fake": options})
        with self.assertRaises(FrozenInstanceError):
            request.raw_text = "changed"
        metadata["font_name"] = "Nudi 01 e"
        metadata["encoding_name"][0] = explicit[0] = inherited[0] = "nudi"
        options["nested"]["values"].append("before call")
        options["flag"] = True
        fake.initialize()
        result = _engine(fake, scoring=_weights(kannada_composition_weight=1.0)).convert_span(request)
        scored = result.scoring_result
        generation = scored.generation_result
        self.assertIs(result.outcome, SelectionOutcome.SELECTED)
        self.assertEqual(result.selected_text, "ಕನ್ನಡ")
        self.assertIs(result.preserved_text, request.raw_text)
        self.assertIs(fake.requests[0].raw_text, request.raw_text)
        self.assertEqual(fake.requests[0].encoding, "nudi")
        self.assertEqual(fake.initialize_calls, 1)
        self.assertIs(generation.candidates[0].result, fake.responses[0])
        self.assertIs(scored.candidate_scores[0].candidate, generation.candidates[0])
        self.assertIs(result.selected_group.representative, scored.candidate_scores[0])
        self.assertIn(("flag", True), fake.responses[0].effective_options)
        self.assertTrue(any(item.source == "explicit_encoding_hint" for item in generation.detection.evidence))
        self.assertEqual(
            sum(item.source == "metadata_encoding_hint" for item in generation.detection.evidence), 2
        )
        self.assertFalse(scored.score_is_calibrated)
        self.assertFalse(result.score_is_calibrated)

    def test_preservation_and_non_candidate_routing(self):
        fake = FakeSpanConverter("fake")
        engine = _engine(fake)
        for raw, metadata, validation in (
            ("ಕನ್ನಡ ಪಠ್ಯ, 2025.", None, True),
            (" English 42\r\n", None, False),
            ("\u0915", "Unicode Font", False),
            ("", None, False),
            (" \t\r\n", None, False),
        ):
            with self.subTest(raw=raw):
                result = engine.convert_span(SpanConversionRequest(raw, metadata))
                self.assertIs(result.outcome, SelectionOutcome.PRESERVED_INPUT)
                self.assertIs(result.preserved_text, raw)
                self.assertIsNone(result.selected_text)
                self.assertEqual(result.advisory.validation_recommended, validation)
                self.assertFalse(result.advisory.ocr_recommended)
                self.assertFalse(result.advisory.manual_review_required)
                self.assertEqual(result.scoring_result.candidate_scores, ())
                self.assertEqual(
                    result.scoring_result.generation_result.warnings[0].code,
                    "preserve_routing_evidence_only",
                )

        cases = (
            (SpanConversionRequest("Legacy", font_metadata=[]), "malformed_or_unrecognized_metadata"),
            (SpanConversionRequest("Legacy", encoding_hint=[42]), "malformed_or_unrecognized_metadata"),
            (_legacy(encoding_hint="akruti"), "conflicting_layout_evidence"),
            (_legacy("ಕನ್ನಡ Legacy"), "mixed_unicode_and_legacy_indicators"),
            (_legacy("Legacy \u2603"), "text_incompatible_with_cp1252_adapters"),
        )
        for request, reason in cases:
            with self.subTest(reason=reason):
                result = engine.convert_span(request)
                self.assertIs(result.outcome, SelectionOutcome.ABSTAINED_DETECTION_UNCERTAIN)
                self.assertEqual(result.scoring_result.generation_result.detection.reason_codes, (reason,))
                self.assertIs(result.preserved_text, request.raw_text)
                self.assertTrue(result.advisory.ocr_recommended)
                self.assertTrue(result.advisory.manual_review_required)
        for request, expected in (
            (SpanConversionRequest("Legacy", "Shree-Kan-0851"), SelectionOutcome.ABSTAINED_UNSUPPORTED_LAYOUT),
            (SpanConversionRequest("caf\u00e9"), SelectionOutcome.ABSTAINED_UNKNOWN_LAYOUT),
        ):
            with self.subTest(outcome=expected):
                result = engine.convert_span(request)
                self.assertIs(result.outcome, expected)
                self.assertIs(result.preserved_text, request.raw_text)
                self.assertIsNone(result.selected_text)
        self.assertEqual(fake.requests, [])

    def test_invalid_envelopes_options_and_configuration(self):
        fake = FakeSpanConverter("fake")
        engine = _engine(fake)
        for value in (None, "text", object()):
            with self.subTest(value=value), self.assertRaises(TypeError):
                engine.convert_span(value)
        result = engine.convert_span(SpanConversionRequest(b"not text"))
        self.assertIs(result.outcome, SelectionOutcome.INVALID_INPUT)
        self.assertIs(result.scoring_result.generation_result.disposition, GenerationDisposition.INVALID_INPUT)
        self.assertEqual(result.advisory, AdvisoryRecommendations(False, False, True, ("invalid_input",)))
        self.assertIsNone(result.preserved_text)
        self.assertIsNone(result.selected_text)
        for options in ("bad", {"unknown": {}}, {"fake": []}, {"fake": {5: 1}}, {"fake": {"bad": object()}}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                engine.convert_span(SpanConversionRequest(None, converter_options=options))
        for kwargs in (
            {"generation_config": object()},
            {"generation_config": CandidateGenerationConfig(frozenset({"unknown"}))},
            {"scoring_config": object()},
            {"selection_config": object()},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                ConversionEngine((fake,), **kwargs)
        for config, kwargs in (
            (CandidateGenerationConfig, {"max_attempts_per_span": 0}),
            (ScoringConfig, {"kannada_composition_weight": -1.0}),
            (SelectionConfig, {"ambiguity_margin": 1.1}),
        ):
            with self.subTest(config=config), self.assertRaises(ValueError):
                config(**kwargs)
        self.assertEqual(fake.requests, [])
        self.assertEqual(fake.initialize_calls, 0)

    def test_attempt_order_budget_and_failure_provenance(self):
        events = []
        failure_error = ConversionError("unsupported_option", "Fake rejected adapter-specific options")

        def fail(req, response):
            events.append("failed")
            return replace(
                response, status=AdapterConversionStatus.INVALID_INPUT, recovered_text=None,
                unknown_glyphs=None, malformed_output=None, error=failure_error,
            )

        def raise_during_conversion(req, response):
            events.append("raising")
            raise RuntimeError("fake adapter failure")

        def mismatch(req, response):
            events.append("mismatch")
            return replace(response, original_text="wrong source")

        def succeed(req, response):
            events.append("selected")
            return response

        failed = RecordingConverter("failed", fail)
        raising = RecordingConverter("raising", raise_during_conversion)
        mismatched = RecordingConverter("mismatch", mismatch)
        selected = RecordingConverter("selected", succeed)
        budget_skip = FakeSpanConverter("budget")
        disabled = FakeSpanConverter("disabled")
        engine = _engine(
            disabled, failed, raising, mismatched, selected, budget_skip,
            enabled=("failed", "raising", "mismatch", "selected", "budget"), budget=4,
        )
        result = engine.convert_span(_legacy())
        self.assertIs(result.outcome, SelectionOutcome.SELECTED)
        self.assertEqual(events, ["failed", "raising", "mismatch", "selected"])
        generation = result.scoring_result.generation_result
        self.assertIs(generation.failed_attempts[0].result, failed.responses[0])
        self.assertIs(generation.failed_attempts[0].error, failure_error)
        self.assertEqual(generation.failed_attempts[1].error.code, "adapter_execution_exception")
        self.assertIsNone(generation.failed_attempts[1].result)
        self.assertEqual(generation.failed_attempts[2].error.code, "adapter_response_mismatch")
        self.assertIn("original_text", generation.failed_attempts[2].error.message)
        self.assertEqual(
            tuple(item.reason_code for item in generation.skipped_attempts),
            ("converter_not_enabled", "attempt_budget_exceeded"),
        )
        self.assertEqual(generation.warnings[0].code, "execution_success_not_linguistic_accuracy")
        self.assertEqual(budget_skip.requests, [])
        no_candidates = _engine(failed, raising).convert_span(_legacy())
        self.assertIs(no_candidates.outcome, SelectionOutcome.NO_CANDIDATES)
        self.assertTrue(no_candidates.advisory.ocr_recommended)
        self.assertEqual(len(no_candidates.scoring_result.generation_result.failed_attempts), 2)

    def test_selection_rejections_and_threshold_equality(self):
        bad = RecordingConverter("bad", lambda req, result: replace(result, recovered_text="Latin"))
        no_eligible = _engine(bad).convert_span(_legacy())
        self.assertIs(no_eligible.outcome, SelectionOutcome.NO_ELIGIBLE_CANDIDATES)
        self.assertIs(no_eligible.ineligible_candidates[0], no_eligible.scoring_result.candidate_scores[0])
        normal = FakeSpanConverter("normal")
        zero = _engine(
            normal, scoring=_weights(evidence_consistency_weight=1.0),
            selection=SelectionConfig(min_selection_score=0.0),
        ).convert_span(_legacy())
        self.assertIs(zero.outcome, SelectionOutcome.REJECTED_LOW_SCORE)
        self.assertEqual(zero.scoring_result.candidate_scores[0].applicable_weight_sum, 0.0)
        self.assertIn("no_applicable_scoring_evidence", zero.advisory.reasons)
        self.assertNotIn("top_group_below_min_selection_score", zero.advisory.reasons)

        # Preserve an exact fraction of the punctuation sequence for an exact 0.5 score.
        half = RecordingConverter("half", lambda req, result: replace(result, recovered_text="ಕನ್ನಡ."))
        scoring = _weights(content_preservation_weight=1.0)
        equal = _engine(half, scoring=scoring, selection=SelectionConfig(min_selection_score=0.5))
        low = _engine(half, scoring=scoring, selection=SelectionConfig(min_selection_score=0.51))
        request = _legacy("Legacy.,")
        accepted = equal.convert_span(request)
        rejected = low.convert_span(request)
        self.assertIs(accepted.outcome, SelectionOutcome.SELECTED)
        self.assertEqual(accepted.selected_group.group_score, 0.5)
        self.assertIs(rejected.outcome, SelectionOutcome.REJECTED_LOW_SCORE)
        self.assertIn("top_group_below_min_selection_score", rejected.advisory.reasons)
        self.assertIsNone(rejected.selected_text)
        self.assertEqual(rejected.preserved_text, request.raw_text)

    def test_distinct_group_ties_and_insufficient_margin(self):
        a = RecordingConverter("a", lambda req, result: replace(result, recovered_text="ಕನ್ನಡ.,"))
        b = RecordingConverter("b", lambda req, result: replace(result, recovered_text="ಕನಾಟಕ."))
        tie = _engine(
            a, b, scoring=_weights(adapter_diagnostics_weight=1.0),
            selection=SelectionConfig(ambiguity_margin=0.0),
        ).convert_span(_legacy("Legacy.,"))
        self.assertIs(tie.outcome, SelectionOutcome.ABSTAINED_AMBIGUOUS_CANDIDATES)
        self.assertIn("exact_tie_distinct_outputs", tie.advisory.reasons)
        close = _engine(
            a, b, scoring=_weights(content_preservation_weight=1.0),
            selection=SelectionConfig(ambiguity_margin=0.6),
        ).convert_span(_legacy("Legacy.,"))
        self.assertIs(close.outcome, SelectionOutcome.ABSTAINED_AMBIGUOUS_CANDIDATES)
        self.assertEqual(tuple(group.group_score for group in close.ranked_groups), (1.0, 0.5))
        self.assertIn("ambiguity_margin_not_met", close.advisory.reasons)
        self.assertTrue(close.advisory.ocr_recommended)

    def test_group_wide_review_and_information_preserve_candidate_identity(self):
        warning = AdapterWarning("fake_warning", "Synthetic warning", WarningScope.BACKEND_CAPABILITY)
        ready = RecordingConverter("ready")
        missing = RecordingConverter(
            "missing",
            lambda req, result: replace(
                result, status=AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE,
                unknown_glyphs=None, malformed_output=None, warnings=(warning,),
            ),
        )
        request = SpanConversionRequest("LegacyA", encoding_hint="nudi")
        scoring = _weights(kannada_composition_weight=1.0)
        informational = _engine(ready, scoring=scoring).convert_span(request)
        self.assertEqual(informational.advisory.reasons, ("info_warning:hint_without_registry_font_match(0:ready)",))
        self.assertFalse(informational.advisory.manual_review_required)
        result = _engine(ready, missing, scoring=scoring).convert_span(request)
        self.assertIs(result.outcome, SelectionOutcome.SELECTED)
        self.assertEqual(len(result.ranked_groups), 1)
        group = result.selected_group
        self.assertEqual(group.group_score, 1.0)
        self.assertIs(group.representative, group.members[0])
        self.assertIs(group.members[1], result.scoring_result.candidate_scores[1])
        self.assertIs(group.members[1].candidate.result, missing.responses[0])
        self.assertIs(group.members[1].candidate.result.warnings[0], warning)
        self.assertEqual(group.members[1].metrics.diagnostic_evidence_coverage, 0.0)
        self.assertTrue(result.advisory.manual_review_required)
        self.assertIn("review_flag:diagnostics_unavailable(1:missing)", result.advisory.reasons)
        self.assertIn("info_warning:hint_without_registry_font_match(0:ready,1:missing)", result.advisory.reasons)

    def test_internal_exception_propagates(self):
        engine = ConversionEngine()
        with patch.object(CandidateScorer, "score", side_effect=RuntimeError("unexpected scorer failure")):
            with self.assertRaisesRegex(RuntimeError, "unexpected scorer failure"):
                engine.convert_span(SpanConversionRequest("English"))


class OrderedSpanConversionTests(unittest.TestCase):
    def test_ordered_public_envelope_invariants(self):
        request = SpanConversionRequest(None)
        result = ConversionEngine().convert_span(request)
        self.assertIs(result.outcome, SelectionOutcome.INVALID_INPUT)
        for envelope, payload in ((OrderedSpanInput, request), (OrderedSpanResult, result)):
            for span_id, bbox, error in (
                (42, None, TypeError),
                ("", None, ValueError),
                (" \t", None, ValueError),
                ("span", [1, 2, 3, 4], TypeError),
                ("span", (1, 2, 3), ValueError),
                ("span", (1, 2, 3, 4, 5), ValueError),
                ("span", (True, 2, 3, 4), TypeError),
                ("span", (1, 2, 3, "4"), TypeError),
                ("span", (1, 2, 3, float("nan")), ValueError),
                ("span", (1, 2, 3, float("inf")), ValueError),
                ("span", (1, 2, 3, float("-inf")), ValueError),
            ):
                with self.subTest(envelope=envelope, span_id=span_id, bbox=bbox):
                    with self.assertRaises(error):
                        envelope(span_id, payload, bbox)
            with self.assertRaises(TypeError):
                envelope("span", None)

    def test_failed_batch_preflight_prevents_all_calls(self):
        fake = FakeSpanConverter("fake")
        engine = _engine(fake)
        first = OrderedSpanInput("first", _legacy())

        class UncheckedInput(OrderedSpanInput):
            # Exercise runtime batch validation even when a subtype skipped construction checks.
            def __post_init__(self):
                pass

        self.assertEqual(engine.convert_spans(()), ())
        for spans, error in (
            ([first], TypeError),
            ((first, object()), TypeError),
            ((first, UncheckedInput("second", None)), TypeError),
            ((first, UncheckedInput(" ", _legacy())), ValueError),
            ((first, UncheckedInput("second", _legacy(), (1, False, 2, 3))), TypeError),
            ((first, OrderedSpanInput("first", _legacy())), ValueError),
            ((first, OrderedSpanInput("second", _legacy(converter_options={"unknown": {}}))), ValueError),
            ((first, OrderedSpanInput("second", SpanConversionRequest(None, converter_options="bad"))), ValueError),
        ):
            with self.subTest(error=error, spans=spans), self.assertRaises(error):
                engine.convert_spans(spans)
        self.assertEqual(fake.initialize_calls, 0)
        self.assertEqual(fake.requests, [])

    def test_all_options_snapshotted_before_dispatch_in_input_order(self):
        events = []
        later_options = {"nested": {"values": ["original"]}}

        def observe_options(request, response):
            events.append(request.raw_text)
            if request.raw_text == "Legacy first":
                later_options["nested"]["values"].append("modified during first attempt")
                self.assertEqual(request.options["nested"]["values"], ("first",))
            else:
                self.assertEqual(request.options["nested"]["values"], ("original",))
            return response

        fake = RecordingConverter("fake", observe_options)
        unused = FakeSpanConverter("unused")
        bbox: BoundingBox = (9, -0.0, -4, 2.5)
        spans = (
            OrderedSpanInput(
                " span ", _legacy("Legacy first", converter_options={"fake": {"nested": {"values": ["first"]}}}), bbox
            ),
            OrderedSpanInput("span", _legacy("Legacy second", converter_options={"fake": later_options})),
        )
        results = _engine(fake, unused, budget=1).convert_spans(spans)
        self.assertEqual(tuple(result.span_id for result in results), (" span ", "span"))
        self.assertEqual(events, ["Legacy first", "Legacy second"])
        self.assertEqual([req.raw_text for req in fake.requests], events)
        self.assertEqual(later_options["nested"]["values"], ["original", "modified during first attempt"])
        self.assertEqual(unused.requests, [])
        self.assertIs(results[0].bbox, bbox)
        self.assertEqual(tuple(type(item) for item in results[0].bbox), (int, float, int, float))
        self.assertIsNone(results[1].bbox)
        for span, result, response in zip(spans, results, fake.responses, strict=True):
            self.assertIs(result.selection.outcome, SelectionOutcome.SELECTED)
            self.assertEqual(result.selection.preserved_text, span.request.raw_text)
            self.assertIs(result.selection.selected_group.representative.candidate.result, response)
            skipped = result.selection.scoring_result.generation_result.skipped_attempts
            self.assertEqual((skipped[0].converter_id, skipped[0].reason_code), ("unused", "attempt_budget_exceeded"))

    def test_mixed_outcomes_keep_boundaries_and_do_not_inherit_inputs(self):
        fake = FakeSpanConverter("fake")
        spans = (
            OrderedSpanInput("selected", _legacy("Legacy A", converter_options={"fake": {"flag": True}})),
            OrderedSpanInput("preserved", SpanConversionRequest(" English\n")),
            OrderedSpanInput("invalid", SpanConversionRequest(12)),
            OrderedSpanInput("uncertain", _legacy("ಕನ್ನಡ Legacy")),
            OrderedSpanInput("selected-again", _legacy("Legacy B")),
        )
        results = _engine(fake).convert_spans(spans)
        self.assertIsInstance(results, tuple)
        self.assertEqual(tuple(result.span_id for result in results), tuple(span.span_id for span in spans))
        self.assertEqual(
            tuple(result.selection.outcome for result in results),
            (
                SelectionOutcome.SELECTED, SelectionOutcome.PRESERVED_INPUT, SelectionOutcome.INVALID_INPUT,
                SelectionOutcome.ABSTAINED_DETECTION_UNCERTAIN, SelectionOutcome.SELECTED,
            ),
        )
        self.assertEqual(
            tuple(result.selection.preserved_text for result in results),
            ("Legacy A", " English\n", None, "ಕನ್ನಡ Legacy", "Legacy B"),
        )
        self.assertEqual(
            tuple(result.selection.selected_text for result in results),
            ("ಕನ್ನಡ", None, None, None, "ಕನ್ನಡ"),
        )
        self.assertEqual([req.raw_text for req in fake.requests], ["Legacy A", "Legacy B"])
        self.assertEqual(dict(fake.requests[0].options), {"flag": True})
        self.assertEqual(dict(fake.requests[1].options), {})
        self.assertEqual(OrderedSpanResult.__slots__, ("span_id", "selection", "bbox"))

    def test_unexpected_exception_stops_dispatch_without_rolling_back_calls(self):
        fake = FakeSpanConverter("fake")
        spans = tuple(OrderedSpanInput(label, _legacy(f"Legacy {label}")) for label in ("first", "second", "third"))
        actual_score = CandidateScorer.score

        def score_or_fail(scorer, generation):
            if generation.original_text == "Legacy second":
                raise RuntimeError("unexpected internal failure")
            return actual_score(scorer, generation)

        with patch.object(CandidateScorer, "score", score_or_fail):
            with self.assertRaisesRegex(RuntimeError, "unexpected internal failure"):
                _engine(fake).convert_spans(spans)
        self.assertEqual([req.raw_text for req in fake.requests], ["Legacy first", "Legacy second"])
