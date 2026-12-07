"""Deterministic unit and synthetic boundary tests for candidate selection."""

from __future__ import annotations

import math
import unittest
from dataclasses import FrozenInstanceError, replace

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
from backend.app.converters.candidate_selector import (
    AdvisoryRecommendations,
    CandidateGroup,
    CandidateSelector,
    DEFAULT_AMBIGUITY_MARGIN,
    DEFAULT_MIN_SELECTION_SCORE,
    SelectionConfig,
    SelectionOutcome,
    SelectionResult,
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
    AdapterWarning,
    CanonicalEncoding,
    ConverterRequest,
    ConverterResult,
    DiagnosticPosition,
    DiagnosticPositionUnit,
    DiagnosticSource,
    InitializationResult,
    InitializationStatus,
    WarningScope,
)
from backend.app.converters.omission_trace import OmissionTrace


class _StubConverter:
    """Controlled Converter stub that counts calls to detect unwanted re-execution."""

    def __init__(
        self,
        converter_id: str,
        *,
        supported_encodings: frozenset[CanonicalEncoding] = frozenset({CanonicalEncoding.NUDI}),
        response_factory=None,
    ) -> None:
        self.converter_id = converter_id
        self.backend_version = "1.0"
        self.backend_revision = "rev-selector-test"
        self.supported_encodings = supported_encodings
        self._init = InitializationResult(
            converter_id=converter_id,
            backend_version=self.backend_version,
            backend_revision=self.backend_revision,
            status=InitializationStatus.READY,
            integrity_verified=True,
        )
        self._response_factory = response_factory
        self.convert_calls = 0

    @property
    def initialization_result(self) -> InitializationResult:
        return self._init

    def initialize(self) -> InitializationResult:
        return self._init

    def convert(self, request: ConverterRequest) -> ConverterResult:
        self.convert_calls += 1
        return self._response_factory(self, request)


def _make_result(
    converter_id: str,
    encoding: CanonicalEncoding,
    original_text: str,
    recovered_text: str,
    *,
    unknown_glyphs: tuple[AdapterDiagnostic, ...] | None = (),
    malformed_output: tuple[AdapterDiagnostic, ...] | None = (),
    adapter_diagnostics: tuple[AdapterDiagnostic, ...] = (),
    warnings: tuple[AdapterWarning, ...] = (),
    effective_options: tuple[tuple[str, bool | int | float | str | None], ...] = (),
    omission_trace: OmissionTrace = OmissionTrace(),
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
        backend_revision="rev-selector-test",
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
        warnings=warnings,
        error=None,
        integrity_verified=True,
        omission_trace=omission_trace,
    )


def _generate_multi(
    raw_text: str,
    specs: list[tuple[str, CanonicalEncoding, str, dict]],
    *,
    font_metadata: object = "Nudi 01 e",
    encoding_hint: object = None,
) -> tuple[CandidateGenerationResult, list[_StubConverter]]:
    converters: list[_StubConverter] = []
    enabled: set[str] = set()
    by_id_spec = {cid: (enc, rec, kwargs) for cid, enc, rec, kwargs in specs}

    for cid, enc, rec, kwargs in specs:
        def _factory(conv, req, _rec=rec, _kw=kwargs):
            return _make_result(
                conv.converter_id,
                CanonicalEncoding(req.encoding),
                str(req.raw_text),
                _rec,
                **_kw,
            )

        converters.append(_StubConverter(cid, supported_encodings=frozenset({enc}), response_factory=_factory))
        enabled.add(cid)

    generator = CandidateGenerator(
        converters,
        config=CandidateGenerationConfig(enabled_converter_ids=frozenset(enabled)),
    )
    gen = generator.generate(raw_text, font_metadata=font_metadata, encoding_hint=encoding_hint)
    return gen, converters


