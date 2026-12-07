"""Production boundary for the pinned Open Kannada Python reference reader."""

from __future__ import annotations

import json
import logging
import os
import sys
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from threading import Lock
from types import ModuleType
from uuid import uuid4

from .kle_integrity import (
    CANONICAL_LAYOUTS,
    PINNED_REVISION,
    IntegrityVerificationError,
    VerifiedBundle,
    verify_bundle,
)
from .kle_trace import KleTraceConfig, KleTraceSidecar
from .omission_trace import OmissionTrace, OmissionTraceState
from .schemas import (
    AdapterConversionStatus,
    AdapterDiagnostic,
    AdapterDiagnosticKind,
    AdapterWarning,
    CanonicalEncoding,
    ConversionError,
    ConverterRequest,
    ConverterResult,
    DiagnosticPosition,
    DiagnosticPositionUnit,
    DiagnosticSource,
    InitializationError,
    InitializationResult,
    InitializationStatus,
    WarningScope,
    is_unsupported_option_container,
    unsupported_option_value_type,
)


LOGGER = logging.getLogger(__name__)
_OPTION_DEFAULTS = (
    ("zero_as_anusvara", True),
    ("kannada_digits", False),
)
_CAPABILITY_WARNINGS = (
    AdapterWarning(
        code="kle_normalizes_syllables_to_nfc",
        message="KLE applies NFC normalization while assembling syllables.",
        scope=WarningScope.BACKEND_CAPABILITY,
    ),
    AdapterWarning(
        code="kle_ignore_entries_may_be_unreported",
        message="KLE may drop entries marked ignore without reporting per-glyph diagnostics.",
        scope=WarningScope.BACKEND_CAPABILITY,
    ),
)
_UNAVAILABLE_PATH_CODES = frozenset(
    {"bundle_path_unavailable", "bundle_unavailable", "bundle_manifest_unavailable"}
)


