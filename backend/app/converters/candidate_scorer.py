"""Deterministic, read-only heuristic scorer for generated conversion candidates."""

from __future__ import annotations

import math
import unicodedata
from bisect import bisect_right
from dataclasses import dataclass
from enum import Enum

from .candidate_generator import (
    CandidateGenerationResult,
    GeneratedCandidate,
    GenerationDisposition,
)
from .schemas import (
    AdapterConversionStatus,
    AdapterDiagnostic,
    AdapterDiagnosticKind,
    CanonicalEncoding,
    DiagnosticPositionUnit,
)


_SCORE_PRECISION = 9
_WEIGHT_SUM_TOLERANCE = 1e-6

_KANNADA_BLOCK_START = 0x0C80
_KANNADA_BLOCK_END = 0x0CFF
_KANNADA_DIGIT_START = 0x0CE6
_KANNADA_DIGIT_END = 0x0CEF
_VIRAMA = 0x0CCD
_NUKTA = 0x0CBC
_ZWNJ = "\u200c"
_ZWJ = "\u200d"
_JOINERS = frozenset({_ZWNJ, _ZWJ})
_REPLACEMENT_CHAR = "\ufffd"

_KANNADA_CONSONANTS = frozenset(
    {
        code_point
        for code_point in range(0x0C95, 0x0CBA)
        if unicodedata.category(chr(code_point)) == "Lo"
    }
    | {0x0CDE}
)
_KANNADA_INDEPENDENT_VOWELS = frozenset(
    {
        code_point
        for code_point in range(0x0C85, 0x0C95)
        if unicodedata.category(chr(code_point)) == "Lo"
    }
    | {0x0CE0, 0x0CE1}
)
_KANNADA_OTHER_LETTERS = frozenset({0x0C80, 0x0CBD, 0x0CDD, 0x0CF1, 0x0CF2})
_KANNADA_LENGTH_MARKS = frozenset({0x0CD5, 0x0CD6})
_KANNADA_DEPENDENT_VOWEL_SIGNS = frozenset(
    {
        code_point
        for code_point in (*range(0x0CBE, 0x0CCD), 0x0CE2, 0x0CE3)
        if unicodedata.category(chr(code_point)) in ("Mn", "Mc")
    }
    | _KANNADA_LENGTH_MARKS
)
_KANNADA_POST_BASE_SIGNS = frozenset({0x0C81, 0x0C82, 0x0C83, 0x0CF3})

_BILINGUAL_LAYOUTS = frozenset({CanonicalEncoding.NUDI_B, CanonicalEncoding.KAN_ENG})
_CP1252_UNDEFINED_CODEPOINTS = frozenset({0x0081, 0x008D, 0x008F, 0x0090, 0x009D})
_BENIGN_EXTENDED_SYMBOLS = frozenset(
    "€£¥¢₹©®™°§±×÷–—‘’“”‚„•…†‡‰‹›«»·¬µ¶¼½¾¿¡"
)
# Conservative subset of ASCII glyphs that legacy fonts commonly remap when embedded inside
# Kannada words without whitespace; email/identifier symbols like '@' and '_' are excluded.
_CONTEXTUAL_LEGACY_ASCII_SYMBOLS = frozenset("^~|\\`")
_SAFE_PUNCTUATION = frozenset(".,;:?!()-/%\"'")
_SUCCESS_STATUSES = frozenset(
    {
        AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS,
        AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS,
        AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE,
    }
)
_SEVERE_STRUCTURAL_CODES = frozenset(
    {
        "unassigned_kannada_codepoint",
        "orphan_dependent_vowel_sign",
        "orphan_or_repeated_virama",
        "orphan_nukta",
        "orphan_post_base_sign",
    }
)


class DiagnosticChannelState(str, Enum):
    UNAVAILABLE = "unavailable"
    REPORTED_EMPTY = "reported_empty"
    REPORTED_ISSUES = "reported_issues"