def _synthetic_scored_candidates(
    original_text: str,
    items: list[tuple[str, CanonicalEncoding, str, float, bool, tuple[str, ...], dict]],
    *,
    scoring_config: ScoringConfig | None = None,
) -> SpanScoringResult:
    """Build deterministic SpanScoringResult with exact controlled heuristic_scores."""
    cfg = scoring_config or ScoringConfig()
    # Use a config with 1.0 on kannada_composition_weight if direct exact score control is needed,
    # OR build valid MetricBreakdown matching config. Here we use 1.0 kannada_composition_weight
    # when exact float scores are supplied so SpanScoringResult aggregate validation holds cleanly.
    exact_cfg = scoring_config or ScoringConfig(
        kannada_composition_weight=1.0,
        structural_validity_weight=0.0,
        residual_legacy_weight=0.0,
        adapter_diagnostics_weight=0.0,
        length_ratio_weight=0.0,
        content_preservation_weight=0.0,
        evidence_consistency_weight=0.0,
    )
    encs = tuple(dict.fromkeys(enc for _, enc, _, _, _, _, _ in items))
    encodings_by_converter: dict[str, list[CanonicalEncoding]] = {}
    for cid, enc, *_ in items:
        encodings_by_converter.setdefault(cid, []).append(enc)
    caps = tuple(
        BackendCapability(cid, tuple(dict.fromkeys(encodings)))
        for cid, encodings in encodings_by_converter.items()
    )
    enc_cands = tuple(
        EncodingCandidate(
            enc,
            ("explicit_encoding_hint",),
            tuple(cid for cid, e, _, _, _, _, _ in items if e is enc),
        )
        for enc in encs
    )
    det = EncodingDetectionResult(
        original_text=original_text,
        outcome=DetectionOutcome.CANDIDATE_GENERATION,
        reason_codes=("legacy_layout_hint_requires_validation",),
        text_characteristics=EncodingDetector._characteristics(original_text),
        font_matches=(),
        candidates=enc_cands,
        evidence=tuple(
            DetectionEvidence("explicit_encoding_hint", "explicit_encoding_hint", e.value, e) for e in encs
        ),
        backend_capabilities=caps,
    )
    gen_cands: list[GeneratedCandidate] = []
    score_objs: list[CandidateScore] = []
    for idx, (cid, enc, rec_text, h_score, eligible, review_flags, extra) in enumerate(items):
        u_diags = extra.get("unknown_glyphs", ())
        m_diags = extra.get("malformed_output", ())
        warnings = extra.get("warnings", ())
        res_warnings = extra.get("result_warnings", ())
        res = _make_result(
            cid,
            enc,
            original_text,
            rec_text,
            unknown_glyphs=u_diags,
            malformed_output=m_diags,
            warnings=res_warnings,
        )
        cand = GeneratedCandidate(cid, enc, res)
        gen_cands.append(cand)

        u_state = (
            DiagnosticChannelState.UNAVAILABLE
            if u_diags is None
            else (DiagnosticChannelState.REPORTED_ISSUES if u_diags else DiagnosticChannelState.REPORTED_EMPTY)
        )
        m_state = (
            DiagnosticChannelState.UNAVAILABLE
            if m_diags is None
            else (DiagnosticChannelState.REPORTED_ISSUES if m_diags else DiagnosticChannelState.REPORTED_EMPTY)
        )
        avail = int(u_diags is not None) + int(m_diags is not None)
        cov = round(avail / 2.0, 9)
        diag_score = 0.0 if avail == 0 else (0.5 if avail == 1 else 1.0)
        metrics = MetricBreakdown(
            raw_kannada_composition=h_score,
            kannada_composition=h_score,
            structural_validity=1.0,
            residual_legacy=1.0,
            adapter_diagnostics=diag_score,
            length_ratio=1.0,
            content_preservation=None,
            evidence_consistency=None,
            unknown_glyphs_state=u_state,
            malformed_output_state=m_state,
            diagnostic_evidence_coverage=cov,
        )
        inelig = () if eligible else extra.get("ineligibility_reasons", ("synthetic_ineligible",))
        score_objs.append(
            CandidateScore(
                candidate_index=idx,
                candidate=cand,
                metrics=metrics,
                applicable_weight_sum=1.0,
                heuristic_score=h_score,
                is_eligible=eligible,
                ineligibility_reasons=inelig,
                review_flags=review_flags,
                warnings=warnings,
            )
        )

    gen = CandidateGenerationResult(
        original_text=original_text,
        preserved_text=original_text,
        disposition=GenerationDisposition.CANDIDATES_GENERATED,
        detection=det,
        candidates=tuple(gen_cands),
    )
    return SpanScoringResult(generation_result=gen, config=exact_cfg, candidate_scores=tuple(score_objs))


