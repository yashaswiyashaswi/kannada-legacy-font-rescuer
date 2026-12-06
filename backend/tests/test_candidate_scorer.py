"""Deterministic unit and synthetic boundary tests for candidate scoring."""

from __future__ import annotations

import math
import unittest
from dataclasses import FrozenInstanceError

from backend.app.converters.candidate_generator import (
    CandidateGenerationConfig,
    CandidateGenerationResult,
    CandidateGenerator,
    GeneratedCandidate,
    GenerationDisposition,
)
from backend.app.converters.candidate_scorer import (
    CandidateScore,
    CandidateScorer,
    DiagnosticChannelState,
    MetricBreakdown,
    ScoringConfig,
    SpanScoringResult,
)
from backend.app.converters.encoding_detector import (
    BackendCapability,
    DetectionEvidence,
    DetectionOutcome,
    EncodingCandidate,
    EncodingDetectionResult,
    EncodingDetector,
)
from backend.app.converters.schemas import (
    AdapterConversionStatus,
    AdapterDiagnostic,
    AdapterDiagnosticKind,
    CanonicalEncoding,
    ConverterRequest,
    ConverterResult,
    DiagnosticPosition,
    DiagnosticPositionUnit,
    DiagnosticSource,
    InitializationResult,
    InitializationStatus,
)


class _ControlledConverter:
    """Minimal Converter stub for synthetic scoring tests."""

    def __init__(
        self,
        converter_id: str,
        *,
        supported_encodings: frozenset[CanonicalEncoding] = frozenset({CanonicalEncoding.NUDI}),
        response_factory=None,
    ) -> None:
        self.converter_id = converter_id
        self.backend_version = "1.0"
        self.backend_revision = "rev-test"
        self.supported_encodings = supported_encodings
        self._init = InitializationResult(
            converter_id=converter_id,
            backend_version=self.backend_version,
            backend_revision=self.backend_revision,
            status=InitializationStatus.READY,
            integrity_verified=True,
        )
        self._response_factory = response_factory

    @property
    def initialization_result(self) -> InitializationResult:
        return self._init

    def initialize(self) -> InitializationResult:
        return self._init

    def convert(self, request: ConverterRequest) -> ConverterResult:
        if self._response_factory is not None:
            return self._response_factory(self, request)
        return _make_converter_result(
            converter_id=self.converter_id,
            encoding=CanonicalEncoding(request.encoding),
            original_text=str(request.raw_text),
            recovered_text="ಕನ್ನಡ",
        )


def _make_converter_result(
    *,
    converter_id: str = "conv-a",
    encoding: CanonicalEncoding = CanonicalEncoding.NUDI,
    original_text: str = "legacy",
    recovered_text: str = "ಕನ್ನಡ",
    unknown_glyphs: tuple[AdapterDiagnostic, ...] | None = (),
    malformed_output: tuple[AdapterDiagnostic, ...] | None = (),
    adapter_diagnostics: tuple[AdapterDiagnostic, ...] = (),
    effective_options: tuple[tuple[str, bool | int | float | str | None], ...] = (),
) -> ConverterResult:
    if adapter_diagnostics or unknown_glyphs or malformed_output:
        status = AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS
    elif unknown_glyphs is None or malformed_output is None:
        status = AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE
    else:
        status = AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS
    return ConverterResult(
        converter_id=converter_id,
        backend_version="1.0",
        backend_revision="rev-test",
        initialization_status=InitializationStatus.READY,
        requested_encoding=encoding.value,
        resolved_encoding=encoding,
        status=status,
        original_text=original_text,
        recovered_text=recovered_text,
        effective_options=effective_options,
        unknown_glyphs=unknown_glyphs,
        malformed_output=malformed_output,
        adapter_diagnostics=adapter_diagnostics,
        warnings=(),
        error=None,
        integrity_verified=True,
    )


def _generate_one(
    raw_text: str,
    recovered_text: str,
    *,
    encoding: CanonicalEncoding = CanonicalEncoding.NUDI,
    font_metadata: object = "Nudi 01 e",
    encoding_hint: object = None,
    unknown_glyphs: tuple[AdapterDiagnostic, ...] | None = (),
    malformed_output: tuple[AdapterDiagnostic, ...] | None = (),
    adapter_diagnostics: tuple[AdapterDiagnostic, ...] = (),
    effective_options: tuple[tuple[str, bool | int | float | str | None], ...] = (),
) -> CandidateGenerationResult:
    converter = _ControlledConverter(
        "conv-a",
        supported_encodings=frozenset({encoding}),
        response_factory=lambda conv, req: _make_converter_result(
            converter_id=conv.converter_id,
            encoding=CanonicalEncoding(req.encoding),
            original_text=str(req.raw_text),
            recovered_text=recovered_text,
            unknown_glyphs=unknown_glyphs,
            malformed_output=malformed_output,
            adapter_diagnostics=adapter_diagnostics,
            effective_options=effective_options,
        ),
    )
    generator = CandidateGenerator(
        [converter],
        config=CandidateGenerationConfig(enabled_converter_ids=frozenset({"conv-a"})),
    )
    return generator.generate(
        raw_text,
        font_metadata=font_metadata,
        encoding_hint=encoding_hint,
    )