def _validate_unit_float(value: object, name: str) -> float:
    if type(value) is bool or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number in [0.0, 1.0]")
    if isinstance(value, int) and (value < 0 or value > 1):
        raise ValueError(f"{name} must be a finite number in [0.0, 1.0]")
    try:
        numeric = float(value)
    except (OverflowError, TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number in [0.0, 1.0]") from exc
    if not math.isfinite(numeric) or not 0.0 <= numeric <= 1.0:
        raise ValueError(f"{name} must be a finite number in [0.0, 1.0]")
    return round(numeric, _SCORE_PRECISION)


def _validate_optional_unit_float(value: object, name: str) -> float | None:
    if value is None:
        return None
    return _validate_unit_float(value, name)


@dataclass(frozen=True, slots=True)
class ScoringConfig:
    """Provisional, uncalibrated heuristic weights for candidate evaluation."""

    kannada_composition_weight: float = 0.28
    structural_validity_weight: float = 0.24
    residual_legacy_weight: float = 0.18
    adapter_diagnostics_weight: float = 0.12
    length_ratio_weight: float = 0.08
    content_preservation_weight: float = 0.06
    evidence_consistency_weight: float = 0.04

    def __post_init__(self) -> None:
        weights = (
            ("kannada_composition_weight", self.kannada_composition_weight),
            ("structural_validity_weight", self.structural_validity_weight),
            ("residual_legacy_weight", self.residual_legacy_weight),
            ("adapter_diagnostics_weight", self.adapter_diagnostics_weight),
            ("length_ratio_weight", self.length_ratio_weight),
            ("content_preservation_weight", self.content_preservation_weight),
            ("evidence_consistency_weight", self.evidence_consistency_weight),
        )
        total = 0.0
        for field_name, raw_value in weights:
            validated = _validate_unit_float(raw_value, field_name)
            object.__setattr__(self, field_name, validated)
            total += validated
        if total <= 0.0 or abs(total - 1.0) > _WEIGHT_SUM_TOLERANCE:
            raise ValueError(f"scoring weights must sum to 1.0 within {_WEIGHT_SUM_TOLERANCE} (got {total:.9f})")


@dataclass(frozen=True, slots=True)
class MetricBreakdown:
    """Per-metric scores in [0.0, 1.0] (None when not applicable) and diagnostic states."""

    raw_kannada_composition: float | None
    kannada_composition: float | None
    structural_validity: float | None
    residual_legacy: float | None
    adapter_diagnostics: float
    length_ratio: float | None
    content_preservation: float | None
    evidence_consistency: float | None
    unknown_glyphs_state: DiagnosticChannelState
    malformed_output_state: DiagnosticChannelState
    diagnostic_evidence_coverage: float

    def __post_init__(self) -> None:
        for field_name in (
            "raw_kannada_composition",
            "kannada_composition",
            "structural_validity",
            "residual_legacy",
            "length_ratio",
            "content_preservation",
            "evidence_consistency",
        ):
            object.__setattr__(
                self,
                field_name,
                _validate_optional_unit_float(getattr(self, field_name), field_name),
            )
        diag_score = _validate_unit_float(self.adapter_diagnostics, "adapter_diagnostics")
        object.__setattr__(self, "adapter_diagnostics", diag_score)
        if not isinstance(self.unknown_glyphs_state, DiagnosticChannelState):
            raise ValueError("unknown_glyphs_state must be a DiagnosticChannelState")
        if not isinstance(self.malformed_output_state, DiagnosticChannelState):
            raise ValueError("malformed_output_state must be a DiagnosticChannelState")
        coverage = _validate_unit_float(self.diagnostic_evidence_coverage, "diagnostic_evidence_coverage")
        object.__setattr__(self, "diagnostic_evidence_coverage", coverage)

        available_channels = int(
            self.unknown_glyphs_state is not DiagnosticChannelState.UNAVAILABLE
        ) + int(self.malformed_output_state is not DiagnosticChannelState.UNAVAILABLE)
        expected_coverage = round(available_channels / 2.0, _SCORE_PRECISION)
        if coverage != expected_coverage:
            raise ValueError(
                "diagnostic_evidence_coverage must equal available diagnostic channels divided by 2"
            )
        if diag_score > coverage:
            raise ValueError(
                "adapter_diagnostics cannot exceed available diagnostic_evidence_coverage"
            )


def _channel_state(items: tuple[AdapterDiagnostic, ...] | None) -> DiagnosticChannelState:
    if items is None:
        return DiagnosticChannelState.UNAVAILABLE
    if not items:
        return DiagnosticChannelState.REPORTED_EMPTY
    return DiagnosticChannelState.REPORTED_ISSUES


def _compute_weighted_aggregate(
    config: ScoringConfig,
    metrics: MetricBreakdown,
) -> tuple[float, float]:
    """Compute normalized applicable weight share and heuristic score in [0.0, 1.0]."""
    total_configured = (
        config.kannada_composition_weight
        + config.structural_validity_weight
        + config.residual_legacy_weight
        + config.adapter_diagnostics_weight
        + config.length_ratio_weight
        + config.content_preservation_weight
        + config.evidence_consistency_weight
    )
    weighted_terms = (
        (config.kannada_composition_weight, metrics.kannada_composition),
        (config.structural_validity_weight, metrics.structural_validity),
        (config.residual_legacy_weight, metrics.residual_legacy),
        (config.adapter_diagnostics_weight, metrics.adapter_diagnostics),
        (config.length_ratio_weight, metrics.length_ratio),
        (config.content_preservation_weight, metrics.content_preservation),
        (config.evidence_consistency_weight, metrics.evidence_consistency),
    )
    applicable_raw = sum(weight for weight, value in weighted_terms if value is not None)
    if applicable_raw <= 0.0 or total_configured <= 0.0:
        return 0.0, 0.0
    applicable_weight_sum = min(1.0, round(applicable_raw / total_configured, _SCORE_PRECISION))
    if applicable_weight_sum == 0.0:
        return 0.0, 0.0
    weighted_sum = sum(weight * value for weight, value in weighted_terms if value is not None)
    heuristic_score = min(1.0, round(weighted_sum / applicable_raw, _SCORE_PRECISION))
    return applicable_weight_sum, heuristic_score


@dataclass(frozen=True, slots=True)
class CandidateScore:
    """Uncalibrated heuristic evaluation of one GeneratedCandidate."""

    candidate_index: int
    candidate: GeneratedCandidate
    metrics: MetricBreakdown
    applicable_weight_sum: float
    heuristic_score: float
    is_eligible: bool
    ineligibility_reasons: tuple[str, ...] = ()
    review_flags: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.candidate_index) is not int or self.candidate_index < 0:
            raise ValueError("candidate_index must be a non-negative integer")
        if not isinstance(self.candidate, GeneratedCandidate):
            raise ValueError("candidate must be a GeneratedCandidate")
        if not isinstance(self.metrics, MetricBreakdown):
            raise ValueError("metrics must be a MetricBreakdown")
        applicable = _validate_unit_float(self.applicable_weight_sum, "applicable_weight_sum")
        score = _validate_unit_float(self.heuristic_score, "heuristic_score")
        object.__setattr__(self, "applicable_weight_sum", applicable)
        object.__setattr__(self, "heuristic_score", score)
        if applicable == 0.0 and score != 0.0:
            raise ValueError("heuristic_score must be 0.0 when applicable_weight_sum is 0.0")
        expected_u_state = _channel_state(self.candidate.result.unknown_glyphs)
        expected_m_state = _channel_state(self.candidate.result.malformed_output)
        if (
            self.metrics.unknown_glyphs_state is not expected_u_state
            or self.metrics.malformed_output_state is not expected_m_state
        ):
            raise ValueError("metrics diagnostic states conflict with candidate ConverterResult")
        if type(self.is_eligible) is not bool:
            raise ValueError("is_eligible must be a boolean")
        for collection_name in ("ineligibility_reasons", "review_flags", "warnings"):
            items = getattr(self, collection_name)
            if not isinstance(items, tuple) or any(
                not isinstance(item, str) or not item for item in items
            ):
                raise ValueError(f"{collection_name} must be a tuple of non-empty strings")
        if self.is_eligible and self.ineligibility_reasons:
            raise ValueError("eligible candidates cannot contain ineligibility_reasons")
        if not self.is_eligible and not self.ineligibility_reasons:
            raise ValueError("ineligible candidates require at least one ineligibility reason")


