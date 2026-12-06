"""Contract tests for the backend-independent converter boundary."""

from __future__ import annotations

import unittest

from backend.app.converters.base_converter import Converter
from backend.app.converters.schemas import (
    AdapterConversionStatus,
    AdapterDiagnostic,
    AdapterDiagnosticKind,
    CanonicalEncoding,
    ConversionError,
    DiagnosticPosition,
    DiagnosticPositionUnit,
    ConverterRequest,
    ConverterResult,
    DiagnosticSource,
    InitializationError,
    InitializationResult,
    InitializationStatus,
)


class FakeConverter:
    converter_id = "test-fake"
    backend_version = "1"
    backend_revision = None
    supported_encodings = frozenset({CanonicalEncoding.NUDI})

    def __init__(self) -> None:
        self._initialization = InitializationResult(
            self.converter_id,
            self.backend_version,
            self.backend_revision,
            InitializationStatus.UNINITIALIZED,
            None,
        )

    @property
    def initialization_result(self) -> InitializationResult:
        return self._initialization

    def initialize(self) -> InitializationResult:
        self._initialization = InitializationResult(
            self.converter_id,
            self.backend_version,
            self.backend_revision,
            InitializationStatus.READY,
            None,
        )
        return self._initialization

    def convert(self, request: ConverterRequest) -> ConverterResult:
        return ConverterResult(
            converter_id=self.converter_id,
            backend_version=self.backend_version,
            backend_revision=self.backend_revision,
            initialization_status=InitializationStatus.READY,
            requested_encoding="nudi",
            resolved_encoding=CanonicalEncoding.NUDI,
            status=AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE,
            original_text=request.raw_text,
            recovered_text=request.raw_text,
            effective_options=(),
            unknown_glyphs=None,
            malformed_output=None,
            adapter_diagnostics=(),
            warnings=(),
            error=None,
            integrity_verified=None,
        )


def use_converter(converter: Converter) -> ConverterResult:
    return converter.convert(ConverterRequest("AB", "nudi"))


def make_success_result(**overrides: object) -> ConverterResult:
    values: dict[str, object] = {
        "converter_id": "test-fake",
        "backend_version": None,
        "backend_revision": None,
        "initialization_status": InitializationStatus.READY,
        "requested_encoding": "nudi",
        "resolved_encoding": CanonicalEncoding.NUDI,
        "status": AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS,
        "original_text": "AB",
        "recovered_text": "ಕನ್ನಡ",
        "effective_options": (),
        "unknown_glyphs": (),
        "malformed_output": (),
        "adapter_diagnostics": (),
        "warnings": (),
        "error": None,
        "integrity_verified": None,
    }
    values.update(overrides)
    return ConverterResult(**values)


