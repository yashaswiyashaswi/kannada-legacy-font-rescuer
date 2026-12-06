"""Bounded, fail-closed text-span candidate generation over converter adapters."""

from __future__ import annotations

import inspect
import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType

from .base_converter import Converter
from .encoding_detector import DetectionOutcome, EncodingDetectionResult, EncodingDetector
from .schemas import (
    AdapterConversionStatus,
    CanonicalEncoding,
    ConversionError,
    ConverterRequest,
    ConverterResult,
    InitializationError,
    InitializationResult,
    InitializationStatus,
    is_unsupported_option_container,
    unsupported_option_value_type,
)


LOGGER = logging.getLogger(__name__)
DEFAULT_MAX_ATTEMPTS_PER_SPAN = 8
HARD_MAX_ATTEMPTS_PER_SPAN = 16
_EMPTY_OPTIONS: Mapping[str, object] = MappingProxyType({})
_LAYOUT_ORDER = {encoding: index for index, encoding in enumerate(CanonicalEncoding)}
_SUCCESS_STATUSES = frozenset(
    {
        AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS,
        AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS,
        AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE,
    }
)


class GenerationDisposition(str, Enum):
    PRESERVED = "preserved"
    CANDIDATES_GENERATED = "candidates_generated"
    NO_CANDIDATES_GENERATED = "no_candidates_generated"
    ABSTAINED_UNCERTAIN = "abstained_uncertain"
    UNSUPPORTED_LAYOUT = "unsupported_layout"
    UNKNOWN_LAYOUT = "unknown_layout"
    INVALID_INPUT = "invalid_input"


@dataclass(frozen=True, slots=True)
class GenerationWarning:
    code: str
    message: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code or not isinstance(self.message, str) or not self.message:
            raise ValueError("generation warnings require a non-empty code and message")


@dataclass(frozen=True, slots=True)
class CandidateGenerationConfig:
    enabled_converter_ids: frozenset[str] = frozenset()
    max_attempts_per_span: int = DEFAULT_MAX_ATTEMPTS_PER_SPAN

    def __post_init__(self) -> None:
        enabled = self.enabled_converter_ids
        if isinstance(enabled, (str, bytes, Mapping)) or not isinstance(enabled, Collection):
            raise ValueError("enabled_converter_ids must be a collection of converter ID strings")
        normalized: list[str] = []
        for item in enabled:
            if not isinstance(item, str) or not item:
                raise ValueError("enabled_converter_ids entries must be non-empty strings")
            normalized.append(item)
        object.__setattr__(self, "enabled_converter_ids", frozenset(normalized))

        if type(self.max_attempts_per_span) is not int:
            raise ValueError("max_attempts_per_span must be an integer")
        if not 1 <= self.max_attempts_per_span <= HARD_MAX_ATTEMPTS_PER_SPAN:
            raise ValueError(
                f"max_attempts_per_span must be between 1 and {HARD_MAX_ATTEMPTS_PER_SPAN}"
            )


@dataclass(frozen=True, slots=True)
class GeneratedCandidate:
    converter_id: str
    encoding: CanonicalEncoding
    result: ConverterResult

    def __post_init__(self) -> None:
        if not isinstance(self.converter_id, str) or not self.converter_id:
            raise ValueError("converter_id must not be empty")
        if not isinstance(self.encoding, CanonicalEncoding):
            raise ValueError("encoding must be a CanonicalEncoding")
        if not isinstance(self.result, ConverterResult):
            raise ValueError("result must be a ConverterResult")
        if self.result.status not in _SUCCESS_STATUSES:
            raise ValueError("generated candidates require a successful ConverterResult")
        if (
            self.result.converter_id != self.converter_id
            or self.result.requested_encoding != self.encoding.value
            or self.result.resolved_encoding is not self.encoding
            or self.result.original_text is None
            or self.result.recovered_text is None
            or self.result.initialization_status is not InitializationStatus.READY
        ):
            raise ValueError("generated candidate ConverterResult conflicts with requested attempt identity")