class CandidateSelectorTests(unittest.TestCase):
    @staticmethod
    def _score_without_applicable_weight(original: str) -> SpanScoringResult:
        config = ScoringConfig(
            kannada_composition_weight=0.0,
            structural_validity_weight=0.0,
            residual_legacy_weight=0.0,
            adapter_diagnostics_weight=0.0,
            length_ratio_weight=0.0,
            content_preservation_weight=0.0,
            evidence_consistency_weight=1.0,
        )
        generated, _ = _generate_multi(
            original, [("conv-zero", CanonicalEncoding.NUDI, "ಕನ್ನಡ", {})]
        )
        return CandidateScorer(config).score(generated)

    def test_zero_applicable_weight_rejects_even_at_zero_threshold(self) -> None:
        original = " \tlegacy\r\n"
        scored = self._score_without_applicable_weight(original)
        generated = scored.generation_result
        (candidate,) = scored.candidate_scores
        self.assertTrue(candidate.is_eligible)
        self.assertEqual(candidate.applicable_weight_sum, 0.0)
        self.assertEqual(candidate.heuristic_score, 0.0)

        for selection_config in (SelectionConfig(min_selection_score=0.0), SelectionConfig()):
            with self.subTest(min_selection_score=selection_config.min_selection_score):
                result = CandidateSelector(selection_config).select(scored)
                self.assertIs(result.outcome, SelectionOutcome.REJECTED_LOW_SCORE)
                self.assertIsNone(result.selected_text)
                self.assertIsNone(result.selected_group)
                self.assertFalse(result.advisory.validation_recommended)
                self.assertTrue(result.advisory.ocr_recommended)
                self.assertTrue(result.advisory.manual_review_required)
                self.assertIn("no_applicable_scoring_evidence", result.advisory.reasons)
                self.assertNotIn("top_group_below_min_selection_score", result.advisory.reasons)
                (group,) = result.ranked_groups
                self.assertEqual(group.group_score, 0.0)
                self.assertIs(group.members[0], candidate)
                self.assertIs(group.representative, candidate)
                self.assertIs(result.scoring_result, scored)
                self.assertIs(result.scoring_result.generation_result, generated)
                self.assertIs(candidate.candidate, generated.candidates[0])
                self.assertEqual(result.preserved_text, original)

    def test_zero_applicable_weight_direct_construction_invariants(self) -> None:
        scored = self._score_without_applicable_weight("legacy")
        (zero,) = scored.candidate_scores
        config = SelectionConfig(min_selection_score=0.0)
        group = CandidateGroup("ಕನ್ನಡ", 0.0, zero, (zero,))

        with self.assertRaisesRegex(ValueError, "selection outcome conflicts"):
            SelectionResult(
                scoring_result=scored,
                config=config,
                outcome=SelectionOutcome.SELECTED,
                selected_text=group.recovered_text,
                preserved_text=scored.generation_result.preserved_text,
                selected_group=group,
                ranked_groups=(group,),
                ineligible_candidates=(),
                advisory=AdvisoryRecommendations(True, False, False),
            )
        with self.assertRaisesRegex(ValueError, "no_applicable_scoring_evidence"):
            SelectionResult(
                scoring_result=scored,
                config=config,
                outcome=SelectionOutcome.REJECTED_LOW_SCORE,
                selected_text=None,
                preserved_text=scored.generation_result.preserved_text,
                selected_group=None,
                ranked_groups=(group,),
                ineligible_candidates=(),
                advisory=AdvisoryRecommendations(
                    False, True, True, ("top_group_below_min_selection_score",)
                ),
            )

    @staticmethod
    def _mixed_applicable_weight_scores() -> SpanScoringResult:
        base = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-zero", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.0, True, (), {}),
                ("conv-positive", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.0, True, (), {}),
            ],
        )
        config = replace(
            base.config, kannada_composition_weight=0.0, content_preservation_weight=1.0
        )
        zero, positive = base.candidate_scores
        # Content preservation is the only weighted metric. Its applicable value can be zero.
        zero = replace(zero, applicable_weight_sum=0.0)
        positive = replace(positive, metrics=replace(positive.metrics, content_preservation=0.0))
        return replace(base, config=config, candidate_scores=(zero, positive))

    def test_identical_output_group_with_positive_weight_member_passes_at_equality(self) -> None:
        scored = self._mixed_applicable_weight_scores()
        result = CandidateSelector(SelectionConfig(min_selection_score=0.0)).select(scored)
        self.assertIs(result.outcome, SelectionOutcome.SELECTED)
        (group,) = result.ranked_groups
        zero, positive = scored.candidate_scores
        self.assertEqual((zero.applicable_weight_sum, positive.applicable_weight_sum), (0.0, 1.0))
        self.assertEqual(group.group_score, 0.0)
        self.assertIs(result.selected_group, group)
        self.assertIs(group.representative, zero)
        self.assertIs(group.members[0], zero)
        self.assertIs(group.members[1], positive)

    def test_config_validation_and_oversized_integers(self) -> None:
        default = SelectionConfig()
        self.assertEqual(default.min_selection_score, DEFAULT_MIN_SELECTION_SCORE)
        self.assertEqual(default.ambiguity_margin, DEFAULT_AMBIGUITY_MARGIN)

        invalid_values = [True, False, "0.72", math.nan, math.inf, -math.inf, -0.01, 1.01, 10**500, -(10**500)]
        for bad in invalid_values:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    SelectionConfig(min_selection_score=bad)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    SelectionConfig(ambiguity_margin=bad)  # type: ignore[arg-type]

        with self.assertRaises(ValueError):
            CandidateSelector(config="bad")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            CandidateSelector().select("bad")  # type: ignore[arg-type]

    def test_all_seven_dispositions_and_empty_whitespace_preserved(self) -> None:
        converter = _StubConverter(
            "conv-a",
            response_factory=lambda conv, req: _make_result(conv.converter_id, CanonicalEncoding.NUDI, str(req.raw_text), "ಕನ್ನಡ"),
        )
        generator = CandidateGenerator(
            [converter],
            config=CandidateGenerationConfig(enabled_converter_ids=frozenset({"conv-a"})),
        )
        scorer = CandidateScorer()
        selector = CandidateSelector()

        # INVALID_INPUT
        inv_sel = selector.select(scorer.score(generator.generate(None)))
        self.assertIs(inv_sel.outcome, SelectionOutcome.INVALID_INPUT)
        self.assertIsNone(inv_sel.selected_text)
        self.assertIsNone(inv_sel.preserved_text)
        self.assertFalse(inv_sel.advisory.validation_recommended)
        self.assertFalse(inv_sel.advisory.ocr_recommended)
        self.assertTrue(inv_sel.advisory.manual_review_required)

        # PRESERVED: Kannada vs English vs empty "" vs whitespace "   " (no truthiness confusion!)
        for text, expect_val in [("ಕನ್ನಡ", True), ("English", False), ("", False), ("   ", False)]:
            gen = generator.generate(text, font_metadata=None)
            self.assertIs(gen.disposition, GenerationDisposition.PRESERVED)
            sel = selector.select(scorer.score(gen))
            self.assertIs(sel.outcome, SelectionOutcome.PRESERVED_INPUT)
            self.assertIsNone(sel.selected_text)
            self.assertEqual(sel.preserved_text, text)
            self.assertIs(sel.advisory.validation_recommended, expect_val)
            self.assertFalse(sel.advisory.ocr_recommended)
            self.assertFalse(sel.advisory.manual_review_required)

        # UNCERTAIN, UNSUPPORTED_LAYOUT, UNKNOWN_LAYOUT, NO_CANDIDATES_GENERATED
        fallback_cases = [
            ("legacy", "Baraha", GenerationDisposition.ABSTAINED_UNCERTAIN, SelectionOutcome.ABSTAINED_DETECTION_UNCERTAIN),
            ("legacy", "Shree-Kan-0851", GenerationDisposition.UNSUPPORTED_LAYOUT, SelectionOutcome.ABSTAINED_UNSUPPORTED_LAYOUT),
            ("PÀ£ÀßqÀ", None, GenerationDisposition.UNKNOWN_LAYOUT, SelectionOutcome.ABSTAINED_UNKNOWN_LAYOUT),
        ]
        for raw, font, exp_disp, exp_out in fallback_cases:
            gen = generator.generate(raw, font_metadata=font)
            self.assertIs(gen.disposition, exp_disp)
            sel = selector.select(scorer.score(gen))
            self.assertIs(sel.outcome, exp_out)
            self.assertIsNone(sel.selected_text)
            self.assertEqual(sel.preserved_text, raw)
            self.assertFalse(sel.advisory.validation_recommended)
            self.assertTrue(sel.advisory.ocr_recommended)
            self.assertTrue(sel.advisory.manual_review_required)

        no_cand_gen = CandidateGenerator([converter]).generate("legacy", font_metadata="Nudi 01 e")
        self.assertIs(no_cand_gen.disposition, GenerationDisposition.NO_CANDIDATES_GENERATED)
        no_cand_sel = selector.select(scorer.score(no_cand_gen))
        self.assertIs(no_cand_sel.outcome, SelectionOutcome.NO_CANDIDATES)
        self.assertIsNone(no_cand_sel.selected_text)
        self.assertEqual(no_cand_sel.preserved_text, "legacy")
        self.assertTrue(no_cand_sel.advisory.ocr_recommended)
        self.assertTrue(no_cand_sel.advisory.manual_review_required)

    def test_single_eligible_candidate_and_no_reexecution(self) -> None:
        gen, stubs = _generate_multi("legacy", [("conv-a", CanonicalEncoding.NUDI, "ಕನ್ನಡ", {})])
        self.assertEqual(stubs[0].convert_calls, 1)
        scored = CandidateScorer().score(gen)
        sel = CandidateSelector().select(scored)
        self.assertEqual(stubs[0].convert_calls, 1)  # no re-execution
        self.assertIs(sel.outcome, SelectionOutcome.SELECTED)
        self.assertEqual(sel.selected_text, "ಕನ್ನಡ")
        self.assertEqual(sel.preserved_text, "legacy")
        self.assertIs(sel.scoring_result, scored)
        self.assertIs(sel.selected_group, sel.ranked_groups[0])
        self.assertTrue(sel.advisory.validation_recommended)
        self.assertFalse(sel.advisory.ocr_recommended)
        self.assertFalse(sel.advisory.manual_review_required)
        self.assertFalse(sel.score_is_calibrated)

    def test_identical_output_grouping_max_score_no_bonus_and_exact_unicode(self) -> None:
        # Three backends: two produce identical NFC "ಕೀ", one produces NFD "ಕ\u0cbf\u0cd5" (must stay separate!)
        scored = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-1", CanonicalEncoding.NUDI, "ಕ\u0cc0", 0.80, True, (), {"unknown_glyphs": None, "malformed_output": None}),
                ("conv-2", CanonicalEncoding.NUDI, "ಕ\u0cc0", 0.90, True, (), {"unknown_glyphs": (), "malformed_output": ()}),
                ("conv-3", CanonicalEncoding.NUDI, "ಕ\u0cbf\u0cd5", 0.81, True, (), {"unknown_glyphs": (), "malformed_output": ()}),
            ],
        )
        sel = CandidateSelector().select(scored)
        self.assertIs(sel.outcome, SelectionOutcome.SELECTED)
        self.assertEqual(len(sel.ranked_groups), 2)
        top = sel.ranked_groups[0]
        # Group score equals max (0.90), NO agreement bonus above 0.90
        self.assertEqual(top.group_score, 0.90)
        self.assertEqual(top.recovered_text, "ಕ\u0cc0")
        self.assertEqual(len(top.members), 2)
        self.assertIs(top.members[0], scored.candidate_scores[0])
        self.assertIs(top.members[1], scored.candidate_scores[1])
        self.assertIs(top.representative, scored.candidate_scores[1])
        # NFC and NFD remained distinct groups
        self.assertEqual(sel.ranked_groups[1].recovered_text, "ಕ\u0cbf\u0cd5")

    def test_ineligible_highest_scoring_and_shared_text_partition(self) -> None:
        # Candidate 0 has highest score 0.99 but is ineligible; Candidate 1 shares recovered_text "ಕನ್ನಡ" and is eligible
        scored = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-bad", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.99, False, (), {"ineligibility_reasons": ("orphan_nukta",)}),
                ("conv-ok", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.85, True, (), {}),
            ],
        )
        sel = CandidateSelector().select(scored)
        self.assertIs(sel.outcome, SelectionOutcome.SELECTED)
        self.assertEqual(len(sel.ineligible_candidates), 1)
        self.assertIs(sel.ineligible_candidates[0], scored.candidate_scores[0])
        self.assertEqual(replace(sel), sel)
        self.assertEqual(sel.selected_group.group_score, 0.85)  # type: ignore[union-attr]
        self.assertEqual(len(sel.selected_group.members), 1)  # type: ignore[union-attr]

        # All candidates ineligible -> NO_ELIGIBLE_CANDIDATES
        all_bad = _synthetic_scored_candidates(
            "legacy",
            [("conv-bad", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.95, False, (), {"ineligibility_reasons": ("orphan_nukta",)})],
        )
        bad_sel = CandidateSelector().select(all_bad)
        self.assertIs(bad_sel.outcome, SelectionOutcome.NO_ELIGIBLE_CANDIDATES)
        self.assertEqual(bad_sel.ranked_groups, ())
        self.assertIsNone(bad_sel.selected_group)
        self.assertIsNone(bad_sel.selected_text)
        self.assertTrue(bad_sel.advisory.ocr_recommended)
        self.assertTrue(bad_sel.advisory.manual_review_required)

    def test_ineligible_sequence_preserves_interleaved_order_and_identity(self) -> None:
        scored = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-z", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.10, False, (), {}),
                ("conv-first", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.90, True, (), {}),
                ("conv-a", CanonicalEncoding.NUDI, "ಕನಾಟಕ", 0.95, False, (), {}),
                ("conv-second", CanonicalEncoding.NUDI, "ಕನಾಟಕ", 0.80, True, (), {}),
                ("conv-m", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.50, False, (), {}),
            ],
        )
        first, middle, last = (scored.candidate_scores[index] for index in (0, 2, 4))
        expected = (first, middle, last)
        cases = (
            (SelectionConfig(), SelectionOutcome.SELECTED),
            (SelectionConfig(min_selection_score=0.95), SelectionOutcome.REJECTED_LOW_SCORE),
            (SelectionConfig(ambiguity_margin=0.20), SelectionOutcome.ABSTAINED_AMBIGUOUS_CANDIDATES),
        )
        for config, outcome in cases:
            with self.subTest(outcome=outcome):
                result = CandidateSelector(config).select(scored)
                self.assertIs(result.outcome, outcome)
                reconstructed = replace(result, ineligible_candidates=expected)
                for current in (result, reconstructed):
                    self.assertEqual(len(current.ineligible_candidates), len(expected))
                    for actual, original in zip(current.ineligible_candidates, expected):
                        self.assertIs(actual, original)
                with self.assertRaisesRegex(ValueError, "ineligible_candidates.*original order"):
                    replace(result, ineligible_candidates=(last, middle, first))

        result = CandidateSelector().select(scored)
        with self.assertRaisesRegex(ValueError, "ineligible_candidates.*original order"):
            replace(result, ineligible_candidates=(middle, last, first))

    def test_ineligible_sequence_rejects_missing_duplicate_and_equal_copy(self) -> None:
        scored = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-bad-a", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.90, False, (), {}),
                ("conv-bad-b", CanonicalEncoding.NUDI, "ಕನಾಟಕ", 0.80, False, (), {}),
                ("conv-ok", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.85, True, (), {}),
            ],
        )
        result = CandidateSelector().select(scored)
        first, second = result.ineligible_candidates
        equal_copy = replace(first)
        self.assertEqual(equal_copy, first)
        self.assertIsNot(equal_copy, first)
        for invalid in ((first,), (first, first), (equal_copy, second)):
            with self.subTest(indices=tuple(item.candidate_index for item in invalid)):
                with self.assertRaises(ValueError):
                    replace(result, ineligible_candidates=invalid)

    def test_all_ineligible_sequence_preserves_original_order_and_identity(self) -> None:
        scored = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-z", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.50, False, (), {}),
                ("conv-a", CanonicalEncoding.NUDI, "ಕನಾಟಕ", 0.90, False, (), {}),
            ],
        )
        result = CandidateSelector().select(scored)
        self.assertIs(result.outcome, SelectionOutcome.NO_ELIGIBLE_CANDIDATES)
        first, second = result.ineligible_candidates
        self.assertIs(first, scored.candidate_scores[0])
        self.assertIs(second, scored.candidate_scores[1])
        self.assertEqual(replace(result), result)
        with self.assertRaisesRegex(ValueError, "ineligible_candidates.*original order"):
            replace(result, ineligible_candidates=(second, first))

    def test_thresholds_margins_and_distinct_zero_margin_ties(self) -> None:
        selector = CandidateSelector(SelectionConfig(min_selection_score=0.72, ambiguity_margin=0.08))

        # Below minimum threshold -> REJECTED_LOW_SCORE (ranked_groups retained!)
        low = _synthetic_scored_candidates("legacy", [("conv-a", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.719999999, True, (), {})])
        low_sel = selector.select(low)
        self.assertIs(low_sel.outcome, SelectionOutcome.REJECTED_LOW_SCORE)
        self.assertEqual(len(low_sel.ranked_groups), 1)
        self.assertIsNone(low_sel.selected_group)
        self.assertIsNone(low_sel.selected_text)
        self.assertTrue(low_sel.advisory.ocr_recommended)
        self.assertTrue(low_sel.advisory.manual_review_required)

        # Equality with min_selection_score passes
        exact_min = _synthetic_scored_candidates("legacy", [("conv-a", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.72, True, (), {})])
        self.assertIs(selector.select(exact_min).outcome, SelectionOutcome.SELECTED)

        # Below ambiguity_margin -> ABSTAINED_AMBIGUOUS_CANDIDATES
        amb = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-1", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.85, True, (), {}),
                ("conv-2", CanonicalEncoding.NUDI, "ಕನಾಟಕ", 0.78, True, (), {}),
            ],
        )
        amb_sel = selector.select(amb)
        self.assertIs(amb_sel.outcome, SelectionOutcome.ABSTAINED_AMBIGUOUS_CANDIDATES)
        self.assertEqual(len(amb_sel.ranked_groups), 2)
        self.assertIsNone(amb_sel.selected_group)
        self.assertTrue(amb_sel.advisory.ocr_recommended)
        self.assertTrue(amb_sel.advisory.manual_review_required)

        # Equality with ambiguity_margin (0.80 - 0.72 == 0.08) passes
        margin_eq = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-1", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.80, True, (), {}),
                ("conv-2", CanonicalEncoding.NUDI, "ಕನಾಟಕ", 0.72, True, (), {}),
            ],
        )
        self.assertIs(selector.select(margin_eq).outcome, SelectionOutcome.SELECTED)

        # Distinct exact tie MUST abstain even when ambiguity_margin == 0.0
        zero_margin_sel = CandidateSelector(SelectionConfig(min_selection_score=0.72, ambiguity_margin=0.0))
        tie = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-1", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.90, True, (), {}),
                ("conv-2", CanonicalEncoding.NUDI, "ಕನಾಟಕ", 0.90, True, (), {}),
            ],
        )
        tie_res = zero_margin_sel.select(tie)
        self.assertIs(tie_res.outcome, SelectionOutcome.ABSTAINED_AMBIGUOUS_CANDIDATES)
        self.assertIsNone(tie_res.selected_text)

        # Zero margin with strict >0 gap selects
        non_tie = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-1", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.900000001, True, (), {}),
                ("conv-2", CanonicalEncoding.NUDI, "ಕನಾಟಕ", 0.90, True, (), {}),
            ],
        )
        self.assertIs(zero_margin_sel.select(non_tie).outcome, SelectionOutcome.SELECTED)

    def test_representative_and_group_tie_breakers(self) -> None:
        # 1. Diagnostic availability breaks equal-score representative tie: full > partial > unavailable
        avail_scored = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-unavail", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.85, True, (), {"unknown_glyphs": None, "malformed_output": None}),
                ("conv-partial", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.85, True, (), {"unknown_glyphs": (), "malformed_output": None}),
                ("conv-full", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.85, True, (), {"unknown_glyphs": (), "malformed_output": ()}),
            ],
        )
        avail_sel = CandidateSelector().select(avail_scored)
        self.assertIs(avail_sel.selected_group.representative, avail_scored.candidate_scores[2])  # type: ignore[union-attr]

        # 2. Diagnostic count breaks equal-score, equal-availability tie: fewer reported diagnostics wins
        u_two = (
            AdapterDiagnostic(AdapterDiagnosticKind.UNKNOWN_GLYPH, DiagnosticSource.BACKEND, DiagnosticPosition(DiagnosticPositionUnit.INPUT_CODE_INDEX, 0)),
            AdapterDiagnostic(AdapterDiagnosticKind.UNKNOWN_GLYPH, DiagnosticSource.BACKEND, DiagnosticPosition(DiagnosticPositionUnit.INPUT_CODE_INDEX, 1)),
        )
        u_one = (
            AdapterDiagnostic(AdapterDiagnosticKind.UNKNOWN_GLYPH, DiagnosticSource.BACKEND, DiagnosticPosition(DiagnosticPositionUnit.INPUT_CODE_INDEX, 0)),
        )
        count_scored = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-2diag", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.85, True, (), {"unknown_glyphs": u_two, "malformed_output": ()}),
                ("conv-1diag", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.85, True, (), {"unknown_glyphs": u_one, "malformed_output": ()}),
            ],
        )
        count_sel = CandidateSelector().select(count_scored)
        self.assertIs(count_sel.selected_group.representative, count_scored.candidate_scores[1])  # type: ignore[union-attr]

        # 3. Lower candidate_index breaks remaining tie
        idx_scored = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-first", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.85, True, (), {}),
                ("conv-second", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.85, True, (), {}),
            ],
        )
        idx_sel = CandidateSelector().select(idx_scored)
        self.assertIs(idx_sel.selected_group.representative, idx_scored.candidate_scores[0])  # type: ignore[union-attr]

        # 4. Group ordering: higher group_score -> better rep availability -> lower rep index (while still abstaining on tie!)
        grp_scored = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-unavail", CanonicalEncoding.NUDI, "ಆಯ್ಕೆ1", 0.88, True, (), {"unknown_glyphs": None, "malformed_output": None}),
                ("conv-full", CanonicalEncoding.NUDI, "ಆಯ್ಕೆ2", 0.88, True, (), {"unknown_glyphs": (), "malformed_output": ()}),
            ],
        )
        grp_sel = CandidateSelector().select(grp_scored)
        self.assertIs(grp_sel.outcome, SelectionOutcome.ABSTAINED_AMBIGUOUS_CANDIDATES)
        self.assertEqual(grp_sel.ranked_groups[0].recovered_text, "ಆಯ್ಕೆ2")
        self.assertEqual(grp_sel.ranked_groups[1].recovered_text, "ಆಯ್ಕೆ1")

    def test_group_wide_warning_preservation_and_informational_warnings(self) -> None:
        # Representative (conv-rep) has NO review flags, but non-representative member (conv-aux)
        # has missing diagnostics + digit ambiguity! Manual review MUST be required and traceable.
        scored = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-rep", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.92, True, (), {"unknown_glyphs": (), "malformed_output": ()}),
                (
                    "conv-aux",
                    CanonicalEncoding.NUDI,
                    "ಕನ್ನಡ",
                    0.85,
                    True,
                    ("diagnostics_unavailable", "zero_as_anusvara_digit_ambiguity"),
                    {
                        "unknown_glyphs": None,
                        "malformed_output": None,
                        "warnings": ("hint_without_registry_font_match",),
                    },
                ),
            ],
        )
        sel = CandidateSelector().select(scored)
        self.assertIs(sel.outcome, SelectionOutcome.SELECTED)
        self.assertTrue(sel.advisory.validation_recommended)
        self.assertFalse(sel.advisory.ocr_recommended)
        self.assertTrue(sel.advisory.manual_review_required)
        self.assertIn("review_flag:diagnostics_unavailable(1:conv-aux)", sel.advisory.reasons)
        self.assertIn("review_flag:zero_as_anusvara_digit_ambiguity(1:conv-aux)", sel.advisory.reasons)
        self.assertEqual(len(sel.selected_group.members), 2)  # type: ignore[union-attr]
        info_reason = "info_warning:hint_without_registry_font_match(1:conv-aux)"
        self.assertIn(info_reason, sel.advisory.reasons)
        review_only = tuple(reason for reason in sel.advisory.reasons if reason != info_reason)
        with self.assertRaisesRegex(ValueError, "informational warning"):
            replace(sel, advisory=replace(sel.advisory, reasons=review_only))
        with self.assertRaisesRegex(ValueError, "group-wide review evidence"):
            replace(sel, advisory=replace(sel.advisory, reasons=(info_reason,)))

        # Purely informational warnings MUST NOT automatically trigger manual_review_required
        info_scored = _synthetic_scored_candidates(
            "legacy",
            [
                (
                    "conv-info",
                    CanonicalEncoding.NUDI_B,
                    "ಕನ್ನಡ",
                    0.95,
                    True,
                    (),
                    {
                        "warnings": ("bilingual_latin_content_present", "hint_without_registry_font_match"),
                        "result_warnings": (
                            AdapterWarning("kle_normalizes_syllables_to_nfc", "NFC", WarningScope.BACKEND_CAPABILITY),
                        ),
                    },
                )
            ],
        )
        info_sel = CandidateSelector().select(info_scored)
        self.assertIs(info_sel.outcome, SelectionOutcome.SELECTED)
        self.assertTrue(info_sel.advisory.validation_recommended)
        self.assertFalse(info_sel.advisory.manual_review_required)
        self.assertIn("info_warning:bilingual_latin_content_present(0:conv-info)", info_sel.advisory.reasons)

    def test_selected_result_requires_all_informational_warning_reasons(self) -> None:
        scored = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-rep", CanonicalEncoding.NUDI_B, "ಕನ್ನಡ", 0.92, True, (), {
                    "warnings": ("bilingual_latin_content_present",),
                }),
                ("conv-aux", CanonicalEncoding.NUDI_B, "ಕನ್ನಡ", 0.85, True, (), {
                    "warnings": ("hint_without_registry_font_match",),
                }),
            ],
        )
        result = CandidateSelector().select(scored)
        self.assertIs(result.outcome, SelectionOutcome.SELECTED)
        (group,) = result.ranked_groups
        self.assertIs(group.representative, scored.candidate_scores[0])
        rep_reason = "info_warning:bilingual_latin_content_present(0:conv-rep)"
        aux_reason = "info_warning:hint_without_registry_font_match(1:conv-aux)"
        self.assertEqual(
            result.advisory, AdvisoryRecommendations(True, False, False, (rep_reason, aux_reason))
        )

        for incomplete in ((), (rep_reason,), (aux_reason,)):
            with self.subTest(reasons=incomplete):
                with self.assertRaisesRegex(ValueError, "informational warning"):
                    replace(result, advisory=replace(result.advisory, reasons=incomplete))

        self.assertEqual(replace(result), result)
        extra_reasons = (rep_reason, aux_reason, "additional_advisory_context")
        extended = replace(result, advisory=replace(result.advisory, reasons=extra_reasons))
        self.assertEqual(extended.advisory.reasons, extra_reasons)
        self.assertFalse(extended.advisory.manual_review_required)

    def test_informational_warning_references_are_unique_per_candidate(self) -> None:
        shared = "hint_without_registry_font_match"
        other = "bilingual_latin_content_present"
        warnings = (shared, other, shared, other)
        adapter_warning = AdapterWarning(shared, "Example hint", WarningScope.BACKEND_CAPABILITY)
        scored = _synthetic_scored_candidates(
            "legacy",
            [
                (
                    "conv-z", CanonicalEncoding.NUDI_B, "ಕನ್ನಡ", 0.85, True, (),
                    {"warnings": warnings, "result_warnings": (adapter_warning,)},
                ),
                ("conv-a", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.90, True, (), {
                    "warnings": (shared, shared),
                }),
                ("conv-z", CanonicalEncoding.KAN_ENG, "ಕನ್ನಡ", 0.95, True, (), {
                    "warnings": (shared,),
                }),
            ],
        )
        selector = CandidateSelector()
        result = selector.select(scored)
        self.assertIs(result.outcome, SelectionOutcome.SELECTED)
        self.assertFalse(result.advisory.manual_review_required)
        self.assertIs(result.scoring_result, scored)
        (group,) = result.ranked_groups
        self.assertIs(group.representative, scored.candidate_scores[2])
        for index, member in enumerate(group.members):
            self.assertIs(member, scored.candidate_scores[index])
            self.assertIs(member.candidate, scored.generation_result.candidates[index])
        self.assertIs(group.members[0].warnings, warnings)
        self.assertEqual(group.members[1].warnings, (shared, shared))
        self.assertIs(group.members[0].candidate.result.warnings[0], adapter_warning)

        canonical = (
            f"info_warning:{other}(0:conv-z)",
            f"info_warning:{shared}(0:conv-z,1:conv-a,2:conv-z)",
        )
        obsolete = (
            f"info_warning:{other}(0:conv-z,0:conv-z)",
            f"info_warning:{shared}(0:conv-z,0:conv-z,1:conv-a,1:conv-a,2:conv-z)",
        )
        with self.subTest("selector emits canonical reasons"):
            self.assertEqual(result.advisory.reasons, canonical)
            self.assertEqual(selector.select(scored).advisory.reasons, canonical)
        with self.subTest("direct construction accepts canonical reasons"):
            reconstructed = replace(result, advisory=replace(result.advisory, reasons=canonical))
            self.assertEqual(reconstructed, result)
        with self.subTest("direct construction rejects obsolete reasons"):
            with self.assertRaisesRegex(ValueError, "informational warning"):
                replace(result, advisory=replace(result.advisory, reasons=obsolete))

    def test_public_contract_invariants_immutability_and_determinism(self) -> None:
        scored = _synthetic_scored_candidates(
            "legacy",
            [
                ("conv-1", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.90, True, (), {}),
                ("conv-2", CanonicalEncoding.NUDI, "ಕನಾಟಕ", 0.75, True, (), {}),
            ],
        )
        selector = CandidateSelector()
        first = selector.select(scored)
        second = selector.select(scored)
        self.assertEqual(first, second)
        self.assertEqual(first.ineligible_candidates, ())
        without_reasons = replace(first, advisory=replace(first.advisory, reasons=()))
        self.assertIs(without_reasons.outcome, SelectionOutcome.SELECTED)
        self.assertEqual(without_reasons.advisory, AdvisoryRecommendations(True, False, False))

        with self.assertRaises(FrozenInstanceError):
            first.selected_text = "mutated"  # type: ignore[misc]

        # Contradictory CandidateGroup constructions
        with self.assertRaises(ValueError):
            CandidateGroup(
                recovered_text="ಕನ್ನಡ",
                group_score=0.50,  # wrong max
                representative=scored.candidate_scores[0],
                members=(scored.candidate_scores[0],),
            )
        with self.assertRaises(ValueError):
            CandidateGroup(
                recovered_text="wrong",
                group_score=0.90,
                representative=scored.candidate_scores[0],
                members=(scored.candidate_scores[0],),
            )

        # Contradictory SelectionResult constructions
        with self.assertRaises(ValueError):
            SelectionResult(
                scoring_result=scored,
                config=SelectionConfig(),
                outcome=SelectionOutcome.SELECTED,
                selected_text="wrong-text",
                preserved_text="legacy",
                selected_group=first.selected_group,
                ranked_groups=first.ranked_groups,
                ineligible_candidates=(),
                advisory=first.advisory,
            )
        with self.assertRaises(ValueError):
            SelectionResult(
                scoring_result=scored,
                config=SelectionConfig(),
                outcome=SelectionOutcome.SELECTED,
                selected_text="ಕನ್ನಡ",
                preserved_text="legacy",
                selected_group=first.selected_group,
                ranked_groups=first.ranked_groups,
                ineligible_candidates=(),
                advisory=first.advisory,
                score_is_calibrated=True,  # forbidden
            )
        with self.assertRaises(ValueError):
            # Missing candidate partition (missing second candidate)
            SelectionResult(
                scoring_result=scored,
                config=SelectionConfig(),
                outcome=SelectionOutcome.SELECTED,
                selected_text="ಕನ್ನಡ",
                preserved_text="legacy",
                selected_group=first.selected_group,
                ranked_groups=(first.ranked_groups[0],),
                ineligible_candidates=(),
                advisory=first.advisory,
            )
        with self.assertRaises(ValueError):
            # Out-of-order ranked_groups
            SelectionResult(
                scoring_result=scored,
                config=SelectionConfig(),
                outcome=SelectionOutcome.SELECTED,
                selected_text="ಕನ್ನಡ",
                preserved_text="legacy",
                selected_group=first.selected_group,
                ranked_groups=(first.ranked_groups[1], first.ranked_groups[0]),
                ineligible_candidates=(),
                advisory=first.advisory,
            )
        with self.assertRaises(ValueError):
            # Wrong representative in CandidateGroup
            dup_scored = _synthetic_scored_candidates(
                "legacy",
                [
                    ("conv-1", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.90, True, (), {"unknown_glyphs": None, "malformed_output": None}),
                    ("conv-2", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.90, True, (), {"unknown_glyphs": (), "malformed_output": ()}),
                ],
            )
            CandidateGroup(
                recovered_text="ಕನ್ನಡ",
                group_score=0.90,
                representative=dup_scored.candidate_scores[0],  # unavailable, should be conv-2
                members=dup_scored.candidate_scores,
            )
        with self.assertRaises(ValueError):
            # SELECTED below threshold
            SelectionResult(
                scoring_result=scored,
                config=SelectionConfig(min_selection_score=0.95),
                outcome=SelectionOutcome.SELECTED,
                selected_text="ಕನ್ನಡ",
                preserved_text="legacy",
                selected_group=first.selected_group,
                ranked_groups=first.ranked_groups,
                ineligible_candidates=(),
                advisory=first.advisory,
            )
        with self.assertRaises(ValueError):
            # SELECTED concealing non-representative member review flag
            flagged_scored = _synthetic_scored_candidates(
                "legacy",
                [
                    ("conv-1", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.92, True, (), {}),
                    ("conv-2", CanonicalEncoding.NUDI, "ಕನ್ನಡ", 0.85, True, ("digit_sequence_changed",), {}),
                ],
            )
            flagged_sel = selector.select(flagged_scored)
            SelectionResult(
                scoring_result=flagged_scored,
                config=SelectionConfig(),
                outcome=SelectionOutcome.SELECTED,
                selected_text="ಕನ್ನಡ",
                preserved_text="legacy",
                selected_group=flagged_sel.selected_group,
                ranked_groups=flagged_sel.ranked_groups,
                ineligible_candidates=(),
                advisory=AdvisoryRecommendations(True, False, False, ("concealed",)),
            )


if __name__ == "__main__":
    unittest.main()
