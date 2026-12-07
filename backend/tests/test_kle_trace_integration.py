"""Opt-in parity checks for the accepted private CE-E04.2 diagnostic register."""

import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.app.converters.candidate_generator import CandidateGenerationConfig
from backend.app.converters.candidate_selector import SelectionOutcome
from backend.app.converters.classification_handoff import ClassifiedPage, ClassifiedSpan, handoff_page
from backend.app.converters.conversion_engine import ConversionEngine, OrderedSpanInput, SpanConversionRequest
from backend.app.converters.kle_adapter import KleAdapter
from backend.app.converters.kle_trace import KleTraceConfig
from backend.app.converters.omission_trace import OmissionTrace, OmissionTraceState
from backend.app.converters.schemas import ConverterRequest, InitializationStatus


_REGISTER_SHA256 = "ac82a665e817b08ad97564dd89fa50ecdaed0e826afc7a04e51e35d0ec8d5a73"
_OBSERVATIONS_SHA256 = "5a8f80ee8405e8aea418ee09e471a665c251419915ab0f8f516c74a9a3a687cd"


@unittest.skipUnless(os.environ.get("KLE_TRACE_INTEGRATION_TESTS") == "1", "set KLE_TRACE_INTEGRATION_TESTS=1")
class KleTraceIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["KLE_ROOT"])
        cls.derivative = Path(os.environ["KLE_TRACE_DERIVATIVE"])
        cls.baseline = KleAdapter(cls.root)
        cls.traced = KleAdapter(cls.root, trace_config=KleTraceConfig(cls.derivative))
        for adapter in (cls.baseline, cls.traced):
            if adapter.initialize().status is not InitializationStatus.READY:
                raise AssertionError("verified KLE adapter did not initialize")

    def test_exact_private_register_and_previous_observations(self):
        registry_bytes = self.derivative.with_name("case_register.json").read_bytes()
        observations_bytes = self.derivative.with_name("observations.jsonl").read_bytes()
        self.assertEqual(hashlib.sha256(registry_bytes).hexdigest(), _REGISTER_SHA256)
        self.assertEqual(hashlib.sha256(observations_bytes).hexdigest(), _OBSERVATIONS_SHA256)
        registry = json.loads(registry_bytes)
        observation_rows = [json.loads(line) for line in observations_bytes.splitlines()]
        previous = {row["id"]: row for row in observation_rows if row["kind"] in {"case", "boundary"}}
        pairs = registry["prior"] + registry["fresh"]
        self.assertEqual(len(pairs), 38)
        event_count = 0
        for case_id, layout, value, starts, *_ in pairs:
            with self.subTest(case=case_id):
                options = {"zero_as_anusvara": case_id != "K20", "kannada_digits": False}
                request = ConverterRequest(bytes.fromhex(value).decode("cp1252"), layout, options)
                result = self.traced.convert(request)
                original = self.baseline.convert(request)
                self.assertEqual(replace(result, omission_trace=OmissionTrace()), original)
                old = previous[case_id]
                self.assertEqual(result.recovered_text, old["output"])
                self.assertEqual(result.status.value, old["status"])
                self.assertEqual(
                    [entry.backend_payload for entry in result.unknown_glyphs],
                    [entry["payload"] for entry in old["unknown"]],
                )
                self.assertEqual(
                    [list(entry.backend_payload) for entry in result.malformed_output],
                    [entry["payload"] for entry in old["malformed"]],
                )
                events = [(entry.start, entry.end, entry.matched_hex) for entry in result.omission_trace.events]
                self.assertEqual([start for start, _, _ in events], starts)
                self.assertEqual(events, [
                    (entry["start"], entry["end_exclusive"], entry["matched_hex"]) for entry in old["events"]
                ])
                self.assertIs(
                    result.omission_trace.state,
                    OmissionTraceState.AVAILABLE_EVENTS if starts else OmissionTraceState.AVAILABLE_EMPTY,
                )
                event_count += len(events)
        self.assertEqual(event_count, 16)

        for case_id, layout, source, expected_code, expected_status in registry["invalid"]:
            with self.subTest(case=case_id):
                raw = source.encode("ascii").decode("unicode_escape")
                request = ConverterRequest(raw, layout)
                result = self.traced.convert(request)
                self.assertEqual(replace(result, omission_trace=OmissionTrace()), self.baseline.convert(request))
                self.assertEqual(result.error.code, expected_code)
                self.assertEqual(result.status.value, expected_status)
                self.assertIs(result.omission_trace.state, OmissionTraceState.UNAVAILABLE)
                self.assertTrue(result.omission_trace.required)

    def test_engine_and_handoff_hold_nudi_but_keep_authoritative_suggestion(self):
        raw = bytes.fromhex("50 C0 F6 50 C0").decode("cp1252")
        request = SpanConversionRequest(raw, encoding_hint="nudi")
        config = CandidateGenerationConfig(frozenset({"openkannada-kle-reference"}))
        baseline = ConversionEngine((self.baseline,), generation_config=config)
        traced = ConversionEngine((self.traced,), generation_config=config)
        old = baseline.convert_span(request)
        self.assertEqual(old.outcome, SelectionOutcome.SELECTED)
        self.assertFalse(old.advisory.manual_review_required)
        source = ClassifiedSpan(OrderedSpanInput("nudi-ignore", request), span_class="legacy_encoded")
        page = ClassifiedPage((source,), page_class="legacy_encoded")
        span = handoff_page(traced, page).spans[0]
        self.assertEqual(span.selection.outcome, SelectionOutcome.REVIEW_REQUIRED_OMISSION_TRACE)
        self.assertTrue(span.advisory.manual_review_required)
        self.assertEqual(span.original_text, raw)
        self.assertIsNone(span.provisional_text)
        self.assertEqual(span.selection.advisory_candidates[0].candidate.result.recovered_text, old.selected_text)
        for value in ("CAT", "\u0c95\u0cc6\u0cc2\u0cd5", ""):
            with self.subTest(value=value):
                control = SpanConversionRequest(value)
                result = traced.convert_span(control)
                self.assertEqual(result, baseline.convert_span(control))
                self.assertEqual(result.preserved_text, value)

    def test_file_replacement_cannot_change_executed_snapshot(self):
        with TemporaryDirectory() as folder:
            private = Path(folder)
            source = private / "diagnostic.py"
            source.write_bytes(self.derivative.read_bytes())
            for name in ("LICENSE-MIT", "NOTICE.md"):
                (private / name).write_bytes(self.derivative.with_name(name).read_bytes())
            adapter = KleAdapter(self.root, trace_config=KleTraceConfig(source))
            self.assertIs(adapter.initialize().status, InitializationStatus.READY)
            source.write_bytes(b"raise SystemExit(99)\n")
            request = ConverterRequest(bytes.fromhex("50 C0 F6 50 C0").decode("cp1252"), "nudi")
            self.assertIs(adapter.convert(request).omission_trace.state, OmissionTraceState.AVAILABLE_EVENTS)
            fresh = KleAdapter(self.root, trace_config=KleTraceConfig(source))
            self.assertIs(fresh.initialize().status, InitializationStatus.READY)
            failure = fresh.convert(request)
            self.assertIs(failure.omission_trace.state, OmissionTraceState.FAILED)
            self.assertEqual(failure.omission_trace.reason, "sidecar_initialization")
            self.assertEqual(replace(failure, omission_trace=OmissionTrace()), self.baseline.convert(request))

    def test_scoped_worker_reuses_process_and_preserves_request_parity(self):
        requests = [
            ConverterRequest(bytes.fromhex(value).decode("cp1252"), layout)
            for value, layout in (("50 C0 F6 50 C0", "nudi"), ("24 C2", "shree-lipi"), ("31 2D 32", "akruti"))
        ]
        one_shot = [self.traced.convert(request) for request in requests]
        self.assertEqual([len(result.omission_trace.events) for result in one_shot], [1, 0, 1])
        with self.traced.trace_session():
            session = self.traced._trace_sidecar._session.get()
            for index, request in enumerate(requests):
                self.assertEqual(self.traced.convert(request), one_shot[index])
                if index == 0:
                    process = session.process
                    self.assertIsNotNone(process)
                else:
                    self.assertIs(session.process, process)
        self.assertIsNone(session.process)
        self.assertIsNotNone(process.poll())