@dataclass(frozen=True, slots=True)
class FailedAttempt:
    converter_id: str
    encoding: CanonicalEncoding
    error: ConversionError
    result: ConverterResult | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.converter_id, str) or not self.converter_id:
            raise ValueError("converter_id must not be empty")
        if not isinstance(self.encoding, CanonicalEncoding):
            raise ValueError("encoding must be a CanonicalEncoding")
        if not isinstance(self.error, ConversionError):
            raise ValueError("error must be a ConversionError")
        if self.result is not None:
            if not isinstance(self.result, ConverterResult):
                raise ValueError("result must be a ConverterResult or None")
            if self.result.status in _SUCCESS_STATUSES:
                raise ValueError("failed attempts cannot retain a successful ConverterResult")
            if (
                self.result.converter_id != self.converter_id
                or self.result.requested_encoding != self.encoding.value
                or self.result.resolved_encoding not in (None, self.encoding)
                or self.result.error is None
            ):
                raise ValueError("retained failure ConverterResult conflicts with attempt identity or encoding")
            if self.error != self.result.error:
                raise ValueError("attempt error must match the retained ConverterResult error")


@dataclass(frozen=True, slots=True)
class SkippedAttempt:
    converter_id: str | None
    encoding: CanonicalEncoding | None
    reason_code: str
    message: str
    initialization_status: InitializationStatus | None = None
    initialization_error: InitializationError | None = None

    def __post_init__(self) -> None:
        if self.converter_id is not None and (not isinstance(self.converter_id, str) or not self.converter_id):
            raise ValueError("converter_id must be a non-empty string or None")
        if self.encoding is not None and not isinstance(self.encoding, CanonicalEncoding):
            raise ValueError("encoding must be a CanonicalEncoding or None")
        if (
            not isinstance(self.reason_code, str)
            or not self.reason_code
            or not isinstance(self.message, str)
            or not self.message
        ):
            raise ValueError("skipped attempts require a non-empty reason_code and message")
        if self.initialization_status is not None and not isinstance(self.initialization_status, InitializationStatus):
            raise ValueError("initialization_status must be an InitializationStatus or None")
        if self.initialization_error is not None and not isinstance(self.initialization_error, InitializationError):
            raise ValueError("initialization_error must be an InitializationError or None")