class KleAdapter:
    """Explicitly initialized adapter for the pinned KLE reference reader."""

    converter_id = "openkannada-kle-reference"
    backend_version = None
    backend_revision = PINNED_REVISION
    supported_encodings = frozenset(CanonicalEncoding)

    def __init__(
        self, bundle_root: str | os.PathLike[str] | None = None, *,
        trace_config: KleTraceConfig | None = None,
    ):
        if bundle_root is not None and not os.fspath(bundle_root).strip():
            raise ValueError("bundle_root must not be empty")
        self._configured_root = Path(bundle_root).expanduser() if bundle_root is not None else None
        self._initialization_lock = Lock()
        self._initialization = InitializationResult(
            converter_id=self.converter_id,
            backend_version=self.backend_version,
            backend_revision=self.backend_revision,
            status=InitializationStatus.UNINITIALIZED,
            integrity_verified=None,
        )
        self._backend: ModuleType | None = None
        self._tables: dict[str, object] = {}
        self._aliases: dict[str, str] = {}
        if trace_config is not None and not isinstance(trace_config, KleTraceConfig):
            raise TypeError("trace_config must be a KleTraceConfig")
        self._trace_config = trace_config
        self._trace_sidecar: KleTraceSidecar | None = None

    @property
    def initialization_result(self) -> InitializationResult:
        with self._initialization_lock:
            return self._initialization

    def initialize(self) -> InitializationResult:
        with self._initialization_lock:
            return self._initialize_once()

    def trace_session(self):
        """Scope optional worker reuse to a bounded, synchronous caller batch."""
        if self._trace_config is None or self._trace_sidecar is None:
            return nullcontext()
        return self._trace_sidecar.session()

    def _initialize_once(self) -> InitializationResult:
        if self._initialization.status is not InitializationStatus.UNINITIALIZED:
            return self._initialization

        configured = self._configured_root
        environment_root = os.environ.get("KLE_ROOT") if configured is None else None
        root_value = configured if configured is not None else environment_root
        if root_value is None or not str(root_value).strip():
            return self._cache_initialization(
                InitializationStatus.UNAVAILABLE,
                None,
                InitializationError(
                    code="kle_root_not_configured",
                    message="Provide bundle_root or set KLE_ROOT before initialization.",
                ),
            )

        root = Path(root_value).expanduser()
        try:
            bundle = verify_bundle(root)
            backend = self._load_verified_backend(bundle)
            tables, aliases = self._load_verified_tables(bundle, backend)
        except IntegrityVerificationError as exc:
            integrity_verified = None if exc.code in _UNAVAILABLE_PATH_CODES else False
            status = (
                InitializationStatus.UNAVAILABLE
                if exc.code in _UNAVAILABLE_PATH_CODES
                else InitializationStatus.FAILED
            )
            LOGGER.error("KLE bundle verification failed [%s]: %s", exc.code, exc)
            return self._cache_initialization(
                status,
                integrity_verified,
                InitializationError(exc.code, str(exc), type(exc).__name__),
            )
        except Exception as exc:
            LOGGER.exception("KLE backend initialization failed")
            return self._cache_initialization(
                InitializationStatus.FAILED,
                True,
                InitializationError(
                    "kle_backend_initialization_failed",
                    "The verified KLE source or mapping tables could not be initialized.",
                    type(exc).__name__,
                ),
            )

        self._backend = backend
        self._tables = tables
        self._aliases = aliases
        if self._trace_config is not None:
            try:
                self._trace_sidecar = KleTraceSidecar(self._trace_config, bundle)
            except (IntegrityVerificationError, OSError, ValueError, TypeError):
                # Keep authoritative recovery available as evidence. Its required
                # trace will fail closed in selection, with no path or input in logs.
                self._trace_sidecar = None
        self._initialization = InitializationResult(
            converter_id=self.converter_id,
            backend_version=self.backend_version,
            backend_revision=self.backend_revision,
            status=InitializationStatus.READY,
            integrity_verified=True,
        )
        return self._initialization

    def convert(self, request: ConverterRequest) -> ConverterResult:
        if not isinstance(request, ConverterRequest):
            return self._failure(
                AdapterConversionStatus.INVALID_INPUT,
                "request must be a ConverterRequest instance",
                "invalid_request_type",
            )
        if not isinstance(request.raw_text, str):
            return self._failure(
                AdapterConversionStatus.INVALID_INPUT,
                "raw_text must be a string",
                "invalid_raw_text_type",
                request=request,
            )
        if not isinstance(request.encoding, str):
            return self._failure(
                AdapterConversionStatus.INVALID_INPUT,
                "encoding must be a string",
                "invalid_encoding_type",
                request=request,
            )

        resolved_encoding = self._resolve_encoding(request.encoding)
        if resolved_encoding is None:
            return self._failure(
                AdapterConversionStatus.UNSUPPORTED_ENCODING,
                f"unsupported encoding: {request.encoding!r}",
                "unsupported_encoding",
                request=request,
            )

        effective_options, option_error = self._resolve_options(request)
        if option_error is not None:
            return self._failure(
                AdapterConversionStatus.INVALID_INPUT,
                option_error[1],
                option_error[0],
                request=request,
                resolved_encoding=resolved_encoding,
            )

        if self._initialization.status is InitializationStatus.UNINITIALIZED:
            return self._failure(
                AdapterConversionStatus.NOT_INITIALIZED,
                "initialize() must succeed before convert() is called",
                "converter_not_initialized",
                request=request,
                resolved_encoding=resolved_encoding,
                effective_options=effective_options,
            )
        if self._initialization.status is InitializationStatus.UNAVAILABLE:
            return self._failure(
                AdapterConversionStatus.CONVERTER_UNAVAILABLE,
                self._initialization.error.message if self._initialization.error else "converter is unavailable",
                self._initialization.error.code if self._initialization.error else "converter_unavailable",
                request=request,
                resolved_encoding=resolved_encoding,
                effective_options=effective_options,
            )
        if self._initialization.status is InitializationStatus.FAILED:
            return self._failure(
                AdapterConversionStatus.INITIALIZATION_FAILED,
                self._initialization.error.message if self._initialization.error else "converter initialization failed",
                self._initialization.error.code if self._initialization.error else "initialization_failed",
                request=request,
                resolved_encoding=resolved_encoding,
                effective_options=effective_options,
            )

        if request.raw_text == "":
            result = self._success(
                request,
                resolved_encoding,
                "",
                effective_options,
                (),
                (),
                (),
                (),
            )
            return self._with_trace(result, b"")

        try:
            encoded = request.raw_text.encode("cp1252", errors="strict")
        except UnicodeEncodeError as exc:
            return self._failure(
                AdapterConversionStatus.INVALID_INPUT,
                "raw_text cannot be represented by strict CP1252",
                "cp1252_unrepresentable_input",
                request=request,
                resolved_encoding=resolved_encoding,
                effective_options=effective_options,
                cause_type=type(exc).__name__,
            )

        backend = self._backend
        table = self._tables.get(resolved_encoding.value)
        if backend is None or table is None:
            return self._failure(
                AdapterConversionStatus.INITIALIZATION_FAILED,
                "initialized backend state is incomplete",
                "kle_backend_state_incomplete",
                request=request,
                resolved_encoding=resolved_encoding,
                effective_options=effective_options,
            )

        try:
            backend_result = backend.read(
                list(encoded),
                table,
                zero_as_anusvara=effective_options["zero_as_anusvara"],
                kannada_digits=effective_options["kannada_digits"],
            )
            recovered_text, unknown, malformed = self._validate_backend_result(backend_result, len(encoded))
        except Exception as exc:
            LOGGER.exception("KLE conversion failed for encoding %s", resolved_encoding.value)
            return self._failure(
                AdapterConversionStatus.CONVERSION_FAILED,
                "KLE conversion failed or returned an invalid result.",
                "kle_conversion_failed",
                request=request,
                resolved_encoding=resolved_encoding,
                effective_options=effective_options,
                cause_type=type(exc).__name__,
            )

        adapter_diagnostics: tuple[AdapterDiagnostic, ...] = ()
        warnings = _CAPABILITY_WARNINGS
        if recovered_text == "":
            adapter_diagnostics = (
                AdapterDiagnostic(
                    kind=AdapterDiagnosticKind.EMPTY_OUTPUT_FOR_NONEMPTY_INPUT,
                    source=DiagnosticSource.ADAPTER,
                ),
            )
            warnings += (
                AdapterWarning(
                    code="nonempty_input_produced_empty_output",
                    message="This non-empty input produced empty output; information may have been lost.",
                    scope=WarningScope.INPUT_OBSERVATION,
                ),
            )

        if unknown or malformed or adapter_diagnostics:
            status = AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS
        else:
            status = AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS

        result = self._result(
            status=status,
            requested_encoding=request.encoding,
            resolved_encoding=resolved_encoding,
            original_text=request.raw_text,
            recovered_text=recovered_text,
            effective_options=tuple(effective_options.items()),
            unknown_glyphs=unknown,
            malformed_output=malformed,
            adapter_diagnostics=adapter_diagnostics,
            warnings=warnings,
            error=None,
        )
        return self._with_trace(result, encoded)

    def _with_trace(self, result: ConverterResult, encoded: bytes) -> ConverterResult:
        if self._trace_config is None:
            return result
        if self._trace_sidecar is None:
            trace = OmissionTrace(
                state=OmissionTraceState.FAILED, required=True, reason="sidecar_initialization",
            )
        else:
            assert result.resolved_encoding is not None and result.recovered_text is not None
            trace = self._trace_sidecar.trace(
                self.converter_id, result.resolved_encoding.value, encoded, result.effective_options,
                result.recovered_text,
                [item.position.start for item in result.unknown_glyphs or ()],
                [[item.position.start, item.position.end] for item in result.malformed_output or ()],
                result.status.value,
            )
        return replace(result, omission_trace=trace)

    def _cache_initialization(
        self,
        status: InitializationStatus,
        integrity_verified: bool | None,
        error: InitializationError,
    ) -> InitializationResult:
        self._initialization = InitializationResult(
            converter_id=self.converter_id,
            backend_version=self.backend_version,
            backend_revision=self.backend_revision,
            status=status,
            integrity_verified=integrity_verified,
            error=error,
        )
        return self._initialization

    def _load_verified_backend(self, bundle: VerifiedBundle) -> ModuleType:
        source = bundle.files["reference/kle.py"]
        module_name = f"_kannada_legacy_kle_{uuid4().hex}"
        module = ModuleType(module_name)
        module.__file__ = str(bundle.root / "reference" / "kle.py")
        module.__package__ = ""
        sys.modules[module_name] = module
        try:
            code = compile(source, module.__file__, "exec")
            exec(code, module.__dict__)
        finally:
            sys.modules.pop(module_name, None)
        return module

    def _load_verified_tables(
        self,
        bundle: VerifiedBundle,
        backend: ModuleType,
    ) -> tuple[dict[str, object], dict[str, str]]:
        layout_data = json.loads(bundle.files["tables/layouts.json"].decode("utf-8"))
        if not isinstance(layout_data, dict) or not isinstance(layout_data.get("layouts"), list):
            raise ValueError("verified layout metadata has an invalid shape")

        layout_ids: list[str] = []
        aliases: dict[str, str] = {}
        for layout in layout_data["layouts"]:
            if not isinstance(layout, dict):
                raise ValueError("verified layout metadata contains a non-object layout")
            layout_id = layout.get("id")
            layout_aliases = layout.get("aliases", [])
            if not isinstance(layout_id, str) or not isinstance(layout_aliases, list):
                raise ValueError("verified layout metadata has invalid identifiers or aliases")
            layout_ids.append(layout_id)
            aliases[layout_id] = layout_id
            for alias in layout_aliases:
                if not isinstance(alias, str) or alias in aliases:
                    raise ValueError("verified layout metadata contains an invalid or duplicate alias")
                aliases[alias] = layout_id

        if tuple(layout_ids) != CANONICAL_LAYOUTS or aliases.get("baraha") != "nudi":
            raise ValueError("verified layout metadata does not match the pinned supported layouts")

        tables: dict[str, object] = {}
        table_type = getattr(backend, "Table", None)
        if not callable(table_type):
            raise TypeError("verified KLE module does not expose Table")
        for layout_id in CANONICAL_LAYOUTS:
            document = json.loads(bundle.files[f"tables/json/{layout_id}.json"].decode("utf-8"))
            if not isinstance(document, dict) or document.get("id") != layout_id:
                raise ValueError(f"verified {layout_id} table has an invalid shape or identifier")
            table = table_type(document)
            if getattr(table, "id", None) != layout_id or not getattr(table, "entries", None):
                raise ValueError(f"verified {layout_id} table did not initialize correctly")
            tables[layout_id] = table
        return tables, aliases

    @staticmethod
    def _resolve_encoding(value: str) -> CanonicalEncoding | None:
        if value == "baraha":
            return CanonicalEncoding.NUDI
        try:
            return CanonicalEncoding(value)
        except ValueError:
            return None

    @staticmethod
    def _resolve_options(
        request: ConverterRequest,
    ) -> tuple[dict[str, bool], tuple[str, str] | None]:
        if is_unsupported_option_container(request.options):
            return {}, ("invalid_options_type", "options must be a mapping")
        if not isinstance(request.options, dict) and not hasattr(request.options, "items"):
            return {}, ("invalid_options_type", "options must be a mapping")

        options = dict(request.options.items())
        effective = dict(_OPTION_DEFAULTS)
        for key, value in options.items():
            if not isinstance(key, str):
                return {}, ("invalid_option_key_type", "option names must be strings")
            if key not in effective:
                return {}, ("unsupported_option", f"unsupported KLE option: {key!r}")
            invalid_type = unsupported_option_value_type(value)
            if invalid_type is not None:
                return {}, ("invalid_option_type", f"option {key!r} has unsupported value type {invalid_type}")
            if type(value) is not bool:
                return {}, ("invalid_option_type", f"option {key!r} must be a boolean")
            effective[key] = value
        return effective, None

    @staticmethod
    def _validate_backend_result(
        result: object,
        input_code_count: int,
    ) -> tuple[str, tuple[AdapterDiagnostic, ...], tuple[AdapterDiagnostic, ...]]:
        text = getattr(result, "text", None)
        unknown_payload = getattr(result, "unknown", None)
        malformed_payload = getattr(result, "malformed", None)
        clean = getattr(result, "clean", None)
        if not isinstance(text, str):
            raise TypeError("backend result text must be a string")
        if not isinstance(unknown_payload, (list, tuple)):
            raise TypeError("backend unknown diagnostics must be a sequence")
        if not isinstance(malformed_payload, (list, tuple)):
            raise TypeError("backend malformed diagnostics must be a sequence")

        unknown: list[AdapterDiagnostic] = []
        for index in unknown_payload:
            if type(index) is not int or not 0 <= index < input_code_count:
                raise ValueError("backend unknown diagnostic index is outside the input-code range")
            unknown.append(
                AdapterDiagnostic(
                    kind=AdapterDiagnosticKind.UNKNOWN_GLYPH,
                    source=DiagnosticSource.BACKEND,
                    position=DiagnosticPosition(DiagnosticPositionUnit.INPUT_CODE_INDEX, index),
                    backend_payload=index,
                )
            )

        malformed: list[AdapterDiagnostic] = []
        for coordinate_range in malformed_payload:
            if (
                not isinstance(coordinate_range, (list, tuple))
                or len(coordinate_range) != 2
            ):
                raise ValueError("backend malformed diagnostic must be a two-coordinate range")
            start, end = coordinate_range
            if (
                type(start) is not int
                or type(end) is not int
                or start < 0
                or start >= end
                or end > len(text)
            ):
                raise ValueError("backend malformed diagnostic is outside the output-code-point range")
            malformed.append(
                AdapterDiagnostic(
                    kind=AdapterDiagnosticKind.MALFORMED_OUTPUT,
                    source=DiagnosticSource.BACKEND,
                    position=DiagnosticPosition(DiagnosticPositionUnit.OUTPUT_CODE_POINT, start, end),
                    backend_payload=tuple(coordinate_range),
                )
            )

        if type(clean) is not bool or clean != (not unknown and not malformed):
            raise ValueError("backend clean flag conflicts with its diagnostic payloads")
        return text, tuple(unknown), tuple(malformed)

    def _success(
        self,
        request: ConverterRequest,
        resolved_encoding: CanonicalEncoding,
        recovered_text: str,
        effective_options: dict[str, bool],
        unknown_glyphs: tuple[AdapterDiagnostic, ...] | None,
        malformed_output: tuple[AdapterDiagnostic, ...] | None,
        adapter_diagnostics: tuple[AdapterDiagnostic, ...],
        warnings: tuple[AdapterWarning, ...],
    ) -> ConverterResult:
        status = (
            AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS
            if (unknown_glyphs or malformed_output or adapter_diagnostics)
            else AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE
            if unknown_glyphs is None or malformed_output is None
            else AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS
        )
        return self._result(
            status=status,
            requested_encoding=request.encoding,
            resolved_encoding=resolved_encoding,
            original_text=request.raw_text,
            recovered_text=recovered_text,
            effective_options=tuple(effective_options.items()),
            unknown_glyphs=unknown_glyphs,
            malformed_output=malformed_output,
            adapter_diagnostics=adapter_diagnostics,
            warnings=warnings,
            error=None,
        )

    def _failure(
        self,
        status: AdapterConversionStatus,
        message: str,
        code: str,
        request: ConverterRequest | None = None,
        resolved_encoding: CanonicalEncoding | None = None,
        effective_options: dict[str, bool] | None = None,
        cause_type: str | None = None,
    ) -> ConverterResult:
        original_text = request.raw_text if request is not None and isinstance(request.raw_text, str) else None
        requested_encoding = (
            request.encoding if request is not None and isinstance(request.encoding, str) else None
        )
        initialization_status = self._initialization.status
        if status is AdapterConversionStatus.NOT_INITIALIZED:
            initialization_status = InitializationStatus.UNINITIALIZED
        elif status is AdapterConversionStatus.CONVERTER_UNAVAILABLE:
            initialization_status = InitializationStatus.UNAVAILABLE
        elif status is AdapterConversionStatus.INITIALIZATION_FAILED:
            initialization_status = InitializationStatus.FAILED
        return ConverterResult(
            converter_id=self.converter_id,
            backend_version=self.backend_version,
            backend_revision=self.backend_revision,
            initialization_status=initialization_status,
            requested_encoding=requested_encoding,
            resolved_encoding=resolved_encoding,
            status=status,
            original_text=original_text,
            recovered_text=None,
            effective_options=tuple((effective_options or {}).items()),
            unknown_glyphs=None,
            malformed_output=None,
            adapter_diagnostics=(),
            warnings=self._initialization.warnings,
            error=ConversionError(code, message, cause_type),
            integrity_verified=self._initialization.integrity_verified,
            omission_trace=(
                OmissionTrace(required=True, reason="reader_not_dispatched")
                if self._trace_config is not None else OmissionTrace()
            ),
        )

    def _result(
        self,
        *,
        status: AdapterConversionStatus,
        requested_encoding: str,
        resolved_encoding: CanonicalEncoding,
        original_text: str,
        recovered_text: str,
        effective_options: tuple[tuple[str, bool], ...],
        unknown_glyphs: tuple[AdapterDiagnostic, ...] | None,
        malformed_output: tuple[AdapterDiagnostic, ...] | None,
        adapter_diagnostics: tuple[AdapterDiagnostic, ...],
        warnings: tuple[AdapterWarning, ...],
        error: ConversionError | None,
    ) -> ConverterResult:
        return ConverterResult(
            converter_id=self.converter_id,
            backend_version=self.backend_version,
            backend_revision=self.backend_revision,
            initialization_status=self._initialization.status,
            requested_encoding=requested_encoding,
            resolved_encoding=resolved_encoding,
            status=status,
            original_text=original_text,
            recovered_text=recovered_text,
            effective_options=effective_options,
            unknown_glyphs=unknown_glyphs,
            malformed_output=malformed_output,
            adapter_diagnostics=adapter_diagnostics,
            warnings=warnings,
            error=error,
            integrity_verified=self._initialization.integrity_verified,
        )
