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
from .encoding_detector import EncodingDetector
from .font_registry import FontRegistry

__all__ = (
    "CandidateGenerationConfig",
    "CandidateGenerationResult",
    "CandidateGenerator",
    "DEFAULT_MAX_ATTEMPTS_PER_SPAN",
    "EncodingDetector",
    "FailedAttempt",
    "FontRegistry",
    "GeneratedCandidate",
    "GenerationDisposition",
    "GenerationWarning",
    "HARD_MAX_ATTEMPTS_PER_SPAN",
    "SkippedAttempt",
)