@dataclass(frozen=True, slots=True)
class CandidateGenerationResult:
    original_text: str | None
    preserved_text: str | None
    disposition: GenerationDisposition
    detection: EncodingDetectionResult
    candidates: tuple[GeneratedCandidate, ...] = ()
    failed_attempts: tuple[FailedAttempt, ...] = ()
    skipped_attempts: tuple[SkippedAttempt, ...] = ()
    warnings: tuple[GenerationWarning, ...] = ()
    error: ConversionError | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, GenerationDisposition):
            raise ValueError("disposition must be a GenerationDisposition")
        if not isinstance(self.detection, EncodingDetectionResult):
            raise ValueError("detection must be an EncodingDetectionResult")
        if not all(
            isinstance(items, tuple)
            for items in (self.candidates, self.failed_attempts, self.skipped_attempts, self.warnings)
        ):
            raise ValueError("generation result collections must be immutable tuples")
        if any(not isinstance(item, GeneratedCandidate) for item in self.candidates):
            raise ValueError("candidates must contain GeneratedCandidate values")
        if any(not isinstance(item, FailedAttempt) for item in self.failed_attempts):
            raise ValueError("failed_attempts must contain FailedAttempt values")
        if any(not isinstance(item, SkippedAttempt) for item in self.skipped_attempts):
            raise ValueError("skipped_attempts must contain SkippedAttempt values")
        if any(not isinstance(item, GenerationWarning) for item in self.warnings):
            raise ValueError("warnings must contain GenerationWarning values")
        if self.error is not None and not isinstance(self.error, ConversionError):
            raise ValueError("error must be a ConversionError or None")

        if self.disposition is GenerationDisposition.INVALID_INPUT:
            if (
                self.original_text is not None
                or self.preserved_text is not None
                or self.candidates
                or self.failed_attempts
                or self.skipped_attempts
                or self.error is None
                or self.detection.outcome is not DetectionOutcome.INVALID_INPUT
            ):
                raise ValueError("invalid-input generation results cannot retain text or attempts")
            return

        if not isinstance(self.original_text, str) or self.preserved_text != self.original_text:
            raise ValueError("valid-input generation results must preserve original_text verbatim")
        if self.original_text != self.detection.original_text or self.error is not None:
            raise ValueError("valid-input generation results must match detection text without top-level error")

        if self.disposition is GenerationDisposition.CANDIDATES_GENERATED:
            if self.detection.outcome is not DetectionOutcome.CANDIDATE_GENERATION or not self.candidates:
                raise ValueError("candidates_generated requires candidate-generation detection and >=1 candidate")
        else:
            if self.candidates:
                raise ValueError(f"{self.disposition.value} results cannot contain generated candidates")
            expected_outcome = {
                GenerationDisposition.PRESERVED: DetectionOutcome.PRESERVE,
                GenerationDisposition.ABSTAINED_UNCERTAIN: DetectionOutcome.UNCERTAIN,
                GenerationDisposition.UNSUPPORTED_LAYOUT: DetectionOutcome.UNSUPPORTED_LAYOUT,
                GenerationDisposition.UNKNOWN_LAYOUT: DetectionOutcome.UNKNOWN_LAYOUT,
                GenerationDisposition.NO_CANDIDATES_GENERATED: DetectionOutcome.CANDIDATE_GENERATION,
            }[self.disposition]
            if self.detection.outcome is not expected_outcome:
                raise ValueError("generation disposition conflicts with detection outcome")
            if self.disposition is not GenerationDisposition.NO_CANDIDATES_GENERATED and self.failed_attempts:
                raise ValueError("non-candidate dispositions cannot record failed conversion attempts")
            if self.skipped_attempts and self.disposition not in (
                GenerationDisposition.NO_CANDIDATES_GENERATED, GenerationDisposition.ABSTAINED_UNCERTAIN
            ):
                raise ValueError("disposition cannot record skipped converter attempts")

        detected_encodings = {candidate.encoding for candidate in self.detection.candidates}
        for candidate in self.candidates:
            if candidate.encoding not in detected_encodings:
                raise ValueError("generated candidate encoding is not present in detection candidates")
            if candidate.result.original_text != self.original_text:
                raise ValueError("generated candidate original_text conflicts with generation result")
        for failed in self.failed_attempts:
            if failed.encoding not in detected_encodings:
                raise ValueError("failed attempt encoding is not present in detection candidates")
            if failed.result is not None and failed.result.original_text != self.original_text:
                raise ValueError("retained failure result original_text conflicts with generation result")


def _contains_unsupported_option_value(value: object) -> bool:
    if unsupported_option_value_type(value) is not None:
        return True
    if isinstance(value, Mapping):
        return any(
            _contains_unsupported_option_value(key) or _contains_unsupported_option_value(item)
            for key, item in value.items()
        )
    if isinstance(value, (tuple, frozenset)):
        return any(_contains_unsupported_option_value(item) for item in value)
    return False


@dataclass(frozen=True, slots=True)
class _AdapterDescriptor:
    converter_id: str
    backend_version: str | None
    backend_revision: str | None
    supported_encodings: frozenset[CanonicalEncoding]

    @classmethod
    def read(cls, converter: Converter) -> _AdapterDescriptor:
        try:
            converter_id = converter.converter_id
            version = converter.backend_version
            revision = converter.backend_revision
            encodings = converter.supported_encodings
        except Exception as exc:
            raise ValueError("could not read converter descriptor") from exc
        if not isinstance(converter_id, str) or not converter_id:
            raise ValueError("converter_id must be a non-empty string")
        if version is not None and not isinstance(version, str):
            raise ValueError(f"converter {converter_id!r} backend_version must be a string or None")
        if revision is not None and not isinstance(revision, str):
            raise ValueError(f"converter {converter_id!r} backend_revision must be a string or None")
        if not isinstance(encodings, (set, frozenset)) or any(
            not isinstance(encoding, CanonicalEncoding) for encoding in encodings
        ):
            raise ValueError(f"invalid supported_encodings for {converter_id!r}")
        return cls(converter_id, version, revision, frozenset(encodings))

    def check(self, converter: Converter) -> ConversionError | None:
        try:
            current = self.read(converter)
        except ValueError as exc:
            cause = type(exc.__cause__).__name__ if exc.__cause__ is not None else None
            return ConversionError("invalid_adapter_descriptor", str(exc), cause)
        if current != self:
            return ConversionError(
                "adapter_descriptor_changed",
                f"Converter {self.converter_id!r} changed its registered identity or capabilities.",
            )
        return None


