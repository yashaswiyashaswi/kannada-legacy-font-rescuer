"""Backend-independent request and result contracts for converter adapters."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import TypeAlias

from .omission_trace import OmissionTrace


OptionScalar: TypeAlias = bool | int | float | str | bytes | None
EffectiveOptionValue: TypeAlias = bool | int | float | str | None


class CanonicalEncoding(str, Enum):
    NUDI = "nudi"
    AKRUTI = "akruti"
    SHREE_LIPI = "shree-lipi"
    NUDI_B = "nudi-b"
    KAN_ENG = "kan-eng"


class InitializationStatus(str, Enum):
    UNINITIALIZED = "uninitialized"
    READY = "ready"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"


class AdapterConversionStatus(str, Enum):
    """Execution/diagnostic outcomes; none of these states expresses accuracy."""

    NOT_INITIALIZED = "not_initialized"
    CONVERTER_UNAVAILABLE = "converter_unavailable"
    INITIALIZATION_FAILED = "initialization_failed"
    INVALID_INPUT = "invalid_input"
    UNSUPPORTED_ENCODING = "unsupported_encoding"
    CONVERSION_FAILED = "conversion_failed"
    SUCCESS_NO_REPORTED_DIAGNOSTICS = "success_no_reported_diagnostics"
    SUCCESS_WITH_DIAGNOSTICS = "success_with_diagnostics"
    SUCCESS_DIAGNOSTICS_UNAVAILABLE = "success_diagnostics_unavailable"


class DiagnosticPositionUnit(str, Enum):
    INPUT_CODE_INDEX = "input_code_index"
    INPUT_BYTE_OFFSET = "input_byte_offset"
    OUTPUT_CODE_POINT = "output_code_point"


class AdapterDiagnosticKind(str, Enum):
    UNKNOWN_GLYPH = "unknown_glyph"
    MALFORMED_OUTPUT = "malformed_output"
    EMPTY_OUTPUT_FOR_NONEMPTY_INPUT = "empty_output_for_nonempty_input"


class DiagnosticSource(str, Enum):
    BACKEND = "backend"
    ADAPTER = "adapter"


class WarningScope(str, Enum):
    BACKEND_CAPABILITY = "backend_capability"
    INPUT_OBSERVATION = "input_observation"


@dataclass(frozen=True, slots=True)
class InitializationError:
    code: str
    message: str
    cause_type: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code or not isinstance(self.message, str) or not self.message:
            raise ValueError("initialization errors require a code and message")
        if self.cause_type is not None and not isinstance(self.cause_type, str):
            raise ValueError("cause_type must be a string or None")


@dataclass(frozen=True, slots=True)
class AdapterWarning:
    code: str
    message: str
    scope: WarningScope

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code or not isinstance(self.message, str) or not self.message:
            raise ValueError("warnings require a code and message")
        if not isinstance(self.scope, WarningScope):
            raise ValueError("warning scope must be a WarningScope")


@dataclass(frozen=True, slots=True)
class InitializationResult:
    converter_id: str
    backend_version: str | None
    backend_revision: str | None
    status: InitializationStatus
    integrity_verified: bool | None
    warnings: tuple[AdapterWarning, ...] = ()
    error: InitializationError | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.converter_id, str) or not self.converter_id:
            raise ValueError("converter_id must not be empty")
        if self.backend_version is not None and not isinstance(self.backend_version, str):
            raise ValueError("backend_version must be a string or None")
        if self.backend_revision is not None and not isinstance(self.backend_revision, str):
            raise ValueError("backend_revision must be a string or None")
        if not isinstance(self.status, InitializationStatus):
            raise ValueError("status must be an InitializationStatus")
        if self.integrity_verified is not None and type(self.integrity_verified) is not bool:
            raise ValueError("integrity_verified must be a boolean or None")
        if not isinstance(self.warnings, tuple):
            raise ValueError("initialization warnings must be an immutable tuple")
        if any(not isinstance(warning, AdapterWarning) for warning in self.warnings):
            raise ValueError("initialization warnings must contain AdapterWarning values")
        if self.error is not None and not isinstance(self.error, InitializationError):
            raise ValueError("initialization error must be an InitializationError or None")
        if self.status is InitializationStatus.UNINITIALIZED:
            if self.integrity_verified is not None or self.error is not None or self.warnings:
                raise ValueError("uninitialized results cannot claim verification or an error")
        elif self.status is InitializationStatus.READY:
            if self.error is not None or self.integrity_verified is False:
                raise ValueError("ready initialization cannot contain an error or failed integrity state")
        elif self.status in (InitializationStatus.UNAVAILABLE, InitializationStatus.FAILED):
            if self.error is None:
                raise ValueError("unavailable and failed initialization require an error")
            if self.status is InitializationStatus.UNAVAILABLE and self.integrity_verified is not None:
                raise ValueError("unavailable initialization cannot claim an integrity result")


@dataclass(frozen=True, slots=True)
class ConverterRequest:
    """Untrusted runtime boundary; adapters validate values before use."""

    raw_text: object
    encoding: object
    options: object = field(default_factory=dict)

    def __post_init__(self) -> None:
        options = self.options
        if not isinstance(options, Mapping):
            object.__setattr__(
                self,
                "options",
                _UnsupportedOptionContainer(type(options).__name__),
            )
            return
        object.__setattr__(self, "options", _freeze_mapping(options))


@dataclass(frozen=True, slots=True)
class DiagnosticPosition:
    unit: DiagnosticPositionUnit
    start: int
    end: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.unit, DiagnosticPositionUnit):
            raise ValueError("diagnostic unit must be a DiagnosticPositionUnit")
        if type(self.start) is not int or self.start < 0:
            raise ValueError("diagnostic start must be a non-negative integer")
        if self.end is not None and (type(self.end) is not int or self.end <= self.start):
            raise ValueError("diagnostic end must be an integer greater than start")


@dataclass(frozen=True, slots=True)
class AdapterDiagnostic:
    kind: AdapterDiagnosticKind
    source: DiagnosticSource
    position: DiagnosticPosition | None = None
    backend_payload: object | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, AdapterDiagnosticKind):
            raise ValueError("diagnostic kind must be an AdapterDiagnosticKind")
        if not isinstance(self.source, DiagnosticSource):
            raise ValueError("diagnostic source must be a DiagnosticSource")
        if self.position is not None and not isinstance(self.position, DiagnosticPosition):
            raise ValueError("diagnostic position must be a DiagnosticPosition or None")
        if self.kind is AdapterDiagnosticKind.EMPTY_OUTPUT_FOR_NONEMPTY_INPUT:
            if self.source is not DiagnosticSource.ADAPTER or self.position is not None:
                raise ValueError("empty-output diagnostics must be adapter-level and positionless")
        elif self.kind is AdapterDiagnosticKind.UNKNOWN_GLYPH:
            if self.position is not None and self.position.unit not in (
                DiagnosticPositionUnit.INPUT_CODE_INDEX,
                DiagnosticPositionUnit.INPUT_BYTE_OFFSET,
            ):
                raise ValueError("unknown-glyph positions must use an input coordinate unit")
        elif self.kind is AdapterDiagnosticKind.MALFORMED_OUTPUT:
            if self.position is not None and (
                self.position.unit is not DiagnosticPositionUnit.OUTPUT_CODE_POINT
                or self.position.end is None
            ):
                raise ValueError("malformed-output positions must be half-open output-code-point ranges")


@dataclass(frozen=True, slots=True)
class ConversionError:
    code: str
    message: str
    cause_type: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not self.code or not isinstance(self.message, str) or not self.message:
            raise ValueError("conversion errors require a code and message")
        if self.cause_type is not None and not isinstance(self.cause_type, str):
            raise ValueError("cause_type must be a string or None")


@dataclass(frozen=True, slots=True)
class ConverterResult:
    converter_id: str
    backend_version: str | None
    backend_revision: str | None
    initialization_status: InitializationStatus
    requested_encoding: str | None
    resolved_encoding: CanonicalEncoding | None
    status: AdapterConversionStatus
    original_text: str | None
    recovered_text: str | None
    effective_options: tuple[tuple[str, EffectiveOptionValue], ...]
    unknown_glyphs: tuple[AdapterDiagnostic, ...] | None
    malformed_output: tuple[AdapterDiagnostic, ...] | None
    adapter_diagnostics: tuple[AdapterDiagnostic, ...]
    warnings: tuple[AdapterWarning, ...]
    error: ConversionError | None
    integrity_verified: bool | None
    omission_trace: OmissionTrace = OmissionTrace()

    def __post_init__(self) -> None:
        if not isinstance(self.converter_id, str) or not self.converter_id:
            raise ValueError("converter_id must not be empty")
        if self.backend_version is not None and not isinstance(self.backend_version, str):
            raise ValueError("backend_version must be a string or None")
        if self.backend_revision is not None and not isinstance(self.backend_revision, str):
            raise ValueError("backend_revision must be a string or None")
        if not isinstance(self.status, AdapterConversionStatus):
            raise ValueError("status must be an AdapterConversionStatus")
        if not isinstance(self.initialization_status, InitializationStatus):
            raise ValueError("initialization_status must be an InitializationStatus")
        if self.requested_encoding is not None and not isinstance(self.requested_encoding, str):
            raise ValueError("requested_encoding must be a string or None")
        if self.resolved_encoding is not None and not isinstance(self.resolved_encoding, CanonicalEncoding):
            raise ValueError("resolved_encoding must be a CanonicalEncoding or None")
        if self.original_text is not None and not isinstance(self.original_text, str):
            raise ValueError("original_text must be a string or None")
        if self.integrity_verified is not None and type(self.integrity_verified) is not bool:
            raise ValueError("integrity_verified must be a boolean or None")
        if (
            self.initialization_status in (InitializationStatus.UNINITIALIZED, InitializationStatus.UNAVAILABLE)
            and self.integrity_verified is not None
        ):
            raise ValueError("uninitialized or unavailable results cannot claim an integrity result")
        if self.initialization_status is InitializationStatus.READY and self.integrity_verified is False:
            raise ValueError("ready results cannot claim failed integrity verification")
        if not isinstance(self.omission_trace, OmissionTrace):
            raise ValueError("omission_trace must be an OmissionTrace")
        if not isinstance(self.effective_options, tuple):
            raise ValueError("effective_options must be an immutable tuple")
        option_names: set[str] = set()
        for option in self.effective_options:
            if not isinstance(option, tuple) or len(option) != 2:
                raise ValueError("effective options must be (name, value) tuples")
            name, value = option
            if not isinstance(name, str) or name in option_names:
                raise ValueError("effective option names must be unique strings")
            if value is not None and type(value) not in (bool, int, float, str):
                raise ValueError("effective option values must be supported scalar values")
            option_names.add(name)
        self.omission_trace.validate_request(
            self.converter_id, self.backend_revision,
            self.resolved_encoding.value if self.resolved_encoding is not None else None,
            self.original_text, self.effective_options,
            succeeded=self.status in _SUCCESS_STATUSES and self.integrity_verified is True,
        )
        if not isinstance(self.adapter_diagnostics, tuple) or not isinstance(self.warnings, tuple):
            raise ValueError("adapter diagnostics and warnings must be immutable tuples")
        if any(not isinstance(item, AdapterDiagnostic) for item in self.adapter_diagnostics):
            raise ValueError("adapter diagnostics must contain AdapterDiagnostic values")
        if any(item.source is not DiagnosticSource.ADAPTER for item in self.adapter_diagnostics):
            raise ValueError("adapter_diagnostics must contain adapter-sourced diagnostics")
        if any(not isinstance(item, AdapterWarning) for item in self.warnings):
            raise ValueError("warnings must contain AdapterWarning values")
        if self.unknown_glyphs is not None and not isinstance(self.unknown_glyphs, tuple):
            raise ValueError("unknown_glyphs must be a tuple or None")
        if self.malformed_output is not None and not isinstance(self.malformed_output, tuple):
            raise ValueError("malformed_output must be a tuple or None")
        if self.unknown_glyphs is not None and any(
            not isinstance(item, AdapterDiagnostic)
            or item.kind is not AdapterDiagnosticKind.UNKNOWN_GLYPH
            or item.source is not DiagnosticSource.BACKEND
            for item in self.unknown_glyphs
        ):
            raise ValueError("unknown_glyphs must contain backend unknown-glyph diagnostics")
        if self.malformed_output is not None and any(
            not isinstance(item, AdapterDiagnostic)
            or item.kind is not AdapterDiagnosticKind.MALFORMED_OUTPUT
            or item.source is not DiagnosticSource.BACKEND
            for item in self.malformed_output
        ):
            raise ValueError("malformed_output must contain backend malformed-output diagnostics")
        if self.error is not None and not isinstance(self.error, ConversionError):
            raise ValueError("error must be a ConversionError or None")
        if self.status in _SUCCESS_STATUSES:
            if self.original_text is None or self.recovered_text is None:
                raise ValueError("successful results require original and recovered text")
            if not isinstance(self.original_text, str) or not isinstance(self.recovered_text, str):
                raise ValueError("successful text fields must be strings")
            if not self.requested_encoding or self.resolved_encoding is None or self.error is not None:
                raise ValueError("successful results require requested/resolved encodings and no error")
            if self.initialization_status is not InitializationStatus.READY:
                raise ValueError("successful results require a ready converter")
            if self.integrity_verified is False:
                raise ValueError("successful results cannot claim failed integrity verification")
        else:
            if self.recovered_text is not None:
                raise ValueError("failed results must not contain recovered_text")
            if self.error is None:
                raise ValueError("failed results require a structured error")
            expected_initialization = {
                AdapterConversionStatus.NOT_INITIALIZED: InitializationStatus.UNINITIALIZED,
                AdapterConversionStatus.CONVERTER_UNAVAILABLE: InitializationStatus.UNAVAILABLE,
                AdapterConversionStatus.INITIALIZATION_FAILED: InitializationStatus.FAILED,
            }.get(self.status)
            if expected_initialization is not None and self.initialization_status is not expected_initialization:
                raise ValueError("conversion status conflicts with the initialization lifecycle")
            if (
                self.status is AdapterConversionStatus.CONVERTER_UNAVAILABLE
                and self.integrity_verified is not None
            ):
                raise ValueError("unavailable converter results cannot claim an integrity result")
            if (
                self.status is AdapterConversionStatus.CONVERSION_FAILED
                and self.initialization_status is not InitializationStatus.READY
            ):
                raise ValueError("conversion failures require a ready converter")

        if self.status is AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS:
            if (
                self.unknown_glyphs != ()
                or self.malformed_output != ()
                or self.adapter_diagnostics
            ):
                raise ValueError("diagnostic-free success requires supported empty diagnostic tuples")
        elif self.status is AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS:
            if not (
                (self.unknown_glyphs is not None and self.unknown_glyphs)
                or (self.malformed_output is not None and self.malformed_output)
                or self.adapter_diagnostics
            ):
                raise ValueError("diagnostic success requires at least one reported diagnostic")
        elif self.status is AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE:
            has_unavailable = self.unknown_glyphs is None or self.malformed_output is None
            has_reported = bool(self.adapter_diagnostics) or bool(self.unknown_glyphs) or bool(self.malformed_output)
            if not has_unavailable or has_reported:
                raise ValueError("diagnostics-unavailable status requires an unavailable diagnostic field")
        if self.status in _SUCCESS_STATUSES and self.malformed_output is not None:
            for diagnostic in self.malformed_output:
                position = diagnostic.position
                if position is not None and position.end is not None and position.end > len(self.recovered_text or ""):
                    raise ValueError("malformed-output diagnostic exceeds recovered output")

        empty_output_reported = any(
            diagnostic.kind is AdapterDiagnosticKind.EMPTY_OUTPUT_FOR_NONEMPTY_INPUT
            for diagnostic in self.adapter_diagnostics
        )
        empty_output_observed = (
            self.status in _SUCCESS_STATUSES and bool(self.original_text) and self.recovered_text == ""
        )
        if empty_output_observed and not empty_output_reported:
            raise ValueError("non-empty input with empty output requires an explicit diagnostic")
        if empty_output_reported and not empty_output_observed:
            raise ValueError("empty-output diagnostic conflicts with the conversion result")


_SUCCESS_STATUSES = frozenset(
    {
        AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS,
        AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS,
        AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE,
    }
)


@dataclass(frozen=True, slots=True)
class _UnsupportedOptionContainer:
    type_name: str


@dataclass(frozen=True, slots=True)
class _UnsupportedOptionValue:
    type_name: str


def _freeze_value_with_active(value: object, active: set[int]) -> object:
    if isinstance(value, Mapping):
        return _freeze_mapping(value, active)
    if isinstance(value, (tuple, list)):
        identity = id(value)
        if identity in active:
            return _UnsupportedOptionValue("recursive_container")
        active.add(identity)
        try:
            return tuple(_freeze_value_with_active(item, active) for item in value)
        finally:
            active.remove(identity)
    if isinstance(value, (set, frozenset)):
        identity = id(value)
        if identity in active:
            return _UnsupportedOptionValue("recursive_container")
        active.add(identity)
        try:
            return frozenset(_freeze_value_with_active(item, active) for item in value)
        finally:
            active.remove(identity)
    if value is None or type(value) in (bool, int, float, str, bytes):
        return value
    return _UnsupportedOptionValue(type(value).__name__)


def _freeze_mapping(
    value: Mapping[object, object],
    active: set[int] | None = None,
) -> Mapping[object, object] | _UnsupportedOptionValue:
    if active is None:
        active = set()
    identity = id(value)
    if identity in active:
        return _UnsupportedOptionValue("recursive_container")
    active.add(identity)
    try:
        frozen = {
            key if type(key) in (str, int, float, bool, bytes) else _UnsupportedOptionValue(type(key).__name__):
            _freeze_value_with_active(item, active)
            for key, item in value.items()
        }
    finally:
        active.remove(identity)
    return MappingProxyType(frozen)


def is_unsupported_option_container(value: object) -> bool:
    return isinstance(value, _UnsupportedOptionContainer)


def unsupported_option_value_type(value: object) -> str | None:
    if isinstance(value, _UnsupportedOptionValue):
        return value.type_name
    return None
