"""Verify benchmark evidence boundaries and deterministic metric accounting."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import benchmark_conversion_engine as runner


class ConversionBenchmarkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = json.loads(runner.DEFAULT_MANIFEST.read_text(encoding="utf-8"))

    def _model_eligible_record(self, name: str, reference: str) -> dict:
        # In-memory schema test double. No review or eligibility is written to the manifest.
        template = next(fixture for fixture in self.manifest["fixtures"] if fixture["id"] == "unsupported-unmapped-glyph-policy")
        record = copy.deepcopy(template)
        record.update(
            id=name,
            category="independently_verified_legacy",
            execution_status="runnable",
            accuracy_evaluation_eligible=True,
            verification_status="human_verified",
            expected_unicode_text={"status": "specified", "value": reference},
            expected_output_provenance={"type": "independent_human_verified", "details": "Schema test double."},
        )
        record["input"].update(raw_legacy_text="SYNTH", raw_bytes_hex="53594e5448")
        record["source"].update(
            type="independent_source", license_or_redistribution_status="cleared",
            url="https://example.invalid/synthetic-test", pinned_revision="0" * 40,
        )
        record["human_verification"] = {
            "status": "verified",
            "record": {
                "reviewer": "test-double", "date": "2000-01-01", "scope": "schema test only",
                "source_locator": "test fixture", "encoding_origin_evidence": "schema test only",
                "linguistic_review": "schema test only", "uncertainty": "schema test only",
                "rights_status": "cleared", "adjudication": None,
            },
        }
        return record

    def test_default_software_measures_and_stable_order(self) -> None:
        a = runner.benchmark(self.manifest)
        self.manifest["fixtures"].reverse()
        self.assertEqual(a, runner.benchmark(self.manifest))
        self.assertEqual(a["evidence"], "synthetic/software_behavior")
        self.assertEqual(a["inventory"]["record_exclusions"], {"reference_only": 5, "requires_owner_approval": 1})
        self.assertEqual(a["inventory"]["measured_spans"], 20)
        rates = a["metrics"]["rates"]
        self.assertEqual(rates["preservation_correctness"], runner._rate(13, 13))
        self.assertEqual(rates["routing_correctness"], runner._rate(19, 20))
        self.assertEqual(rates["candidate_coverage"], runner._rate(4, 20))
        self.assertEqual(rates["selection_coverage"], runner._rate(0, 20))
        self.assertEqual(rates["abstention_rate"], runner._rate(5, 20))
        self.assertEqual(a["metrics"]["diagnostic_states"], {"reported_empty": 4, "reported_issues": 4})
        self.assertNotIn("exact_match", rates)
        self.assertIsNone(a["timing"])
        self.assertFalse(a["score_is_calibrated"])
        misses = [row["fixture_id"] for row in a["observations"] if row["route_correct"] is False]
        self.assertEqual(misses, ["ambiguous-missing-font-metadata"])

    def test_no_external_execution_or_accuracy_claim_for_empty_eligible_set(self) -> None:
        with patch("backend.app.converters.kle_adapter.KleAdapter", side_effect=AssertionError("external backend")):
            report = runner.benchmark(self.manifest, mode="independent")
            self.assertEqual(report["accuracy_status"], "unavailable")
            self.assertEqual(report["inventory"]["independent_eligible"], 0)
            self.assertIsNone(report["metrics"]["rates"]["cer"]["value"])
            self.assertIsNone(report["metrics"]["rates"]["exact_match"]["value"])
            with self.assertRaisesRegex(ValueError, "explicit authorization"):
                runner.benchmark(self.manifest, mode="real", kle_bundle=Path("unused"))
            empty_real = runner.benchmark(
                self.manifest, mode="real", allow_real_backend=True, kle_bundle=Path("unused"),
            )
            self.assertEqual(empty_real["accuracy_status"], "unavailable")

    def test_predictions_cannot_promote_gated_mapping_derived_or_unreviewed_fixtures(self) -> None:
        inputs = {"source_revision": "test", "configuration": {}, "backends": [], "records": []}
        for fixture_id in ("nudi-upstream-regression-pending", "unicode-kannada-word", "kle-nudi-001-reference"):
            with self.subTest(fixture_id=fixture_id):
                inputs["records"] = [{"fixture_id": fixture_id, "selected_text": "text", "encoding": "nudi"}]
                with self.assertRaisesRegex(ValueError, "excluded"):
                    runner.benchmark(self.manifest, mode="independent", predictions=inputs)
        pending = self.manifest["fixtures"][5]
        pending["accuracy_evaluation_eligible"] = True
        with self.assertRaisesRegex(ValueError, "schema errors"):
            runner.benchmark(self.manifest, mode="independent")

    def test_independent_metric_denominators_and_empty_reference(self) -> None:
        self.manifest["fixtures"].extend(
            self._model_eligible_record(name, expected)
            for name, expected in (
                ("test-exact", "ಕನ್ನಡ"), ("test-wrong", "ಕೀ"),
                ("test-abstain", "ಕನ್ನಡ"), ("test-empty", ""), ("test-missing", "ಕ"),
            )
        )
        inputs = {
            "source_revision": "test", "configuration": {}, "backends": [],
            "records": [
                {"fixture_id": "test-exact", "selected_text": "ಕನ್ನಡ", "encoding": "nudi"},
                {"fixture_id": "test-wrong", "selected_text": "ಕೀ", "encoding": "nudi"},
                {"fixture_id": "test-abstain", "selected_text": None, "encoding": None},
                {"fixture_id": "test-empty", "selected_text": "", "encoding": "nudi"},
            ],
        }
        result = runner.benchmark(self.manifest, mode="independent", predictions=inputs)
        rates = result["metrics"]["rates"]
        self.assertEqual(result["inventory"]["prediction_exclusions"], {"missing_prediction": 1})
        self.assertEqual(rates["exact_match"], runner._rate(2, 3))
        self.assertEqual(rates["correct_recovery_coverage"], runner._rate(2, 5))
        self.assertEqual(rates["incorrect_selection"], runner._rate(1, 4))
        self.assertEqual(rates["abstention_rate"], runner._rate(1, 4))
        self.assertEqual(rates["selection_coverage"], runner._rate(3, 4))
        self.assertEqual(rates["wer"], runner._rate(1, 2) | {"excluded_selected": {"empty_reference": 1}})
        self.assertEqual(rates["cer"], runner._rate(2, 7) | {"excluded_selected": {"empty_reference": 1}})
        self.assertEqual(result["by_layout"]["nudi"]["rates"]["exact_match"], runner._rate(2, 3))
        self.assertNotIn("abstained_detection_uncertain", result["metrics"]["outcomes"])
        self.assertNotIn("ಕನ್ನಡ", json.dumps(result, ensure_ascii=False))

    def test_empty_and_resource_boundaries(self) -> None:
        report = runner.benchmark(self.manifest | {"fixtures": []})
        self.assertIsNone(report["metrics"]["rates"]["candidate_coverage"]["value"])
        self.assertEqual(runner.edit_distance("", "ಕ"), 1)
        self.assertEqual(runner.edit_distance("ಕೀ", "ಕೀ"), 2)
        self.assertEqual(runner.edit_distance("kitten", "sitting"), 3)
        with self.assertRaisesRegex(ValueError, "work limit"):
            runner.edit_distance("a" * 501, "b" * 501)
        fixture = self._model_eligible_record("test-long", "ಕ" * (runner.MAX_TEXT + 1))
        self.manifest["fixtures"] = [fixture]
        report = runner.benchmark(self.manifest, mode="independent")
        self.assertEqual(report["inventory"]["record_exclusions"], {"fixture_text_limit": 1})
        self.assertEqual(report["inventory"]["independent_eligible"], 1)

    def test_command_outputs_machine_readable_json(self) -> None:
        result = subprocess.run(
            [sys.executable, "-B", str(runner.ROOT / "scripts" / "benchmark_conversion_engine.py")],
            capture_output=True, text=True, check=True, timeout=15,
        )
        report = json.loads(result.stdout)
        self.assertEqual(report["mode"], "development")
        self.assertRegex(report["manifest_sha256"], r"^[a-f0-9]{64}$")
        self.assertNotIn("Quarterly report", result.stdout)