class CandidateGenerator:
    """Generates unranked span conversion candidates over explicitly initialized converters."""

    def __init__(
        self,
        converters: Sequence[Converter] = (),
        *,
        config: CandidateGenerationConfig | None = None,
    ) -> None:
        if config is None:
            resolved_config = CandidateGenerationConfig()
        elif isinstance(config, CandidateGenerationConfig):
            resolved_config = config
        else:
            raise ValueError("config must be a CandidateGenerationConfig or None")

        if isinstance(converters, (str, bytes, Mapping)) or not isinstance(converters, Sequence):
            raise ValueError("converters must be a sequence of Converter instances")

        registered: list[Converter] = []
        descriptors: list[_AdapterDescriptor] = []
        by_id: dict[str, Converter] = {}
        for converter in converters:
            descriptor = _AdapterDescriptor.read(converter)
            converter_id = descriptor.converter_id
            if converter_id in by_id:
                raise ValueError(f"duplicate converter_id registered: {converter_id!r}")
            try:
                inspect.getattr_static(converter, "initialization_result")
            except AttributeError as exc:
                raise ValueError(f"converter {converter_id!r} missing initialization_result") from exc
            for method_name in ("initialize", "convert"):
                try:
                    method = inspect.getattr_static(converter, method_name)
                except AttributeError as exc:
                    raise ValueError(f"converter {converter_id!r} must implement initialize() and convert()") from exc
                if not callable(method) and not callable(getattr(converter, method_name, None)):
                    raise ValueError(f"converter {converter_id!r} must implement initialize() and convert()")
            registered.append(converter)
            descriptors.append(descriptor)
            by_id[converter_id] = converter

        unknown_allowlist = sorted(resolved_config.enabled_converter_ids.difference(by_id))
        if unknown_allowlist:
            raise ValueError(f"unknown converter IDs in enabled_converter_ids: {', '.join(unknown_allowlist)}")

        self._converters = tuple(registered)
        self._descriptors = tuple(descriptors)
        self._converters_by_id = MappingProxyType(by_id)
        self._config = resolved_config
        self._detector = EncodingDetector(converters=self._descriptors)

    @property
    def config(self) -> CandidateGenerationConfig:
        return self._config

    @property
    def converters(self) -> tuple[Converter, ...]:
        return self._converters

    def generate(
        self,
        raw_text: object,
        *,
        font_metadata: object = None,
        encoding_hint: object = None,
        metadata_encoding_hint: object = None,
        converter_options: Mapping[str, Mapping[str, object]] | None = None,
    ) -> CandidateGenerationResult:
        snapshotted_options = self.validate_and_snapshot_options(converter_options)
        detection = self._detector.detect(
            raw_text,
            font_metadata=font_metadata,
            encoding_hint=encoding_hint,
            metadata_encoding_hint=metadata_encoding_hint,
        )

        if detection.outcome is DetectionOutcome.INVALID_INPUT:
            return CandidateGenerationResult(
                original_text=None,
                preserved_text=None,
                disposition=GenerationDisposition.INVALID_INPUT,
                detection=detection,
                error=ConversionError(
                    code="invalid_input",
                    message="raw_text must be a string",
                    cause_type=type(raw_text).__name__,
                ),
            )

        assert detection.original_text is not None
        assert detection.text_characteristics is not None
        original_text = detection.original_text

        if detection.outcome is DetectionOutcome.PRESERVE:
            return CandidateGenerationResult(
                original_text=original_text,
                preserved_text=original_text,
                disposition=GenerationDisposition.PRESERVED,
                detection=detection,
                warnings=(
                    GenerationWarning(
                        code="preserve_routing_evidence_only",
                        message=(
                            "PRESERVE reflects routing evidence only and does not certify "
                            "Kannada structural or linguistic accuracy."
                        ),
                    ),
                ),
            )

        if detection.outcome is DetectionOutcome.UNCERTAIN:
            reason = detection.reason_codes[0] if detection.reason_codes else "uncertain_detection"
            abstained = tuple(
                SkippedAttempt(
                    converter_id=None,
                    encoding=candidate.encoding,
                    reason_code=reason,
                    message=(
                        f"Abstained from whole-span {candidate.encoding.value} conversion due to "
                        f"uncertain detection ({reason})."
                    ),
                )
                for candidate in sorted(detection.candidates, key=lambda item: _LAYOUT_ORDER[item.encoding])
            )
            return CandidateGenerationResult(
                original_text=original_text,
                preserved_text=original_text,
                disposition=GenerationDisposition.ABSTAINED_UNCERTAIN,
                detection=detection,
                skipped_attempts=abstained,
            )

        if detection.outcome is DetectionOutcome.UNSUPPORTED_LAYOUT:
            return CandidateGenerationResult(
                original_text=original_text,
                preserved_text=original_text,
                disposition=GenerationDisposition.UNSUPPORTED_LAYOUT,
                detection=detection,
            )

        if detection.outcome is DetectionOutcome.UNKNOWN_LAYOUT:
            return CandidateGenerationResult(
                original_text=original_text,
                preserved_text=original_text,
                disposition=GenerationDisposition.UNKNOWN_LAYOUT,
                detection=detection,
            )

        generated: list[GeneratedCandidate] = []
        failed: list[FailedAttempt] = []
        skipped: list[SkippedAttempt] = []
        conversion_calls = 0

        ordered_candidates = sorted(detection.candidates, key=lambda item: _LAYOUT_ORDER[item.encoding])
        for candidate in ordered_candidates:
            supporting_converters = [
                (converter, descriptor)
                for converter, descriptor in zip(self._converters, self._descriptors, strict=True)
                if candidate.encoding in descriptor.supported_encodings
            ]
            if not supporting_converters:
                skipped.append(
                    SkippedAttempt(
                        converter_id=None,
                        encoding=candidate.encoding,
                        reason_code="no_supporting_registered_converter",
                        message=f"No registered converter supports layout {candidate.encoding.value!r}.",
                    )
                )
                continue

            for converter, descriptor in supporting_converters:
                converter_id = descriptor.converter_id
                if converter_id not in self._config.enabled_converter_ids:
                    skipped.append(
                        SkippedAttempt(
                            converter_id=converter_id,
                            encoding=candidate.encoding,
                            reason_code="converter_not_enabled",
                            message=f"Converter {converter_id!r} is not explicitly enabled in allowlist.",
                        )
                    )
                    continue

                try:
                    init_result = converter.initialization_result
                except Exception as exc:
                    LOGGER.warning(
                        "Converter %s raised %s while reading initialization_result",
                        converter_id,
                        type(exc).__name__,
                    )
                    skipped.append(
                        SkippedAttempt(
                            converter_id=converter_id,
                            encoding=candidate.encoding,
                            reason_code="initialization_state_exception",
                            message=(
                                f"Converter {converter_id!r} raised {type(exc).__name__} "
                                "while reading initialization_result."
                            ),
                        )
                    )
                    continue

                if not isinstance(init_result, InitializationResult):
                    skipped.append(
                        SkippedAttempt(
                            converter_id=converter_id,
                            encoding=candidate.encoding,
                            reason_code="invalid_initialization_state",
                            message=f"Converter {converter_id!r} exposed an invalid initialization_result.",
                        )
                    )
                    continue

                descriptor_error = descriptor.check(converter)
                if descriptor_error is not None:
                    skipped.append(
                        SkippedAttempt(
                            converter_id, candidate.encoding, descriptor_error.code,
                            descriptor_error.message, init_result.status, init_result.error,
                        )
                    )
                    continue

                if (
                    init_result.converter_id != converter_id
                    or init_result.backend_version != descriptor.backend_version
                    or init_result.backend_revision != descriptor.backend_revision
                ):
                    skipped.append(
                        SkippedAttempt(
                            converter_id=converter_id,
                            encoding=candidate.encoding,
                            reason_code="initialization_identity_mismatch",
                            message=(
                                f"Converter {converter_id!r} reported inconsistent initialization "
                                "identity or version metadata."
                            ),
                            initialization_status=init_result.status,
                            initialization_error=init_result.error,
                        )
                    )
                    continue

                if init_result.status is not InitializationStatus.READY:
                    reason_code = {
                        InitializationStatus.UNINITIALIZED: "converter_not_initialized",
                        InitializationStatus.UNAVAILABLE: "converter_unavailable",
                        InitializationStatus.FAILED: "converter_initialization_failed",
                    }[init_result.status]
                    skipped.append(
                        SkippedAttempt(
                            converter_id=converter_id,
                            encoding=candidate.encoding,
                            reason_code=reason_code,
                            message=(
                                init_result.error.message
                                if init_result.error is not None
                                else f"Converter {converter_id!r} is {init_result.status.value}."
                            ),
                            initialization_status=init_result.status,
                            initialization_error=init_result.error,
                        )
                    )
                    continue

                if not detection.text_characteristics.cp1252_representable:
                    skipped.append(
                        SkippedAttempt(
                            converter_id=converter_id,
                            encoding=candidate.encoding,
                            reason_code="cp1252_unrepresentable_input",
                            message="Input is not strictly representable in CP1252 for current adapters.",
                        )
                    )
                    continue

                if conversion_calls >= self._config.max_attempts_per_span:
                    skipped.append(
                        SkippedAttempt(
                            converter_id=converter_id,
                            encoding=candidate.encoding,
                            reason_code="attempt_budget_exceeded",
                            message=(
                                f"Span conversion call limit ({self._config.max_attempts_per_span}) reached."
                            ),
                        )
                    )
                    continue

                options = snapshotted_options.get(converter_id, _EMPTY_OPTIONS)
                request = ConverterRequest(
                    raw_text=original_text,
                    encoding=candidate.encoding.value,
                    options=options,
                )
                conversion_calls += 1
                self._execute_attempt(
                    converter=converter,
                    descriptor=descriptor,
                    encoding=candidate.encoding,
                    original_text=original_text,
                    initialization_snapshot=init_result,
                    request=request,
                    generated=generated,
                    failed=failed,
                )

        if generated:
            return CandidateGenerationResult(
                original_text=original_text,
                preserved_text=original_text,
                disposition=GenerationDisposition.CANDIDATES_GENERATED,
                detection=detection,
                candidates=tuple(generated),
                failed_attempts=tuple(failed),
                skipped_attempts=tuple(skipped),
                warnings=(
                    GenerationWarning(
                        code="execution_success_not_linguistic_accuracy",
                        message=(
                            "Adapter execution success and empty diagnostics do not establish "
                            "linguistic accuracy."
                        ),
                    ),
                ),
            )

        return CandidateGenerationResult(
            original_text=original_text,
            preserved_text=original_text,
            disposition=GenerationDisposition.NO_CANDIDATES_GENERATED,
            detection=detection,
            failed_attempts=tuple(failed),
            skipped_attempts=tuple(skipped),
        )

    def validate_and_snapshot_options(
        self,
        converter_options: Mapping[str, Mapping[str, object]] | None,
    ) -> Mapping[str, Mapping[str, object]]:
        """Validate option structure and snapshot nested options without running adapters."""
        if converter_options is None:
            return {}
        if not isinstance(converter_options, Mapping):
            raise ValueError("converter_options must be a mapping or None")

        snapshotted: dict[str, Mapping[str, object]] = {}
        for converter_id, option_map in converter_options.items():
            if not isinstance(converter_id, str) or converter_id not in self._converters_by_id:
                raise ValueError(f"unknown converter_id in converter_options: {converter_id!r}")
            if not isinstance(option_map, Mapping):
                raise ValueError(f"options for converter {converter_id!r} must be a mapping")
            for option_key in option_map:
                if not isinstance(option_key, str):
                    raise ValueError(f"option names for converter {converter_id!r} must be strings")
            probe = ConverterRequest("", CanonicalEncoding.NUDI.value, option_map)
            if is_unsupported_option_container(probe.options) or _contains_unsupported_option_value(
                probe.options
            ):
                raise ValueError(f"options for converter {converter_id!r} contain unsupported value types")
            snapshotted[converter_id] = probe.options
        return snapshotted

    @staticmethod
    def _execute_attempt(
        *,
        converter: Converter,
        descriptor: _AdapterDescriptor,
        encoding: CanonicalEncoding,
        original_text: str,
        initialization_snapshot: InitializationResult,
        request: ConverterRequest,
        generated: list[GeneratedCandidate],
        failed: list[FailedAttempt],
    ) -> None:
        converter_id = descriptor.converter_id
        try:
            response = converter.convert(request)
        except Exception as exc:
            LOGGER.warning("Converter %s raised %s during candidate generation", converter_id, type(exc).__name__)
            failed.append(
                FailedAttempt(
                    converter_id=converter_id,
                    encoding=encoding,
                    error=ConversionError(
                        code="adapter_execution_exception",
                        message=f"Converter {converter_id!r} raised {type(exc).__name__} during conversion.",
                        cause_type=type(exc).__name__,
                    ),
                )
            )
            return

        descriptor_error = descriptor.check(converter)
        if descriptor_error is not None:
            failed.append(FailedAttempt(converter_id, encoding, descriptor_error))
            return

        if not isinstance(response, ConverterResult):
            failed.append(
                FailedAttempt(
                    converter_id=converter_id,
                    encoding=encoding,
                    error=ConversionError(
                        code="invalid_adapter_response_type",
                        message=f"Converter {converter_id!r} returned {type(response).__name__} instead of ConverterResult.",
                        cause_type=type(response).__name__,
                    ),
                )
            )
            return

        mismatches: list[str] = []
        if response.converter_id != converter_id:
            mismatches.append("converter_id")
        if response.backend_version != initialization_snapshot.backend_version:
            mismatches.append("backend_version")
        if response.backend_revision != initialization_snapshot.backend_revision:
            mismatches.append("backend_revision")
        if response.requested_encoding != encoding.value:
            mismatches.append("requested_encoding")
        if response.original_text != original_text:
            mismatches.append("original_text")

        if response.status in _SUCCESS_STATUSES:
            if response.resolved_encoding is not encoding:
                mismatches.append("resolved_encoding")
            if response.recovered_text is None:
                mismatches.append("recovered_text")
            if response.initialization_status is not InitializationStatus.READY:
                mismatches.append("initialization_status")
            if response.integrity_verified != initialization_snapshot.integrity_verified:
                mismatches.append("integrity_verified")
            if mismatches:
                failed.append(
                    FailedAttempt(
                        converter_id=converter_id,
                        encoding=encoding,
                        error=ConversionError(
                            code="adapter_response_mismatch",
                            message=(
                                f"Converter {converter_id!r} returned a mismatched response for "
                                f"fields: {', '.join(mismatches)}."
                            ),
                        ),
                    )
                )
                return
            generated.append(
                GeneratedCandidate(
                    converter_id=converter_id,
                    encoding=encoding,
                    result=response,
                )
            )
            return

        if response.resolved_encoding not in (None, encoding):
            mismatches.append("resolved_encoding")
        if (
            response.initialization_status is InitializationStatus.READY
            and response.integrity_verified != initialization_snapshot.integrity_verified
        ):
            mismatches.append("integrity_verified")
        if mismatches or response.error is None:
            failed.append(
                FailedAttempt(
                    converter_id=converter_id,
                    encoding=encoding,
                    error=ConversionError(
                        code="adapter_response_mismatch",
                        message=(
                            f"Converter {converter_id!r} returned an inconsistent failure response for "
                            f"fields: {', '.join(mismatches or ['error'])}."
                        ),
                    ),
                )
            )
            return

        failed.append(
            FailedAttempt(
                converter_id=converter_id,
                encoding=encoding,
                error=response.error,
                result=response,
            )
        )
