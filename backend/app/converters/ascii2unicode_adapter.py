"""Optional, disabled-by-default subprocess adapter for pinned ASCII2Unicode."""

from __future__ import annotations

import logging
import math
import os
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from threading import Lock

from .ascii2unicode_integrity import (
    PINNED_REVISION,
    IntegrityVerificationError,
    VerifiedAscii2UnicodeBundle,
    verify_ascii2unicode_bundle,
)
from .schemas import (
    AdapterConversionStatus,
    AdapterDiagnostic,
    AdapterDiagnosticKind,
    AdapterWarning,
    CanonicalEncoding,
    ConversionError,
    ConverterRequest,
    ConverterResult,
    DiagnosticSource,
    InitializationError,
    InitializationResult,
    InitializationStatus,
    WarningScope,
    is_unsupported_option_container,
)


LOGGER = logging.getLogger(__name__)
CONVERTER_ID = "ascii2unicode-knconverter"
DEFAULT_TIMEOUT_SECONDS = 5.0
MAX_TIMEOUT_SECONDS = 60.0
MAX_INPUT_CHARS = 1_048_576
MAX_INPUT_BYTES = 1_048_576
MAX_OUTPUT_BYTES = 4_194_304
_UNAVAILABLE_INTEGRITY_CODES = frozenset({"bundle_path_unavailable"})
_CAPABILITY_WARNINGS = (
    AdapterWarning(
        "ascii2unicode_strips_line_edge_whitespace",
        "The backend strips leading and trailing whitespace on each input line.",
        WarningScope.BACKEND_CAPABILITY,
    ),
    AdapterWarning(
        "ascii2unicode_may_transform_english",
        "The backend may convert English text as legacy Kannada; routing must be explicit.",
        WarningScope.BACKEND_CAPABILITY,
    ),
    AdapterWarning(
        "ascii2unicode_diagnostics_unavailable",
        "The backend does not report unknown glyphs or malformed output.",
        WarningScope.BACKEND_CAPABILITY,
    ),
)


class _AdapterConfigurationError(Exception):
    def __init__(self, code: str, message: str, cause_type: str | None = None):
        super().__init__(message)
        self.code = code
        self.cause_type = cause_type


def _parse_enabled(value: object) -> bool:
    if type(value) is bool:
        return value
    if not isinstance(value, str):
        raise ValueError("enabled must be a boolean")
    normalized = value.strip().casefold()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off", ""}:
        return False
    raise ValueError("ASCII2UNICODE_ENABLED must be a boolean value")


def _configured_path(value: str | os.PathLike[str] | None, name: str) -> Path | None:
    if value is None:
        return None
    try:
        raw = os.fspath(value)
    except TypeError as exc:
        raise ValueError(f"{name} must be a filesystem path") from exc
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{name} must not be empty")
    return Path(raw).expanduser()


def _parse_timeout(value: float | int | str | None) -> float:
    if value is None:
        raw = os.environ.get("ASCII2UNICODE_TIMEOUT_SECONDS")
        value = DEFAULT_TIMEOUT_SECONDS if raw is None or not raw.strip() else raw
    if type(value) is bool:
        raise ValueError("timeout_seconds must be a finite positive number")
    try:
        timeout = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("timeout_seconds must be a finite positive number") from exc
    if not math.isfinite(timeout) or timeout <= 0 or timeout > MAX_TIMEOUT_SECONDS:
        raise ValueError(f"timeout_seconds must be greater than 0 and at most {MAX_TIMEOUT_SECONDS}")
    return timeout


def _parse_limit(value: int | str | None, environment_name: str, default: int) -> int:
    if value is None:
        raw = os.environ.get(environment_name)
        value = default if raw is None or not raw.strip() else raw
    if type(value) is bool:
        raise ValueError(f"{environment_name} must be a positive integer")
    if type(value) is int:
        limit = value
    elif isinstance(value, str):
        try:
            limit = int(value)
        except ValueError as exc:
            raise ValueError(f"{environment_name} must be a positive integer") from exc
    else:
        raise ValueError(f"{environment_name} must be a positive integer")
    if limit <= 0 or limit > default:
        raise ValueError(f"{environment_name} must be between 1 and {default}")
    return limit


