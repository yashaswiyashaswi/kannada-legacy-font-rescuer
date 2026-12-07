"""Deterministic tests for omission records, transport validation and selection."""

import json
import subprocess
import unittest
from dataclasses import asdict, replace
from unittest.mock import patch

from backend.app.converters.candidate_scorer import CandidateScorer
from backend.app.converters.candidate_selector import CandidateSelector, SelectionOutcome
from backend.app.converters.kle_integrity import PINNED_REVISION
from backend.app.converters.kle_trace import KleTraceSidecar
from backend.app.converters.omission_trace import (
    MAX_TRACE_EVENTS, MAX_TRACE_INPUT, IgnoredEntryEvent, OmissionTrace,
    OmissionTraceState, request_fingerprint,
)
from backend.app.converters.schemas import CanonicalEncoding
from backend.tests.test_candidate_selector import _generate_multi, _make_result


SOURCE = "P\xc0\xf6P\xc0"
RECOVERY = "\u0c95\u0c95"
REVISION = "rev-selector-test"
EVENT = IgnoredEntryEvent(2, 3, "F6", 0)


def completed_trace(backend="sidecar", events=()):
    return OmissionTrace(
        state=OmissionTraceState.AVAILABLE_EVENTS if events else OmissionTraceState.AVAILABLE_EMPTY,
        required=True, backend_id=backend, backend_revision=REVISION, layout="nudi",
        implementation_id="test-provider", implementation_sha256="1" * 64,
        table_sha256="2" * 64,
        request_sha256=request_fingerprint(backend, REVISION, "nudi", SOURCE.encode("cp1252"), ()),
        events=events,
    )


