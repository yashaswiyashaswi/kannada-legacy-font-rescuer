"""Unit tests for ASCII2Unicode adapter behavior with controlled execution."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock
from types import SimpleNamespace
from unittest import mock

from backend.app.converters import ascii2unicode_adapter as adapter_module
from backend.app.converters.ascii2unicode_integrity import IntegrityVerificationError
from backend.app.converters.schemas import (
    AdapterConversionStatus,
    AdapterDiagnosticKind,
    CanonicalEncoding,
    ConverterRequest,
    InitializationStatus,
    WarningScope,
)


class ASCII2UnicodeAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.bundle = SimpleNamespace(
            root=self.root,
            files={"knconverter": b"verified synthetic script"},
            records=(),
        )
        self.environment = mock.patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.verifier_patch = mock.patch.object(
            adapter_module,
            "verify_ascii2unicode_bundle",
            return_value=self.bundle,
        )
        self.verify_bundle = self.verifier_patch.start()
        self.addCleanup(self.verifier_patch.stop)
        self.adapter = self.make_adapter()

    def make_adapter(self, **overrides: object) -> adapter_module.ASCII2UnicodeAdapter:
        values: dict[str, object] = {
            "enabled": True,
            "bundle_root": self.root,
            "python_executable": Path(sys.executable),
        }
        values.update(overrides)
        return adapter_module.ASCII2UnicodeAdapter(**values)

    @staticmethod
    def completed(
        stdout: bytes = b"output\n",
        stderr: bytes = b"",
        returncode: int = 0,
    ) -> SimpleNamespace:
        return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)

    def initialize(self) -> None:
        self.assertEqual(InitializationStatus.READY, self.adapter.initialize().status)

    def test_disabled_by_default_and_does_not_verify_bundle(self) -> None:
        adapter = adapter_module.ASCII2UnicodeAdapter()
        result = adapter.initialize()
        self.assertEqual(InitializationStatus.UNAVAILABLE, result.status)
        self.assertEqual("ascii2unicode_disabled", result.error.code)
        self.verify_bundle.assert_not_called()

    def test_environment_opt_in_and_explicit_configuration_precedence(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                "ASCII2UNICODE_ENABLED": "true",
                "ASCII2UNICODE_ROOT": str(self.root / "environment"),
                "ASCII2UNICODE_PYTHON": str(Path(sys.executable)),
                "ASCII2UNICODE_TIMEOUT_SECONDS": "7",
            },
        ):
            configured = adapter_module.ASCII2UnicodeAdapter(
                bundle_root=self.root,
                timeout_seconds=3,
            )
        result = configured.initialize()
        self.assertEqual(InitializationStatus.READY, result.status)
        self.verify_bundle.assert_called_once_with(self.root)
        self.assertEqual(3.0, configured._timeout_seconds)

    def test_initialization_is_explicit_serialized_and_idempotent(self) -> None:
        self.assertEqual(InitializationStatus.UNINITIALIZED, self.adapter.initialization_result.status)
        not_initialized = self.adapter.convert(ConverterRequest("PÀ", "nudi"))
        self.assertEqual(AdapterConversionStatus.NOT_INITIALIZED, not_initialized.status)
        self.verify_bundle.assert_not_called()
        first = self.adapter.initialize()
        second = self.adapter.initialize()
        self.assertIs(first, second)
        self.assertEqual(1, self.verify_bundle.call_count)
        self.assertTrue(first.integrity_verified)

    def test_concurrent_initialization_verifies_once(self) -> None:
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(lambda _: self.adapter.initialize(), range(4)))
        self.assertTrue(all(result.status is InitializationStatus.READY for result in results))
        self.assertEqual(1, self.verify_bundle.call_count)

    def test_initialization_failure_is_cached_and_blocks_execution(self) -> None:
        with mock.patch.object(
            adapter_module,
            "verify_ascii2unicode_bundle",
            side_effect=IntegrityVerificationError("file_hash_mismatch", "mismatch"),
        ) as verify:
            adapter = self.make_adapter()
            first = adapter.initialize()
            second = adapter.initialize()
            result = adapter.convert(ConverterRequest("PÀ", "nudi"))
        self.assertIs(first, second)
        self.assertEqual(InitializationStatus.FAILED, first.status)
        self.assertFalse(first.integrity_verified)
        self.assertEqual(AdapterConversionStatus.INITIALIZATION_FAILED, result.status)
        self.assertIsNone(result.recovered_text)
        verify.assert_called_once()

    def test_missing_configuration_and_missing_interpreter_are_structured(self) -> None:
        missing_root = adapter_module.ASCII2UnicodeAdapter(enabled=True)
        root_result = missing_root.initialize()
        self.assertEqual(InitializationStatus.UNAVAILABLE, root_result.status)
        self.assertEqual("ascii2unicode_root_not_configured", root_result.error.code)

        missing_python = self.make_adapter(python_executable=self.root / "missing-python.exe")
        python_result = missing_python.initialize()
        self.assertEqual(InitializationStatus.UNAVAILABLE, python_result.status)
        self.assertEqual("python_interpreter_unavailable", python_result.error.code)

    def test_configuration_limits_are_validated(self) -> None:
        for value in (0, -1, float("inf"), 61):
            with self.subTest(timeout=value):
                with self.assertRaises(ValueError):
                    self.make_adapter(timeout_seconds=value)
        with self.assertRaises(ValueError):
            self.make_adapter(max_input_bytes=0)
        with self.assertRaises(ValueError):
            self.make_adapter(max_input_chars=0)
        with self.assertRaises(ValueError):
            self.make_adapter(max_output_bytes="invalid")
        with self.assertRaises(ValueError):
            self.make_adapter(max_input_bytes=1.5)
        with self.assertRaises(ValueError):
            self.make_adapter(max_input_bytes=adapter_module.MAX_INPUT_BYTES + 1)
        with self.assertRaises(ValueError):
            self.make_adapter(max_output_bytes=adapter_module.MAX_OUTPUT_BYTES + 1)

    def test_only_canonical_nudi_is_supported_and_options_are_rejected(self) -> None:
        self.initialize()
        for encoding in ("baraha", "akruti", "shree-lipi", "nudi-b", "kan-eng"):
            result = self.adapter.convert(ConverterRequest("AB", encoding))
            self.assertEqual(AdapterConversionStatus.UNSUPPORTED_ENCODING, result.status)
            self.assertIsNone(result.recovered_text)

        option_result = self.adapter.convert(ConverterRequest("AB", "nudi", {"mode": "x"}))
        self.assertEqual(AdapterConversionStatus.INVALID_INPUT, option_result.status)
        self.assertEqual("unsupported_option", option_result.error.code)
        invalid_container = self.adapter.convert(ConverterRequest("AB", "nudi", ["not", "a", "mapping"]))
        self.assertEqual(AdapterConversionStatus.INVALID_INPUT, invalid_container.status)
        self.assertEqual("invalid_options_type", invalid_container.error.code)

    def test_invalid_runtime_types_and_strict_cp1252_are_rejected(self) -> None:
        self.initialize()
        requests = (
            ConverterRequest(["not", "text"], "nudi"),
            ConverterRequest("AB", 17),
            ConverterRequest("\u0081", "nudi"),
            ConverterRequest("ಕನ್ನಡ", "nudi"),
        )
        results = [self.adapter.convert(request) for request in requests]
        self.assertEqual(
            [AdapterConversionStatus.INVALID_INPUT] * len(requests),
            [result.status for result in results],
        )
        self.assertEqual("invalid_raw_text_type", results[0].error.code)
        self.assertEqual("invalid_encoding_type", results[1].error.code)
        self.assertEqual("cp1252_unrepresentable_input", results[2].error.code)
        self.assertEqual("\u0081", results[2].original_text)
        self.assertEqual("ಕನ್ನಡ", results[3].original_text)

    def test_input_limit_rejects_before_launch_and_preserves_input(self) -> None:
        self.adapter = self.make_adapter(max_input_bytes=1)
        self.initialize()
        with mock.patch.object(self.adapter, "_run_process") as runner:
            result = self.adapter.convert(ConverterRequest("AB", "nudi"))
        self.assertEqual(AdapterConversionStatus.INVALID_INPUT, result.status)
        self.assertEqual("input_limit_exceeded", result.error.code)
        self.assertEqual("AB", result.original_text)
        self.assertIsNone(result.recovered_text)
        runner.assert_not_called()

    def test_character_limit_rejects_before_cp1252_encoding(self) -> None:
        class EncodingMustNotRun(str):
            def encode(self, *args: object, **kwargs: object) -> bytes:
                raise AssertionError("oversized input must be rejected before encoding")

        self.adapter = self.make_adapter(max_input_chars=1)
        self.initialize()
        with mock.patch.object(self.adapter, "_run_process") as runner:
            result = self.adapter.convert(ConverterRequest(EncodingMustNotRun("AB"), "nudi"))
        self.assertEqual(AdapterConversionStatus.INVALID_INPUT, result.status)
        self.assertEqual("input_character_limit_exceeded", result.error.code)
        self.assertEqual("AB", result.original_text)
        self.assertIsNone(result.recovered_text)
        runner.assert_not_called()

    def test_conversion_waits_for_active_initialization(self) -> None:
        verification_started = Event()
        finish_verification = Event()

        class ObservableLock:
            def __init__(self) -> None:
                self._lock = Lock()
                self._counter_lock = Lock()
                self.attempts = 0
                self.second_attempt = Event()

            def __enter__(self):
                with self._counter_lock:
                    self.attempts += 1
                    if self.attempts == 2:
                        self.second_attempt.set()
                self._lock.acquire()
                return self

            def __exit__(self, exc_type, exc_value, traceback) -> None:
                self._lock.release()

        def verify_after_release(root: Path):
            verification_started.set()
            if not finish_verification.wait(5):
                raise TimeoutError("test initialization was not released")
            return self.bundle

        self.adapter._initialization_lock = ObservableLock()
        self.verify_bundle.side_effect = verify_after_release
        with mock.patch.object(self.adapter, "_run_process", return_value=self.completed(b"done\n")):
            with ThreadPoolExecutor(max_workers=2) as executor:
                initialization = executor.submit(self.adapter.initialize)
                self.assertTrue(verification_started.wait(5))
                conversion = executor.submit(self.adapter.convert, ConverterRequest("A", "nudi"))
                try:
                    self.assertTrue(self.adapter._initialization_lock.second_attempt.wait(5))
                    self.assertFalse(conversion.done())
                finally:
                    finish_verification.set()
                self.assertEqual(InitializationStatus.READY, initialization.result(5).status)
                self.assertEqual(AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE, conversion.result(5).status)

    def test_initialization_lock_is_not_held_during_subprocess(self) -> None:
        self.initialize()
        process_started = Event()
        finish_process = Event()

        def block_process(command: list[str], input_bytes: bytes, cwd: Path):
            process_started.set()
            if not finish_process.wait(5):
                raise TimeoutError("test subprocess was not released")
            return self.completed(b"done\n")

        with mock.patch.object(self.adapter, "_run_process", side_effect=block_process):
            with ThreadPoolExecutor(max_workers=2) as executor:
                conversion = executor.submit(self.adapter.convert, ConverterRequest("A", "nudi"))
                self.assertTrue(process_started.wait(5))
                initialization = executor.submit(self.adapter.initialize)
                try:
                    self.assertEqual(InitializationStatus.READY, initialization.result(5).status)
                finally:
                    finish_process.set()
                self.assertEqual(AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE, conversion.result(5).status)

    def test_invalid_interpreter_resolution_errors_are_structured(self) -> None:
        invalid_path = self.make_adapter(python_executable=str(self.root / "bad\x00python"))
        invalid_result = invalid_path.initialize()
        self.assertEqual(InitializationStatus.UNAVAILABLE, invalid_result.status)
        self.assertEqual("python_interpreter_unavailable", invalid_result.error.code)
        self.assertEqual("OSError", invalid_result.error.cause_type)

        for exception_type in (ValueError, RuntimeError):
            with self.subTest(exception_type=exception_type.__name__):
                unresolved_path = self.make_adapter(python_executable=self.root / "python.exe")
                with mock.patch.object(Path, "resolve", side_effect=exception_type("resolution failure")):
                    unresolved_result = unresolved_path.initialize()
                self.assertEqual(InitializationStatus.UNAVAILABLE, unresolved_result.status)
                self.assertEqual("python_interpreter_unavailable", unresolved_result.error.code)
                self.assertEqual(exception_type.__name__, unresolved_result.error.cause_type)

    def test_success_uses_binary_isolated_subprocess_and_records_provenance(self) -> None:
        self.initialize()
        captured: dict[str, object] = {}

        def fake_run(command: list[str], input_bytes: bytes, cwd: Path):
            captured.update(command=command, input_bytes=input_bytes, cwd=cwd)
            self.assertEqual(b"P\xc0", input_bytes)
            self.assertEqual(b"verified synthetic script", (cwd / "knconverter").read_bytes())
            return self.completed("ಕನ್ನಡ\r\n".encode("utf-8"))

        with mock.patch.object(self.adapter, "_run_process", side_effect=fake_run):
            result = self.adapter.convert(ConverterRequest("PÀ", "nudi"))
        command = captured["command"]
        self.assertIn("-I", command)
        self.assertIn("-X", command)
        self.assertIn("utf8", command)
        self.assertIn("-B", command)
        self.assertEqual(AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE, result.status)
        self.assertEqual("ಕನ್ನಡ", result.recovered_text)
        self.assertEqual("PÀ", result.original_text)
        self.assertIsNone(result.unknown_glyphs)
        self.assertIsNone(result.malformed_output)
        self.assertEqual(adapter_module.PINNED_REVISION, result.backend_revision)
        self.assertTrue(result.integrity_verified)
        self.assertIn(("timeout_seconds", 5.0), result.effective_options)
        terminal_warning = next(item for item in result.warnings if item.code == "ascii2unicode_terminal_crlf_removed")
        self.assertEqual(WarningScope.INPUT_OBSERVATION, terminal_warning.scope)
        self.assertIn("from backend stdout", terminal_warning.message)
        self.assertFalse(Path(captured["cwd"]).exists())

    def test_process_runner_passes_shell_false_binary_pipes_timeout_and_private_cwd(self) -> None:
        self.initialize()
        def fake_subprocess_run(*args: object, **kwargs: object):
            self.assertTrue(Path(kwargs["cwd"]).is_dir())
            self.assertEqual(b"P\xc0", kwargs["input"])
            return self.completed(b"out\n")

        with mock.patch.object(adapter_module.subprocess, "run", side_effect=fake_subprocess_run) as run:
            result = self.adapter.convert(ConverterRequest("PÀ", "nudi"))
        self.assertEqual(AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE, result.status)
        arguments = run.call_args.kwargs
        self.assertEqual(b"P\xc0", arguments["input"])
        self.assertIs(arguments["shell"], False)
        self.assertIs(arguments["stdout"], subprocess.PIPE)
        self.assertIs(arguments["stderr"], subprocess.PIPE)
        self.assertEqual(5.0, arguments["timeout"])
        self.assertFalse(Path(arguments["cwd"]).exists())

    def test_removes_at_most_one_terminal_line_ending(self) -> None:
        self.initialize()
        with mock.patch.object(self.adapter, "_run_process", return_value=self.completed(b"A\r\n\r\n")):
            result = self.adapter.convert(ConverterRequest("A", "nudi"))
        self.assertEqual("A\r\n", result.recovered_text)
        self.assertEqual(AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE, result.status)

    def test_nonempty_input_empty_semantic_output_has_adapter_diagnostic(self) -> None:
        self.initialize()
        with mock.patch.object(self.adapter, "_run_process", return_value=self.completed(b"\r\n")):
            result = self.adapter.convert(ConverterRequest(" \t ", "nudi"))
        self.assertEqual(AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS, result.status)
        self.assertEqual("", result.recovered_text)
        self.assertIsNone(result.unknown_glyphs)
        self.assertIsNone(result.malformed_output)
        self.assertEqual(
            AdapterDiagnosticKind.EMPTY_OUTPUT_FOR_NONEMPTY_INPUT,
            result.adapter_diagnostics[0].kind,
        )

    def test_empty_input_is_successful_with_unavailable_diagnostics(self) -> None:
        self.initialize()
        with mock.patch.object(self.adapter, "_run_process", return_value=self.completed(b"")) as runner:
            result = self.adapter.convert(ConverterRequest("", "nudi"))
        runner.assert_called_once()
        self.assertEqual(AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE, result.status)
        self.assertEqual("", result.recovered_text)

    def test_repeated_conversions_reuse_verified_snapshot(self) -> None:
        self.initialize()
        with mock.patch.object(
            self.adapter,
            "_run_process",
            side_effect=(self.completed(b"first\n"), self.completed(b"second\n")),
        ) as runner:
            results = (
                self.adapter.convert(ConverterRequest("A", "nudi")),
                self.adapter.convert(ConverterRequest("B", "nudi")),
            )
        self.assertEqual(2, runner.call_count)
        self.assertEqual(1, self.verify_bundle.call_count)
        self.assertEqual(("first", "second"), tuple(result.recovered_text for result in results))

    def test_successful_stderr_is_reported_without_retaining_its_content(self) -> None:
        self.initialize()
        with mock.patch.object(
            self.adapter,
            "_run_process",
            return_value=self.completed(b"output\n", b"private diagnostic"),
        ):
            result = self.adapter.convert(ConverterRequest("A", "nudi"))
        stderr_warning = next(warning for warning in result.warnings if warning.code == "ascii2unicode_stderr_reported")
        self.assertIn(str(len(b"private diagnostic")), stderr_warning.message)
        self.assertNotIn("private diagnostic", stderr_warning.message)

    def test_execution_failures_are_structured_and_never_return_partial_text(self) -> None:
        failures = (
            (OSError("cannot start"), "ascii2unicode_startup_failed"),
            (subprocess.TimeoutExpired(["python"], 5), "ascii2unicode_timeout"),
        )
        self.initialize()
        for exception, expected_code in failures:
            with self.subTest(code=expected_code):
                with mock.patch.object(self.adapter, "_run_process", side_effect=exception):
                    result = self.adapter.convert(ConverterRequest("PÀ", "nudi"))
                self.assertEqual(AdapterConversionStatus.CONVERSION_FAILED, result.status)
                self.assertEqual(expected_code, result.error.code)
                self.assertEqual("PÀ", result.original_text)
                self.assertIsNone(result.recovered_text)

    def test_temporary_snapshot_is_cleaned_after_execution_failure(self) -> None:
        self.initialize()
        temporary_paths: list[Path] = []

        def fail_after_snapshot(command: list[str], input_bytes: bytes, cwd: Path):
            temporary_paths.append(cwd)
            self.assertTrue((cwd / "knconverter").is_file())
            raise OSError("controlled startup failure")

        with mock.patch.object(self.adapter, "_run_process", side_effect=fail_after_snapshot):
            result = self.adapter.convert(ConverterRequest("PÀ", "nudi"))
        self.assertEqual(AdapterConversionStatus.CONVERSION_FAILED, result.status)
        self.assertEqual(1, len(temporary_paths))
        self.assertFalse(temporary_paths[0].exists())

    def test_nonzero_exit_invalid_utf8_and_output_limit_fail(self) -> None:
        self.initialize()
        responses = (
            (self.completed(b"partial", b"failure", 3), "ascii2unicode_nonzero_exit"),
            (self.completed(b"\xff"), "ascii2unicode_invalid_utf8_output"),
            (self.completed(b"too long"), "output_limit_exceeded"),
        )
        for response, code in responses:
            with self.subTest(code=code):
                adapter = self.make_adapter(max_output_bytes=2) if code == "output_limit_exceeded" else self.adapter
                if adapter is not self.adapter:
                    self.assertEqual(InitializationStatus.READY, adapter.initialize().status)
                with mock.patch.object(adapter, "_run_process", return_value=response):
                    result = adapter.convert(ConverterRequest("PÀ", "nudi"))
                self.assertEqual(AdapterConversionStatus.CONVERSION_FAILED, result.status)
                self.assertEqual(code, result.error.code)
                self.assertIsNone(result.recovered_text)

    def test_capability_warnings_do_not_claim_accuracy(self) -> None:
        self.initialize()
        with mock.patch.object(self.adapter, "_run_process", return_value=self.completed(b"CAT\r\n")):
            result = self.adapter.convert(ConverterRequest("CAT", "nudi"))
        self.assertEqual("CAT", result.original_text)
        self.assertEqual(AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE, result.status)
        self.assertEqual(
            {WarningScope.BACKEND_CAPABILITY, WarningScope.INPUT_OBSERVATION},
            {warning.scope for warning in result.warnings},
        )


if __name__ == "__main__":
    unittest.main()