class ASCII2UnicodeAdapter:
    """Experimental Nudi adapter backed by the externally configured CLI."""

    converter_id = CONVERTER_ID
    backend_version = None
    backend_revision = PINNED_REVISION
    supported_encodings = frozenset({CanonicalEncoding.NUDI})

    def __init__(
        self,
        *,
        enabled: bool | None = None,
        bundle_root: str | os.PathLike[str] | None = None,
        python_executable: str | os.PathLike[str] | None = None,
        timeout_seconds: float | int | str | None = None,
        max_input_chars: int | str | None = None,
        max_input_bytes: int | str | None = None,
        max_output_bytes: int | str | None = None,
    ) -> None:
        enabled_value = os.environ.get("ASCII2UNICODE_ENABLED", "false") if enabled is None else enabled
        self._enabled = _parse_enabled(enabled_value)

        if bundle_root is not None:
            self._configured_root = _configured_path(bundle_root, "bundle_root")
        else:
            self._configured_root = _configured_path(
                os.environ.get("ASCII2UNICODE_ROOT") or None,
                "ASCII2UNICODE_ROOT",
            )

        if python_executable is not None:
            self._configured_python = _configured_path(python_executable, "python_executable")
        else:
            self._configured_python = _configured_path(
                os.environ.get("ASCII2UNICODE_PYTHON") or sys.executable,
                "ASCII2UNICODE_PYTHON",
            )

        self._timeout_seconds = _parse_timeout(timeout_seconds)
        self._max_input_chars = _parse_limit(max_input_chars, "ASCII2UNICODE_MAX_INPUT_CHARS", MAX_INPUT_CHARS)
        self._max_input_bytes = _parse_limit(max_input_bytes, "ASCII2UNICODE_MAX_INPUT_BYTES", MAX_INPUT_BYTES)
        self._max_output_bytes = _parse_limit(max_output_bytes, "ASCII2UNICODE_MAX_OUTPUT_BYTES", MAX_OUTPUT_BYTES)
        self._initialization_lock = Lock()
        self._initialization = InitializationResult(
            converter_id=self.converter_id,
            backend_version=self.backend_version,
            backend_revision=self.backend_revision,
            status=InitializationStatus.UNINITIALIZED,
            integrity_verified=None,
        )
        self._bundle: VerifiedAscii2UnicodeBundle | None = None
        self._python_executable: Path | None = None

    @property
    def initialization_result(self) -> InitializationResult:
        with self._initialization_lock:
            return self._initialization

    def initialize(self) -> InitializationResult:
        with self._initialization_lock:
            if self._initialization.status is not InitializationStatus.UNINITIALIZED:
                return self._initialization

            if not self._enabled:
                return self._cache_initialization(
                    InitializationStatus.UNAVAILABLE,
                    None,
                    InitializationError(
                        "ascii2unicode_disabled",
                        "ASCII2Unicode is disabled; explicitly enable it before initialization.",
                    ),
                )
            if self._configured_root is None:
                return self._cache_initialization(
                    InitializationStatus.UNAVAILABLE,
                    None,
                    InitializationError(
                        "ascii2unicode_root_not_configured",
                        "Provide bundle_root or set ASCII2UNICODE_ROOT before initialization.",
                    ),
                )

            try:
                self._python_executable = self._resolve_python_executable()
            except _AdapterConfigurationError as exc:
                return self._cache_initialization(
                    InitializationStatus.UNAVAILABLE,
                    None,
                    InitializationError(exc.code, str(exc), exc.cause_type),
                )

            try:
                bundle = verify_ascii2unicode_bundle(self._configured_root)
            except IntegrityVerificationError as exc:
                status = (
                    InitializationStatus.UNAVAILABLE
                    if exc.code in _UNAVAILABLE_INTEGRITY_CODES
                    else InitializationStatus.FAILED
                )
                integrity_verified = None if status is InitializationStatus.UNAVAILABLE else False
                LOGGER.error("ASCII2Unicode bundle verification failed [%s]: %s", exc.code, exc)
                return self._cache_initialization(
                    status,
                    integrity_verified,
                    InitializationError(exc.code, str(exc), type(exc).__name__),
                )
            except Exception as exc:
                LOGGER.exception("ASCII2Unicode integrity verification failed")
                return self._cache_initialization(
                    InitializationStatus.FAILED,
                    False,
                    InitializationError(
                        "ascii2unicode_integrity_failed",
                        "The configured ASCII2Unicode bundle could not be verified.",
                        type(exc).__name__,
                    ),
                )

            self._bundle = bundle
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

        requested_encoding = request.encoding.value if isinstance(request.encoding, CanonicalEncoding) else request.encoding
        if requested_encoding != CanonicalEncoding.NUDI.value:
            return self._failure(
                AdapterConversionStatus.UNSUPPORTED_ENCODING,
                f"unsupported encoding: {requested_encoding!r}",
                "unsupported_encoding",
                request=request,
                requested_encoding=requested_encoding,
            )
        if is_unsupported_option_container(request.options) or not isinstance(request.options, Mapping):
            return self._failure(
                AdapterConversionStatus.INVALID_INPUT,
                "options must be an empty mapping",
                "invalid_options_type",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
            )
        if request.options:
            return self._failure(
                AdapterConversionStatus.INVALID_INPUT,
                "ASCII2Unicode does not support request-level conversion options",
                "unsupported_option",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
            )

        lifecycle_error = self._lifecycle_failure(request, requested_encoding)
        if lifecycle_error is not None:
            return lifecycle_error

        effective_options = self._effective_options()
        if len(request.raw_text) > self._max_input_chars:
            return self._failure(
                AdapterConversionStatus.INVALID_INPUT,
                f"input exceeds the configured {self._max_input_chars}-character limit",
                "input_character_limit_exceeded",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                effective_options=effective_options,
            )
        try:
            input_bytes = request.raw_text.encode("cp1252", errors="strict")
        except UnicodeEncodeError as exc:
            return self._failure(
                AdapterConversionStatus.INVALID_INPUT,
                "raw_text cannot be represented by strict CP1252",
                "cp1252_unrepresentable_input",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                cause_type=type(exc).__name__,
            )
        if len(input_bytes) > self._max_input_bytes:
            return self._failure(
                AdapterConversionStatus.INVALID_INPUT,
                f"input exceeds the configured {self._max_input_bytes}-byte limit",
                "input_limit_exceeded",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                effective_options=effective_options,
            )

        bundle = self._bundle
        python_executable = self._python_executable
        if bundle is None or python_executable is None:
            return self._failure(
                AdapterConversionStatus.INITIALIZATION_FAILED,
                "initialized ASCII2Unicode backend state is incomplete",
                "ascii2unicode_backend_state_incomplete",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                effective_options=effective_options,
            )

        try:
            with tempfile.TemporaryDirectory(prefix="ascii2unicode-") as temporary_directory:
                working_directory = Path(temporary_directory)
                script_path = working_directory / "knconverter"
                source_bytes = bundle.files["knconverter"]
                with script_path.open("xb") as script_file:
                    script_file.write(source_bytes)
                if script_path.read_bytes() != source_bytes:
                    raise OSError("temporary converter snapshot differs from verified source bytes")
                command = [
                    str(python_executable),
                    "-I",
                    "-X",
                    "utf8",
                    "-B",
                    str(script_path),
                ]
                completed = self._run_process(command, input_bytes, working_directory)
        except subprocess.TimeoutExpired as exc:
            return self._failure(
                AdapterConversionStatus.CONVERSION_FAILED,
                f"ASCII2Unicode exceeded the {self._timeout_seconds:g}-second timeout.",
                "ascii2unicode_timeout",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                effective_options=effective_options,
                cause_type=type(exc).__name__,
            )
        except OSError as exc:
            return self._failure(
                AdapterConversionStatus.CONVERSION_FAILED,
                "ASCII2Unicode could not be started or its temporary snapshot could not be prepared.",
                "ascii2unicode_startup_failed",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                effective_options=effective_options,
                cause_type=type(exc).__name__,
            )
        except Exception as exc:
            LOGGER.exception("ASCII2Unicode conversion execution failed")
            return self._failure(
                AdapterConversionStatus.CONVERSION_FAILED,
                "ASCII2Unicode execution failed.",
                "ascii2unicode_execution_failed",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                effective_options=effective_options,
                cause_type=type(exc).__name__,
            )

        stdout = getattr(completed, "stdout", None)
        stderr = getattr(completed, "stderr", None)
        returncode = getattr(completed, "returncode", None)
        if type(returncode) is not int or not isinstance(stdout, bytes) or not isinstance(stderr, bytes):
            return self._failure(
                AdapterConversionStatus.CONVERSION_FAILED,
                "ASCII2Unicode returned an invalid subprocess result.",
                "ascii2unicode_invalid_process_result",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                effective_options=effective_options,
            )
        if len(stdout) + len(stderr) > self._max_output_bytes:
            return self._failure(
                AdapterConversionStatus.CONVERSION_FAILED,
                f"combined subprocess output exceeds the configured {self._max_output_bytes}-byte limit.",
                "output_limit_exceeded",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                effective_options=effective_options,
            )
        if returncode != 0:
            return self._failure(
                AdapterConversionStatus.CONVERSION_FAILED,
                f"ASCII2Unicode exited with return code {returncode}; stderr bytes: {len(stderr)}.",
                "ascii2unicode_nonzero_exit",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                effective_options=effective_options,
                cause_type="ProcessExit",
            )

        try:
            recovered_text = stdout.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            return self._failure(
                AdapterConversionStatus.CONVERSION_FAILED,
                "ASCII2Unicode stdout is not valid UTF-8.",
                "ascii2unicode_invalid_utf8_output",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                effective_options=effective_options,
                cause_type=type(exc).__name__,
            )

        recovered_text, terminal_line_ending = self._remove_one_terminal_line_ending(recovered_text)
        warnings = list(_CAPABILITY_WARNINGS)
        if terminal_line_ending is not None:
            line_ending_name = "crlf" if terminal_line_ending == "\r\n" else "lf"
            warnings.append(
                AdapterWarning(
                    f"ascii2unicode_terminal_{line_ending_name}_removed",
                    f"Removed exactly one terminal {line_ending_name.upper()} from backend stdout under the adapter policy.",
                    WarningScope.INPUT_OBSERVATION,
                )
            )
        if stderr:
            warnings.append(
                AdapterWarning(
                    "ascii2unicode_stderr_reported",
                    f"Backend wrote {len(stderr)} bytes to stderr; content was not retained.",
                    WarningScope.INPUT_OBSERVATION,
                )
            )

        adapter_diagnostics: tuple[AdapterDiagnostic, ...] = ()
        if request.raw_text and recovered_text == "":
            adapter_diagnostics = (
                AdapterDiagnostic(
                    AdapterDiagnosticKind.EMPTY_OUTPUT_FOR_NONEMPTY_INPUT,
                    DiagnosticSource.ADAPTER,
                ),
            )
            warnings.append(
                AdapterWarning(
                    "nonempty_input_produced_empty_output",
                    "Non-empty input produced empty semantic output.",
                    WarningScope.INPUT_OBSERVATION,
                )
            )
        status = (
            AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS
            if adapter_diagnostics
            else AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE
        )
        return self._result(
            status=status,
            request=request,
            requested_encoding=requested_encoding,
            resolved_encoding=CanonicalEncoding.NUDI,
            recovered_text=recovered_text,
            effective_options=effective_options,
            adapter_diagnostics=adapter_diagnostics,
            warnings=tuple(warnings),
        )

    def _resolve_python_executable(self) -> Path:
        configured = self._configured_python
        if configured is None or not configured.is_absolute():
            raise _AdapterConfigurationError(
                "python_interpreter_not_absolute",
                "The configured Python interpreter must be an absolute path.",
            )
        try:
            resolved = configured.resolve(strict=True)
            if not resolved.is_file():
                raise _AdapterConfigurationError(
                    "python_interpreter_unavailable",
                    "The configured Python interpreter is not a file.",
                )
        except _AdapterConfigurationError:
            raise
        except (OSError, RuntimeError, ValueError) as exc:
            raise _AdapterConfigurationError(
                "python_interpreter_unavailable",
                "The configured Python interpreter path could not be resolved.",
                type(exc).__name__,
            ) from exc
        return resolved

    def _run_process(
        self,
        command: list[str],
        input_bytes: bytes,
        working_directory: Path,
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            command,
            input=input_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=self._timeout_seconds,
            shell=False,
            cwd=str(working_directory),
            check=False,
        )

    @staticmethod
    def _remove_one_terminal_line_ending(text: str) -> tuple[str, str | None]:
        if text.endswith("\r\n"):
            return text[:-2], "\r\n"
        if text.endswith("\n"):
            return text[:-1], "\n"
        return text, None

    def _lifecycle_failure(
        self,
        request: ConverterRequest,
        requested_encoding: str,
    ) -> ConverterResult | None:
        with self._initialization_lock:
            initialization = self._initialization
        if initialization.status is InitializationStatus.UNINITIALIZED:
            return self._failure(
                AdapterConversionStatus.NOT_INITIALIZED,
                "initialize() must succeed before convert() is called",
                "converter_not_initialized",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                initialization=initialization,
            )
        if initialization.status is InitializationStatus.UNAVAILABLE:
            return self._failure(
                AdapterConversionStatus.CONVERTER_UNAVAILABLE,
                initialization.error.message if initialization.error else "converter is unavailable",
                initialization.error.code if initialization.error else "converter_unavailable",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                initialization=initialization,
            )
        if initialization.status is InitializationStatus.FAILED:
            return self._failure(
                AdapterConversionStatus.INITIALIZATION_FAILED,
                initialization.error.message if initialization.error else "converter initialization failed",
                initialization.error.code if initialization.error else "initialization_failed",
                request=request,
                requested_encoding=requested_encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                initialization=initialization,
            )
        return None

    def _effective_options(self) -> tuple[tuple[str, bool | int | float | str | None], ...]:
        executable = self._python_executable or self._configured_python
        return (
            ("python_executable", str(executable) if executable is not None else None),
            ("python_isolated", True),
            ("input_encoding", "cp1252"),
            ("output_encoding", "utf-8"),
            ("timeout_seconds", self._timeout_seconds),
            ("max_input_chars", self._max_input_chars),
            ("max_input_bytes", self._max_input_bytes),
            ("max_output_bytes", self._max_output_bytes),
            ("shell", False),
            ("stdout_line_ending_policy", "remove_one_terminal_crlf_or_lf"),
        )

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

    def _result(
        self,
        *,
        status: AdapterConversionStatus,
        request: ConverterRequest,
        requested_encoding: str,
        resolved_encoding: CanonicalEncoding,
        recovered_text: str,
        effective_options: tuple[tuple[str, bool | int | float | str | None], ...],
        adapter_diagnostics: tuple[AdapterDiagnostic, ...],
        warnings: tuple[AdapterWarning, ...],
    ) -> ConverterResult:
        initialization = self.initialization_result
        return ConverterResult(
            converter_id=self.converter_id,
            backend_version=self.backend_version,
            backend_revision=self.backend_revision,
            initialization_status=initialization.status,
            requested_encoding=requested_encoding,
            resolved_encoding=resolved_encoding,
            status=status,
            original_text=request.raw_text,
            recovered_text=recovered_text,
            effective_options=effective_options,
            unknown_glyphs=None,
            malformed_output=None,
            adapter_diagnostics=adapter_diagnostics,
            warnings=warnings,
            error=None,
            integrity_verified=initialization.integrity_verified,
        )

    def _failure(
        self,
        status: AdapterConversionStatus,
        message: str,
        code: str,
        *,
        request: ConverterRequest | None = None,
        requested_encoding: str | None = None,
        resolved_encoding: CanonicalEncoding | None = None,
        effective_options: tuple[tuple[str, bool | int | float | str | None], ...] | None = None,
        cause_type: str | None = None,
        initialization: InitializationResult | None = None,
    ) -> ConverterResult:
        initialization = initialization or self.initialization_result
        original_text = (
            request.raw_text
            if isinstance(request, ConverterRequest) and isinstance(request.raw_text, str)
            else None
        )
        requested = requested_encoding
        if requested is None and isinstance(request, ConverterRequest) and isinstance(request.encoding, str):
            requested = request.encoding
        return ConverterResult(
            converter_id=self.converter_id,
            backend_version=self.backend_version,
            backend_revision=self.backend_revision,
            initialization_status=initialization.status,
            requested_encoding=requested,
            resolved_encoding=resolved_encoding,
            status=status,
            original_text=original_text,
            recovered_text=None,
            effective_options=effective_options or self._effective_options(),
            unknown_glyphs=None,
            malformed_output=None,
            adapter_diagnostics=(),
            warnings=(),
            error=ConversionError(code, message, cause_type),
            integrity_verified=initialization.integrity_verified,
        )
