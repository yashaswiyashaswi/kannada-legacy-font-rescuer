"""Text-span converter contracts and backend adapters."""

from .candidate_generator import (
    CandidateGenerationConfig,
    CandidateGenerationResult,
    CandidateGenerator,
    DEFAULT_MAX_ATTEMPTS_PER_SPAN,
    FailedAttempt,
    GeneratedCandidate,
    GenerationDisposition,
    GenerationWarning,
    HARD_MAX_ATTEMPTS_PER_SPAN,
    SkippedAttempt,
)
from .candidate_scorer import (
    CandidateScore,
    CandidateScorer,
    DiagnosticChannelState,
    MetricBreakdown,
    ScoringConfig,
    SpanScoringResult,
)
from .candidate_selector import (
    AdvisoryRecommendations,
    CandidateGroup,
    CandidateSelector,
    SelectionConfig,
    SelectionOutcome,
    SelectionResult,
)
from .conversion_engine import (
    BoundingBox,
    ConversionEngine,
    OrderedSpanInput,
    OrderedSpanResult,
    SpanConversionRequest,
)
from .classification_handoff import (
    ClassifiedPage,
    ClassifiedSpan,
    HandoffRoute,
    PageHandoff,
    SpanHandoff,
    ValidationStatus,
    handoff_page,
)
from .encoding_detector import EncodingDetector
from .font_registry import FontRegistry

__all__ = (
    "AdvisoryRecommendations",
    "BoundingBox",
    "CandidateGenerationConfig",
    "CandidateGenerationResult",
    "CandidateGenerator",
    "CandidateGroup",
    "CandidateScore",
    "CandidateScorer",
    "CandidateSelector",
    "ClassifiedPage",
    "ClassifiedSpan",
    "ConversionEngine",
    "DEFAULT_MAX_ATTEMPTS_PER_SPAN",
    "DiagnosticChannelState",
    "EncodingDetector",
    "FailedAttempt",
    "FontRegistry",
    "GeneratedCandidate",
    "GenerationDisposition",
    "GenerationWarning",
    "HARD_MAX_ATTEMPTS_PER_SPAN",
    "HandoffRoute",
    "MetricBreakdown",
    "OrderedSpanInput",
    "OrderedSpanResult",
    "PageHandoff",
    "ScoringConfig",
    "SelectionConfig",
    "SelectionOutcome",
    "SelectionResult",
    "SkippedAttempt",
    "SpanConversionRequest",
    "SpanHandoff",
    "SpanScoringResult",
    "ValidationStatus",
    "handoff_page",
)