def _make_synthetic_generation(
    original_text: str,
    recovered_text: str,
    *,
    encoding: CanonicalEncoding = CanonicalEncoding.NUDI,
    unknown_glyphs: tuple[AdapterDiagnostic, ...] | None = (),
    malformed_output: tuple[AdapterDiagnostic, ...] | None = (),
    evidence_code: str = "explicit_encoding_hint",
    supported_by: tuple[str, ...] = ("conv-a",),
) -> CandidateGenerationResult:
    res = _make_converter_result(
        original_text=original_text,
        recovered_text=recovered_text,
        encoding=encoding,
        unknown_glyphs=unknown_glyphs,
        malformed_output=malformed_output,
    )
    det = EncodingDetectionResult(
        original_text=original_text,
        outcome=DetectionOutcome.CANDIDATE_GENERATION,
        reason_codes=("legacy_layout_hint_requires_validation",),
        text_characteristics=EncodingDetector._characteristics(original_text),
        font_matches=(),
        candidates=(EncodingCandidate(encoding, (evidence_code,), supported_by),),
        evidence=(DetectionEvidence(evidence_code, "explicit_encoding_hint", encoding.value, encoding),),
        backend_capabilities=(BackendCapability("conv-a", (encoding,)),),
    )
    return CandidateGenerationResult(
        original_text=original_text,
        preserved_text=original_text,
        disposition=GenerationDisposition.CANDIDATES_GENERATED,
        detection=det,
        candidates=(GeneratedCandidate("conv-a", encoding, res),),
    )


