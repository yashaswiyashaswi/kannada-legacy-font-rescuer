"""Deterministic unit and synthetic regression tests for candidate generation."""

from __future__ import annotations

import threading
import unittest
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest import mock

from backend.app.converters import kle_adapter
from backend.app.converters.base_converter import Converter
from backend.app.converters.candidate_generator import (
    CandidateGenerationConfig,
    CandidateGenerationResult,
    CandidateGenerator,
    DEFAULT_MAX_ATTEMPTS_PER_SPAN,
    FailedAttempt,
    GeneratedCandidate,
    GenerationDisposition,
    HARD_MAX_ATTEMPTS_PER_SPAN,
    SkippedAttempt,
)
from backend.app.converters.encoding_detector import DetectionOutcome, EncodingDetector
from backend.app.converters.schemas import (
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
)


class FakeSpanConverter:
    """Controlled fake satisfying the Converter Protocol for deterministic tests."""

    def __init__(
        self,
        converter_id: str,
        *,
        supported_encodings: frozenset[CanonicalEncoding] = frozenset({CanonicalEncoding.NUDI}),
        backend_version: str | None = "1.0",
        backend_revision: str | None = "rev-1",
        init_status: InitializationStatus = InitializationStatus.READY,
        init_error: InitializationError | None = None,
        integrity_verified: bool | None = True,
        response_factory=None,
    ) -> None:
        self.converter_id = converter_id
        self.supported_encodings = supported_encodings
        self.backend_version = backend_version
        self.backend_revision = backend_revision
        self._init_result = InitializationResult(
            converter_id=converter_id,
            backend_version=backend_version,
            backend_revision=backend_revision,
            status=init_status,
            integrity_verified=integrity_verified,
            error=init_error,
        )
        self._response_factory = response_factory
        self.initialize_calls = 0
        self.requests: list[ConverterRequest] = []

    @property
    def initialization_result(self) -> InitializationResult:
        return self._init_result

    def initialize(self) -> InitializationResult:
        self.initialize_calls += 1
        return self._init_result

    def convert(self, request: ConverterRequest) -> ConverterResult:
        self.requests.append(request)
        if self._response_factory is not None:
            return self._response_factory(self, request)
        encoding = CanonicalEncoding(request.encoding)
        effective_options = tuple(
            (key, value)
            for key, value in request.options.items()
            if value is None or type(value) in (bool, int, float, str)
        )
        return ConverterResult(
            converter_id=self.converter_id,
            backend_version=self.backend_version,
            backend_revision=self.backend_revision,
            initialization_status=self._init_result.status,
            requested_encoding=request.encoding,
            resolved_encoding=encoding,
            status=AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS,
            original_text=request.raw_text,
            recovered_text="ಕನ್ನಡ",
            effective_options=effective_options,
            unknown_glyphs=(),
            malformed_output=(),
            adapter_diagnostics=(),
            warnings=(),
            error=None,
            integrity_verified=self._init_result.integrity_verified,
        )


def _use_protocol(converter: Converter) -> InitializationStatus:
    return converter.initialization_result.status


