"""Unit tests for KLE adapter behavior using a controlled fake backend."""

from __future__ import annotations

import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from backend.app.converters import kle_adapter
from backend.app.converters.kle_integrity import IntegrityVerificationError
from backend.app.converters.schemas import (
    AdapterConversionStatus,
    AdapterDiagnosticKind,
    CanonicalEncoding,
    ConverterRequest,
    DiagnosticPositionUnit,
    DiagnosticSource,
    InitializationStatus,
    WarningScope,
)


class FakeResult:
    def __init__(
        self,
        text: str,
        unknown: list[int] | tuple[int, ...] = (),
        malformed: list[tuple[int, int]] | tuple[tuple[int, int], ...] = (),
    ):
        self.text = text
        self.unknown = unknown
        self.malformed = malformed

    @property
    def clean(self) -> bool:
        return not self.unknown and not self.malformed


class FakeBackend:
    def __init__(self):
        self.calls: list[tuple[list[int], object, dict[str, bool]]] = []
        self.result_factory = lambda codes: FakeResult(bytes(codes).decode("cp1252"))
        self.failure: Exception | None = None

    def read(self, codes, table, **options):
        self.calls.append((codes, table, options))
        if self.failure is not None:
            raise self.failure
        return self.result_factory(codes)


class KleAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = FakeBackend()
        self.tables = {encoding.value: object() for encoding in CanonicalEncoding}
        self.aliases = {encoding.value: encoding.value for encoding in CanonicalEncoding}
        self.aliases["baraha"] = "nudi"
        self.bundle = SimpleNamespace(
            root="C:\\verified",
            files={"reference/kle.py": b"pass"},
        )
        self.adapter = kle_adapter.KleAdapter("C:\\explicit")
        self.verify_patcher = mock.patch.object(kle_adapter, "verify_bundle", return_value=self.bundle)
        self.backend_patcher = mock.patch.object(
            self.adapter,
            "_load_verified_backend",
            return_value=self.backend,
        )
        self.tables_patcher = mock.patch.object(
            self.adapter,
            "_load_verified_tables",
            return_value=(self.tables, self.aliases),
        )
        self.verify_mock = self.verify_patcher.start()
        self.backend_mock = self.backend_patcher.start()
        self.tables_mock = self.tables_patcher.start()
        self.addCleanup(self.verify_patcher.stop)
        self.addCleanup(self.backend_patcher.stop)
        self.addCleanup(self.tables_patcher.stop)

    def test_initialization_is_explicit_and_idempotent(self) -> None:
        self.assertEqual(InitializationStatus.UNINITIALIZED, self.adapter.initialization_result.status)
        self.verify_mock.assert_not_called()
        self.backend_mock.assert_not_called()
        self.tables_mock.assert_not_called()
        self.assertEqual(
            AdapterConversionStatus.NOT_INITIALIZED,
            self.adapter.convert(ConverterRequest("AB", "nudi")).status,
        )
        self.verify_mock.assert_not_called()
        self.assertEqual(0, len(self.backend.calls))
        first = self.adapter.initialize()
        second = self.adapter.initialize()
        self.assertIs(first, second)
        self.assertEqual(InitializationStatus.READY, first.status)
        self.assertEqual(1, self.verify_mock.call_count)
        self.assertEqual(1, self.tables_mock.call_count)

    def test_concurrent_initialization_loads_tables_once(self) -> None:
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(lambda _: self.adapter.initialize(), range(4)))
        self.assertTrue(all(result.status is InitializationStatus.READY for result in results))
        self.assertEqual(1, self.verify_mock.call_count)
        self.assertEqual(1, self.tables_mock.call_count)

    def test_explicit_root_takes_precedence_over_environment(self) -> None:
        with mock.patch.dict(os.environ, {"KLE_ROOT": "C:\\environment"}):
            self.adapter.initialize()
        self.verify_mock.assert_called_once_with(mock.ANY)
        self.assertEqual("C:\\explicit", str(self.verify_mock.call_args.args[0]))

    def test_missing_configuration_is_unavailable_without_external_load(self) -> None:
        adapter = kle_adapter.KleAdapter()
        with mock.patch.dict(os.environ, {}, clear=True):
            result = adapter.initialize()
        self.assertEqual(InitializationStatus.UNAVAILABLE, result.status)
        self.assertIsNone(result.integrity_verified)
        self.assertEqual("kle_root_not_configured", result.error.code)
        self.verify_mock.assert_not_called()

    def test_empty_explicit_root_is_rejected_instead_of_using_current_directory(self) -> None:
        with self.assertRaisesRegex(ValueError, "bundle_root must not be empty"):
            kle_adapter.KleAdapter("")

    def test_missing_bundle_is_unavailable_and_cached(self) -> None:
        with mock.patch.object(
            kle_adapter,
            "verify_bundle",
            side_effect=IntegrityVerificationError("bundle_path_unavailable", "missing"),
        ) as verify:
            adapter = kle_adapter.KleAdapter("C:\\missing")
            first = adapter.initialize()
            second = adapter.initialize()
        self.assertEqual(InitializationStatus.UNAVAILABLE, first.status)
        self.assertIsNone(first.integrity_verified)
        self.assertIs(first, second)
        verify.assert_called_once()

    def test_backend_initialization_failure_is_cached_and_blocks_conversion(self) -> None:
        adapter = kle_adapter.KleAdapter("C:\\invalid-source")
        with mock.patch.object(adapter, "_load_verified_backend", side_effect=RuntimeError("synthetic")):
            result = adapter.initialize()
            repeated = adapter.initialize()
            conversion = adapter.convert(ConverterRequest("A", "nudi"))
        self.assertIs(result, repeated)
        self.assertEqual(InitializationStatus.FAILED, result.status)
        self.assertTrue(result.integrity_verified)
        self.assertEqual("RuntimeError", result.error.cause_type)
        self.assertEqual(AdapterConversionStatus.INITIALIZATION_FAILED, conversion.status)
        self.assertIsNone(conversion.recovered_text)

    def test_integrity_mismatch_prevents_external_loading(self) -> None:
        with mock.patch.object(
            kle_adapter,
            "verify_bundle",
            side_effect=IntegrityVerificationError("file_hash_mismatch", "mismatch"),
        ):
            adapter = kle_adapter.KleAdapter("C:\\invalid")
            with (
                mock.patch.object(adapter, "_load_verified_backend") as load_backend,
                mock.patch.object(adapter, "_load_verified_tables") as load_tables,
            ):
                result = adapter.initialize()
        self.assertEqual(InitializationStatus.FAILED, result.status)
        self.assertFalse(result.integrity_verified)
        load_backend.assert_not_called()
        load_tables.assert_not_called()

    def test_invalid_runtime_request_types_are_structured(self) -> None:
        self.adapter.initialize()
        raw_result = self.adapter.convert(ConverterRequest(["not", "text"], "nudi"))
        encoding_result = self.adapter.convert(ConverterRequest("AB", 17))
        request_result = self.adapter.convert({"raw_text": "AB", "encoding": "nudi"})
        self.assertEqual(AdapterConversionStatus.INVALID_INPUT, raw_result.status)
        self.assertEqual("invalid_raw_text_type", raw_result.error.code)
        self.assertIsNone(raw_result.original_text)
        self.assertEqual(AdapterConversionStatus.INVALID_INPUT, encoding_result.status)
        self.assertEqual("invalid_encoding_type", encoding_result.error.code)
        self.assertEqual(AdapterConversionStatus.INVALID_INPUT, request_result.status)
        self.assertEqual("invalid_request_type", request_result.error.code)

    def test_unsupported_encoding_does_not_fall_back(self) -> None:
        self.adapter.initialize()
        result = self.adapter.convert(ConverterRequest("AB", "unknown"))
        self.assertEqual(AdapterConversionStatus.UNSUPPORTED_ENCODING, result.status)
        self.assertEqual("AB", result.original_text)
        self.assertIsNone(result.recovered_text)
        self.assertEqual(0, len(self.backend.calls))

    def test_baraha_alias_resolves_to_nudi_explicitly(self) -> None:
        self.adapter.initialize()
        result = self.adapter.convert(ConverterRequest("AB", "baraha"))
        self.assertEqual(CanonicalEncoding.NUDI, result.resolved_encoding)
        self.assertEqual("baraha", result.requested_encoding)
        self.assertIs(self.tables["nudi"], self.backend.calls[0][1])

    def test_cp1252_is_strict_for_unrepresentable_and_undefined_characters(self) -> None:
        self.adapter.initialize()
        for text in ("ಕನ್ನಡ", "A\u0081", "A\u0090"):
            result = self.adapter.convert(ConverterRequest(text, "nudi"))
            self.assertEqual(AdapterConversionStatus.INVALID_INPUT, result.status)
            self.assertEqual("cp1252_unrepresentable_input", result.error.code)
            self.assertEqual(text, result.original_text)
        self.assertEqual(0, len(self.backend.calls))

    def test_valid_cp1252_character_is_encoded_without_loss(self) -> None:
        self.adapter.initialize()
        result = self.adapter.convert(ConverterRequest("€", "nudi"))
        self.assertEqual([0x80], self.backend.calls[-1][0])
        self.assertEqual("€", result.original_text)
        self.assertEqual("€", result.recovered_text)

    def test_empty_input_is_successful_and_does_not_call_backend(self) -> None:
        self.adapter.initialize()
        result = self.adapter.convert(ConverterRequest("", "nudi"))
        self.assertEqual(AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS, result.status)
        self.assertEqual("", result.original_text)
        self.assertEqual("", result.recovered_text)
        self.assertEqual((), result.unknown_glyphs)
        self.assertEqual((), result.malformed_output)
        self.assertEqual(0, len(self.backend.calls))

    def test_nonempty_input_with_empty_output_has_observation_diagnostic(self) -> None:
        self.adapter.initialize()
        self.backend.result_factory = lambda codes: FakeResult("")
        result = self.adapter.convert(ConverterRequest("AB", "nudi"))
        self.assertEqual(AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS, result.status)
        self.assertEqual("AB", result.original_text)
        self.assertEqual("", result.recovered_text)
        self.assertEqual(
            AdapterDiagnosticKind.EMPTY_OUTPUT_FOR_NONEMPTY_INPUT,
            result.adapter_diagnostics[0].kind,
        )
        observation = [warning for warning in result.warnings if warning.scope is WarningScope.INPUT_OBSERVATION]
        self.assertEqual(["nonempty_input_produced_empty_output"], [warning.code for warning in observation])

    def test_option_defaults_and_overrides_are_reported(self) -> None:
        self.adapter.initialize()
        default = self.adapter.convert(ConverterRequest("AB", "nudi"))
        custom = self.adapter.convert(
            ConverterRequest("AB", "nudi", {"kannada_digits": True})
        )
        self.assertEqual(
            (("zero_as_anusvara", True), ("kannada_digits", False)),
            default.effective_options,
        )
        self.assertEqual(
            {"zero_as_anusvara": True, "kannada_digits": True},
            self.backend.calls[-1][2],
        )
        self.assertEqual((("zero_as_anusvara", True), ("kannada_digits", True)), custom.effective_options)

    def test_invalid_options_are_rejected_without_backend_call(self) -> None:
        self.adapter.initialize()
        cyclic_option: dict[str, object] = {}
        cyclic_option["self"] = cyclic_option
        requests = (
            ConverterRequest("AB", "nudi", ["not", "a", "mapping"]),
            ConverterRequest("AB", "nudi", {"unknown": True}),
            ConverterRequest("AB", "nudi", {"kannada_digits": 1}),
            ConverterRequest("AB", "nudi", {"zero_as_anusvara": []}),
            ConverterRequest("AB", "nudi", {"zero_as_anusvara": cyclic_option}),
        )
        for request in requests:
            result = self.adapter.convert(request)
            self.assertEqual(AdapterConversionStatus.INVALID_INPUT, result.status)
            self.assertIsNone(result.recovered_text)
        self.assertEqual(0, len(self.backend.calls))

    def test_unknown_and_malformed_diagnostics_keep_original_coordinates(self) -> None:
        self.adapter.initialize()
        self.backend.result_factory = lambda codes: FakeResult("ಕXನ್ನಡ", [1], [(1, 2)])
        result = self.adapter.convert(ConverterRequest("AB", "nudi"))
        self.assertEqual(AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS, result.status)
        unknown = result.unknown_glyphs[0]
        malformed = result.malformed_output[0]
        self.assertEqual(DiagnosticPositionUnit.INPUT_CODE_INDEX, unknown.position.unit)
        self.assertEqual(1, unknown.position.start)
        self.assertEqual(1, unknown.backend_payload)
        self.assertEqual(DiagnosticPositionUnit.OUTPUT_CODE_POINT, malformed.position.unit)
        self.assertEqual((1, 2), (malformed.position.start, malformed.position.end))
        self.assertEqual((1, 2), malformed.backend_payload)
        self.assertIs(DiagnosticSource.BACKEND, unknown.source)

    def test_invalid_backend_diagnostic_coordinates_fail_conversion(self) -> None:
        self.adapter.initialize()
        invalid_results = (
            FakeResult("x", [2], ()),
            FakeResult("x", (), [(0, 2)]),
            FakeResult("x", (), [(True, 1)]),
        )
        for backend_result in invalid_results:
            self.backend.result_factory = lambda codes, value=backend_result: value
            result = self.adapter.convert(ConverterRequest("A", "nudi"))
            self.assertEqual(AdapterConversionStatus.CONVERSION_FAILED, result.status)
            self.assertIsNone(result.recovered_text)
            self.assertEqual("kle_conversion_failed", result.error.code)

    def test_invalid_backend_shape_and_clean_flag_fail_conversion(self) -> None:
        self.adapter.initialize()
        self.backend.result_factory = lambda codes: SimpleNamespace(
            text=123,
            unknown=[],
            malformed=[],
            clean=True,
        )
        invalid_shape = self.adapter.convert(ConverterRequest("A", "nudi"))
        self.backend.result_factory = lambda codes: SimpleNamespace(
            text="A",
            unknown=[0],
            malformed=[],
            clean=True,
        )
        invalid_clean_flag = self.adapter.convert(ConverterRequest("A", "nudi"))
        self.assertEqual(AdapterConversionStatus.CONVERSION_FAILED, invalid_shape.status)
        self.assertEqual(AdapterConversionStatus.CONVERSION_FAILED, invalid_clean_flag.status)

    def test_backend_exception_is_structured_and_preserves_input(self) -> None:
        self.adapter.initialize()
        self.backend.failure = RuntimeError("synthetic backend failure")
        result = self.adapter.convert(ConverterRequest("AB", "nudi"))
        self.assertEqual(AdapterConversionStatus.CONVERSION_FAILED, result.status)
        self.assertEqual("AB", result.original_text)
        self.assertIsNone(result.recovered_text)
        self.assertEqual("RuntimeError", result.error.cause_type)

    def test_whitespace_is_not_trimmed_and_capability_warnings_are_not_loss_claims(self) -> None:
        self.adapter.initialize()
        text = " \t\r\n "
        result = self.adapter.convert(ConverterRequest(text, "nudi"))
        self.assertEqual(text, result.original_text)
        self.assertEqual(text, result.recovered_text)
        scopes = {warning.scope for warning in result.warnings}
        self.assertEqual({WarningScope.BACKEND_CAPABILITY}, scopes)
        self.assertEqual((), result.adapter_diagnostics)

    def test_repeated_conversions_reuse_loaded_tables(self) -> None:
        self.adapter.initialize()
        first = self.adapter.convert(ConverterRequest("A", "nudi"))
        second = self.adapter.convert(ConverterRequest("B", "nudi"))
        self.assertEqual(AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS, first.status)
        self.assertEqual(AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS, second.status)
        self.tables_mock.assert_called_once()
        self.assertEqual(2, len(self.backend.calls))

    def test_backend_loading_does_not_change_import_search_path(self) -> None:
        bundle = SimpleNamespace(
            root=Path("C:\\verified"),
            files={"reference/kle.py": b"VALUE = 42"},
        )
        adapter = kle_adapter.KleAdapter("C:\\verified")
        before = list(sys.path)
        adapter._load_verified_backend(bundle)
        after = list(sys.path)
        self.assertEqual(before, after)

    def test_verified_module_loader_uses_unique_temporary_module_name(self) -> None:
        bundle = SimpleNamespace(
            root=Path("C:\\verified"),
            files={"reference/kle.py": b"VALUE = 42"},
        )
        adapter = kle_adapter.KleAdapter("C:\\verified")
        before = set(sys.modules)
        module = adapter._load_verified_backend(bundle)
        self.assertEqual(42, module.VALUE)
        self.assertNotIn(module.__name__, sys.modules)
        self.assertEqual(before, set(sys.modules))

    def test_verified_module_loader_cleans_up_after_execution_failure(self) -> None:
        bundle = SimpleNamespace(
            root=Path("C:\\verified"),
            files={"reference/kle.py": b"raise RuntimeError('synthetic')"},
        )
        adapter = kle_adapter.KleAdapter("C:\\verified")
        before = set(sys.modules)
        with self.assertRaisesRegex(RuntimeError, "synthetic"):
            adapter._load_verified_backend(bundle)
        self.assertEqual(before, set(sys.modules))

    def test_verified_module_loader_cleans_up_after_process_exit(self) -> None:
        bundle = SimpleNamespace(
            root=Path("C:\\verified"),
            files={"reference/kle.py": b"raise SystemExit('synthetic')"},
        )
        adapter = kle_adapter.KleAdapter("C:\\verified")
        before = set(sys.modules)
        with self.assertRaisesRegex(SystemExit, "synthetic"):
            adapter._load_verified_backend(bundle)
        self.assertEqual(before, set(sys.modules))

    def test_backend_identity_and_integrity_are_in_results(self) -> None:
        initialization = self.adapter.initialize()
        result = self.adapter.convert(ConverterRequest("A", "nudi"))
        self.assertEqual("openkannada-kle-reference", initialization.converter_id)
        self.assertEqual(kle_adapter.PINNED_REVISION, result.backend_revision)
        self.assertIsNone(result.backend_version)
        self.assertTrue(result.integrity_verified)
        self.assertEqual(InitializationStatus.READY, result.initialization_status)


if __name__ == "__main__":
    unittest.main()