@dataclass(frozen=True, slots=True)
class SpanScoringResult:
    """Unranked heuristic scoring output preserving CE-06 generation provenance."""

    generation_result: CandidateGenerationResult
    config: ScoringConfig
    candidate_scores: tuple[CandidateScore, ...] = ()
    score_is_calibrated: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.generation_result, CandidateGenerationResult):
            raise ValueError("generation_result must be a CandidateGenerationResult")
        if not isinstance(self.config, ScoringConfig):
            raise ValueError("config must be a ScoringConfig")
        if not isinstance(self.candidate_scores, tuple) or any(
            not isinstance(item, CandidateScore) for item in self.candidate_scores
        ):
            raise ValueError("candidate_scores must be an immutable tuple of CandidateScore")
        if self.score_is_calibrated is not False:
            raise ValueError("heuristic scores cannot be marked as calibrated probabilities")

        if self.generation_result.disposition is not GenerationDisposition.CANDIDATES_GENERATED:
            if self.candidate_scores:
                raise ValueError("non-candidate dispositions must produce empty candidate_scores")
            return

        candidates = self.generation_result.candidates
        if len(self.candidate_scores) != len(candidates):
            raise ValueError("candidate_scores must align 1:1 with generation_result.candidates")
        for index, (score_item, candidate) in enumerate(zip(self.candidate_scores, candidates)):
            if score_item.candidate_index != index or score_item.candidate is not candidate:
                raise ValueError("candidate_scores must preserve generation_result.candidates order and identity")
            expected_applicable, expected_score = _compute_weighted_aggregate(self.config, score_item.metrics)
            if (
                score_item.applicable_weight_sum != expected_applicable
                or score_item.heuristic_score != expected_score
            ):
                raise ValueError("candidate_score aggregate values conflict with config and metric breakdown")


@dataclass(frozen=True, slots=True)
class _CompositionCounts:
    kannada_letters: int
    kannada_marks: int
    kannada_unassigned: int
    kannada_digits: int
    kannada_punctuation: int
    joiners: int
    whitespace: int
    latin_letters: int
    latin_marks: int
    ascii_digits: int
    other_digits: int
    non_kannada_punctuation: int
    other_non_neutral: int


def _is_kannada_block(code_point: int) -> bool:
    return _KANNADA_BLOCK_START <= code_point <= _KANNADA_BLOCK_END


def _is_latin_letter(ch: str, cat: str) -> bool:
    return bool(cat) and cat[0] == "L" and "LATIN" in unicodedata.name(ch, "")


def _is_latin_combining_mark(ch: str, cat: str) -> bool:
    return cat == "Mn" and 0x0300 <= ord(ch) <= 0x036F


def _partition_text(text: str) -> tuple[_CompositionCounts, set[int]]:
    k_letters = 0
    k_marks = 0
    k_unassigned = 0
    k_digits = 0
    k_punct = 0
    joiners = 0
    whitespace = 0
    latin_letters = 0
    latin_marks = 0
    ascii_digits = 0
    other_digits = 0
    non_kannada_punct = 0
    other_non_neutral = 0
    latin_indices: set[int] = set()

    for idx, ch in enumerate(text):
        code_point = ord(ch)
        cat = unicodedata.category(ch)
        if ch.isspace():
            whitespace += 1
        elif ch in _JOINERS:
            joiners += 1
        elif _is_kannada_block(code_point):
            if cat == "Lo":
                k_letters += 1
            elif cat in ("Mn", "Mc"):
                k_marks += 1
            elif _KANNADA_DIGIT_START <= code_point <= _KANNADA_DIGIT_END:
                k_digits += 1
            elif cat == "Po":
                k_punct += 1
            elif cat == "Cn":
                k_unassigned += 1
            else:
                other_non_neutral += 1
        elif _is_latin_letter(ch, cat):
            latin_letters += 1
            latin_indices.add(idx)
        elif _is_latin_combining_mark(ch, cat) and (idx - 1) in latin_indices:
            latin_marks += 1
            latin_indices.add(idx)
        elif ch.isascii() and ch.isdigit():
            ascii_digits += 1
        elif cat == "Nd":
            other_digits += 1
        elif cat[0] in ("P", "S"):
            non_kannada_punct += 1
        else:
            other_non_neutral += 1

    return (
        _CompositionCounts(
            kannada_letters=k_letters,
            kannada_marks=k_marks,
            kannada_unassigned=k_unassigned,
            kannada_digits=k_digits,
            kannada_punctuation=k_punct,
            joiners=joiners,
            whitespace=whitespace,
            latin_letters=latin_letters,
            latin_marks=latin_marks,
            ascii_digits=ascii_digits,
            other_digits=other_digits,
            non_kannada_punctuation=non_kannada_punct,
            other_non_neutral=other_non_neutral,
        ),
        latin_indices,
    )


def _is_valid_decomposed_vowel_extension(
    text: str,
    index: int,
    code_point: int,
    valid_vowel_indices: set[int],
) -> bool:
    if index == 0 or (index - 1) not in valid_vowel_indices:
        return False
    prev_cp = ord(text[index - 1])
    if code_point == 0x0CD5:
        if prev_cp in (0x0CBF, 0x0CC6, 0x0CCA):
            return True
        if prev_cp == 0x0CC2 and index >= 2 and ord(text[index - 2]) == 0x0CC6 and (index - 2) in valid_vowel_indices:
            return True
        return False
    if code_point == 0x0CD6:
        return prev_cp == 0x0CC6
    if code_point == 0x0CC2:
        return prev_cp == 0x0CC6
    return False