class CandidateScorerTests(unittest.TestCase):
    def test_config_validation_consistency_rounding_and_overflow_rejection(self) -> None:
        default = ScoringConfig()
        self.assertAlmostEqual(
            default.kannada_composition_weight
            + default.structural_validity_weight
            + default.residual_legacy_weight
            + default.adapter_diagnostics_weight
            + default.length_ratio_weight
            + default.content_preservation_weight
            + default.evidence_consistency_weight,
            1.0,
        )

        # Slightly above and below 1.0 within 1e-6 tolerance must score cleanly without ValueError
        above_cfg = ScoringConfig(
            kannada_composition_weight=0.2800005,
            structural_validity_weight=0.24,
            residual_legacy_weight=0.18,
            adapter_diagnostics_weight=0.12,
            length_ratio_weight=0.08,
            content_preservation_weight=0.06,
            evidence_consistency_weight=0.04,
        )
        below_cfg = ScoringConfig(
            kannada_composition_weight=1 / 3,
            structural_validity_weight=1 / 3,
            residual_legacy_weight=1 / 3,
            adapter_diagnostics_weight=0.0,
            length_ratio_weight=0.0,
            content_preservation_weight=0.0,
            evidence_consistency_weight=0.0,
        )
        all_applicable_cfg = ScoringConfig(
            kannada_composition_weight=0.2800005,
            structural_validity_weight=0.24,
            residual_legacy_weight=0.18,
            adapter_diagnostics_weight=0.12,
            length_ratio_weight=0.08,
            content_preservation_weight=0.0999995,
            evidence_consistency_weight=0.0,
        )
        min_positive_cfg = ScoringConfig(
            kannada_composition_weight=1e-9,
            structural_validity_weight=0.0,
            residual_legacy_weight=0.0,
            adapter_diagnostics_weight=0.0,
            length_ratio_weight=0.0,
            content_preservation_weight=0.0,
            evidence_consistency_weight=0.999999999,
        )
        nearly_one_cfg = ScoringConfig(
            kannada_composition_weight=0.0,
            structural_validity_weight=0.0,
            residual_legacy_weight=0.0,
            adapter_diagnostics_weight=0.9999995,
            length_ratio_weight=0.0,
            content_preservation_weight=0.0,
            evidence_consistency_weight=0.0,
        )
        evidence_dominated_cfg = ScoringConfig(
            kannada_composition_weight=0.0,
            structural_validity_weight=0.0,
            residual_legacy_weight=0.0,
            adapter_diagnostics_weight=1e-9,
            length_ratio_weight=0.0,
            content_preservation_weight=0.0,
            evidence_consistency_weight=0.999999999,
        )
        gen = _generate_one("1, legacy", "1, ಕನ್ನಡ")
        for cfg in (above_cfg, below_cfg, all_applicable_cfg, min_positive_cfg, nearly_one_cfg, evidence_dominated_cfg):
            scored = CandidateScorer(cfg).score(gen)
            item = scored.candidate_scores[0]
            self.assertLessEqual(item.applicable_weight_sum, 1.0)
            self.assertLessEqual(item.heuristic_score, 1.0)
            self.assertGreaterEqual(item.heuristic_score, 0.0)
            if item.applicable_weight_sum == 0.0:
                self.assertEqual(item.heuristic_score, 0.0)
        min_item = CandidateScorer(min_positive_cfg).score(gen).candidate_scores[0]
        self.assertEqual(min_item.applicable_weight_sum, 1e-9)
        self.assertEqual(min_item.heuristic_score, 1.0)
        dom_item = CandidateScorer(evidence_dominated_cfg).score(gen).candidate_scores[0]
        self.assertEqual(dom_item.applicable_weight_sum, 1e-9)
        self.assertEqual(dom_item.heuristic_score, 1.0)
        # When all applicable weights are 0.0 on evidence_dominated_cfg (only evidence_consistency has >0 weight)
        only_evidence_cfg = ScoringConfig(
            kannada_composition_weight=0.0,
            structural_validity_weight=0.0,
            residual_legacy_weight=0.0,
            adapter_diagnostics_weight=0.0,
            length_ratio_weight=0.0,
            content_preservation_weight=0.0,
            evidence_consistency_weight=1.0,
        )
        only_ev_item = CandidateScorer(only_evidence_cfg).score(gen).candidate_scores[0]
        self.assertEqual(only_ev_item.applicable_weight_sum, 0.0)
        self.assertEqual(only_ev_item.heuristic_score, 0.0)

        # Oversized integers must raise ValueError cleanly, never OverflowError
        invalid_cases = [
            {"kannada_composition_weight": True},
            {"kannada_composition_weight": "0.28"},
            {"kannada_composition_weight": math.nan},
            {"kannada_composition_weight": math.inf},
            {"kannada_composition_weight": -0.01},
            {"kannada_composition_weight": 1.01},
            {"kannada_composition_weight": 0.50},
            {"kannada_composition_weight": 10**500},
            {"kannada_composition_weight": -(10**500)},
        ]
        for kwargs in invalid_cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    ScoringConfig(**kwargs)

        with self.assertRaises(ValueError):
            CandidateScorer(config="invalid")  # type: ignore[arg-type]

        scorer = CandidateScorer()
        with self.assertRaises(ValueError):
            scorer.score("not-a-generation-result")  # type: ignore[arg-type]

    def test_all_seven_dispositions_handled_without_converter_execution(self) -> None:
        converter = _ControlledConverter(
            "conv-a",
            supported_encodings=frozenset({CanonicalEncoding.NUDI}),
            response_factory=lambda conv, req: _make_converter_result(
                original_text=str(req.raw_text),
                recovered_text="ಕನ್ನಡ",
            ),
        )
        generator = CandidateGenerator(
            [converter],
            config=CandidateGenerationConfig(enabled_converter_ids=frozenset({"conv-a"})),
        )
        scorer = CandidateScorer()

        non_candidate_inputs = [
            (None, None, None, GenerationDisposition.INVALID_INPUT),
            ("ಕನ್ನಡ", "Nudi Unicode", None, GenerationDisposition.PRESERVED),
            ("legacy", "Baraha", None, GenerationDisposition.ABSTAINED_UNCERTAIN),
            ("legacy", "Shree-Kan-0851", None, GenerationDisposition.UNSUPPORTED_LAYOUT),
            ("PÀ£ÀßqÀ", None, None, GenerationDisposition.UNKNOWN_LAYOUT),
        ]
        for raw_text, font_meta, hint, expected_disp in non_candidate_inputs:
            gen = generator.generate(raw_text, font_metadata=font_meta, encoding_hint=hint)
            self.assertIs(gen.disposition, expected_disp)
            scored = scorer.score(gen)
            self.assertIs(scored.generation_result, gen)
            self.assertEqual(scored.candidate_scores, ())
            self.assertFalse(scored.score_is_calibrated)

        disabled_gen = CandidateGenerator([converter]).generate("legacy", font_metadata="Nudi 01 e")
        self.assertIs(disabled_gen.disposition, GenerationDisposition.NO_CANDIDATES_GENERATED)
        self.assertEqual(scorer.score(disabled_gen).candidate_scores, ())

        gen_ok = generator.generate("legacy", font_metadata="Nudi 01 e")
        self.assertIs(gen_ok.disposition, GenerationDisposition.CANDIDATES_GENERATED)
        scored_ok = scorer.score(gen_ok)
        self.assertEqual(len(scored_ok.candidate_scores), 1)
        self.assertIs(scored_ok.candidate_scores[0].candidate, gen_ok.candidates[0])
        self.assertFalse(scored_ok.score_is_calibrated)

    def test_diagnostic_availability_coverage_and_zero_applicable_weight(self) -> None:
        scorer = CandidateScorer()

        gen_full = _generate_one("legacy", "ಕನ್ನಡ", unknown_glyphs=(), malformed_output=())
        score_full = scorer.score(gen_full).candidate_scores[0]
        self.assertEqual(score_full.metrics.unknown_glyphs_state, DiagnosticChannelState.REPORTED_EMPTY)
        self.assertEqual(score_full.metrics.malformed_output_state, DiagnosticChannelState.REPORTED_EMPTY)
        self.assertEqual(score_full.metrics.diagnostic_evidence_coverage, 1.0)
        self.assertEqual(score_full.metrics.adapter_diagnostics, 1.0)

        gen_partial = _generate_one("legacy", "ಕನ್ನಡ", unknown_glyphs=(), malformed_output=None)
        score_partial = scorer.score(gen_partial).candidate_scores[0]
        self.assertEqual(score_partial.metrics.diagnostic_evidence_coverage, 0.5)
        self.assertEqual(score_partial.metrics.adapter_diagnostics, 0.5)
        self.assertIn("diagnostics_partially_unavailable", score_partial.review_flags)

        gen_unavail = _generate_one("legacy", "ಕನ್ನಡ", unknown_glyphs=None, malformed_output=None)
        score_unavail = scorer.score(gen_unavail).candidate_scores[0]
        self.assertEqual(score_unavail.metrics.diagnostic_evidence_coverage, 0.0)
        self.assertEqual(score_unavail.metrics.adapter_diagnostics, 0.0)
        self.assertEqual(score_unavail.applicable_weight_sum, score_full.applicable_weight_sum)
        self.assertLess(score_unavail.heuristic_score, score_full.heuristic_score)
        self.assertIn("diagnostics_unavailable", score_unavail.review_flags)

        gen_empty = _make_synthetic_generation("", "")
        zero_cfg = ScoringConfig(
            kannada_composition_weight=0.5,
            structural_validity_weight=0.5,
            residual_legacy_weight=0.0,
            adapter_diagnostics_weight=0.0,
            length_ratio_weight=0.0,
            content_preservation_weight=0.0,
            evidence_consistency_weight=0.0,
        )
        empty_score = CandidateScorer(zero_cfg).score(gen_empty).candidate_scores[0]
        self.assertEqual(empty_score.applicable_weight_sum, 0.0)
        self.assertEqual(empty_score.heuristic_score, 0.0)

    def test_diagnostic_deduplication_overlap_large_intervals_positionless_and_bounds(self) -> None:
        scorer = CandidateScorer()

        unknown = (
            AdapterDiagnostic(
                AdapterDiagnosticKind.UNKNOWN_GLYPH,
                DiagnosticSource.BACKEND,
                DiagnosticPosition(DiagnosticPositionUnit.INPUT_CODE_INDEX, 0),
            ),
            AdapterDiagnostic(
                AdapterDiagnosticKind.UNKNOWN_GLYPH,
                DiagnosticSource.BACKEND,
                DiagnosticPosition(DiagnosticPositionUnit.INPUT_BYTE_OFFSET, 0),
            ),
            AdapterDiagnostic(
                AdapterDiagnosticKind.UNKNOWN_GLYPH,
                DiagnosticSource.BACKEND,
                DiagnosticPosition(DiagnosticPositionUnit.INPUT_CODE_INDEX, 1, 3),
            ),
            AdapterDiagnostic(
                AdapterDiagnosticKind.UNKNOWN_GLYPH,
                DiagnosticSource.BACKEND,
                DiagnosticPosition(DiagnosticPositionUnit.INPUT_CODE_INDEX, 1, 2),
            ),
        )
        malformed = (
            AdapterDiagnostic(
                AdapterDiagnosticKind.MALFORMED_OUTPUT,
                DiagnosticSource.BACKEND,
                DiagnosticPosition(DiagnosticPositionUnit.OUTPUT_CODE_POINT, 1, 3),
            ),
        )
        gen = _generate_one("abcd", "ಕ\u0ccd\u0ccd", unknown_glyphs=unknown, malformed_output=malformed)
        score = scorer.score(gen).candidate_scores[0]
        expected_diag = round(0.5 * 0.25 + 0.5 * (1.0 - 1.0 / 3.0), 9)
        self.assertAlmostEqual(score.metrics.adapter_diagnostics or 0.0, expected_diag, places=8)
        self.assertFalse(score.is_eligible)
        self.assertIn("orphan_or_repeated_virama", score.ineligibility_reasons)

        # Many overlapping large malformed ranges coalesce cleanly without interval expansion
        large_text = "ಕನ್ನಡ " * 1000
        overlapping_malformed = tuple(
            AdapterDiagnostic(
                AdapterDiagnosticKind.MALFORMED_OUTPUT,
                DiagnosticSource.BACKEND,
                DiagnosticPosition(DiagnosticPositionUnit.OUTPUT_CODE_POINT, 0, len(large_text)),
            )
            for _ in range(300)
        )
        large_gen = _generate_one("x" * 6000, large_text, malformed_output=overlapping_malformed)
        large_score = scorer.score(large_gen).candidate_scores[0]
        self.assertEqual(large_score.metrics.adapter_diagnostics, 0.5)

        # Positionless unknown diagnostic remains reported evidence
        posless_gen = _generate_one(
            "abcd",
            "ಕನ್ನಡ",
            unknown_glyphs=(
                AdapterDiagnostic(AdapterDiagnosticKind.UNKNOWN_GLYPH, DiagnosticSource.BACKEND, None),
            ),
            malformed_output=(),
        )
        posless_score = scorer.score(posless_gen).candidate_scores[0]
        self.assertEqual(posless_score.metrics.unknown_glyphs_state, DiagnosticChannelState.REPORTED_ISSUES)
        self.assertEqual(posless_score.metrics.adapter_diagnostics, round(0.5 * 0.75 + 0.5 * 1.0, 9))

        # Out-of-bounds unknown_glyph coordinate is not silently clamped
        oob_gen = _generate_one(
            "ab",
            "ಕನ್ನಡ",
            unknown_glyphs=(
                AdapterDiagnostic(
                    AdapterDiagnosticKind.UNKNOWN_GLYPH,
                    DiagnosticSource.BACKEND,
                    DiagnosticPosition(DiagnosticPositionUnit.INPUT_CODE_INDEX, 5),
                ),
            ),
            malformed_output=(),
        )
        oob_score = scorer.score(oob_gen).candidate_scores[0]
        self.assertFalse(oob_score.is_eligible)
        self.assertIn("inconsistent_adapter_diagnostics", oob_score.ineligibility_reasons)
        self.assertIn("diagnostic_coordinate_out_of_bounds", oob_score.review_flags)

    def test_strict_cp1252_failure_in_byte_offset_diagnostic(self) -> None:
        gen = _make_synthetic_generation(
            "😀",
            "ಕನ್ನಡ",
            unknown_glyphs=(
                AdapterDiagnostic(
                    AdapterDiagnosticKind.UNKNOWN_GLYPH,
                    DiagnosticSource.BACKEND,
                    DiagnosticPosition(DiagnosticPositionUnit.INPUT_BYTE_OFFSET, 0),
                ),
            ),
            malformed_output=(),
        )
        score = CandidateScorer().score(gen).candidate_scores[0]
        self.assertFalse(score.is_eligible)
        self.assertIn("inconsistent_adapter_diagnostics", score.ineligibility_reasons)
        self.assertIn("diagnostic_cp1252_denominator_unavailable", score.review_flags)

    def test_empty_output_diagnostic_cannot_penalize_nonempty_recovery(self) -> None:
        diagnostic = AdapterDiagnostic(
            kind=AdapterDiagnosticKind.EMPTY_OUTPUT_FOR_NONEMPTY_INPUT,
            source=DiagnosticSource.ADAPTER,
        )
        with self.assertRaisesRegex(ValueError, "empty.output"):
            _make_converter_result(
                converter_id="conv-a", encoding=CanonicalEncoding.NUDI,
                original_text="legacy", recovered_text="ಕನ್ನಡ", adapter_diagnostics=(diagnostic,),
            )

    def test_kannada_and_telugu_signs_keep_separate_structural_evidence(self) -> None:
        scorer = CandidateScorer()
        kannada = scorer.score(_generate_one("legacy", "\u0cbfಕ")).candidate_scores[0]
        telugu = scorer.score(_generate_one("legacy", "\u0c3fಕ")).candidate_scores[0]
        self.assertIn("orphan_dependent_vowel_sign", kannada.ineligibility_reasons)
        self.assertNotIn("orphan_dependent_vowel_sign", telugu.ineligibility_reasons)
        self.assertIn("unsupported_mixed_script_output", telugu.review_flags)

    def test_valid_kannada_composed_decomposed_conjuncts_joiners_and_invalid_chains(self) -> None:
        scorer = CandidateScorer()
        valid_samples = [
            "ಕನ್ನಡ",
            "ಕ್ಷೇತ್ರಂ",
            "ಕ\u0cbf\u0cd5 ಕ\u0cc6\u0cd5 ಕ\u0cc6\u0cd6 ಕ\u0cc6\u0cc2 ಕ\u0cc6\u0cc2\u0cd5 ಕ\u0cca\u0cd5",
            "ಕ್\u200cಷ ಕ್\u200dಷ ರ\u200d\u0ccdಕ",
            "ಕನ್ನಡ 👨‍👩‍👧",
        ]
        for sample in valid_samples:
            with self.subTest(sample=sample):
                gen = _generate_one("legacy_input", sample)
                score = scorer.score(gen).candidate_scores[0]
                self.assertEqual(score.metrics.structural_validity, 1.0)
                self.assertTrue(score.is_eligible)
                self.assertNotIn("stray_kannada_joiner", score.review_flags)

        # Accumulated review-only soft anomalies below 0.50 structural validity must NOT hard-reject
        soft_heavy = "ಕ\u0c82\u0c82\u0c82\u0c82\u0c82"  # 1 valid anusvara + 4 repeated (2/6 = 0.333333333)
        soft_score = scorer.score(_generate_one("legacy", soft_heavy)).candidate_scores[0]
        self.assertLess(soft_score.metrics.structural_validity or 1.0, 0.50)
        self.assertTrue(soft_score.is_eligible)
        self.assertIn("repeated_post_base_sign", soft_score.review_flags)

        # Preceding invalid sign must NOT act as valid base for repeated post-base or joiners
        invalid_post_chain = _generate_one("legacy", "ಕ\u0ccd\u0c82\u0c82")
        post_chain_score = scorer.score(invalid_post_chain).candidate_scores[0]
        self.assertFalse(post_chain_score.is_eligible)
        self.assertIn("orphan_post_base_sign", post_chain_score.ineligibility_reasons)
        self.assertNotIn("repeated_post_base_sign", post_chain_score.review_flags)

        invalid_virama_joiner = _generate_one("legacy", "\u0ccd\u200cಕ")
        virama_joiner_score = scorer.score(invalid_virama_joiner).candidate_scores[0]
        self.assertFalse(virama_joiner_score.is_eligible)
        self.assertIn("orphan_or_repeated_virama", virama_joiner_score.ineligibility_reasons)
        self.assertIn("stray_kannada_joiner", virama_joiner_score.review_flags)

    def test_severe_structural_defects_override_long_valid_text(self) -> None:
        scorer = CandidateScorer()
        long_prefix = "ಕನ್ನಡ " * 30
        severe_cases = [
            (long_prefix + "\u0cbe", "orphan_dependent_vowel_sign"),
            (long_prefix + "ಕ\u0ccd\u0ccd", "orphan_or_repeated_virama"),
            (long_prefix + "\u0ccdಕ", "orphan_or_repeated_virama"),
            (long_prefix + "\u0cbcಕ", "orphan_nukta"),
            (long_prefix + " \u0c82", "orphan_post_base_sign"),
            (long_prefix + "\u0ca9", "unassigned_kannada_codepoint"),
        ]
        for text, expected_reason in severe_cases:
            with self.subTest(expected_reason=expected_reason):
                gen = _generate_one("x" * len(text), text)
                score = scorer.score(gen).candidate_scores[0]
                self.assertGreater(score.heuristic_score, 0.85)
                self.assertFalse(score.is_eligible)
                self.assertIn(expected_reason, score.ineligibility_reasons)

    def test_bilingual_layouts_latin_accents_decomposed_and_unsupported_scripts(self) -> None:
        scorer = CandidateScorer()

        bilingual_texts = [
            "Order 101 ಕನ್ನಡ",
            "José Café ಕನ್ನಡ",
            "Jose\u0301 Cafe\u0301 ಕನ್ನಡ",
        ]
        for enc in (CanonicalEncoding.NUDI_B, CanonicalEncoding.KAN_ENG):
            for text in bilingual_texts:
                with self.subTest(enc=enc, text=text):
                    gen = _generate_one("legacy text", text, encoding=enc, font_metadata=None, encoding_hint=enc.value)
                    score = scorer.score(gen).candidate_scores[0]
                    self.assertTrue(score.is_eligible)
                    self.assertLess(score.metrics.raw_kannada_composition or 1.0, 0.6)
                    self.assertEqual(score.metrics.kannada_composition, 1.0)
                    self.assertIn("bilingual_latin_content_present", score.warnings)
                    self.assertNotIn("mixed_language_output", score.review_flags)

        # Unsupported mixed script (Cyrillic/Devanagari) in bilingual layout still reduces composition and flags review
        unsupported_mix = _generate_one(
            "legacy",
            "ಕನ್ನಡ Привет",
            encoding=CanonicalEncoding.NUDI_B,
            font_metadata=None,
            encoding_hint="nudi-b",
        )
        unsup_score = scorer.score(unsupported_mix).candidate_scores[0]
        self.assertLess(unsup_score.metrics.kannada_composition or 1.0, 1.0)
        self.assertIn("unsupported_mixed_script_output", unsup_score.review_flags)

        # Standard NUDI reflects raw share and flags mixed language
        nudi_mix = _generate_one("Order 101 legacy", "Order 101 ಕನ್ನಡ", encoding=CanonicalEncoding.NUDI)
        nudi_score = scorer.score(nudi_mix).candidate_scores[0]
        self.assertEqual(nudi_score.metrics.kannada_composition, nudi_score.metrics.raw_kannada_composition)
        self.assertIn("mixed_language_output", nudi_score.review_flags)

        # English/Latin-only output from substantive input gets 0.0 composition credit and is ineligible
        for non_kan in ("Order 101", "José Café"):
            eng_only = _generate_one(
                "Order 101",
                non_kan,
                encoding=CanonicalEncoding.KAN_ENG,
                font_metadata=None,
                encoding_hint="kan-eng",
            )
            eng_score = scorer.score(eng_only).candidate_scores[0]
            self.assertEqual(eng_score.metrics.kannada_composition, 0.0)
            self.assertFalse(eng_score.is_eligible)
            self.assertIn("no_kannada_letters_in_recovered_output", eng_score.ineligibility_reasons)

    def test_residual_legacy_conservative_context_vs_benign_symbols(self) -> None:
        scorer = CandidateScorer()

        # Email, identifier, currency, accented names, punctuation adjacent to Kannada must not penalize
        benign = "ಕನ್ನಡ@example.com ಕನ್ನಡ_01 José Café Jose\u0301 €100 £50 © 2025 98.6° – test"
        benign_gen = _generate_one(
            "legacy@example.com José €100",
            benign,
            encoding=CanonicalEncoding.KAN_ENG,
            font_metadata=None,
            encoding_hint="kan-eng",
        )
        benign_score = scorer.score(benign_gen).candidate_scores[0]
        self.assertTrue(benign_score.is_eligible)
        self.assertEqual(benign_score.metrics.residual_legacy, 1.0)
        self.assertNotIn("contextual_residual_legacy_glyphs", benign_score.review_flags)

        # Single isolated ambiguous symbol -> informational warning only, no numeric penalty
        isolated_gen = _generate_one("legacy", "ಕನ್ನಡ^")
        isolated_score = scorer.score(isolated_gen).candidate_scores[0]
        self.assertEqual(isolated_score.metrics.residual_legacy, 1.0)
        self.assertIn("isolated_ambiguous_symbol_observed", isolated_score.warnings)
        self.assertNotIn("contextual_residual_legacy_glyphs", isolated_score.review_flags)

        # Stronger contextual evidence (>=2 embedded legacy-symbol glitches or >=3 high-range glyphs)
        for bad_ctx in ("ಕ^ನ~ಡ", "ಕನ್ನಡ À¤ß"):
            ctx_gen = _generate_one("legacy", bad_ctx)
            ctx_score = scorer.score(ctx_gen).candidate_scores[0]
            self.assertTrue(ctx_score.is_eligible)
            self.assertLess(ctx_score.metrics.residual_legacy or 1.0, 1.0)
            self.assertIn("contextual_residual_legacy_glyphs", ctx_score.review_flags)

        for bad_char, reason in (("\ufffd", "replacement_character_present"), ("\x07", "control_character_present")):
            bad_gen = _generate_one("legacy", "ಕನ್ನಡ" + bad_char)
            bad_score = scorer.score(bad_gen).candidate_scores[0]
            self.assertFalse(bad_score.is_eligible)
            self.assertIn(reason, bad_score.ineligibility_reasons)

    def test_linear_positional_preservation_and_review_advisories(self) -> None:
        scorer = CandidateScorer()

        # Identical Kannada digits and long repeated digits
        self.assertEqual(
            scorer.score(_generate_one("2025, legacy.", "೨೦೨೫, ಕನ್ನಡ.")).candidate_scores[0].metrics.content_preservation,
            1.0,
        )
        long_digits = "1" * 5000
        self.assertEqual(
            scorer.score(_generate_one(long_digits, long_digits + "ಕ")).candidate_scores[0].metrics.content_preservation,
            1.0,
        )

        # Exact linear positional values: substitution (2/3), deletion (1/3), insertion (1/3), reordering (0/2)
        sub_score = scorer.score(_generate_one("123", "193ಕ")).candidate_scores[0]
        self.assertAlmostEqual(sub_score.metrics.content_preservation or 0.0, round(2 / 3, 9), places=8)
        self.assertIn("digit_sequence_changed", sub_score.review_flags)

        del_score = scorer.score(_generate_one("123", "13ಕ")).candidate_scores[0]
        self.assertAlmostEqual(del_score.metrics.content_preservation or 0.0, round(1 / 3, 9), places=8)

        ins_score = scorer.score(_generate_one("12", "192ಕ")).candidate_scores[0]
        self.assertAlmostEqual(ins_score.metrics.content_preservation or 0.0, round(1 / 3, 9), places=8)

        reord_score = scorer.score(_generate_one("12", "21ಕ")).candidate_scores[0]
        self.assertEqual(reord_score.metrics.content_preservation, 0.0)

        # zero_as_anusvara=True ambiguity warning without anusvara compensation
        zero_gen = _generate_one(
            "100 legacy",
            "1ಂಂ ಕನ್ನಡಂ",
            effective_options=(("zero_as_anusvara", True), ("kannada_digits", False)),
        )
        zero_score = scorer.score(zero_gen).candidate_scores[0]
        self.assertLess(zero_score.metrics.content_preservation or 1.0, 1.0)
        self.assertIn("zero_as_anusvara_digit_ambiguity", zero_score.review_flags)

        # Punctuation reordering emits review flag and penalty
        punct_score = scorer.score(_generate_one("a.b,c", "ಕ,ನ.ಡ")).candidate_scores[0]
        self.assertEqual(punct_score.metrics.content_preservation, 0.0)
        self.assertIn("punctuation_sequence_changed", punct_score.review_flags)

        # Ordered CR/LF sequence change (same individual \r and \n counts, reversed order)
        crlf_score = scorer.score(_generate_one("a\r\nb", "ಕ\n\rನ")).candidate_scores[0]
        self.assertIn("newline_structure_altered", crlf_score.review_flags)
        self.assertGreaterEqual(crlf_score.metrics.content_preservation or 0.0, 0.0)

        # Edge whitespace & length contraction/expansion review flags
        ws_score = scorer.score(_generate_one("  legacy ", "ಕನ್ನಡ")).candidate_scores[0]
        self.assertIn("edge_whitespace_altered", ws_score.review_flags)

        short_score = scorer.score(_generate_one("a" * 20, "ಕ")).candidate_scores[0]
        self.assertIn("suspicious_length_contraction", short_score.review_flags)

        long_score = scorer.score(_generate_one("ab", "ಕನ್ನಡ" * 5)).candidate_scores[0]
        self.assertIn("suspicious_length_expansion", long_score.review_flags)

    def test_public_result_invariants_and_direct_construction_checks(self) -> None:
        # Reject adapter_diagnostics=None so unavailable diagnostics cannot be excluded via None
        with self.assertRaises(ValueError):
            MetricBreakdown(
                raw_kannada_composition=1.0,
                kannada_composition=1.0,
                structural_validity=1.0,
                residual_legacy=1.0,
                adapter_diagnostics=None,  # type: ignore[arg-type]
                length_ratio=1.0,
                content_preservation=None,
                evidence_consistency=None,
                unknown_glyphs_state=DiagnosticChannelState.UNAVAILABLE,
                malformed_output_state=DiagnosticChannelState.UNAVAILABLE,
                diagnostic_evidence_coverage=0.0,
            )

        # Invalid diagnostic_evidence_coverage vs channel states
        with self.assertRaises(ValueError):
            MetricBreakdown(
                raw_kannada_composition=1.0,
                kannada_composition=1.0,
                structural_validity=1.0,
                residual_legacy=1.0,
                adapter_diagnostics=0.5,
                length_ratio=1.0,
                content_preservation=None,
                evidence_consistency=None,
                unknown_glyphs_state=DiagnosticChannelState.REPORTED_EMPTY,
                malformed_output_state=DiagnosticChannelState.UNAVAILABLE,
                diagnostic_evidence_coverage=1.0,
            )

        # Unavailable channels claiming positive adapter_diagnostics
        with self.assertRaises(ValueError):
            MetricBreakdown(
                raw_kannada_composition=1.0,
                kannada_composition=1.0,
                structural_validity=1.0,
                residual_legacy=1.0,
                adapter_diagnostics=0.1,
                length_ratio=1.0,
                content_preservation=None,
                evidence_consistency=None,
                unknown_glyphs_state=DiagnosticChannelState.UNAVAILABLE,
                malformed_output_state=DiagnosticChannelState.UNAVAILABLE,
                diagnostic_evidence_coverage=0.0,
            )

        gen = _generate_one("legacy", "ಕನ್ನಡ", unknown_glyphs=(), malformed_output=())
        valid_metrics = CandidateScorer().score(gen).candidate_scores[0].metrics

        # Mismatched diagnostic state against ConverterResult
        bad_diag_metrics = MetricBreakdown(
            raw_kannada_composition=1.0,
            kannada_composition=1.0,
            structural_validity=1.0,
            residual_legacy=1.0,
            adapter_diagnostics=0.0,
            length_ratio=1.0,
            content_preservation=None,
            evidence_consistency=None,
            unknown_glyphs_state=DiagnosticChannelState.UNAVAILABLE,
            malformed_output_state=DiagnosticChannelState.UNAVAILABLE,
            diagnostic_evidence_coverage=0.0,
        )
        with self.assertRaises(ValueError):
            CandidateScore(
                candidate_index=0,
                candidate=gen.candidates[0],
                metrics=bad_diag_metrics,
                applicable_weight_sum=0.8,
                heuristic_score=0.8,
                is_eligible=True,
            )

        # Non-zero heuristic_score when applicable_weight_sum == 0.0
        with self.assertRaises(ValueError):
            CandidateScore(
                candidate_index=0,
                candidate=gen.candidates[0],
                metrics=valid_metrics,
                applicable_weight_sum=0.0,
                heuristic_score=0.5,
                is_eligible=True,
            )

        # SpanScoringResult rejects contradictory aggregate values
        tampered_score = CandidateScore(
            candidate_index=0,
            candidate=gen.candidates[0],
            metrics=valid_metrics,
            applicable_weight_sum=0.5,
            heuristic_score=0.123,
            is_eligible=True,
        )
        with self.assertRaises(ValueError):
            SpanScoringResult(
                generation_result=gen,
                config=ScoringConfig(),
                candidate_scores=(tampered_score,),
            )

    def test_no_text_mutation_determinism_immutability_and_no_accuracy_claim(self) -> None:
        nfd_text = "ಕ\u0cbf\u0cd5"
        gen = _generate_one("legacy", nfd_text, font_metadata=None, encoding_hint="nudi")
        scorer = CandidateScorer()
        first = scorer.score(gen)
        second = scorer.score(gen)
        self.assertEqual(first, second)
        self.assertEqual(first.candidate_scores[0].candidate.result.recovered_text, nfd_text)
        self.assertIsNone(first.candidate_scores[0].metrics.evidence_consistency)
        self.assertIn("hint_without_registry_font_match", first.candidate_scores[0].warnings)

        gen_baraha = _make_synthetic_generation(
            "legacy",
            "ಕನ್ನಡ",
            evidence_code="baraha_alias_hint",
            supported_by=(),
        )
        baraha_score = scorer.score(gen_baraha).candidate_scores[0]
        self.assertIn("baraha_alias_unverified", baraha_score.review_flags)
        self.assertFalse(baraha_score.is_eligible)
        self.assertIn("candidate_capability_mismatch", baraha_score.ineligibility_reasons)

        gibberish = _generate_one("legacy", "ಕಖಗಘಙ")
        gib_scored = scorer.score(gibberish)
        self.assertFalse(gib_scored.score_is_calibrated)
        self.assertEqual(gib_scored.candidate_scores[0].metrics.structural_validity, 1.0)

        with self.assertRaises(FrozenInstanceError):
            gib_scored.candidate_scores[0].heuristic_score = 0.0  # type: ignore[misc]


if __name__ == "__main__":
    unittest.main()