class BaseConverterTests(unittest.TestCase):
    def test_protocol_is_satisfied_structurally(self) -> None:
        converter = FakeConverter()
        self.assertEqual(InitializationStatus.UNINITIALIZED, converter.initialization_result.status)
        initialized = converter.initialize()
        self.assertEqual(InitializationStatus.READY, initialized.status)
        self.assertEqual(InitializationStatus.READY, converter.initialization_result.status)
        result = use_converter(converter)
        self.assertEqual(AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE, result.status)

    def test_request_options_are_recursively_snapshotted(self) -> None:
        source = {"outer": {"items": [True, False]}}
        request = ConverterRequest("AB", "nudi", source)
        source["outer"]["items"].append(True)
        self.assertEqual((True, False), request.options["outer"]["items"][0:2])
        self.assertEqual(2, len(request.options["outer"]["items"]))
        with self.assertRaises(TypeError):
            request.options["outer"]["new"] = "value"

    def test_initialization_result_rejects_ready_error(self) -> None:
        with self.assertRaises(ValueError):
            InitializationResult(
                "test-fake",
                None,
                None,
                InitializationStatus.READY,
                True,
                error=InitializationError("bad", "not ready"),
            )

    def test_initialization_integrity_state_must_match_lifecycle(self) -> None:
        with self.assertRaises(ValueError):
            InitializationResult(
                "test-fake",
                None,
                None,
                InitializationStatus.READY,
                False,
            )
        with self.assertRaises(ValueError):
            InitializationResult(
                "test-fake",
                None,
                None,
                InitializationStatus.UNAVAILABLE,
                True,
                error=InitializationError("missing", "bundle unavailable"),
            )

    def test_diagnostic_unavailable_can_coexist_with_an_adapter_observation(self) -> None:
        diagnostic = AdapterDiagnostic(
            AdapterDiagnosticKind.EMPTY_OUTPUT_FOR_NONEMPTY_INPUT,
            DiagnosticSource.ADAPTER,
        )
        result = make_success_result(
            status=AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS,
            recovered_text="",
            unknown_glyphs=None,
            adapter_diagnostics=(diagnostic,),
        )
        self.assertIsNone(result.unknown_glyphs)
        self.assertEqual((diagnostic,), result.adapter_diagnostics)

    def test_diagnostic_positions_reject_unknown_units_and_out_of_output_ranges(self) -> None:
        with self.assertRaises(ValueError):
            DiagnosticPosition("output_code_point", 0)
        malformed = AdapterDiagnostic(
            AdapterDiagnosticKind.MALFORMED_OUTPUT,
            DiagnosticSource.BACKEND,
            DiagnosticPosition(DiagnosticPositionUnit.OUTPUT_CODE_POINT, 4, 7),
            (4, 7),
        )
        with self.assertRaises(ValueError):
            make_success_result(
                status=AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS,
                malformed_output=(malformed,),
            )

    def test_failure_result_cannot_contain_recovered_text(self) -> None:
        with self.assertRaises(ValueError):
            ConverterResult(
                converter_id="test-fake",
                backend_version=None,
                backend_revision=None,
                initialization_status=InitializationStatus.READY,
                requested_encoding="nudi",
                resolved_encoding=CanonicalEncoding.NUDI,
                status=AdapterConversionStatus.CONVERSION_FAILED,
                original_text="AB",
                recovered_text="",
                effective_options=(),
                unknown_glyphs=None,
                malformed_output=None,
                adapter_diagnostics=(),
                warnings=(),
                error=ConversionError("failed", "conversion failed"),
                integrity_verified=True,
            )

    def test_nonempty_input_empty_output_requires_explicit_diagnostic(self) -> None:
        with self.assertRaises(ValueError):
            ConverterResult(
                converter_id="test-fake",
                backend_version=None,
                backend_revision=None,
                initialization_status=InitializationStatus.READY,
                requested_encoding="nudi",
                resolved_encoding=CanonicalEncoding.NUDI,
                status=AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS,
                original_text="AB",
                recovered_text="",
                effective_options=(),
                unknown_glyphs=(),
                malformed_output=(),
                adapter_diagnostics=(),
                warnings=(),
                error=None,
                integrity_verified=True,
            )

    def test_adapter_diagnostic_is_valid_explicit_empty_output_outcome(self) -> None:
        diagnostic = AdapterDiagnostic(
            AdapterDiagnosticKind.EMPTY_OUTPUT_FOR_NONEMPTY_INPUT,
            DiagnosticSource.ADAPTER,
        )
        result = ConverterResult(
            converter_id="test-fake",
            backend_version=None,
            backend_revision=None,
            initialization_status=InitializationStatus.READY,
            requested_encoding="nudi",
            resolved_encoding=CanonicalEncoding.NUDI,
            status=AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS,
            original_text="AB",
            recovered_text="",
            effective_options=(),
            unknown_glyphs=(),
            malformed_output=(),
            adapter_diagnostics=(diagnostic,),
            warnings=(),
            error=None,
            integrity_verified=True,
        )
        self.assertEqual("", result.recovered_text)

    def test_invalid_diagnostic_unavailable_status_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ConverterResult(
                converter_id="test-fake",
                backend_version=None,
                backend_revision=None,
                initialization_status=InitializationStatus.READY,
                requested_encoding="nudi",
                resolved_encoding=CanonicalEncoding.NUDI,
                status=AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE,
                original_text="AB",
                recovered_text="AB",
                effective_options=(),
                unknown_glyphs=(),
                malformed_output=(),
                adapter_diagnostics=(),
                warnings=(),
                error=None,
                integrity_verified=True,
            )

    def test_not_initialized_status_requires_uninitialized_lifecycle(self) -> None:
        with self.assertRaises(ValueError):
            ConverterResult(
                converter_id="test-fake",
                backend_version=None,
                backend_revision=None,
                initialization_status=InitializationStatus.READY,
                requested_encoding="nudi",
                resolved_encoding=None,
                status=AdapterConversionStatus.NOT_INITIALIZED,
                original_text="AB",
                recovered_text=None,
                effective_options=(),
                unknown_glyphs=None,
                malformed_output=None,
                adapter_diagnostics=(),
                warnings=(),
                error=ConversionError("converter_not_initialized", "initialize first"),
                integrity_verified=None,
            )


if __name__ == "__main__":
    unittest.main()