def _analyze_kannada_structure(
    text: str,
    counts: _CompositionCounts,
) -> tuple[float | None, set[int], set[str], set[str]]:
    d_kan = counts.kannada_letters + counts.kannada_marks + counts.kannada_unassigned
    if d_kan == 0:
        return None, set(), set(), set()

    severe_indices: set[int] = set()
    soft_indices: set[int] = set()
    severe_codes: set[str] = set()
    review_codes: set[str] = set()

    valid_nukta_indices: set[int] = set()
    valid_virama_indices: set[int] = set()
    valid_joiner_indices: set[int] = set()
    valid_vowel_indices: set[int] = set()
    valid_post_base_indices: set[int] = set()
    repeated_post_base_indices: set[int] = set()
    kannada_adjacent_joiners = 0

    length = len(text)
    for idx, ch in enumerate(text):
        cp = ord(ch)
        if ch in _JOINERS:
            prev_kan = idx > 0 and _is_kannada_block(ord(text[idx - 1]))
            next_kan = idx + 1 < length and _is_kannada_block(ord(text[idx + 1]))
            if not (prev_kan or next_kan):
                continue
            kannada_adjacent_joiners += 1
            prev_cp = ord(text[idx - 1]) if idx > 0 else None
            next_cp = ord(text[idx + 1]) if idx + 1 < length else None
            valid_joiner = False
            if (idx - 1) in valid_virama_indices:
                if ch == _ZWNJ:
                    valid_joiner = next_cp != _VIRAMA
                else:
                    valid_joiner = next_cp in _KANNADA_CONSONANTS or (
                        next_cp is not None and _is_kannada_block(next_cp) and next_cp != _VIRAMA
                    )
            elif prev_cp in _KANNADA_CONSONANTS and next_cp == _VIRAMA and ch == _ZWJ:
                valid_joiner = True
            if valid_joiner:
                valid_joiner_indices.add(idx)
            else:
                soft_indices.add(idx)
                review_codes.add("stray_kannada_joiner")
            continue

        if not _is_kannada_block(cp):
            continue

        cat = unicodedata.category(ch)
        if cat == "Cn":
            severe_indices.add(idx)
            severe_codes.add("unassigned_kannada_codepoint")
            continue

        prev_cp = ord(text[idx - 1]) if idx > 0 else None

        if cp == _NUKTA:
            if prev_cp in _KANNADA_CONSONANTS:
                valid_nukta_indices.add(idx)
                continue
            severe_indices.add(idx)
            severe_codes.add("orphan_nukta")
            continue

        if cp == _VIRAMA:
            valid_base = (
                prev_cp in _KANNADA_CONSONANTS
                or (idx - 1) in valid_nukta_indices
                or (
                    idx >= 2
                    and text[idx - 1] == _ZWJ
                    and (idx - 1) in valid_joiner_indices
                    and ord(text[idx - 2]) in _KANNADA_CONSONANTS
                )
            )
            if valid_base:
                valid_virama_indices.add(idx)
                continue
            severe_indices.add(idx)
            severe_codes.add("orphan_or_repeated_virama")
            continue

        if cp in _KANNADA_DEPENDENT_VOWEL_SIGNS:
            if cp in _KANNADA_LENGTH_MARKS:
                if _is_valid_decomposed_vowel_extension(text, idx, cp, valid_vowel_indices):
                    valid_vowel_indices.add(idx)
                    continue
                severe_indices.add(idx)
                severe_codes.add("orphan_dependent_vowel_sign")
                continue

            valid_consonant_base = prev_cp in _KANNADA_CONSONANTS or (idx - 1) in valid_nukta_indices
            if valid_consonant_base or _is_valid_decomposed_vowel_extension(text, idx, cp, valid_vowel_indices):
                valid_vowel_indices.add(idx)
                continue
            severe_indices.add(idx)
            severe_codes.add("orphan_dependent_vowel_sign")
            continue

        if cp in _KANNADA_POST_BASE_SIGNS:
            valid_post_base = (
                prev_cp in _KANNADA_CONSONANTS
                or prev_cp in _KANNADA_INDEPENDENT_VOWELS
                or prev_cp in _KANNADA_OTHER_LETTERS
                or (idx - 1) in valid_nukta_indices
                or (idx - 1) in valid_vowel_indices
            )
            if valid_post_base:
                valid_post_base_indices.add(idx)
                continue
            if (idx - 1) in valid_post_base_indices or (idx - 1) in repeated_post_base_indices:
                soft_indices.add(idx)
                repeated_post_base_indices.add(idx)
                review_codes.add("repeated_post_base_sign")
            else:
                severe_indices.add(idx)
                severe_codes.add("orphan_post_base_sign")

    offending_indices = severe_indices | soft_indices
    denominator = d_kan + kannada_adjacent_joiners
    validity = round(max(0.0, 1.0 - (len(offending_indices) / denominator)), _SCORE_PRECISION)
    return validity, offending_indices, severe_codes, review_codes


def _is_cp1252_high_range(ch: str) -> bool:
    try:
        encoded = ch.encode("cp1252", errors="strict")
    except UnicodeEncodeError:
        return False
    return len(encoded) == 1 and encoded[0] >= 0x80