class OmissionTraceContractTests(unittest.TestCase):
    def test_all_states_and_json_serialization(self):
        for state in (OmissionTraceState.UNAVAILABLE, OmissionTraceState.FAILED, OmissionTraceState.INCONSISTENT):
            with self.subTest(state=state):
                trace = OmissionTrace(state, required=True, reason="test")
                self.assertTrue(trace.requires_review)
                self.assertEqual(json.loads(json.dumps(asdict(trace)))["state"], state.value)
        self.assertFalse(OmissionTrace().requires_review)
        self.assertFalse(completed_trace().requires_review)
        event_trace = completed_trace(events=(EVENT,))
        self.assertTrue(event_trace.requires_review)
        event = json.loads(json.dumps(asdict(event_trace)))["events"][0]
        self.assertEqual(event["coordinate_system"], "input_code_index")
        self.assertNotIn("output_position", event)

    def test_invalid_event_coordinates_and_codes(self):
        for values in ((-1, 3, "F6", 0), (3, 3, "F6", 0), (True, 2, "F6", 0),
                       (2, 4, "F6", 0), (2, 3, "FZ", 0), (2, 3, "F6", -1)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                IgnoredEntryEvent(*values)
        with self.assertRaises(ValueError):
            completed_trace(events=(EVENT, EVENT))
        with self.assertRaises(ValueError):
            completed_trace(events=(EVENT,) * (MAX_TRACE_EVENTS + 1))

    def test_invalid_trace_provenance_and_partial_event_states(self):
        valid = completed_trace(events=(EVENT,))
        for change in (
            {"implementation_sha256": "bad"},
            {"implementation_id": ""},
            {"table_sha256": "bad"},
            {"events": ()},
            {"state": OmissionTraceState.FAILED},
            {"reason": "truncated"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(valid, **change)

    def test_atomic_association_to_result_revision_layout_input_and_options(self):
        trace = completed_trace(events=(EVENT,))
        result = _make_result("sidecar", CanonicalEncoding.NUDI, SOURCE, RECOVERY, omission_trace=trace)
        for change in (
            {"backend_revision": "other"},
            {"resolved_encoding": CanonicalEncoding.AKRUTI},
            {"original_text": "P\xc0P\xc0\xf6"},
            {"effective_options": (("zero_as_anusvara", False),)},
            {"integrity_verified": None},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(result, **change)
        with self.assertRaises(ValueError):
            replace(result, omission_trace=completed_trace(events=(IgnoredEntryEvent(2, 3, "FF", 0),)))


class OmissionPolicyTests(unittest.TestCase):
    def _select(self, *providers):
        generation, _ = _generate_multi(
            SOURCE, [(name, CanonicalEncoding.NUDI, RECOVERY, {"omission_trace": value}) for name, value in providers],
        )
        return CandidateSelector().select(CandidateScorer().score(generation))

    def test_disabled_and_complete_empty_preserve_existing_selection(self):
        for trace in (OmissionTrace(), completed_trace()):
            with self.subTest(state=trace.state):
                result = self._select(("sidecar", trace))
                self.assertIs(result.outcome, SelectionOutcome.SELECTED)
                self.assertFalse(result.advisory.manual_review_required)
                self.assertEqual(result.selected_text, RECOVERY)

    def test_high_scoring_affected_candidate_remains_advisory(self):
        result = self._select(("sidecar", completed_trace(events=(EVENT,))))
        self.assertIs(result.outcome, SelectionOutcome.REVIEW_REQUIRED_OMISSION_TRACE)
        self.assertEqual(result.preserved_text, SOURCE)
        self.assertIsNone(result.selected_text)
        self.assertIsNone(result.selected_group)
        self.assertTrue(result.advisory.manual_review_required)
        score = result.advisory_candidates[0]
        self.assertGreater(score.heuristic_score, result.config.min_selection_score)
        self.assertEqual(score.candidate.result.recovered_text, RECOVERY)
        self.assertEqual(score.candidate.result.omission_trace.events, (EVENT,))
        with self.assertRaises(ValueError):
            replace(result, outcome=SelectionOutcome.SELECTED, selected_text=RECOVERY)

    def test_equivalent_output_cannot_override_unresolved_event(self):
        result = self._select(("other", OmissionTrace()), ("sidecar", completed_trace(events=(EVENT,))))
        self.assertIs(result.outcome, SelectionOutcome.REVIEW_REQUIRED_OMISSION_TRACE)
        self.assertEqual(len(result.ranked_groups), 1)
        self.assertEqual(len(result.ranked_groups[0].members), 2)
        self.assertEqual(len(result.advisory_candidates), 2)
        self.assertTrue(result.advisory.manual_review_required)

    def test_required_missing_failed_and_inconsistent_are_holds(self):
        for state in (OmissionTraceState.UNAVAILABLE, OmissionTraceState.FAILED, OmissionTraceState.INCONSISTENT):
            with self.subTest(state=state):
                result = self._select(("sidecar", OmissionTrace(state, required=True, reason="test")))
                self.assertIs(result.outcome, SelectionOutcome.REVIEW_REQUIRED_OMISSION_TRACE)
                self.assertTrue(result.advisory.manual_review_required)
                self.assertIsNone(result.selected_text)
                self.assertEqual(result.preserved_text, SOURCE)


class SidecarReplyTests(unittest.TestCase):
    def setUp(self):
        self.sidecar = object.__new__(KleTraceSidecar)
        self.sidecar._source_hex = ""
        table = {"entries": [{"codes": ["F6"], "kind": "ignore", "value": ""}]}
        self.sidecar._tables = {"tables/json/nudi.json": json.dumps(table).encode("ascii")}

    def _trace(self, **overrides):
        def reply(payload):
            return {
                "nonce": payload["nonce"], "association": payload["association"], "complete": True,
                "text": RECOVERY, "unknown": [], "malformed": [], "clean": True,
                "status": "success_no_reported_diagnostics", "events": [[2, 3, [246], True]],
                "event_count": 1, **overrides,
            }

        with patch("backend.app.converters.kle_trace._run_worker", side_effect=reply):
            return self.sidecar.trace(
                "sidecar", "nudi", SOURCE.encode("cp1252"), (), RECOVERY,
                [], [], "success_no_reported_diagnostics",
            )

    def test_valid_empty_and_nonempty_replies(self):
        self.assertIs(self._trace().state, OmissionTraceState.AVAILABLE_EVENTS)
        self.assertIs(self._trace(events=[], event_count=0).state, OmissionTraceState.AVAILABLE_EMPTY)

    def test_exact_parity_and_request_binding(self):
        for changes in (
            {"text": RECOVERY + "\u0cd5"}, {"unknown": [0]}, {"malformed": [[0, 1]]}, {"clean": 1},
            {"status": "success_with_diagnostics"}, {"nonce": "previous"}, {"association": ["other"]},
        ):
            with self.subTest(changes=changes):
                trace = self._trace(**changes)
                self.assertIs(trace.state, OmissionTraceState.INCONSISTENT)
                self.assertFalse(trace.events)

    def test_incomplete_truncated_and_untrusted_event_lists_fail(self):
        for changes in (
            {"complete": False}, {"events": [], "event_count": 1},
            {"events": [[2, 3, [246], True]] * (MAX_TRACE_EVENTS + 1), "event_count": MAX_TRACE_EVENTS + 1},
            {"events": [[2, 3, [80], True]]}, {"events": [[1, 3, [246], True]]},
            {"events": [[0, 1, [80], False]]},
            {"events": [[2, 3, [246], True], [2, 3, [246], True]], "event_count": 2},
        ):
            with self.subTest(changes=changes):
                trace = self._trace(**changes)
                self.assertIs(trace.state, OmissionTraceState.FAILED)
                self.assertFalse(trace.events)

    def test_input_limit_and_worker_timeout(self):
        with patch("backend.app.converters.kle_trace._run_worker") as worker:
            trace = self.sidecar.trace("sidecar", "nudi", b"P" * (MAX_TRACE_INPUT + 1), (), "", [], [], "")
            self.assertEqual(trace.reason, "input_limit")
            worker.assert_not_called()
            worker.side_effect = subprocess.TimeoutExpired("worker", 5)
            trace = self.sidecar.trace("sidecar", "nudi", b"P", (), "", [], [], "")
            self.assertIs(trace.state, OmissionTraceState.FAILED)
            self.assertEqual(trace.reason, "timeout")
