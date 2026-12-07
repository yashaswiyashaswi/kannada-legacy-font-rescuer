"""Provisional classification and downstream handoffs for caller-ordered spans."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

from .candidate_selector import AdvisoryRecommendations, SelectionOutcome, SelectionResult
from .conversion_engine import ConversionEngine, OrderedSpanInput
from .encoding_detector import DetectionOutcome, EncodingDetectionResult, EncodingDetector

_PAGE_CLASSES = frozenset({"clean_unicode", "legacy_encoded", "mixed", "corrupted_unicode", "scanned", "uncertain"})
_SPAN_CLASSES = (_PAGE_CLASSES - {"mixed"}) | {"non_kannada"}
_RECOMMENDATIONS = frozenset({
    "preserve_and_validate", "convert", "validate_or_ocr", "ocr_fallback", "manual_review",
})
_NON_KANNADA_FONT_UNCERTAINTY = frozenset({
    "unknown_font_with_ascii_text", "font_not_in_verified_registry", "cp1252_text_without_layout_evidence",
})


class HandoffRoute(StrEnum):
    PRESERVE = "preserve"
    ENGINE = "engine"
    REVIEW = "review"
    OCR = "ocr"
    INVALID_INPUT = "invalid_input"


class ValidationStatus(StrEnum):
    """A caller-reported check on an existing candidate, without approval authority."""

    PASSED = "passed"
    FAILED = "failed"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class ClassifiedSpan:
    """Retain the inspected span and borrowed classifier evidence verbatim."""

    span: OrderedSpanInput
    span_class: object = None
    routing_recommendation: object = None
    classification_metadata: object = None
    source_bytes: bytes | None = None
    source_bytes_provenance: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.span, OrderedSpanInput):
            raise TypeError("span must be an OrderedSpanInput")
        if self.source_bytes is None:
            if self.source_bytes_provenance is not None:
                raise ValueError("byte provenance requires source bytes")
        elif not isinstance(self.source_bytes, bytes) or (
            not isinstance(self.source_bytes_provenance, str) or not self.source_bytes_provenance.strip()
        ):
            raise ValueError("supply immutable source bytes and their observed provenance")


@dataclass(frozen=True, slots=True)
class ClassifiedPage:
    """Provisional page context. Only ordered spans carry dispatchable text."""

    spans: tuple[ClassifiedSpan, ...]
    page_class: object = None
    document_id: str | None = None
    page_number: int | None = None
    classification_metadata: object = None

    def __post_init__(self) -> None:
        if not isinstance(self.spans, tuple) or any(not isinstance(span, ClassifiedSpan) for span in self.spans):
            raise TypeError("spans must be a tuple of ClassifiedSpan values")
        if len({span.span.span_id for span in self.spans}) != len(self.spans):
            raise ValueError("duplicate span_id within a page")
        if self.document_id is not None and not isinstance(self.document_id, str):
            raise TypeError("document_id must be a string or None")
        if self.page_number is not None:
            if type(self.page_number) is not int:
                raise TypeError("page_number must be an integer or None")
            if self.page_number < 1:
                raise ValueError("page_number must be positive")


@dataclass(frozen=True, slots=True)
class SpanHandoff:
    source: ClassifiedSpan
    route: HandoffRoute
    reason: str
    selection: SelectionResult | None = None
    detection: EncodingDetectionResult | None = None
    validation_status: ValidationStatus | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.source, ClassifiedSpan) or not isinstance(self.route, HandoffRoute):
            raise TypeError("source and route must be ClassifiedSpan and HandoffRoute")
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("reason must be a nonblank string")
        if self.selection is not None and not isinstance(self.selection, SelectionResult):
            raise TypeError("selection must be a SelectionResult or None")
        if (self.route is HandoffRoute.ENGINE) != (self.selection is not None):
            raise ValueError("only an engine handoff carries a selection result")
        if self.selection is not None and (
            self.original_text is None or self.selection.preserved_text != self.original_text
        ):
            raise ValueError("engine selection must retain the original span text")
        if self.detection is not None:
            if not isinstance(self.detection, EncodingDetectionResult):
                raise TypeError("detection must be an EncodingDetectionResult or None")
            if self.selection is not None or self.detection.original_text != self.original_text:
                raise ValueError("read-only detection evidence must belong to the source span")
        if (self.route is HandoffRoute.INVALID_INPUT) != (self.original_text is None):
            raise ValueError("invalid input route must match the source text type")
        if self.validation_status is not None:
            if not isinstance(self.validation_status, ValidationStatus):
                raise TypeError("validation_status must be a ValidationStatus or None")
            if self.provisional_text is None:
                raise ValueError("validation status requires a selected conversion candidate")

    @property
    def original_text(self) -> str | None:
        raw = self.source.span.request.raw_text
        return raw if isinstance(raw, str) else None

    @property
    def provisional_text(self) -> str | None:
        return self.selection.selected_text if self.selection is not None else None

    def with_validation(self, status: ValidationStatus) -> SpanHandoff:
        """Attach an external check result while keeping the candidate provisional."""
        if not isinstance(status, ValidationStatus):
            raise TypeError("status must be a ValidationStatus")
        return replace(self, validation_status=status)

    @property
    def advisory(self) -> AdvisoryRecommendations:
        if self.selection is not None:
            current = self.selection.advisory
            reasons = (self.reason, *current.reasons)
            review_required = current.manual_review_required
            if self.selection.outcome is SelectionOutcome.PRESERVED_INPUT:
                reasons += ("legacy_layout_not_established",)
                review_required = True
            if self.validation_status in (ValidationStatus.FAILED, ValidationStatus.UNAVAILABLE):
                reasons += (f"validation_{self.validation_status.value}",)
                review_required = True
            return AdvisoryRecommendations(
                current.validation_recommended, current.ocr_recommended, review_required, reasons,
            )

        reasons = (self.reason,)
        if self.detection is not None:
            reasons += self.detection.reason_codes
        chars = self.detection.text_characteristics if self.detection is not None else None
        return AdvisoryRecommendations(
            self.route is HandoffRoute.PRESERVE and chars is not None and chars.has_kannada,
            self.route is HandoffRoute.OCR,
            self.route is not HandoffRoute.PRESERVE,
            reasons,
        )


@dataclass(frozen=True, slots=True)
class PageHandoff:
    source: ClassifiedPage
    spans: tuple[SpanHandoff, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.source, ClassifiedPage):
            raise TypeError("source must be a ClassifiedPage")
        if not isinstance(self.spans, tuple) or any(not isinstance(span, SpanHandoff) for span in self.spans):
            raise TypeError("spans must be a tuple of SpanHandoff values")
        if len(self.spans) != len(self.source.spans) or any(
            result.source is not original for result, original in zip(self.spans, self.source.spans, strict=True)
        ):
            raise ValueError("handoffs must retain each source span in original order")

    @property
    def ocr_recommended(self) -> bool:
        return _label(self.source.page_class, _PAGE_CLASSES) in ("scanned", "corrupted_unicode") or any(
            span.advisory.ocr_recommended for span in self.spans
        )

    @property
    def manual_review_required(self) -> bool:
        return self.ocr_recommended or not self.spans or any(
            span.advisory.manual_review_required for span in self.spans
        )


def _label(value: object, allowed: frozenset[str]) -> str | None:
    return value if isinstance(value, str) and value in allowed else None


def _route(
    page_class: str | None, source: ClassifiedSpan, detector: EncodingDetector,
) -> tuple[HandoffRoute, str, EncodingDetectionResult | None]:
    request = source.span.request
    if not isinstance(request.raw_text, str):
        return HandoffRoute.INVALID_INPUT, "invalid_text_type", None
    if page_class in ("scanned", "corrupted_unicode"):
        return HandoffRoute.OCR, f"page_{page_class}", None
    span_class = _label(source.span_class, _SPAN_CLASSES)
    if span_class in ("scanned", "corrupted_unicode"):
        return HandoffRoute.OCR, f"span_{span_class}", None
    recommendation = _label(source.routing_recommendation, _RECOMMENDATIONS)
    if recommendation in ("ocr_fallback", "validate_or_ocr"):
        return HandoffRoute.OCR, recommendation, None
    if recommendation == "manual_review":
        return HandoffRoute.REVIEW, recommendation, None
    if "\ufffd" in request.raw_text:
        return HandoffRoute.OCR, "replacement_character_in_source", None
    if page_class is None or span_class is None:
        return HandoffRoute.REVIEW, "missing_or_invalid_classification", None
    if page_class == "uncertain" or span_class == "uncertain":
        return HandoffRoute.REVIEW, "uncertain_classification", None
    if (
        (source.routing_recommendation is not None and recommendation is None)
        or (recommendation == "convert" and span_class != "legacy_encoded")
        or (recommendation == "preserve_and_validate" and span_class == "legacy_encoded")
        or (page_class == "clean_unicode" and span_class == "legacy_encoded")
        or (page_class == "legacy_encoded" and span_class != "legacy_encoded")
    ):
        return HandoffRoute.REVIEW, "conflicting_or_invalid_classification_routing", None

    # Malformed routing flags are a hold. Positive ToUnicode data conflicts with legacy routing.
    metadata = request.font_metadata
    if isinstance(metadata, Mapping) and "has_tounicode" in metadata:
        has_tounicode = metadata["has_tounicode"]
        if has_tounicode is not None and type(has_tounicode) is not bool:
            return HandoffRoute.REVIEW, "malformed_tounicode_flag", None
        if has_tounicode is True and span_class == "legacy_encoded":
            return HandoffRoute.REVIEW, "tounicode_conflicts_with_legacy_classification", None
    if span_class == "legacy_encoded":
        return HandoffRoute.ENGINE, "legacy_span_delegated", None

    evidence = detector.detect(
        request.raw_text, font_metadata=request.font_metadata,
        encoding_hint=request.encoding_hint, metadata_encoding_hint=request.metadata_encoding_hint,
    )
    chars = evidence.text_characteristics
    assert chars is not None  # The detector reports characteristics for every string.
    if span_class == "non_kannada" and chars.has_kannada:
        return HandoffRoute.REVIEW, "kannada_text_conflicts_with_non_kannada_classification", evidence
    if evidence.outcome is DetectionOutcome.PRESERVE or (
        span_class == "non_kannada" and not chars.has_suspicious_cp1252_glyph_sequence
        and set(evidence.reason_codes) <= _NON_KANNADA_FONT_UNCERTAINTY
    ):
        return HandoffRoute.PRESERVE, "classified_text_preserved", evidence
    return HandoffRoute.REVIEW, "classification_conflicts_with_text_or_font_evidence", evidence


def handoff_page(engine: ConversionEngine, page: ClassifiedPage) -> PageHandoff:
    """Dispatch eligible spans only, preserving all inputs and the actual CE-09 results.

    Keep borrowed metadata stable while running. Option validation and unexpected
    exceptions follow the engine's non-transactional batch contract.
    """
    if not isinstance(engine, ConversionEngine) or not isinstance(page, ClassifiedPage):
        raise TypeError("engine and page must be ConversionEngine and ClassifiedPage")
    detector = EncodingDetector()
    page_class = _label(page.page_class, _PAGE_CLASSES)
    routes = tuple(_route(page_class, span, detector) for span in page.spans)
    pairs = tuple(zip(page.spans, routes, strict=True))
    eligible = tuple(span.span for span, (route, _, _) in pairs if route is HandoffRoute.ENGINE)
    selected = iter(engine.convert_spans(eligible) if eligible else ())
    return PageHandoff(
        page,
        tuple(
            SpanHandoff(
                span, route, reason,
                next(selected).selection if route is HandoffRoute.ENGINE else None,
                detection,
            )
            for span, (route, reason, detection) in pairs
        ),
    )