def _analyze_residual_legacy(
    text: str,
    counts: _CompositionCounts,
    latin_indices: set[int],
) -> tuple[float | None, set[str], set[str], set[str]]:
    """Evaluate strong corruption vs conservative contextual legacy indicators.

    Limitations:
    - Single ambiguous ASCII glyphs or isolated CP1252 high-range glyphs emit
      informational warnings without numerical penalties so legitimate emails,
      identifiers, currency, punctuation, and accented names are not penalized.
    - Numerical residual penalties require strong corruption (U+FFFD, C0/C1
      controls, undefined CP1252 code points) or repeated contextual legacy
      evidence (>=2 Kannada-embedded legacy-symbol glitches or >=3 isolated
      non-benign high-range CP1252 glyphs lacking Latin-word neighbors).
    """
    non_ws_len = len(text) - counts.whitespace
    if non_ws_len <= 0:
        return None, set(), set(), set()

    hard_failures: set[str] = set()
    review_flags: set[str] = set()
    warnings: set[str] = set()
    penalized_indices: set[int] = set()

    length = len(text)
    embedded_ascii_indices: list[int] = []
    suspicious_high_indices: list[int] = []

    for idx, ch in enumerate(text):
        cp = ord(ch)
        if ch == _REPLACEMENT_CHAR:
            hard_failures.add("replacement_character_present")
            penalized_indices.add(idx)
            continue
        if not ch.isspace() and (cp < 0x20 or 0x7F <= cp <= 0x9F):
            hard_failures.add("control_character_present")
            penalized_indices.add(idx)
            continue
        if cp in _CP1252_UNDEFINED_CODEPOINTS:
            penalized_indices.add(idx)
            review_flags.add("cp1252_undefined_characters_present")
            continue

        prev_kan = idx > 0 and _is_kannada_block(ord(text[idx - 1]))
        next_kan = idx + 1 < length and _is_kannada_block(ord(text[idx + 1]))

        if ch in _CONTEXTUAL_LEGACY_ASCII_SYMBOLS and (prev_kan or next_kan):
            embedded_ascii_indices.append(idx)
            continue

        if _is_cp1252_high_range(ch) and ch not in _BENIGN_EXTENDED_SYMBOLS:
            if idx in latin_indices:
                has_latin_neighbor = ((idx - 1) in latin_indices) or ((idx + 1) in latin_indices)
                if not has_latin_neighbor:
                    suspicious_high_indices.append(idx)
            elif unicodedata.category(ch)[0] not in ("P", "S"):
                suspicious_high_indices.append(idx)
            else:
                # Non-benign CP1252 symbol outside standard punctuation/currency whitelist
                if prev_kan or next_kan or not ch.isalnum():
                    suspicious_high_indices.append(idx)

    if len(embedded_ascii_indices) >= 2:
        penalized_indices.update(embedded_ascii_indices)
        review_flags.add("contextual_residual_legacy_glyphs")
    elif embedded_ascii_indices:
        warnings.add("isolated_ambiguous_symbol_observed")

    if len(suspicious_high_indices) >= 3:
        penalized_indices.update(suspicious_high_indices)
        review_flags.add("contextual_residual_legacy_glyphs")
    elif suspicious_high_indices:
        warnings.add("isolated_high_range_cp1252_observed")

    if penalized_indices:
        warnings.add("residual_legacy_indicators_detected")

    score = round(max(0.0, 1.0 - (len(penalized_indices) / non_ws_len)), _SCORE_PRECISION)
    return score, hard_failures, review_flags, warnings


