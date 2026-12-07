"""Artificial contract examples. No linguistic accuracy or real-PDF evidence."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from backend.app.converters.conversion_engine import ConversionEngine
from backend.app.converters.encoding_detector import DetectionOutcome, EncodingDetector
from backend.app.converters.kle_trace import _TraceSession
from scripts.baraha_intake import check_packet
from scripts.benchmark_conversion_engine import DEFAULT_MANIFEST
from scripts.evaluate_extracted_pdf import evaluate, prepare
from scripts.evaluate_independent import calibration, observations, summarize, verify_register
from scripts.validate_conversion_fixtures import validate_manifest


def _digest(data):
    return sha256(data).hexdigest()


class BarahaEvidenceTests(unittest.TestCase):
    def test_font_alias_and_explicit_origin_are_uncertainty_not_layout(self):
        detector = EncodingDetector()
        alias = detector.detect("legacy", font_metadata="Baraha Kannada")
        self.assertIs(alias.outcome, DetectionOutcome.UNCERTAIN)
        self.assertEqual(alias.font_matches[0].original_font_name, "Baraha Kannada")
        origin_only = detector.detect("legacy", font_metadata={"authoring_software": "Baraha 10"})
        self.assertEqual(origin_only.reason_codes[0], "baraha_origin_layout_unverified")
        self.assertEqual(origin_only.candidates, ())
        with_hint = detector.detect(
            "legacy", font_metadata={"authoring_software": "Baraha"}, encoding_hint="nudi",
        )
        self.assertIs(with_hint.outcome, DetectionOutcome.UNCERTAIN)
        self.assertEqual(with_hint.candidates[0].encoding.value, "nudi")
        conflict = detector.detect(
            "legacy", font_metadata={"font_name": "BRH Kannada", "authoring_software": "Baraha"}, encoding_hint="akruti",
        )
        self.assertEqual(conflict.reason_codes[0], "conflicting_layout_evidence")
        self.assertIs(detector.detect("legacy", encoding_hint="nudi").outcome, DetectionOutcome.CANDIDATE_GENERATION)
        self.assertIs(detector.detect("\u0c95", font_metadata={"authoring_software": "Baraha"}).outcome, DetectionOutcome.PRESERVE)

    def test_artificial_complete_packet_still_requires_human_review(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "source.bin").write_bytes(b"artificial intake bytes")
            (base / "review.txt").write_bytes(b"artificial reference")
            packet = dict.fromkeys((
                "document_family", "authoring_evidence", "font_evidence", "layout_evidence", "reviewed_layout",
                "span_locator", "reviewer", "source_permission", "review_permission",
            ), "artificial contract example")
            packet.update(artifact="source.bin", artifact_sha256=_digest(b"artificial intake bytes"),
                          reference="review.txt", reference_sha256=_digest(b"artificial reference"))
            self.assertFalse(check_packet(packet, base)["origin_verified_by_tool"])
            with self.assertRaises(ValueError):
                check_packet(packet | {"artifact_sha256": "0" * 64}, base)


class IndependentEvaluationTests(unittest.TestCase):
    def test_raw_nfc_and_eligibility_denominators(self):
        rows = [
            {"reference": "\u00e9", "prediction": {"selected_text": "e\u0301", "candidate_count": 1, "manual_review": True}},
            {"reference": "a", "prediction": {"selected_text": "b", "accepted": True, "acceptance_kind": "manual"}},
            {"reference": "a", "prediction": {"selected_text": None, "candidate_count": 0}},
            {"reference": "x", "prediction": None},
        ]
        metrics = summarize(rows)
        self.assertEqual(metrics["raw_exact_selected"]["value"], 0)
        self.assertEqual(metrics["nfc_exact_selected"]["value"], .5)
        self.assertEqual(metrics["missing_prediction"]["value"], .25)
        self.assertAlmostEqual(metrics["abstention_observed"]["value"], 1 / 3)
        self.assertEqual(metrics["wrong_acceptance_conditional"]["value"], 1)
        self.assertIsNone(metrics["wrong_automatic_acceptance_conditional"]["value"])
        self.assertEqual(metrics["candidate_coverage_observed"]["value"], .5)
        self.assertIsNone(summarize([])["cer"]["value"])
        self.assertIsNone(summarize(rows[:1])["wrong_acceptance_conditional"]["value"])

    def test_no_admission_for_existing_development_manifest(self):
        manifest = json.loads(DEFAULT_MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(verify_register(manifest, {"version": 1, "records": []}, DEFAULT_MANIFEST.parent), {})
        predictions = {"source_revision": "artificial", "configuration": {}, "backends": [],
                       "records": [{"fixture_id": manifest["fixtures"][0]["id"], "selected_text": "x"}]}
        with self.assertRaises(ValueError):
            observations({}, predictions)

    def test_offline_source_requires_dedicated_artifact_verification(self):
        source_bytes = b"artificial artifact for contract tests"
        source_digest = _digest(source_bytes)
        manifest = json.loads(DEFAULT_MANIFEST.read_text(encoding="utf-8"))
        fixture = deepcopy(manifest["fixtures"][0])
        manifest["fixtures"] = [fixture]
        locator = "artificial span 1"
        fixture.update(
            id="artificial-a", category="independently_verified_legacy", execution_status="runnable",
            input={"raw_legacy_text": "P", "raw_bytes_hex": "50", "raw_unicode_text": None,
                   "raw_english_text": None, "spans": []},
            expected_unicode_text={"status": "specified", "value": "R"},
            expected_behavior={"route": "candidate_pending_review", "conversion_failure": "manual_review", "diagnostics": []},
            source={"type": "independent_source", "url": None, "pinned_revision": None, "locator": locator,
                    "claimed_status": None, "license_or_redistribution_status": "cleared",
                    "artifact_sha256": source_digest},
            expected_output_provenance={"type": "independent_human_verified", "details": "artificial contract test"},
            verification_status="human_verified", accuracy_evaluation_eligible=True,
            human_verification={"status": "verified", "record": {
                "reviewer": "artificial reviewer", "date": "2020-01-01", "scope": locator, "source_locator": locator,
                "encoding_origin_evidence": "artificial", "linguistic_review": "artificial", "uncertainty": "artificial",
                "rights_status": "cleared", "adjudication": None,
            }},
        )
        self.assertTrue(validate_manifest(manifest))
        self.assertEqual(validate_manifest(manifest, allow_offline_sources=True), [])
        row = {"fixture_id": "artificial-a", "document_family": "a", "partition": "held_out",
               "artifact": "a.bin", "artifact_sha256": source_digest, "source_locator": locator, "source_revision": None,
               "legacy_sha256": _digest(b"P"), "reference_sha256": _digest(b"R"),
               "source_authorization": "artificial", "review_authorization": "artificial"}
        with TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "a.bin").write_bytes(source_bytes)
            admitted = verify_register(manifest, {"version": 1, "records": [row]}, base)
            self.assertIn("artificial-a", admitted)
            with self.assertRaises(ValueError):
                verify_register(manifest, {"version": 1, "records": [row | {"reference_sha256": "0" * 64}]}, base)
            (base / "a.bin").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                verify_register(manifest, {"version": 1, "records": [row]}, base)

    def test_calibration_held_out_probabilities_and_leakage(self):
        row = {"layout": "nudi", "reference": "a", "family": "training", "partition": "calibration", "prediction": None}
        held = row | {"family": "held", "partition": "held_out",
                      "prediction": {"selected_text": "a", "heuristic_score": .8, "probability": .75}}
        config = {"probability_model": {"id": "artificial", "fit_families": ["training"]}}
        self.assertEqual(calibration([row, held], config)["status"], "insufficient_data")
        result = calibration([row] + [held] * 20, config)
        self.assertAlmostEqual(result["ece"], .25)
        self.assertAlmostEqual(result["brier"], .0625)
        with self.assertRaises(ValueError):
            calibration([row, held | {"family": "training"}], config)
        with self.assertRaises(ValueError):
            calibration([row, held], {"probability_model": {"id": "invalid", "fit_families": ["held"]}})


class ExtractedSpanHarnessTests(unittest.TestCase):
    def setUp(self):
        self.document = {
            "version": 1, "document_id": "artificial-span-example", "document_sha256": "0" * 64,
            "extraction_provenance": "unit-test input", "pages": [{
                "page_number": 1, "page_class": "mixed", "spans": [
                    {"span_id": "u", "span_class": "clean_unicode", "raw_text": "\u0c95",
                     "source_bytes": {"hex": "01", "provenance": "artificial encoded layer"}},
                    {"span_id": "x", "span_class": "uncertain", "raw_text": "CAT"},
                ],
            }],
        }

    def test_order_source_and_advisory_export_without_approval(self):
        (page,) = prepare(self.document)
        self.assertEqual(page.spans[0].source_bytes, b"\x01")
        self.assertEqual(page.spans[0].source_bytes_provenance, "artificial encoded layer")
        self.assertIsNone(page.spans[1].source_bytes)
        report = evaluate(self.document, ConversionEngine())
        spans = report["pages"][0]["spans"]
        self.assertEqual([entry["source"]["span_id"] for entry in spans], ["u", "x"])
        self.assertEqual(spans[0]["source"]["source_bytes"]["hex"], "01")
        self.assertNotIn("bbox", spans[0]["source"])
        self.assertEqual(spans[0]["route"], "preserve")
        self.assertTrue(spans[1]["advisory"]["manual_review_required"])
        self.assertEqual(report["approval"], "not_evaluated")
        self.assertIsNone(report["independent_accuracy"])
        json.dumps(report, allow_nan=False)

    def test_duplicate_spans_and_invalid_evidence_rejected(self):
        bad = deepcopy(self.document)
        bad["pages"][0]["spans"][1]["span_id"] = "u"
        with self.assertRaises(ValueError):
            prepare(bad)
        self.document["pages"][0]["spans"][0]["source_bytes"]["hex"] = "gg"
        with self.assertRaises(ValueError):
            prepare(self.document)


class BoundedTraceSessionTests(unittest.TestCase):
    def test_repeat_transport_and_cleanup_with_fake_worker(self):
        worker = Mock()
        worker.stdout.readline.side_effect = [b'{"nonce":"one"}\n', b'{"nonce":"two"}\n']
        worker.poll.return_value = None
        session = _TraceSession()
        with patch("backend.app.converters.kle_trace.subprocess.Popen", return_value=worker) as launch:
            self.assertEqual(session.request({"nonce": "one"}), {"nonce": "one"})
            self.assertEqual(session.request({"nonce": "two"}), {"nonce": "two"})
            launch.assert_called_once()
        session.close()
        worker.kill.assert_called_once()
        worker.wait.assert_called_once()
        worker.stdin.close.assert_called_once()
        worker.stdout.close.assert_called_once()

    def test_exhausted_session_does_not_start_a_worker(self):
        with patch("backend.app.converters.kle_trace.subprocess.Popen") as launch:
            session = _TraceSession()
            session.remaining = 0
            with self.assertRaises(ValueError):
                session.request({})
            launch.assert_not_called()

    def test_truncated_frame_is_not_a_reply(self):
        worker = Mock()
        worker.stdout.readline.return_value = b'{"complete":true}'
        with patch("backend.app.converters.kle_trace.subprocess.Popen", return_value=worker):
            session = _TraceSession()
            with self.assertRaisesRegex(ValueError, "truncated"):
                session.request({})
            session.close()
        worker.wait.assert_called_once()
