"""Compose the text-span conversion stages for caller-supplied spans."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from .base_converter import Converter
from .candidate_generator import CandidateGenerationConfig, CandidateGenerator
from .candidate_scorer import CandidateScorer, ScoringConfig
from .candidate_selector import CandidateSelector, SelectionConfig, SelectionResult


@dataclass(frozen=True, slots=True)
class SpanConversionRequest:
    """Borrow nested inputs for the call. Callers must keep them stable until it returns."""

    raw_text: object
    font_metadata: object = None
    encoding_hint: object = None
    metadata_encoding_hint: object = None
    converter_options: Mapping[str, Mapping[str, object]] | None = None


type BoundingBox = tuple[int | float, int | float, int | float, int | float]


def _validate_request(request: object) -> None:
    if not isinstance(request, SpanConversionRequest):
        raise TypeError("request must be a SpanConversionRequest")


def _validate_span_metadata(span_id: str, bbox: BoundingBox | None) -> None:
    if not isinstance(span_id, str):
        raise TypeError("span_id must be a string")
    if not span_id.strip():
        raise ValueError("span_id must not be blank")
    if bbox is None:
        return
    if not isinstance(bbox, tuple):
        raise TypeError("bbox must be a tuple or None")
    if len(bbox) != 4:
        raise ValueError("bbox must contain exactly four coordinates")
    for coordinate in bbox:
        if type(coordinate) not in (int, float):
            raise TypeError("bbox coordinates must be built-in int or float values")
        if type(coordinate) is float and not math.isfinite(coordinate):
            raise ValueError("bbox coordinates must be finite")


@dataclass(frozen=True, slots=True)
class OrderedSpanInput:
    """A span envelope validated at construction, with caller-owned coordinates."""

    span_id: str
    request: SpanConversionRequest
    bbox: BoundingBox | None = None

    def __post_init__(self) -> None:
        _validate_span_metadata(self.span_id, self.bbox)
        _validate_request(self.request)


@dataclass(frozen=True, slots=True)
class OrderedSpanResult:
    """One span result, with its ID and coordinates validated at construction."""

    span_id: str
    selection: SelectionResult
    bbox: BoundingBox | None = None

    def __post_init__(self) -> None:
        _validate_span_metadata(self.span_id, self.bbox)
        if not isinstance(self.selection, SelectionResult):
            raise TypeError("selection must be a SelectionResult")


class ConversionEngine:
    """Generate, score, and select candidates using caller-initialized adapters."""

    def __init__(
        self,
        converters: Sequence[Converter] = (),
        *,
        generation_config: CandidateGenerationConfig | None = None,
        scoring_config: ScoringConfig | None = None,
        selection_config: SelectionConfig | None = None,
    ) -> None:
        self._generator = CandidateGenerator(converters, config=generation_config)
        self._scorer = CandidateScorer(config=scoring_config)
        self._selector = CandidateSelector(config=selection_config)

    def convert_span(self, request: SpanConversionRequest) -> SelectionResult:
        """Return the stage result for one span, including preservation and abstention."""
        _validate_request(request)
        generation = self._generator.generate(
            request.raw_text,
            font_metadata=request.font_metadata,
            encoding_hint=request.encoding_hint,
            metadata_encoding_hint=request.metadata_encoding_hint,
            converter_options=request.converter_options,
        )
        scoring = self._scorer.score(generation)
        return self._selector.select(scoring)

    def convert_spans(
        self, spans: tuple[OrderedSpanInput, ...]
    ) -> tuple[OrderedSpanResult, ...]:
        """Preflight all envelopes and options before sequential, non-transactional dispatch.

        Callers keep borrowed inputs stable until the batch returns. An unexpected
        exception stops dispatch and propagates. Earlier adapter calls may already
        have occurred, and no partial result tuple is returned.
        """
        if not isinstance(spans, tuple):
            raise TypeError("spans must be a tuple of OrderedSpanInput objects")
        span_ids: set[str] = set()
        for span in spans:
            if not isinstance(span, OrderedSpanInput):
                raise TypeError("spans must contain OrderedSpanInput objects")
            _validate_span_metadata(span.span_id, span.bbox)
            _validate_request(span.request)
            if span.span_id in span_ids:
                raise ValueError(f"duplicate span_id: {span.span_id!r}")
            span_ids.add(span.span_id)

        requests = tuple(
            replace(
                span.request,
                converter_options=self._generator.validate_and_snapshot_options(
                    span.request.converter_options
                ),
            )
            for span in spans
        )
        return tuple(
            OrderedSpanResult(span.span_id, self.convert_span(request), span.bbox)
            for span, request in zip(spans, requests, strict=True)
        )