def _coalesce_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not intervals:
        return []
    sorted_intervals = sorted(intervals)
    merged: list[tuple[int, int]] = [sorted_intervals[0]]
    for start, end in sorted_intervals[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            if end > prev_end:
                merged[-1] = (prev_start, end)
        else:
            merged.append((start, end))
    return merged


def _merged_interval_coverage(intervals: list[tuple[int, int]]) -> int:
    return sum(end - start for start, end in _coalesce_intervals(intervals))


def _index_in_merged_intervals(
    index: int,
    merged_intervals: list[tuple[int, int]],
    starts: list[int],
) -> bool:
    pos = bisect_right(starts, index) - 1
    if pos < 0:
        return False
    start, end = merged_intervals[pos]
    return start <= index < end


def _analyze_diagnostics(
    result_obj,
    original_text: str,
    recovered_text: str,
    structural_offending_indices: set[int],
) -> tuple[
    float,
    DiagnosticChannelState,
    DiagnosticChannelState,
    float,
    set[str],
    set[str],
    set[str],
]:
    unknown = result_obj.unknown_glyphs
    malformed = result_obj.malformed_output
    adapter_diags = result_obj.adapter_diagnostics

    unknown_state = _channel_state(unknown)
    malformed_state = _channel_state(malformed)
    available_channels = int(unknown is not None) + int(malformed is not None)
    coverage = round(available_channels / 2.0, _SCORE_PRECISION)

    hard_failures: set[str] = set()
    review_flags: set[str] = set()
    warnings: set[str] = set()

    if available_channels == 0:
        review_flags.add("diagnostics_unavailable")
        warnings.add("backend_diagnostics_unavailable")
    elif available_channels == 1:
        review_flags.add("diagnostics_partially_unavailable")
        warnings.add("backend_diagnostics_partially_unavailable")

    input_code_len = len(original_text)
    try:
        cp1252_byte_len: int | None = len(original_text.encode("cp1252", errors="strict"))
    except UnicodeEncodeError:
        cp1252_byte_len = None

    if unknown is None:
        unknown_contrib = 0.0
    else:
        code_intervals: list[tuple[int, int]] = []
        byte_intervals: list[tuple[int, int]] = []
        positionless_unknown = 0
        invalid_unknown = 0

        for diag in unknown:
            pos = diag.position
            if pos is None:
                positionless_unknown += 1
                continue
            start = pos.start
            end = pos.end if pos.end is not None else start + 1
            if pos.unit is DiagnosticPositionUnit.INPUT_CODE_INDEX:
                if end > input_code_len:
                    invalid_unknown += 1
                    hard_failures.add("inconsistent_adapter_diagnostics")
                    review_flags.add("diagnostic_coordinate_out_of_bounds")
                    warnings.add("diagnostic_coordinate_out_of_bounds")
                else:
                    code_intervals.append((start, end))
            elif pos.unit is DiagnosticPositionUnit.INPUT_BYTE_OFFSET:
                if cp1252_byte_len is None:
                    invalid_unknown += 1
                    hard_failures.add("inconsistent_adapter_diagnostics")
                    review_flags.add("diagnostic_cp1252_denominator_unavailable")
                    warnings.add("diagnostic_cp1252_denominator_unavailable")
                elif end > cp1252_byte_len:
                    invalid_unknown += 1
                    hard_failures.add("inconsistent_adapter_diagnostics")
                    review_flags.add("diagnostic_coordinate_out_of_bounds")
                    warnings.add("diagnostic_coordinate_out_of_bounds")
                else:
                    byte_intervals.append((start, end))
            else:
                invalid_unknown += 1
                hard_failures.add("inconsistent_adapter_diagnostics")
                review_flags.add("diagnostic_unit_mismatch")
                warnings.add("diagnostic_unit_mismatch")

        if cp1252_byte_len is not None and cp1252_byte_len == input_code_len:
            covered_unknown = _merged_interval_coverage(code_intervals + byte_intervals)
            unknown_units = covered_unknown + positionless_unknown + invalid_unknown
            unknown_penalty = min(1.0, unknown_units / max(1, input_code_len))
        else:
            code_cov = _merged_interval_coverage(code_intervals)
            byte_cov = _merged_interval_coverage(byte_intervals)
            code_ratio = code_cov / max(1, input_code_len)
            byte_ratio = (byte_cov / max(1, cp1252_byte_len)) if cp1252_byte_len is not None else 0.0
            extra_ratio = (positionless_unknown + invalid_unknown) / max(1, input_code_len)
            unknown_penalty = min(1.0, code_ratio + byte_ratio + extra_ratio)

        if unknown:
            warnings.add("unknown_glyphs_reported")
            review_flags.add("unknown_glyphs_reported")
        unknown_contrib = max(0.0, 1.0 - unknown_penalty)

    output_len = len(recovered_text)
    if malformed is None:
        malformed_contrib = 0.0
    else:
        malformed_intervals: list[tuple[int, int]] = []
        positionless_malformed = 0
        invalid_malformed = 0

        for diag in malformed:
            pos = diag.position
            if pos is None:
                positionless_malformed += 1
                continue
            if pos.unit is not DiagnosticPositionUnit.OUTPUT_CODE_POINT or pos.end is None:
                invalid_malformed += 1
                hard_failures.add("inconsistent_adapter_diagnostics")
                review_flags.add("diagnostic_unit_mismatch")
                warnings.add("diagnostic_unit_mismatch")
                continue
            if pos.end > output_len:
                invalid_malformed += 1
                hard_failures.add("inconsistent_adapter_diagnostics")
                review_flags.add("diagnostic_coordinate_out_of_bounds")
                warnings.add("diagnostic_coordinate_out_of_bounds")
                continue
            malformed_intervals.append((pos.start, pos.end))

        merged_malformed = _coalesce_intervals(malformed_intervals)
        malformed_total_cov = sum(end - start for start, end in merged_malformed)
        if structural_offending_indices and merged_malformed:
            starts = [start for start, _ in merged_malformed]
            overlap_count = sum(
                1
                for idx in structural_offending_indices
                if _index_in_merged_intervals(idx, merged_malformed, starts)
            )
        else:
            overlap_count = 0
        uncovered_malformed = malformed_total_cov - overlap_count
        malformed_units = uncovered_malformed + positionless_malformed + invalid_malformed
        malformed_penalty = min(1.0, malformed_units / max(1, output_len))
        if malformed:
            warnings.add("malformed_output_reported")
            review_flags.add("malformed_output_reported")
        malformed_contrib = max(0.0, 1.0 - malformed_penalty)

    combined = 0.5 * unknown_contrib + 0.5 * malformed_contrib
    if any(diag.kind is AdapterDiagnosticKind.EMPTY_OUTPUT_FOR_NONEMPTY_INPUT for diag in adapter_diags):
        combined *= 0.5
        warnings.add("empty_output_for_nonempty_input")

    return (
        round(combined, _SCORE_PRECISION),
        unknown_state,
        malformed_state,
        coverage,
        hard_failures,
        review_flags,
        warnings,
    )


def _leading_whitespace(text: str) -> str:
    idx = 0
    while idx < len(text) and text[idx].isspace():
        idx += 1
    return text[:idx]


def _trailing_whitespace(text: str) -> str:
    idx = len(text)
    while idx > 0 and text[idx - 1].isspace():
        idx -= 1
    return text[idx:]


def _ordered_newlines(text: str) -> tuple[str, ...]:
    tokens: list[str] = []
    idx = 0
    length = len(text)
    while idx < length:
        ch = text[idx]
        if ch == "\r":
            if idx + 1 < length and text[idx + 1] == "\n":
                tokens.append("\r\n")
                idx += 2
            else:
                tokens.append("\r")
                idx += 1
        elif ch == "\n":
            tokens.append("\n")
            idx += 1
        else:
            idx += 1
    return tuple(tokens)


def _ordered_digits(text: str) -> tuple[int, ...]:
    return tuple(
        unicodedata.digit(ch)
        for ch in text
        if unicodedata.category(ch) == "Nd"
    )


def _ordered_safe_punctuation(text: str) -> tuple[str, ...]:
    return tuple(ch for ch in text if ch in _SAFE_PUNCTUATION)


def _positional_sequence_match(
    seq_a: tuple[object, ...],
    seq_b: tuple[object, ...],
) -> float | None:
    """Linear-time positional preservation heuristic: matching positions / max(len(A), len(B))."""
    if not seq_a and not seq_b:
        return None
    denom = max(len(seq_a), len(seq_b))
    matches = sum(1 for item_a, item_b in zip(seq_a, seq_b) if item_a == item_b)
    return matches / denom


def _analyze_length_ratio(
    original_text: str,
    recovered_text: str,
    recovered_ws: int,
) -> tuple[float | None, set[str], set[str]]:
    orig_ws = sum(1 for ch in original_text if ch.isspace())
    orig_nw = len(original_text) - orig_ws
    if orig_nw <= 0:
        return None, set(), set()

    rec_nw = len(recovered_text) - recovered_ws
    ratio = rec_nw / orig_nw
    review_flags: set[str] = set()
    warnings: set[str] = set()

    if 0.35 <= ratio <= 2.0:
        score = 1.0
    elif ratio < 0.35:
        score = max(0.0, ratio / 0.35)
        if orig_nw >= 4:
            review_flags.add("suspicious_length_contraction")
            warnings.add("suspicious_length_contraction")
    else:
        score = max(0.0, 1.0 - (ratio - 2.0) / 2.0)
        review_flags.add("suspicious_length_expansion")
        warnings.add("suspicious_length_expansion")

    return round(score, _SCORE_PRECISION), review_flags, warnings


def _analyze_content_preservation(
    original_text: str,
    recovered_text: str,
    recovered_ws: int,
    effective_options: tuple[tuple[str, object], ...],
) -> tuple[float | None, set[str], set[str]]:
    """Evaluate bounded whitespace, digit, and punctuation preservation heuristics.

    Limitations:
    - Whitespace-count comparisons cannot establish exact internal whitespace
      preservation when non-edge whitespace shifts between tokens.
    - Digit and punctuation comparisons use linear-time positional matching, not
      edit distance or verified information loss.
    """
    if original_text == "":
        return None, set(), set()

    review_flags: set[str] = set()
    warnings: set[str] = set()
    sub_scores: list[float] = []

    orig_ws = sum(1 for ch in original_text if ch.isspace())
    if orig_ws > 0 or recovered_ws > 0:
        ws_score = 1.0 - abs(orig_ws - recovered_ws) / max(1, orig_ws + recovered_ws)
        if _leading_whitespace(original_text) != _leading_whitespace(recovered_text) or _trailing_whitespace(
            original_text
        ) != _trailing_whitespace(recovered_text):
            ws_score -= 0.25
            review_flags.add("edge_whitespace_altered")
            warnings.add("edge_whitespace_altered")
        if _ordered_newlines(original_text) != _ordered_newlines(recovered_text):
            ws_score -= 0.25
            review_flags.add("newline_structure_altered")
            warnings.add("newline_structure_altered")
        sub_scores.append(min(1.0, max(0.0, ws_score)))

    orig_digits = _ordered_digits(original_text)
    rec_digits = _ordered_digits(recovered_text)
    digit_score = _positional_sequence_match(orig_digits, rec_digits)
    if digit_score is not None:
        sub_scores.append(digit_score)
        options_map = dict(effective_options)
        zero_as_anusvara = options_map.get("zero_as_anusvara") is True
        orig_zeros = sum(1 for d in orig_digits if d == 0)
        rec_zeros = sum(1 for d in rec_digits if d == 0)
        if zero_as_anusvara and orig_zeros > rec_zeros:
            review_flags.add("zero_as_anusvara_digit_ambiguity")
            warnings.add("zero_as_anusvara_digit_ambiguity")
        if orig_digits != rec_digits:
            review_flags.add("digit_sequence_changed")
            warnings.add("digit_sequence_changed")

    orig_punct = _ordered_safe_punctuation(original_text)
    rec_punct = _ordered_safe_punctuation(recovered_text)
    punct_score = _positional_sequence_match(orig_punct, rec_punct)
    if punct_score is not None:
        sub_scores.append(punct_score)
        if orig_punct != rec_punct:
            review_flags.add("punctuation_sequence_changed")
            warnings.add("punctuation_sequence_changed")

    if not sub_scores:
        return None, review_flags, warnings

    mean_score = min(1.0, max(0.0, sum(sub_scores) / len(sub_scores)))
    return round(mean_score, _SCORE_PRECISION), review_flags, warnings


class CandidateScorer:
    """Evaluates CE-06 candidates deterministically without selecting or mutating text."""

    def __init__(self, config: ScoringConfig | None = None) -> None:
        if config is None:
            resolved_config = ScoringConfig()
        elif isinstance(config, ScoringConfig):
            resolved_config = config
        else:
            raise ValueError("config must be a ScoringConfig or None")
        self._config = resolved_config

    @property
    def config(self) -> ScoringConfig:
        return self._config

    def score(self, generation_result: CandidateGenerationResult) -> SpanScoringResult:
        if not isinstance(generation_result, CandidateGenerationResult):
            raise ValueError("generation_result must be a CandidateGenerationResult")

        if generation_result.disposition is not GenerationDisposition.CANDIDATES_GENERATED:
            return SpanScoringResult(
                generation_result=generation_result,
                config=self._config,
                candidate_scores=(),
            )

        candidate_scores = tuple(
            self._score_candidate(index, candidate, generation_result)
            for index, candidate in enumerate(generation_result.candidates)
        )
        return SpanScoringResult(
            generation_result=generation_result,
            config=self._config,
            candidate_scores=candidate_scores,
        )

    def _score_candidate(
        self,
        index: int,
        candidate: GeneratedCandidate,
        generation_result: CandidateGenerationResult,
    ) -> CandidateScore:
        result_obj = candidate.result
        original_text = generation_result.original_text
        recovered_text = result_obj.recovered_text

        ineligibility: set[str] = set()
        review_flags: set[str] = set()
        warnings: set[str] = set()

        if (
            not isinstance(original_text, str)
            or not isinstance(recovered_text, str)
            or result_obj.original_text != original_text
            or result_obj.status not in _SUCCESS_STATUSES
        ):
            ineligibility.add("invalid_candidate_contract")

        if original_text is None:
            original_text = ""
        if recovered_text is None:
            recovered_text = ""

        detection_candidates = {item.encoding: item for item in generation_result.detection.candidates}
        detected_candidate = detection_candidates.get(candidate.encoding)
        if detected_candidate is None or candidate.converter_id not in detected_candidate.supported_by:
            ineligibility.add("candidate_capability_mismatch")

        # Inspect actual detector evidence codes as non-scoring context; CE-06 routing
        # satisfaction alone never receives an artificial quality bonus.
        matching_evidence_codes = {
            ev.code
            for ev in generation_result.detection.evidence
            if ev.layout is candidate.encoding
        }
        if "baraha_alias_hint" in matching_evidence_codes:
            review_flags.add("baraha_alias_unverified")
        if matching_evidence_codes and "font_matched" not in matching_evidence_codes:
            warnings.add("hint_without_registry_font_match")

        counts, latin_indices = _partition_text(recovered_text)
        substantive_input = original_text.strip() != ""

        if substantive_input and (
            recovered_text.strip() == ""
            or any(
                diag.kind is AdapterDiagnosticKind.EMPTY_OUTPUT_FOR_NONEMPTY_INPUT
                for diag in result_obj.adapter_diagnostics
            )
        ):
            ineligibility.add("empty_recovery_for_substantive_input")

        structural_validity, structural_indices, severe_struct_codes, struct_review = _analyze_kannada_structure(
            recovered_text,
            counts,
        )
        ineligibility.update(severe_struct_codes & _SEVERE_STRUCTURAL_CODES)
        review_flags.update(struct_review)

        offending_mark_count = sum(
            1
            for idx in structural_indices
            if _is_kannada_block(ord(recovered_text[idx]))
            and unicodedata.category(recovered_text[idx]) in ("Mn", "Mc")
        )

        latin_total = counts.latin_letters + counts.latin_marks
        d_script = (
            counts.kannada_letters
            + counts.kannada_marks
            + counts.kannada_unassigned
            + latin_total
            + counts.other_non_neutral
        )
        if d_script == 0:
            raw_comp: float | None = None
            layout_comp: float | None = None
        elif counts.kannada_letters == 0:
            raw_comp = 0.0
            layout_comp = 0.0
        else:
            raw_kan = counts.kannada_letters + counts.kannada_marks
            valid_kan = counts.kannada_letters + max(0, counts.kannada_marks - offending_mark_count)
            raw_comp = round(raw_kan / d_script, _SCORE_PRECISION)
            if candidate.encoding in _BILINGUAL_LAYOUTS:
                d_bilingual = (
                    counts.kannada_letters
                    + counts.kannada_marks
                    + counts.kannada_unassigned
                    + counts.other_non_neutral
                )
                layout_comp = round(valid_kan / d_bilingual, _SCORE_PRECISION)
            else:
                layout_comp = round(valid_kan / d_script, _SCORE_PRECISION)

        if substantive_input and counts.kannada_letters == 0 and recovered_text.strip() != "":
            ineligibility.add("no_kannada_letters_in_recovered_output")
        if counts.kannada_letters > 0 and latin_total > 0:
            if candidate.encoding in _BILINGUAL_LAYOUTS:
                warnings.add("bilingual_latin_content_present")
            else:
                review_flags.add("mixed_language_output")
        if counts.kannada_letters > 0 and counts.other_non_neutral > 0:
            review_flags.add("unsupported_mixed_script_output")

        residual_legacy, res_hard, res_review, res_warnings = _analyze_residual_legacy(
            recovered_text,
            counts,
            latin_indices,
        )
        ineligibility.update(res_hard)
        review_flags.update(res_review)
        warnings.update(res_warnings)

        (
            adapter_diagnostics,
            unknown_state,
            malformed_state,
            coverage,
            diag_hard,
            diag_review,
            diag_warnings,
        ) = _analyze_diagnostics(result_obj, original_text, recovered_text, structural_indices)
        ineligibility.update(diag_hard)
        review_flags.update(diag_review)
        warnings.update(diag_warnings)

        length_ratio, len_review, len_warnings = _analyze_length_ratio(
            original_text,
            recovered_text,
            counts.whitespace,
        )
        review_flags.update(len_review)
        warnings.update(len_warnings)

        content_preservation, pres_review, pres_warnings = _analyze_content_preservation(
            original_text,
            recovered_text,
            counts.whitespace,
            result_obj.effective_options,
        )
        review_flags.update(pres_review)
        warnings.update(pres_warnings)

        # Evidence consistency is treated as a contract check above and marked N/A
        # so satisfied CE-06 routing constraints do not inflate quality scores.
        evidence_consistency: float | None = None

        metrics = MetricBreakdown(
            raw_kannada_composition=raw_comp,
            kannada_composition=layout_comp,
            structural_validity=structural_validity,
            residual_legacy=residual_legacy,
            adapter_diagnostics=adapter_diagnostics,
            length_ratio=length_ratio,
            content_preservation=content_preservation,
            evidence_consistency=evidence_consistency,
            unknown_glyphs_state=unknown_state,
            malformed_output_state=malformed_state,
            diagnostic_evidence_coverage=coverage,
        )

        applicable_weight_sum, heuristic_score = _compute_weighted_aggregate(self._config, metrics)
        sorted_ineligibility = tuple(sorted(ineligibility))
        return CandidateScore(
            candidate_index=index,
            candidate=candidate,
            metrics=metrics,
            applicable_weight_sum=applicable_weight_sum,
            heuristic_score=heuristic_score,
            is_eligible=not sorted_ineligibility,
            ineligibility_reasons=sorted_ineligibility,
            review_flags=tuple(sorted(review_flags)),
            warnings=tuple(sorted(warnings)),
        )
