"""Deterministic, read-only selector over scored conversion candidates."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from .candidate_generator import GenerationDisposition
from .candidate_scorer import (
    CandidateScore,
    DiagnosticChannelState,
    SpanScoringResult,
)


_SCORE_PRECISION = 9
DEFAULT_MIN_SELECTION_SCORE = 0.72
DEFAULT_AMBIGUITY_MARGIN = 0.08
_NO_APPLICABLE_SCORING_EVIDENCE = "no_applicable_scoring_evidence"
_BELOW_MIN_SELECTION_SCORE = "top_group_below_min_selection_score"


class SelectionOutcome(str, Enum):
    SELECTED = "selected"
    PRESERVED_INPUT = "preserved_input"
    ABSTAINED_DETECTION_UNCERTAIN = "abstained_detection_uncertain"
    ABSTAINED_UNSUPPORTED_LAYOUT = "abstained_unsupported_layout"
    ABSTAINED_UNKNOWN_LAYOUT = "abstained_unknown_layout"
    NO_CANDIDATES = "no_candidates"
    NO_ELIGIBLE_CANDIDATES = "no_eligible_candidates"
    REJECTED_LOW_SCORE = "rejected_low_score"
    ABSTAINED_AMBIGUOUS_CANDIDATES = "abstained_ambiguous_candidates"
    REVIEW_REQUIRED_OMISSION_TRACE = "review_required_omission_trace"
    INVALID_INPUT = "invalid_input"


_NON_CANDIDATE_OUTCOMES: dict[GenerationDisposition, SelectionOutcome] = {
    GenerationDisposition.PRESERVED: SelectionOutcome.PRESERVED_INPUT,
    GenerationDisposition.ABSTAINED_UNCERTAIN: SelectionOutcome.ABSTAINED_DETECTION_UNCERTAIN,
    GenerationDisposition.UNSUPPORTED_LAYOUT: SelectionOutcome.ABSTAINED_UNSUPPORTED_LAYOUT,
    GenerationDisposition.UNKNOWN_LAYOUT: SelectionOutcome.ABSTAINED_UNKNOWN_LAYOUT,
    GenerationDisposition.NO_CANDIDATES_GENERATED: SelectionOutcome.NO_CANDIDATES,
    GenerationDisposition.INVALID_INPUT: SelectionOutcome.INVALID_INPUT,
}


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


def _diagnostic_availability_rank(score: CandidateScore) -> int:
    available = int(
        score.metrics.unknown_glyphs_state is not DiagnosticChannelState.UNAVAILABLE
    ) + int(score.metrics.malformed_output_state is not DiagnosticChannelState.UNAVAILABLE)
    return 2 - available


def _reported_diagnostic_count(score: CandidateScore) -> int:
    result = score.candidate.result
    unknown_count = len(result.unknown_glyphs) if result.unknown_glyphs is not None else 0
    malformed_count = len(result.malformed_output) if result.malformed_output is not None else 0
    return unknown_count + malformed_count


def _representative_sort_key(score: CandidateScore) -> tuple[float, int, int, int]:
    return (
        -score.heuristic_score,
        _diagnostic_availability_rank(score),
        _reported_diagnostic_count(score),
        score.candidate_index,
    )


def _pick_representative(members: tuple[CandidateScore, ...]) -> CandidateScore:
    return min(members, key=_representative_sort_key)


def _group_sort_key(group: CandidateGroup) -> tuple[float, int, int]:
    return (
        -group.group_score,
        _diagnostic_availability_rank(group.representative),
        group.representative.candidate_index,
    )


def _collect_group_review_evidence(group: CandidateGroup) -> tuple[bool, tuple[str, ...]]:
    """Aggregate all review evidence across every member of an identical-output group."""
    members_by_flag: dict[str, list[CandidateScore]] = {}
    for member in group.members:
        flags = set(member.review_flags)
        if (
            member.metrics.unknown_glyphs_state is DiagnosticChannelState.UNAVAILABLE
            and member.metrics.malformed_output_state is DiagnosticChannelState.UNAVAILABLE
        ):
            flags.add("diagnostics_unavailable")
        elif (
            member.metrics.unknown_glyphs_state is DiagnosticChannelState.UNAVAILABLE
            or member.metrics.malformed_output_state is DiagnosticChannelState.UNAVAILABLE
        ):
            flags.add("diagnostics_partially_unavailable")
        for flag in flags:
            members_by_flag.setdefault(flag, []).append(member)

    if not members_by_flag:
        return False, ()

    reasons = tuple(
        f"review_flag:{flag}({','.join(f'{m.candidate_index}:{m.candidate.converter_id}' for m in members_by_flag[flag])})"
        for flag in sorted(members_by_flag)
    )
    return True, reasons


def _collect_group_info_reasons(group: CandidateGroup) -> tuple[str, ...]:
    warnings_by_code: dict[str, list[CandidateScore]] = {}
    for member in group.members:
        for warning_code in set(member.warnings):
            warnings_by_code.setdefault(warning_code, []).append(member)
    return tuple(
        f"info_warning:{code}({','.join(f'{m.candidate_index}:{m.candidate.converter_id}' for m in warnings_by_code[code])})"
        for code in sorted(warnings_by_code)
    )


def _has_applicable_scoring_evidence(group: CandidateGroup) -> bool:
    return any(member.applicable_weight_sum > 0.0 for member in group.members)


def _omission_review_reasons(scoring: SpanScoringResult) -> tuple[str, ...]:
    """Inspect all candidates before choosing an equivalent-output representative."""
    candidates = tuple(
        f"omission_trace:{trace.state.value}({score.candidate_index}:{score.candidate.converter_id})"
        for score in scoring.candidate_scores
        if (trace := score.candidate.result.omission_trace).requires_review
    )
    failed = tuple(
        f"omission_trace:{trace.state.value}(failed:{index}:{attempt.converter_id})"
        for index, attempt in enumerate(scoring.generation_result.failed_attempts)
        if attempt.result is not None and (trace := attempt.result.omission_trace).requires_review
    )
    return candidates + failed


def _expected_candidate_outcome(
    ranked_groups: tuple[CandidateGroup, ...],
    config: SelectionConfig,
) -> SelectionOutcome:
    if not ranked_groups:
        return SelectionOutcome.NO_ELIGIBLE_CANDIDATES
    top = ranked_groups[0]
    if not _has_applicable_scoring_evidence(top) or top.group_score < config.min_selection_score:
        return SelectionOutcome.REJECTED_LOW_SCORE
    if len(ranked_groups) >= 2:
        second = ranked_groups[1]
        gap = round(top.group_score - second.group_score, _SCORE_PRECISION)
        if gap == 0.0 or gap < config.ambiguity_margin:
            return SelectionOutcome.ABSTAINED_AMBIGUOUS_CANDIDATES
    return SelectionOutcome.SELECTED


@dataclass(frozen=True, slots=True)
class SelectionConfig:
    """Provisional, uncalibrated threshold and ambiguity-margin configuration."""

    min_selection_score: float = DEFAULT_MIN_SELECTION_SCORE
    ambiguity_margin: float = DEFAULT_AMBIGUITY_MARGIN

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "min_selection_score",
            _validate_unit_float(self.min_selection_score, "min_selection_score"),
        )
        object.__setattr__(
            self,
            "ambiguity_margin",
            _validate_unit_float(self.ambiguity_margin, "ambiguity_margin"),
        )


@dataclass(frozen=True, slots=True)
class AdvisoryRecommendations:
    """Advisory routing flags for downstream validation, OCR, or manual review."""

    validation_recommended: bool
    ocr_recommended: bool
    manual_review_required: bool
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for flag_name in ("validation_recommended", "ocr_recommended", "manual_review_required"):
            if type(getattr(self, flag_name)) is not bool:
                raise ValueError(f"{flag_name} must be a boolean")
        if not isinstance(self.reasons, tuple) or any(
            not isinstance(reason, str) or not reason for reason in self.reasons
        ):
            raise ValueError("advisory reasons must be an immutable tuple of non-empty strings")


@dataclass(frozen=True, slots=True)
class CandidateGroup:
    """Exact-output equivalence group retaining all eligible member provenance."""

    recovered_text: str
    group_score: float
    representative: CandidateScore
    members: tuple[CandidateScore, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.recovered_text, str):
            raise ValueError("recovered_text must be a string")
        object.__setattr__(
            self,
            "group_score",
            _validate_unit_float(self.group_score, "group_score"),
        )
        if not isinstance(self.members, tuple) or not self.members:
            raise ValueError("members must be a non-empty immutable tuple of CandidateScore")
        if any(not isinstance(member, CandidateScore) for member in self.members):
            raise ValueError("members must contain CandidateScore values")
        if not isinstance(self.representative, CandidateScore):
            raise ValueError("representative must be a CandidateScore")

        prev_index = -1
        for member in self.members:
            if not member.is_eligible:
                raise ValueError("candidate groups may contain eligible members only")
            if member.candidate.result.recovered_text != self.recovered_text:
                raise ValueError("group member recovered_text must exactly match group recovered_text")
            if member.candidate_index <= prev_index:
                raise ValueError("group members must preserve strictly increasing candidate_index order")
            prev_index = member.candidate_index

        if not any(member is self.representative for member in self.members):
            raise ValueError("representative must be an identical member of the group")
        expected_group_score = max(member.heuristic_score for member in self.members)
        if self.group_score != expected_group_score:
            raise ValueError("group_score must equal the maximum member heuristic_score")
        expected_rep = _pick_representative(self.members)
        if self.representative is not expected_rep:
            raise ValueError("representative conflicts with deterministic representative ordering")


@dataclass(frozen=True, slots=True)
class SelectionResult:
    """Deterministic selection outcome preserving full scoring and generation provenance."""

    scoring_result: SpanScoringResult
    config: SelectionConfig
    outcome: SelectionOutcome
    selected_text: str | None
    preserved_text: str | None
    selected_group: CandidateGroup | None
    ranked_groups: tuple[CandidateGroup, ...]
    ineligible_candidates: tuple[CandidateScore, ...]
    advisory: AdvisoryRecommendations
    score_is_calibrated: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.scoring_result, SpanScoringResult):
            raise ValueError("scoring_result must be a SpanScoringResult")
        if not isinstance(self.config, SelectionConfig):
            raise ValueError("config must be a SelectionConfig")
        if not isinstance(self.outcome, SelectionOutcome):
            raise ValueError("outcome must be a SelectionOutcome")
        if not isinstance(self.advisory, AdvisoryRecommendations):
            raise ValueError("advisory must be an AdvisoryRecommendations")
        if self.score_is_calibrated is not False:
            raise ValueError("heuristic selection results cannot claim calibrated scores")
        if not isinstance(self.ranked_groups, tuple) or any(
            not isinstance(group, CandidateGroup) for group in self.ranked_groups
        ):
            raise ValueError("ranked_groups must be an immutable tuple of CandidateGroup")
        if not isinstance(self.ineligible_candidates, tuple) or any(
            not isinstance(item, CandidateScore) for item in self.ineligible_candidates
        ):
            raise ValueError("ineligible_candidates must be an immutable tuple of CandidateScore")

        generation = self.scoring_result.generation_result
        if self.preserved_text != generation.preserved_text:
            raise ValueError("preserved_text must match generation_result.preserved_text verbatim")

        expected_non_candidate = _NON_CANDIDATE_OUTCOMES.get(generation.disposition)
        if expected_non_candidate is not None:
            if self.outcome is not expected_non_candidate:
                raise ValueError("selection outcome conflicts with generation disposition")
            if self.ranked_groups or self.ineligible_candidates:
                raise ValueError("non-candidate dispositions cannot retain candidate groups or ineligible items")
            if self.selected_group is not None or self.selected_text is not None:
                raise ValueError("non-candidate dispositions cannot select a candidate or selected_text")
            if self.outcome is SelectionOutcome.INVALID_INPUT:
                if self.preserved_text is not None:
                    raise ValueError("invalid_input selection cannot retain preserved_text")
                if (
                    self.advisory.validation_recommended
                    or self.advisory.ocr_recommended
                    or not self.advisory.manual_review_required
                ):
                    raise ValueError("invalid_input advisory flags conflict with policy")
            elif self.outcome is SelectionOutcome.PRESERVED_INPUT:
                chars = generation.detection.text_characteristics
                expected_val = bool(chars and chars.has_kannada)
                if (
                    self.advisory.validation_recommended is not expected_val
                    or self.advisory.ocr_recommended
                    or self.advisory.manual_review_required
                ):
                    raise ValueError("preserved_input advisory flags conflict with policy")
            else:
                if (
                    self.advisory.validation_recommended
                    or not self.advisory.ocr_recommended
                    or not self.advisory.manual_review_required
                ):
                    raise ValueError("fallback abstention advisory flags conflict with policy")
            return

        # CANDIDATES_GENERATED invariants
        if any(item.is_eligible for item in self.ineligible_candidates):
            raise ValueError("ineligible_candidates cannot contain eligible CandidateScore objects")

        expected_scores = self.scoring_result.candidate_scores
        expected_ineligible = tuple(score for score in expected_scores if not score.is_eligible)
        if len(self.ineligible_candidates) != len(expected_ineligible):
            raise ValueError("ineligible_candidates must contain exactly one entry per ineligible score")
        if any(
            actual is not expected
            for actual, expected in zip(self.ineligible_candidates, expected_ineligible)
        ):
            raise ValueError("ineligible_candidates must preserve candidate identities in original order")

        partitioned: list[CandidateScore] = list(self.ineligible_candidates)
        seen_texts: set[str] = set()
        for group in self.ranked_groups:
            if group.recovered_text in seen_texts:
                raise ValueError("ranked_groups cannot contain duplicate recovered_text groups")
            seen_texts.add(group.recovered_text)
            partitioned.extend(group.members)

        if len(partitioned) != len(expected_scores):
            raise ValueError("ranked_groups and ineligible_candidates must partition all scored candidates")
        if {id(item) for item in partitioned} != {id(item) for item in expected_scores}:
            raise ValueError("partitioned candidates must match scoring_result.candidate_scores identities")

        if self.ranked_groups != tuple(sorted(self.ranked_groups, key=_group_sort_key)):
            raise ValueError("ranked_groups must follow deterministic group ordering")

        expected_outcome = _expected_candidate_outcome(self.ranked_groups, self.config)
        omission_reasons = _omission_review_reasons(self.scoring_result)
        if omission_reasons:
            if (
                self.outcome is not SelectionOutcome.REVIEW_REQUIRED_OMISSION_TRACE
                or self.selected_group is not None
                or self.selected_text is not None
                or self.advisory.validation_recommended
                or self.advisory.ocr_recommended is not (expected_outcome is not SelectionOutcome.SELECTED)
                or not self.advisory.manual_review_required
                or not set(omission_reasons).issubset(self.advisory.reasons)
            ):
                raise ValueError("required omission evidence must hold selection and require manual review")
            return
        if self.outcome is not expected_outcome:
            raise ValueError("selection outcome conflicts with ranked_groups and selection config")

        if self.outcome is SelectionOutcome.SELECTED:
            if self.selected_group is None or self.selected_group is not self.ranked_groups[0]:
                raise ValueError("SELECTED outcome requires selected_group to be the top ranked group")
            if self.selected_text != self.selected_group.recovered_text:
                raise ValueError("selected_text must exactly equal selected_group.recovered_text")
            expected_mr, expected_reasons = _collect_group_review_evidence(self.selected_group)
            if (
                not self.advisory.validation_recommended
                or self.advisory.ocr_recommended
                or self.advisory.manual_review_required is not expected_mr
            ):
                raise ValueError("SELECTED advisory flags conflict with group-wide review policy")
            if not set(expected_reasons).issubset(self.advisory.reasons):
                raise ValueError("SELECTED advisory reasons must preserve all group-wide review evidence")
            expected_info_reasons = _collect_group_info_reasons(self.selected_group)
            if not set(expected_info_reasons).issubset(self.advisory.reasons):
                raise ValueError("SELECTED advisory reasons must preserve all group-wide informational warnings")
        else:
            if self.selected_group is not None or self.selected_text is not None:
                raise ValueError("non-SELECTED outcomes must keep selected_group and selected_text as None")
            if (
                self.advisory.validation_recommended
                or not self.advisory.ocr_recommended
                or not self.advisory.manual_review_required
            ):
                raise ValueError("unsuccessful candidate outcomes must recommend OCR and manual review")
            if (
                self.outcome is SelectionOutcome.REJECTED_LOW_SCORE
                and not _has_applicable_scoring_evidence(self.ranked_groups[0])
            ):
                if _NO_APPLICABLE_SCORING_EVIDENCE not in self.advisory.reasons:
                    raise ValueError("zero-evidence rejection requires no_applicable_scoring_evidence")
                if _BELOW_MIN_SELECTION_SCORE in self.advisory.reasons:
                    raise ValueError("zero-evidence rejection cannot report a numerical threshold failure")


    @property
    def advisory_candidates(self) -> tuple[CandidateScore, ...]:
        """Retain authoritative recovery suggestions when omission evidence holds selection."""
        if self.outcome is SelectionOutcome.REVIEW_REQUIRED_OMISSION_TRACE:
            return self.scoring_result.candidate_scores
        return ()


class CandidateSelector:
    """Selects at most one recovered span candidate without modifying text or re-scoring."""

    def __init__(self, config: SelectionConfig | None = None) -> None:
        if config is None:
            resolved_config = SelectionConfig()
        elif isinstance(config, SelectionConfig):
            resolved_config = config
        else:
            raise ValueError("config must be a SelectionConfig or None")
        self._config = resolved_config

    @property
    def config(self) -> SelectionConfig:
        return self._config

    def select(self, scoring_result: SpanScoringResult) -> SelectionResult:
        if not isinstance(scoring_result, SpanScoringResult):
            raise ValueError("scoring_result must be a SpanScoringResult")

        generation = scoring_result.generation_result
        disposition = generation.disposition
        preserved_text = generation.preserved_text

        non_candidate_outcome = _NON_CANDIDATE_OUTCOMES.get(disposition)
        if non_candidate_outcome is not None:
            advisory = self._non_candidate_advisory(non_candidate_outcome, scoring_result)
            return SelectionResult(
                scoring_result=scoring_result,
                config=self._config,
                outcome=non_candidate_outcome,
                selected_text=None,
                preserved_text=preserved_text,
                selected_group=None,
                ranked_groups=(),
                ineligible_candidates=(),
                advisory=advisory,
            )

        eligible: list[CandidateScore] = []
        ineligible: list[CandidateScore] = []
        for score_item in scoring_result.candidate_scores:
            if score_item.is_eligible:
                eligible.append(score_item)
            else:
                ineligible.append(score_item)

        grouped_map: dict[str, list[CandidateScore]] = {}
        for score_item in eligible:
            text = score_item.candidate.result.recovered_text
            assert text is not None
            grouped_map.setdefault(text, []).append(score_item)

        groups: list[CandidateGroup] = []
        for text, member_list in grouped_map.items():
            members = tuple(member_list)
            representative = _pick_representative(members)
            group_score = max(member.heuristic_score for member in members)
            groups.append(
                CandidateGroup(
                    recovered_text=text,
                    group_score=group_score,
                    representative=representative,
                    members=members,
                )
            )

        ranked_groups = tuple(sorted(groups, key=_group_sort_key))
        ineligible_tuple = tuple(ineligible)
        outcome = _expected_candidate_outcome(ranked_groups, self._config)
        omission_reasons = _omission_review_reasons(scoring_result)
        if omission_reasons:
            return SelectionResult(
                scoring_result=scoring_result,
                config=self._config,
                outcome=SelectionOutcome.REVIEW_REQUIRED_OMISSION_TRACE,
                selected_text=None,
                preserved_text=preserved_text,
                selected_group=None,
                ranked_groups=ranked_groups,
                ineligible_candidates=ineligible_tuple,
                advisory=AdvisoryRecommendations(
                    validation_recommended=False,
                    ocr_recommended=outcome is not SelectionOutcome.SELECTED,
                    manual_review_required=True,
                    reasons=omission_reasons,
                ),
            )

        if outcome is SelectionOutcome.SELECTED:
            selected_group = ranked_groups[0]
            manual_review, review_reasons = _collect_group_review_evidence(selected_group)
            info_reasons = _collect_group_info_reasons(selected_group)
            all_reasons = review_reasons + info_reasons
            if not all_reasons:
                all_reasons = ("selected_candidate_passed_heuristics",)
            return SelectionResult(
                scoring_result=scoring_result,
                config=self._config,
                outcome=outcome,
                selected_text=selected_group.recovered_text,
                preserved_text=preserved_text,
                selected_group=selected_group,
                ranked_groups=ranked_groups,
                ineligible_candidates=ineligible_tuple,
                advisory=AdvisoryRecommendations(
                    validation_recommended=True,
                    ocr_recommended=False,
                    manual_review_required=manual_review,
                    reasons=all_reasons,
                ),
            )

        reasons: list[str] = []
        if outcome is SelectionOutcome.NO_ELIGIBLE_CANDIDATES:
            reasons.append("no_eligible_candidates")
            inelig_codes = sorted({code for item in ineligible_tuple for code in item.ineligibility_reasons})
            reasons.extend(f"ineligible_reason:{code}" for code in inelig_codes)
        elif outcome is SelectionOutcome.REJECTED_LOW_SCORE:
            top = ranked_groups[0]
            reasons.append(
                _BELOW_MIN_SELECTION_SCORE
                if _has_applicable_scoring_evidence(top)
                else _NO_APPLICABLE_SCORING_EVIDENCE
            )
            _, top_review_reasons = _collect_group_review_evidence(top)
            reasons.extend(top_review_reasons)
        elif outcome is SelectionOutcome.ABSTAINED_AMBIGUOUS_CANDIDATES:
            top = ranked_groups[0]
            second = ranked_groups[1]
            gap = round(top.group_score - second.group_score, _SCORE_PRECISION)
            reasons.append("exact_tie_distinct_outputs" if gap == 0.0 else "ambiguity_margin_not_met")
            _, top_review_reasons = _collect_group_review_evidence(top)
            _, second_review_reasons = _collect_group_review_evidence(second)
            reasons.extend(dict.fromkeys((*top_review_reasons, *second_review_reasons)))

        return SelectionResult(
            scoring_result=scoring_result,
            config=self._config,
            outcome=outcome,
            selected_text=None,
            preserved_text=preserved_text,
            selected_group=None,
            ranked_groups=ranked_groups,
            ineligible_candidates=ineligible_tuple,
            advisory=AdvisoryRecommendations(
                validation_recommended=False,
                ocr_recommended=True,
                manual_review_required=True,
                reasons=tuple(dict.fromkeys(reasons)),
            ),
        )

    @staticmethod
    def _non_candidate_advisory(
        outcome: SelectionOutcome,
        scoring_result: SpanScoringResult,
    ) -> AdvisoryRecommendations:
        generation = scoring_result.generation_result
        detection = generation.detection
        if outcome is SelectionOutcome.INVALID_INPUT:
            return AdvisoryRecommendations(
                validation_recommended=False,
                ocr_recommended=False,
                manual_review_required=True,
                reasons=("invalid_input",),
            )
        if outcome is SelectionOutcome.PRESERVED_INPUT:
            has_kannada = bool(detection.text_characteristics and detection.text_characteristics.has_kannada)
            return AdvisoryRecommendations(
                validation_recommended=has_kannada,
                ocr_recommended=False,
                manual_review_required=False,
                reasons=(
                    ("preserved_unicode_kannada_requires_validation",)
                    if has_kannada
                    else ("preserved_non_legacy_input",)
                ),
            )
        reason_codes = tuple(dict.fromkeys((outcome.value, *detection.reason_codes)))
        return AdvisoryRecommendations(
            validation_recommended=False,
            ocr_recommended=True,
            manual_review_required=True,
            reasons=reason_codes,
        )