class CandidateGeneratorTests(unittest.TestCase):
    def test_registration_rejects_raising_and_malformed_descriptors(self) -> None:
        class BrokenIdentity(FakeSpanConverter):
            def __getattribute__(self, name):
                if name == "backend_revision":
                    raise RuntimeError("revision read failed")
                return super().__getattribute__(name)

        for name, value in (("backend_version", 1), ("supported_encodings", frozenset({"nudi"}))):
            with self.subTest(name=name):
                fake = FakeSpanConverter("bad")
                setattr(fake, name, value)
                with self.assertRaises(ValueError):
                    CandidateGenerator((fake,))
                self.assertEqual(fake.requests, [])
        fake = BrokenIdentity("broken")
        with self.assertRaises(ValueError):
            CandidateGenerator((fake,))

    def test_runtime_descriptor_drift_and_read_errors_skip_without_spending_budget(self) -> None:
        class SwitchableCapabilities(FakeSpanConverter):
            broken = False

            def __getattribute__(self, name):
                if name == "supported_encodings" and self.broken:
                    raise RuntimeError("capabilities read failed")
                return super().__getattribute__(name)

        drift = FakeSpanConverter("drift")
        broken = SwitchableCapabilities("broken")
        good = FakeSpanConverter("good")
        generator = CandidateGenerator(
            (drift, broken, good),
            config=CandidateGenerationConfig(frozenset({"drift", "broken", "good"}), 1),
        )
        drift.converter_id = "good"
        drift.supported_encodings = frozenset()
        broken.broken = True
        result = generator.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual([item.converter_id for item in result.candidates], ["good"])
        self.assertEqual(
            [(item.converter_id, item.reason_code) for item in result.skipped_attempts],
            [("drift", "adapter_descriptor_changed"), ("broken", "invalid_adapter_descriptor")],
        )
        self.assertEqual(drift.requests, [])
        self.assertEqual(broken.requests, [])
        self.assertEqual(len(good.requests), 1)

    def test_descriptor_mutation_during_attempt_rejects_response_and_spends_budget(self) -> None:
        def change_identity(converter, request):
            result = reference.convert(request)
            converter.backend_revision = "changed"
            return result

        reference = FakeSpanConverter("changing")
        changing = FakeSpanConverter("changing", response_factory=change_identity)
        next_converter = FakeSpanConverter("next")
        generator = CandidateGenerator(
            (changing, next_converter),
            config=CandidateGenerationConfig(frozenset({"changing", "next"}), 1),
        )
        result = generator.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(result.candidates, ())
        self.assertEqual(result.failed_attempts[0].error.code, "adapter_descriptor_changed")
        self.assertEqual(result.skipped_attempts[0].reason_code, "attempt_budget_exceeded")
        self.assertEqual(next_converter.requests, [])

    def test_failed_attempt_requires_consistent_retained_error(self) -> None:
        fake = FakeSpanConverter("fake")
        response = fake.convert(ConverterRequest("LegacyA", "nudi"))
        error = ConversionError("failed", "adapter failed")
        failure = replace(
            response, status=AdapterConversionStatus.CONVERSION_FAILED, recovered_text=None, error=error
        )
        with self.assertRaisesRegex(ValueError, "error"):
            FailedAttempt("fake", CanonicalEncoding.NUDI, ConversionError("other", "other"), failure)

    def test_registration_and_dispatch_do_not_swallow_control_flow_exceptions(self) -> None:
        class Interrupted(FakeSpanConverter):
            interrupted = False

            def __getattribute__(self, name):
                if name == "supported_encodings" and self.interrupted:
                    raise KeyboardInterrupt
                return super().__getattribute__(name)

        fake = Interrupted("fake")
        generator = CandidateGenerator(
            (fake,), config=CandidateGenerationConfig(frozenset({"fake"}))
        )
        fake.interrupted = True
        with self.assertRaises(KeyboardInterrupt):
            CandidateGenerator((fake,))
        with self.assertRaises(KeyboardInterrupt):
            generator.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(fake.requests, [])

    def test_non_routed_generation_results_cannot_contain_converter_skips(self) -> None:
        generator = CandidateGenerator()
        skip = SkippedAttempt("fake", CanonicalEncoding.NUDI, "unavailable", "Unrelated attempt")
        for original, message in ((None, "attempts"), ("English", "skip"), ("caf\u00e9", "skip")):
            with self.subTest(original=original), self.assertRaisesRegex(ValueError, message):
                replace(generator.generate(original), skipped_attempts=(skip,))

    def test_protocol_and_defaults(self) -> None:
        self.assertEqual(8, DEFAULT_MAX_ATTEMPTS_PER_SPAN)
        self.assertEqual(16, HARD_MAX_ATTEMPTS_PER_SPAN)
        fake = FakeSpanConverter("fake-a")
        self.assertEqual(InitializationStatus.READY, _use_protocol(fake))
        config = CandidateGenerationConfig()
        self.assertEqual(frozenset(), config.enabled_converter_ids)
        self.assertEqual(8, config.max_attempts_per_span)

    def test_empty_registration_and_fail_closed_allowlist_never_run_converters(self) -> None:
        empty_gen = CandidateGenerator(())
        res_empty = empty_gen.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(GenerationDisposition.NO_CANDIDATES_GENERATED, res_empty.disposition)
        self.assertEqual((), res_empty.candidates)
        self.assertEqual("LegacyA", res_empty.preserved_text)
        self.assertEqual("no_supporting_registered_converter", res_empty.skipped_attempts[0].reason_code)

        kle_fake = FakeSpanConverter("openkannada-kle-reference")
        ascii_fake = FakeSpanConverter("ascii2unicode-knconverter")
        default_gen = CandidateGenerator((kle_fake, ascii_fake))
        res_default = default_gen.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(GenerationDisposition.NO_CANDIDATES_GENERATED, res_default.disposition)
        self.assertEqual(0, len(kle_fake.requests))
        self.assertEqual(0, len(ascii_fake.requests))
        self.assertEqual(
            ("converter_not_enabled", "converter_not_enabled"),
            tuple(item.reason_code for item in res_default.skipped_attempts),
        )

        kle_only_gen = CandidateGenerator(
            (kle_fake, ascii_fake),
            config=CandidateGenerationConfig(enabled_converter_ids=("openkannada-kle-reference",)),
        )
        res_kle_only = kle_only_gen.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(GenerationDisposition.CANDIDATES_GENERATED, res_kle_only.disposition)
        self.assertEqual(("openkannada-kle-reference",), tuple(c.converter_id for c in res_kle_only.candidates))
        self.assertEqual(1, len(kle_fake.requests))
        self.assertEqual(0, len(ascii_fake.requests))
        self.assertEqual("ascii2unicode-knconverter", res_kle_only.skipped_attempts[0].converter_id)
        self.assertEqual("converter_not_enabled", res_kle_only.skipped_attempts[0].reason_code)

    def test_all_six_detection_outcomes_and_zero_calls_for_non_candidates(self) -> None:
        fake = FakeSpanConverter(
            "fake-kle",
            supported_encodings=frozenset(CanonicalEncoding),
        )
        gen = CandidateGenerator(
            (fake,),
            config=CandidateGenerationConfig(enabled_converter_ids=("fake-kle",)),
        )

        preserved = gen.generate("ಕನ್ನಡ ಪಠ್ಯ, 2025.")
        self.assertEqual(GenerationDisposition.PRESERVED, preserved.disposition)
        self.assertEqual(DetectionOutcome.PRESERVE, preserved.detection.outcome)
        self.assertEqual("ಕನ್ನಡ ಪಠ್ಯ, 2025.", preserved.preserved_text)
        self.assertEqual("preserve_routing_evidence_only", preserved.warnings[0].code)

        unsupported = gen.generate("legacy", font_metadata="Shree-Kan-0851")
        self.assertEqual(GenerationDisposition.UNSUPPORTED_LAYOUT, unsupported.disposition)
        self.assertEqual(DetectionOutcome.UNSUPPORTED_LAYOUT, unsupported.detection.outcome)
        self.assertEqual("legacy", unsupported.preserved_text)

        unknown = gen.generate("café")
        self.assertEqual(GenerationDisposition.UNKNOWN_LAYOUT, unknown.disposition)
        self.assertEqual(DetectionOutcome.UNKNOWN_LAYOUT, unknown.detection.outcome)
        self.assertEqual("café", unknown.preserved_text)

        invalid = gen.generate(b"raw-bytes")
        self.assertEqual(GenerationDisposition.INVALID_INPUT, invalid.disposition)
        self.assertEqual(DetectionOutcome.INVALID_INPUT, invalid.detection.outcome)
        self.assertIsNone(invalid.original_text)
        self.assertIsNone(invalid.preserved_text)
        self.assertIsNotNone(invalid.error)
        self.assertEqual("invalid_input", invalid.error.code)

        uncertain_cases = (
            ("legacy", {"encoding_hint": "baraha"}),
            ("legacy", {"font_metadata": "Baraha Kannada"}),
            ("legacy", {"encoding_hint": "akruti", "metadata_encoding_hint": "nudi"}),
            ("ಕನ್ನಡ LegacyA", {"font_metadata": "Nudi 01 e"}),
            ("ಕನ್ನಡ", {"encoding_hint": "nudi"}),
            ("LegacyA", {"font_metadata": "ABCDE+Nudi 01 e"}),
            ("LegacyA", {"font_metadata": "Mystery Kannada"}),
            ("legacy", {"font_metadata": "Nudi Unicode", "encoding_hint": "nudi"}),
        )
        for text, kwargs in uncertain_cases:
            with self.subTest(text=text, kwargs=kwargs):
                res = gen.generate(text, **kwargs)
                self.assertEqual(GenerationDisposition.ABSTAINED_UNCERTAIN, res.disposition)
                self.assertEqual(DetectionOutcome.UNCERTAIN, res.detection.outcome)
                self.assertEqual(text, res.original_text)
                self.assertEqual(text, res.preserved_text)
                self.assertEqual((), res.candidates)

        self.assertEqual(0, len(fake.requests))
        self.assertEqual(0, fake.initialize_calls)

        candidate_res = gen.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(GenerationDisposition.CANDIDATES_GENERATED, candidate_res.disposition)
        self.assertEqual(1, len(fake.requests))
        self.assertEqual(0, fake.initialize_calls)

    def test_synthetic_preservation_and_routing_fixtures_preserve_exact_whitespace(self) -> None:
        fake = FakeSpanConverter("fake-kle", supported_encodings=frozenset(CanonicalEncoding))
        gen = CandidateGenerator(
            (fake,),
            config=CandidateGenerationConfig(enabled_converter_ids=("fake-kle",)),
        )
        for text in ("", " \t\r\n ", "  ಕನ್ನಡ  ", "A  B\n\nC", "Report 2025-06-08, total: 1,234.50.", "ಿ"):
            with self.subTest(text=repr(text)):
                res = gen.generate(text)
                self.assertEqual(GenerationDisposition.PRESERVED, res.disposition)
                self.assertEqual(text, res.preserved_text)
        bad_byte_text = "\x81"
        res_bad = gen.generate(bad_byte_text, encoding_hint="nudi")
        self.assertEqual(GenerationDisposition.ABSTAINED_UNCERTAIN, res_bad.disposition)
        self.assertEqual(bad_byte_text, res_bad.preserved_text)
        self.assertEqual(0, len(fake.requests))

    def test_initialization_states_never_implicitly_initialized(self) -> None:
        uninit = FakeSpanConverter("u1", init_status=InitializationStatus.UNINITIALIZED, integrity_verified=None)
        unavail = FakeSpanConverter(
            "u2",
            init_status=InitializationStatus.UNAVAILABLE,
            init_error=InitializationError("ascii2unicode_disabled", "Disabled"),
            integrity_verified=None,
        )
        failed = FakeSpanConverter(
            "u3",
            init_status=InitializationStatus.FAILED,
            init_error=InitializationError("hash_mismatch", "Tampered"),
            integrity_verified=False,
        )
        gen = CandidateGenerator(
            (uninit, unavail, failed),
            config=CandidateGenerationConfig(enabled_converter_ids=("u1", "u2", "u3")),
        )
        res = gen.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(GenerationDisposition.NO_CANDIDATES_GENERATED, res.disposition)
        self.assertEqual(
            ("converter_not_initialized", "converter_unavailable", "converter_initialization_failed"),
            tuple(item.reason_code for item in res.skipped_attempts),
        )
        self.assertEqual("ascii2unicode_disabled", res.skipped_attempts[1].initialization_error.code)
        for conv in (uninit, unavail, failed):
            self.assertEqual(0, conv.initialize_calls)
            self.assertEqual(0, len(conv.requests))

    def test_invalid_config_and_duplicate_ids_rejected(self) -> None:
        for bad_max in (True, False, 0, -1, 17, 1.5, "8", None):
            with self.subTest(bad_max=bad_max):
                with self.assertRaises(ValueError):
                    CandidateGenerationConfig(max_attempts_per_span=bad_max)  # type: ignore[arg-type]

        for bad_ids in ("fake-a", b"fake-a", {"fake-a": True}, [123], [""]):
            with self.subTest(bad_ids=bad_ids):
                with self.assertRaises(ValueError):
                    CandidateGenerationConfig(enabled_converter_ids=bad_ids)  # type: ignore[arg-type]

        a1 = FakeSpanConverter("dup")
        a2 = FakeSpanConverter("dup")
        with self.assertRaises(ValueError):
            CandidateGenerator((a1, a2))

        with self.assertRaises(ValueError):
            CandidateGenerator((a1,), config=CandidateGenerationConfig(enabled_converter_ids=("unknown",)))

        with self.assertRaises(ValueError):
            CandidateGenerator("not-a-sequence")  # type: ignore[arg-type]

        with self.assertRaises(ValueError):
            CandidateGenerator((a1,), config="bad-config")  # type: ignore[arg-type]

    def test_converter_options_validation_and_snapshotting(self) -> None:
        fake = FakeSpanConverter("fake-a")
        gen = CandidateGenerator(
            (fake,),
            config=CandidateGenerationConfig(enabled_converter_ids=("fake-a",)),
        )
        with self.assertRaises(ValueError):
            gen.generate("LegacyA", font_metadata="Nudi 01 e", converter_options="bad")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            gen.generate("LegacyA", font_metadata="Nudi 01 e", converter_options={"unknown": {}})
        with self.assertRaises(ValueError):
            gen.generate("LegacyA", font_metadata="Nudi 01 e", converter_options={"fake-a": "bad"})  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            gen.generate("LegacyA", font_metadata="Nudi 01 e", converter_options={"fake-a": {"bad": object()}})

        caller_opts = {"zero_as_anusvara": False, "nested": ["a"]}
        res = gen.generate(
            "LegacyA",
            font_metadata="Nudi 01 e",
            converter_options={"fake-a": caller_opts},
        )
        caller_opts["zero_as_anusvara"] = True
        caller_opts["nested"].append("b")
        self.assertEqual(GenerationDisposition.CANDIDATES_GENERATED, res.disposition)
        self.assertFalse(fake.requests[0].options["zero_as_anusvara"])
        self.assertEqual(("a",), fake.requests[0].options["nested"])

        def reject_unknown_opt(conv: FakeSpanConverter, req: ConverterRequest) -> ConverterResult:
            return ConverterResult(
                converter_id=conv.converter_id,
                backend_version=conv.backend_version,
                backend_revision=conv.backend_revision,
                initialization_status=InitializationStatus.READY,
                requested_encoding=req.encoding,
                resolved_encoding=CanonicalEncoding(req.encoding),
                status=AdapterConversionStatus.INVALID_INPUT,
                original_text=req.raw_text,
                recovered_text=None,
                effective_options=(),
                unknown_glyphs=None,
                malformed_output=None,
                adapter_diagnostics=(),
                warnings=(),
                error=ConversionError("unsupported_option", "unsupported option"),
                integrity_verified=True,
            )

        strict_fake = FakeSpanConverter("strict-a", response_factory=reject_unknown_opt)
        strict_gen = CandidateGenerator(
            (strict_fake,),
            config=CandidateGenerationConfig(enabled_converter_ids=("strict-a",)),
        )
        rejected_res = strict_gen.generate(
            "LegacyA",
            font_metadata="Nudi 01 e",
            converter_options={"strict-a": {"unsupported": True}},
        )
        self.assertEqual(GenerationDisposition.NO_CANDIDATES_GENERATED, rejected_res.disposition)
        self.assertEqual("unsupported_option", rejected_res.failed_attempts[0].error.code)

    def test_public_option_preflight_reuses_generation_validation(self) -> None:
        fake = FakeSpanConverter("fake-a")
        generator = CandidateGenerator((fake,))
        self.assertEqual(generator.validate_and_snapshot_options(None), {})
        options = {"fake-a": {"nested": {"values": ["initial"]}}}
        snapshot = generator.validate_and_snapshot_options(options)
        options["fake-a"]["nested"]["values"].append("changed")
        self.assertEqual(snapshot["fake-a"]["nested"]["values"], ("initial",))
        with self.assertRaises(TypeError):
            snapshot["fake-a"]["nested"]["values"] = ()
        for invalid in ({"unknown": {}}, {"fake-a": {1: True}}, {"fake-a": {"value": object()}}):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError) as preflight:
                    generator.validate_and_snapshot_options(invalid)
                with self.assertRaises(ValueError) as generation:
                    generator.generate(None, converter_options=invalid)
                self.assertEqual(str(preflight.exception), str(generation.exception))
        self.assertEqual(fake.requests, [])
        self.assertEqual(fake.initialize_calls, 0)

    def test_deterministic_ordering_and_duplicate_output_provenance(self) -> None:
        warn1 = AdapterWarning("w1", "Backend 1 note", WarningScope.BACKEND_CAPABILITY)
        warn2 = AdapterWarning("w2", "Backend 2 note", WarningScope.BACKEND_CAPABILITY)

        def make_resp(warning: AdapterWarning, diag_unavail: bool):
            def _factory(conv: FakeSpanConverter, req: ConverterRequest) -> ConverterResult:
                return ConverterResult(
                    converter_id=conv.converter_id,
                    backend_version=conv.backend_version,
                    backend_revision=conv.backend_revision,
                    initialization_status=InitializationStatus.READY,
                    requested_encoding=req.encoding,
                    resolved_encoding=CanonicalEncoding(req.encoding),
                    status=(
                        AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE
                        if diag_unavail
                        else AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS
                    ),
                    original_text=req.raw_text,
                    recovered_text="ಕನ್ನಡ",
                    effective_options=(),
                    unknown_glyphs=None if diag_unavail else (),
                    malformed_output=None if diag_unavail else (),
                    adapter_diagnostics=(),
                    warnings=(warning,),
                    error=None,
                    integrity_verified=True,
                )

            return _factory

        c1 = FakeSpanConverter("backend-1", backend_revision="rev-1", response_factory=make_resp(warn1, False))
        c2 = FakeSpanConverter("backend-2", backend_revision="rev-2", response_factory=make_resp(warn2, True))
        gen = CandidateGenerator(
            (c1, c2),
            config=CandidateGenerationConfig(enabled_converter_ids=("backend-1", "backend-2")),
        )
        res = gen.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(GenerationDisposition.CANDIDATES_GENERATED, res.disposition)
        self.assertEqual(2, len(res.candidates))
        self.assertEqual(("backend-1", "backend-2"), tuple(c.converter_id for c in res.candidates))
        self.assertEqual(("ಕನ್ನಡ", "ಕನ್ನಡ"), tuple(c.result.recovered_text for c in res.candidates))
        self.assertEqual((), res.candidates[0].result.unknown_glyphs)
        self.assertIsNone(res.candidates[1].result.unknown_glyphs)
        self.assertEqual((warn1,), res.candidates[0].result.warnings)
        self.assertEqual((warn2,), res.candidates[1].result.warnings)
        self.assertEqual("execution_success_not_linguistic_accuracy", res.warnings[0].code)

    def test_budget_exhaustion_counts_failures_and_exceptions_not_skips(self) -> None:
        def fail_resp(conv: FakeSpanConverter, req: ConverterRequest) -> ConverterResult:
            return ConverterResult(
                converter_id=conv.converter_id,
                backend_version=conv.backend_version,
                backend_revision=conv.backend_revision,
                initialization_status=InitializationStatus.READY,
                requested_encoding=req.encoding,
                resolved_encoding=CanonicalEncoding(req.encoding),
                status=AdapterConversionStatus.CONVERSION_FAILED,
                original_text=req.raw_text,
                recovered_text=None,
                effective_options=(),
                unknown_glyphs=None,
                malformed_output=None,
                adapter_diagnostics=(),
                warnings=(),
                error=ConversionError("failed", "Conversion failed"),
                integrity_verified=True,
            )

        def boom(_conv: FakeSpanConverter, _req: ConverterRequest) -> ConverterResult:
            raise RuntimeError("secret/path/credentials")

        disabled = FakeSpanConverter("skip-disabled")
        unready = FakeSpanConverter("skip-unready", init_status=InitializationStatus.UNINITIALIZED, integrity_verified=None)
        f1 = FakeSpanConverter("fail-1", response_factory=fail_resp)
        f2 = FakeSpanConverter("boom-2", response_factory=boom)
        after_budget = FakeSpanConverter("after-budget")
        gen = CandidateGenerator(
            (disabled, unready, f1, f2, after_budget),
            config=CandidateGenerationConfig(
                enabled_converter_ids=("skip-unready", "fail-1", "boom-2", "after-budget"),
                max_attempts_per_span=2,
            ),
        )
        res = gen.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(GenerationDisposition.NO_CANDIDATES_GENERATED, res.disposition)
        self.assertEqual(2, len(res.failed_attempts))
        self.assertIsNotNone(res.failed_attempts[0].result)
        self.assertEqual("failed", res.failed_attempts[0].error.code)
        self.assertIsNone(res.failed_attempts[1].result)
        self.assertEqual("adapter_execution_exception", res.failed_attempts[1].error.code)
        self.assertNotIn("secret/path/credentials", res.failed_attempts[1].error.message)
        self.assertEqual(
            ("converter_not_enabled", "converter_not_initialized", "attempt_budget_exceeded"),
            tuple(s.reason_code for s in res.skipped_attempts),
        )
        self.assertEqual(0, len(after_budget.requests))

    def test_base_exception_not_swallowed_and_mismatched_responses_rejected(self) -> None:
        def interrupt(_conv: FakeSpanConverter, _req: ConverterRequest) -> ConverterResult:
            raise KeyboardInterrupt()

        intr_conv = FakeSpanConverter("intr", response_factory=interrupt)
        intr_gen = CandidateGenerator(
            (intr_conv,),
            config=CandidateGenerationConfig(enabled_converter_ids=("intr",)),
        )
        with self.assertRaises(KeyboardInterrupt):
            intr_gen.generate("LegacyA", font_metadata="Nudi 01 e")

        bad_type = FakeSpanConverter("bad-type", response_factory=lambda _c, _r: "not-a-result")
        wrong_id = FakeSpanConverter(
            "expected-id",
            response_factory=lambda _c, req: ConverterResult(
                converter_id="other-id",
                backend_version="1",
                backend_revision=None,
                initialization_status=InitializationStatus.READY,
                requested_encoding=req.encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                status=AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS,
                original_text=req.raw_text,
                recovered_text="ಕ",
                effective_options=(),
                unknown_glyphs=(),
                malformed_output=(),
                adapter_diagnostics=(),
                warnings=(),
                error=None,
                integrity_verified=True,
            ),
        )
        wrong_text = FakeSpanConverter(
            "wrong-text",
            response_factory=lambda conv, req: ConverterResult(
                converter_id=conv.converter_id,
                backend_version="1",
                backend_revision=None,
                initialization_status=InitializationStatus.READY,
                requested_encoding=req.encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                status=AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS,
                original_text="tampered",
                recovered_text="ಕ",
                effective_options=(),
                unknown_glyphs=(),
                malformed_output=(),
                adapter_diagnostics=(),
                warnings=(),
                error=None,
                integrity_verified=True,
            ),
        )
        gen = CandidateGenerator(
            (bad_type, wrong_id, wrong_text),
            config=CandidateGenerationConfig(enabled_converter_ids=("bad-type", "expected-id", "wrong-text")),
        )
        res = gen.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(GenerationDisposition.NO_CANDIDATES_GENERATED, res.disposition)
        self.assertEqual((), res.candidates)
        self.assertEqual(
            ("invalid_adapter_response_type", "adapter_response_mismatch", "adapter_response_mismatch"),
            tuple(item.error.code for item in res.failed_attempts),
        )
        self.assertTrue(all(item.result is None for item in res.failed_attempts))

    def test_tristate_diagnostics_and_empty_recovered_output_preserved(self) -> None:
        unknown_diag = AdapterDiagnostic(
            AdapterDiagnosticKind.UNKNOWN_GLYPH,
            DiagnosticSource.BACKEND,
            DiagnosticPosition(DiagnosticPositionUnit.INPUT_CODE_INDEX, 0),
            0,
        )
        empty_diag = AdapterDiagnostic(
            AdapterDiagnosticKind.EMPTY_OUTPUT_FOR_NONEMPTY_INPUT,
            DiagnosticSource.ADAPTER,
        )
        diag_conv = FakeSpanConverter(
            "diag-conv",
            response_factory=lambda conv, req: ConverterResult(
                converter_id=conv.converter_id,
                backend_version=conv.backend_version,
                backend_revision=conv.backend_revision,
                initialization_status=InitializationStatus.READY,
                requested_encoding=req.encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                status=AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS,
                original_text=req.raw_text,
                recovered_text="",
                effective_options=(("zero_as_anusvara", True),),
                unknown_glyphs=(unknown_diag,),
                malformed_output=(),
                adapter_diagnostics=(empty_diag,),
                warnings=(),
                error=None,
                integrity_verified=True,
            ),
        )
        gen = CandidateGenerator(
            (diag_conv,),
            config=CandidateGenerationConfig(enabled_converter_ids=("diag-conv",)),
        )
        res = gen.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(GenerationDisposition.CANDIDATES_GENERATED, res.disposition)
        cand = res.candidates[0]
        self.assertEqual("", cand.result.recovered_text)
        self.assertEqual(AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS, cand.result.status)
        self.assertEqual((unknown_diag,), cand.result.unknown_glyphs)
        self.assertEqual((), cand.result.malformed_output)
        self.assertEqual((empty_diag,), cand.result.adapter_diagnostics)

    def test_kle_initialization_result_lock_synchronization_without_deadlock(self) -> None:
        adapter = kle_adapter.KleAdapter("C:\\mock-kle")
        entered = threading.Event()
        release = threading.Event()
        bundle = SimpleNamespace(root="C:\\mock-kle", files={"reference/kle.py": b"pass"})
        tables = {encoding.value: object() for encoding in CanonicalEncoding}
        aliases = {encoding.value: encoding.value for encoding in CanonicalEncoding}
        aliases["baraha"] = "nudi"

        def slow_verify(_root):
            entered.set()
            release.wait(timeout=5)
            return bundle

        with (
            mock.patch.object(kle_adapter, "verify_bundle", side_effect=slow_verify),
            mock.patch.object(adapter, "_load_verified_backend", return_value=object()),
            mock.patch.object(adapter, "_load_verified_tables", return_value=(tables, aliases)),
            ThreadPoolExecutor(max_workers=2) as executor,
        ):
            init_future = executor.submit(adapter.initialize)
            self.assertTrue(entered.wait(timeout=5))
            read_future = executor.submit(lambda: adapter.initialization_result)
            release.set()
            init_res = init_future.result(timeout=5)
            read_res = read_future.result(timeout=5)
        self.assertEqual(InitializationStatus.READY, init_res.status)
        self.assertEqual(InitializationStatus.READY, read_res.status)

    def test_initialization_identity_and_version_mismatches_skipped_without_budget(self) -> None:
        other_id = FakeSpanConverter("conv-a")
        other_id._init_result = InitializationResult(
            converter_id="conv-other",
            backend_version="1.0",
            backend_revision="rev-1",
            status=InitializationStatus.READY,
            integrity_verified=True,
        )
        wrong_ver = FakeSpanConverter("conv-b", backend_version="1.0", backend_revision="rev-1")
        wrong_ver._init_result = InitializationResult(
            converter_id="conv-b",
            backend_version="2.0",
            backend_revision="rev-1",
            status=InitializationStatus.READY,
            integrity_verified=True,
        )
        wrong_rev = FakeSpanConverter("conv-c", backend_version="1.0", backend_revision="rev-1")
        wrong_rev._init_result = InitializationResult(
            converter_id="conv-c",
            backend_version="1.0",
            backend_revision="rev-9",
            status=InitializationStatus.READY,
            integrity_verified=True,
        )
        good = FakeSpanConverter("conv-good")
        gen = CandidateGenerator(
            (other_id, wrong_ver, wrong_rev, good),
            config=CandidateGenerationConfig(
                enabled_converter_ids=("conv-a", "conv-b", "conv-c", "conv-good"),
                max_attempts_per_span=1,
            ),
        )
        res = gen.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(GenerationDisposition.CANDIDATES_GENERATED, res.disposition)
        self.assertEqual(("conv-good",), tuple(c.converter_id for c in res.candidates))
        self.assertEqual(
            (
                "initialization_identity_mismatch",
                "initialization_identity_mismatch",
                "initialization_identity_mismatch",
            ),
            tuple(s.reason_code for s in res.skipped_attempts),
        )
        self.assertEqual(0, len(other_id.requests))
        self.assertEqual(0, len(wrong_ver.requests))
        self.assertEqual(0, len(wrong_rev.requests))
        self.assertEqual(1, len(good.requests))

    def test_initialization_property_exception_contained_and_base_exception_propagates(self) -> None:
        class BrokenInitPropConverter(FakeSpanConverter):
            @property
            def initialization_result(self) -> InitializationResult:
                raise RuntimeError("sensitive/internal/state")

        class InterruptInitPropConverter(FakeSpanConverter):
            @property
            def initialization_result(self) -> InitializationResult:
                raise KeyboardInterrupt()

        broken = BrokenInitPropConverter("broken-init")
        healthy = FakeSpanConverter("healthy")
        gen = CandidateGenerator(
            (broken, healthy),
            config=CandidateGenerationConfig(
                enabled_converter_ids=("broken-init", "healthy"),
                max_attempts_per_span=1,
            ),
        )
        res = gen.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(GenerationDisposition.CANDIDATES_GENERATED, res.disposition)
        self.assertEqual(("healthy",), tuple(c.converter_id for c in res.candidates))
        self.assertEqual(1, len(res.skipped_attempts))
        self.assertEqual("initialization_state_exception", res.skipped_attempts[0].reason_code)
        self.assertNotIn("sensitive/internal/state", res.skipped_attempts[0].message)
        self.assertEqual(0, broken.initialize_calls)
        self.assertEqual(0, len(broken.requests))

        intr_gen = CandidateGenerator(
            (InterruptInitPropConverter("intr-init"),),
            config=CandidateGenerationConfig(enabled_converter_ids=("intr-init",)),
        )
        with self.assertRaises(KeyboardInterrupt):
            intr_gen.generate("LegacyA", font_metadata="Nudi 01 e")

    def test_response_version_revision_and_integrity_mismatches_rejected(self) -> None:
        bad_ver = FakeSpanConverter(
            "bad-ver",
            backend_version="1.0",
            backend_revision="rev-1",
            integrity_verified=True,
            response_factory=lambda conv, req: ConverterResult(
                converter_id=conv.converter_id,
                backend_version="9.9",
                backend_revision="rev-1",
                initialization_status=InitializationStatus.READY,
                requested_encoding=req.encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                status=AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS,
                original_text=req.raw_text,
                recovered_text="ಕ",
                effective_options=(),
                unknown_glyphs=(),
                malformed_output=(),
                adapter_diagnostics=(),
                warnings=(),
                error=None,
                integrity_verified=True,
            ),
        )
        bad_rev = FakeSpanConverter(
            "bad-rev",
            backend_version="1.0",
            backend_revision="rev-1",
            integrity_verified=True,
            response_factory=lambda conv, req: ConverterResult(
                converter_id=conv.converter_id,
                backend_version="1.0",
                backend_revision="rev-wrong",
                initialization_status=InitializationStatus.READY,
                requested_encoding=req.encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                status=AdapterConversionStatus.CONVERSION_FAILED,
                original_text=req.raw_text,
                recovered_text=None,
                effective_options=(),
                unknown_glyphs=None,
                malformed_output=None,
                adapter_diagnostics=(),
                warnings=(),
                error=ConversionError("failed", "failed"),
                integrity_verified=True,
            ),
        )
        bad_integrity = FakeSpanConverter(
            "bad-integrity",
            backend_version="1.0",
            backend_revision="rev-1",
            integrity_verified=True,
            response_factory=lambda conv, req: ConverterResult(
                converter_id=conv.converter_id,
                backend_version="1.0",
                backend_revision="rev-1",
                initialization_status=InitializationStatus.READY,
                requested_encoding=req.encoding,
                resolved_encoding=CanonicalEncoding.NUDI,
                status=AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS,
                original_text=req.raw_text,
                recovered_text="ಕ",
                effective_options=(),
                unknown_glyphs=(),
                malformed_output=(),
                adapter_diagnostics=(),
                warnings=(),
                error=None,
                integrity_verified=None,
            ),
        )
        valid_unavail_failure = FakeSpanConverter(
            "unavail-failure",
            backend_version="1.0",
            backend_revision="rev-1",
            integrity_verified=True,
            response_factory=lambda conv, req: ConverterResult(
                converter_id=conv.converter_id,
                backend_version="1.0",
                backend_revision="rev-1",
                initialization_status=InitializationStatus.UNAVAILABLE,
                requested_encoding=req.encoding,
                resolved_encoding=None,
                status=AdapterConversionStatus.CONVERTER_UNAVAILABLE,
                original_text=req.raw_text,
                recovered_text=None,
                effective_options=(),
                unknown_glyphs=None,
                malformed_output=None,
                adapter_diagnostics=(),
                warnings=(),
                error=ConversionError("unavailable", "unavailable"),
                integrity_verified=None,
            ),
        )
        gen = CandidateGenerator(
            (bad_ver, bad_rev, bad_integrity, valid_unavail_failure),
            config=CandidateGenerationConfig(
                enabled_converter_ids=("bad-ver", "bad-rev", "bad-integrity", "unavail-failure"),
            ),
        )
        res = gen.generate("LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(GenerationDisposition.NO_CANDIDATES_GENERATED, res.disposition)
        self.assertEqual(4, len(res.failed_attempts))
        self.assertEqual("adapter_response_mismatch", res.failed_attempts[0].error.code)
        self.assertIn("backend_version", res.failed_attempts[0].error.message)
        self.assertEqual("adapter_response_mismatch", res.failed_attempts[1].error.code)
        self.assertIn("backend_revision", res.failed_attempts[1].error.message)
        self.assertEqual("adapter_response_mismatch", res.failed_attempts[2].error.code)
        self.assertIn("integrity_verified", res.failed_attempts[2].error.message)
        self.assertEqual("unavailable", res.failed_attempts[3].error.code)
        self.assertIsNotNone(res.failed_attempts[3].result)
        self.assertIsNone(res.failed_attempts[3].result.resolved_encoding)

    def test_non_string_converter_option_keys_rejected_before_execution(self) -> None:
        fake = FakeSpanConverter("fake-a")
        gen = CandidateGenerator(
            (fake,),
            config=CandidateGenerationConfig(enabled_converter_ids=("fake-a",)),
        )
        for bad_key in (1, True, b"zero_as_anusvara", None):
            with self.subTest(bad_key=bad_key):
                with self.assertRaises(ValueError):
                    gen.generate(
                        "LegacyA",
                        font_metadata="Nudi 01 e",
                        converter_options={"fake-a": {bad_key: True}},  # type: ignore[dict-item]
                    )
        self.assertEqual(0, len(fake.requests))

    def test_direct_result_and_failed_attempt_invariants(self) -> None:
        fake = FakeSpanConverter("fake-a", supported_encodings=frozenset(CanonicalEncoding))
        detector = EncodingDetector(converters=(fake,))
        detection = detector.detect("LegacyA", font_metadata="Nudi 01 e")

        wrong_text_success = ConverterResult(
            converter_id="fake-a",
            backend_version="1.0",
            backend_revision="rev-1",
            initialization_status=InitializationStatus.READY,
            requested_encoding="nudi",
            resolved_encoding=CanonicalEncoding.NUDI,
            status=AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS,
            original_text="Other",
            recovered_text="ಕ",
            effective_options=(),
            unknown_glyphs=(),
            malformed_output=(),
            adapter_diagnostics=(),
            warnings=(),
            error=None,
            integrity_verified=True,
        )
        with self.assertRaises(ValueError):
            CandidateGenerationResult(
                original_text="LegacyA",
                preserved_text="LegacyA",
                disposition=GenerationDisposition.CANDIDATES_GENERATED,
                detection=detection,
                candidates=(GeneratedCandidate("fake-a", CanonicalEncoding.NUDI, wrong_text_success),),
            )

        wrong_encoding_success = ConverterResult(
            converter_id="fake-a",
            backend_version="1.0",
            backend_revision="rev-1",
            initialization_status=InitializationStatus.READY,
            requested_encoding="akruti",
            resolved_encoding=CanonicalEncoding.AKRUTI,
            status=AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS,
            original_text="LegacyA",
            recovered_text="ಕ",
            effective_options=(),
            unknown_glyphs=(),
            malformed_output=(),
            adapter_diagnostics=(),
            warnings=(),
            error=None,
            integrity_verified=True,
        )
        with self.assertRaises(ValueError):
            CandidateGenerationResult(
                original_text="LegacyA",
                preserved_text="LegacyA",
                disposition=GenerationDisposition.CANDIDATES_GENERATED,
                detection=detection,
                candidates=(GeneratedCandidate("fake-a", CanonicalEncoding.AKRUTI, wrong_encoding_success),),
            )

        unresolved_failure = ConverterResult(
            converter_id="fake-a",
            backend_version="1.0",
            backend_revision="rev-1",
            initialization_status=InitializationStatus.READY,
            requested_encoding="nudi",
            resolved_encoding=None,
            status=AdapterConversionStatus.CONVERSION_FAILED,
            original_text="LegacyA",
            recovered_text=None,
            effective_options=(),
            unknown_glyphs=None,
            malformed_output=None,
            adapter_diagnostics=(),
            warnings=(),
            error=ConversionError("failed", "failed"),
            integrity_verified=True,
        )
        valid_failed = FailedAttempt(
            "fake-a",
            CanonicalEncoding.NUDI,
            unresolved_failure.error,
            unresolved_failure,
        )
        self.assertIsNone(valid_failed.result.resolved_encoding)

        with self.assertRaises(ValueError):
            FailedAttempt("other-conv", CanonicalEncoding.NUDI, unresolved_failure.error, unresolved_failure)
        with self.assertRaises(ValueError):
            FailedAttempt("fake-a", CanonicalEncoding.AKRUTI, unresolved_failure.error, unresolved_failure)

        other_text_failure = ConverterResult(
            converter_id="fake-a",
            backend_version="1.0",
            backend_revision="rev-1",
            initialization_status=InitializationStatus.READY,
            requested_encoding="nudi",
            resolved_encoding=CanonicalEncoding.NUDI,
            status=AdapterConversionStatus.CONVERSION_FAILED,
            original_text="Mismatch",
            recovered_text=None,
            effective_options=(),
            unknown_glyphs=None,
            malformed_output=None,
            adapter_diagnostics=(),
            warnings=(),
            error=ConversionError("failed", "failed"),
            integrity_verified=True,
        )
        with self.assertRaises(ValueError):
            CandidateGenerationResult(
                original_text="LegacyA",
                preserved_text="LegacyA",
                disposition=GenerationDisposition.NO_CANDIDATES_GENERATED,
                detection=detection,
                failed_attempts=(
                    FailedAttempt(
                        "fake-a",
                        CanonicalEncoding.NUDI,
                        other_text_failure.error,
                        other_text_failure,
                    ),
                ),
            )


if __name__ == "__main__":
    unittest.main()
