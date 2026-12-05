"""Focused tests for the standard-library fixture manifest validator."""

from __future__ import annotations

import copy
import importlib.util
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
VALIDATOR_PATH = ROOT / "scripts" / "validate_conversion_fixtures.py"
MANIFEST_PATH = ROOT / "data" / "manifests" / "conversion_fixtures.json"
SPEC = importlib.util.spec_from_file_location("conversion_fixture_validator", VALIDATOR_PATH)
assert SPEC is not None and SPEC.loader is not None
VALIDATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VALIDATOR)


class FixtureValidatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    def test_project_manifest_is_valid(self) -> None:
        self.assertEqual([], VALIDATOR.validate_manifest(self.manifest))

    def test_empty_expected_output_is_distinct_from_missing_output(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        fixtures = {fixture["id"]: fixture for fixture in manifest["fixtures"]}
        self.assertEqual({"status": "specified", "value": ""}, fixtures["synthetic-empty-text"]["expected_unicode_text"])
        self.assertEqual(
            {"status": "not_specified", "value": None},
            fixtures["unsupported-custom-font-encoding"]["expected_unicode_text"],
        )
        self.assertEqual([], VALIDATOR.validate_manifest(manifest))

    def test_mismatched_bytes_and_text_are_rejected(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        fixture = next(item for item in manifest["fixtures"] if item["id"] == "nudi-upstream-regression-pending")
        fixture["input"]["raw_bytes_hex"] = "4142"
        self.assertTrue(any("CP1252 bytes do not match" in error for error in VALIDATOR.validate_manifest(manifest)))

    def test_accuracy_eligibility_requires_independent_review(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        manifest["fixtures"][0]["accuracy_evaluation_eligible"] = True
        self.assertTrue(any("accuracy eligibility requires" in error for error in VALIDATOR.validate_manifest(manifest)))

    def test_duplicate_fixture_ids_are_rejected(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        manifest["fixtures"][1]["id"] = manifest["fixtures"][0]["id"]
        self.assertTrue(any("id is duplicated" in error for error in VALIDATOR.validate_manifest(manifest)))

    def test_unsupported_fixture_category_is_rejected(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        manifest["fixtures"][0]["category"] = "invented_category"
        self.assertTrue(any("category is unsupported" in error for error in VALIDATOR.validate_manifest(manifest)))

    def test_unsupported_canonical_encoding_is_rejected(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        fixture = next(item for item in manifest["fixtures"] if item["id"] == "nudi-upstream-regression-pending")
        fixture["canonical_encoding"] = "invented-encoding"
        self.assertTrue(any("canonical_encoding is unsupported" in error for error in VALIDATOR.validate_manifest(manifest)))

    def test_unsupported_span_encoding_is_rejected(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        fixture = next(item for item in manifest["fixtures"] if item["input"]["spans"])
        legacy_span = next(span for span in fixture["input"]["spans"] if span["kind"] == "legacy")
        legacy_span["encoding_id"] = "invented-encoding"
        self.assertTrue(any(".encoding_id is unsupported" in error for error in VALIDATOR.validate_manifest(manifest)))

    def test_source_reference_requires_pinned_provenance(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        manifest["fixtures"][0]["source"]["pinned_revision"] = None
        self.assertTrue(any("source URL and pinned revision" in error for error in VALIDATOR.validate_manifest(manifest)))

    def test_undefined_cp1252_byte_is_allowed_only_for_rejection(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        fixture = next(item for item in manifest["fixtures"] if item["id"] == "malformed-undefined-cp1252-byte")
        self.assertEqual([], VALIDATOR.validate_manifest(manifest))

        fixture["expected_behavior"] = {
            "route": "preserve_verbatim",
            "conversion_failure": "not_applicable",
            "diagnostics": [],
        }
        self.assertTrue(any("not strictly decodable as cp1252" in error for error in VALIDATOR.validate_manifest(manifest)))

    def test_valid_cp1252_byte_only_input_is_accepted(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        fixture = next(item for item in manifest["fixtures"] if item["id"] == "unsupported-unmapped-glyph-policy")
        fixture["input"]["raw_legacy_text"] = None
        self.assertEqual([], VALIDATOR.validate_manifest(manifest))

    def test_upstream_regression_cannot_be_enabled_without_owner_approval(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        fixture = next(item for item in manifest["fixtures"] if item["id"] == "nudi-upstream-regression-pending")
        fixture["execution_status"] = "runnable"
        self.assertTrue(any("requires recorded owner approval" in error for error in VALIDATOR.validate_manifest(manifest)))

    def test_upstream_regression_cannot_become_accuracy_eligible_by_flag(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        fixture = next(item for item in manifest["fixtures"] if item["id"] == "nudi-upstream-regression-pending")
        fixture["accuracy_evaluation_eligible"] = True
        self.assertTrue(any("accuracy eligibility requires" in error for error in VALIDATOR.validate_manifest(manifest)))

    def _synthetic_independent_candidate(self) -> dict:
        fixture = copy.deepcopy(
            next(item for item in self.manifest["fixtures"] if item["id"] == "nudi-upstream-regression-pending")
        )
        fixture["id"] = "synthetic-independent-review-test"
        fixture["category"] = "independently_verified_legacy"
        fixture["canonical_encoding"] = "nudi"
        fixture["input"]["raw_legacy_text"] = "AB"
        fixture["input"]["raw_bytes_hex"] = "4142"
        fixture["expected_unicode_text"] = {"status": "specified", "value": "ಕನ್ನಡ"}
        fixture["expected_behavior"] = {
            "route": "preserve_known_spans_and_review_legacy",
            "conversion_failure": "manual_review",
            "diagnostics": [],
        }
        fixture["source"] = {
            "type": "independent_source",
            "url": "https://example.invalid/synthetic-test-only",
            "pinned_revision": "0" * 40,
            "locator": "synthetic-test-only; not a real source",
            "claimed_status": "synthetic_test_data_only",
            "license_or_redistribution_status": "cleared",
        }
        fixture["encoding_provenance"] = {
            "type": "synthetic_test_only",
            "details": "Synthetic validator test metadata; not encoding evidence.",
        }
        fixture["expected_output_provenance"] = {
            "type": "independent_human_verified",
            "details": "Synthetic validator test metadata; no actual linguistic review occurred.",
        }
        fixture["verification_status"] = "human_verified"
        fixture["human_verification"] = {
            "status": "verified",
            "record": {
                "reviewer": "SYNTHETIC TEST ONLY; not a human-review record",
                "date": "2026-01-01",
                "scope": "Synthetic validator test metadata only.",
                "source_locator": "synthetic-test-only; not a real source document.",
                "encoding_origin_evidence": "Synthetic test value only; not evidence.",
                "linguistic_review": "Synthetic test value only; no linguistic review occurred.",
                "uncertainty": "Synthetic test value only.",
                "rights_status": "cleared",
                "adjudication": None,
            },
        }
        fixture["accuracy_evaluation_eligible"] = True
        return fixture

    def test_synthetic_complete_review_candidate_passes_accuracy_gate(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        manifest["fixtures"].append(self._synthetic_independent_candidate())
        self.assertEqual([], VALIDATOR.validate_manifest(manifest))

    def test_unresolved_usage_rights_block_accuracy_eligibility(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        fixture = self._synthetic_independent_candidate()
        fixture["source"]["license_or_redistribution_status"] = "permission unresolved"
        fixture["human_verification"]["record"]["rights_status"] = "pending"
        manifest["fixtures"].append(fixture)
        self.assertTrue(any("accuracy eligibility requires" in error for error in VALIDATOR.validate_manifest(manifest)))

    def test_missing_encoding_origin_evidence_blocks_accuracy_eligibility(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        fixture = self._synthetic_independent_candidate()
        fixture["human_verification"]["record"]["encoding_origin_evidence"] = ""
        manifest["fixtures"].append(fixture)
        self.assertTrue(any("complete human review record" in error for error in VALIDATOR.validate_manifest(manifest)))

    def test_missing_linguistic_review_blocks_accuracy_eligibility(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        fixture = self._synthetic_independent_candidate()
        fixture["human_verification"]["record"]["linguistic_review"] = ""
        manifest["fixtures"].append(fixture)
        self.assertTrue(any("complete human review record" in error for error in VALIDATOR.validate_manifest(manifest)))

    def test_malformed_field_shapes_return_validation_errors(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        manifest["fixtures"][0]["category"] = []
        manifest["fixtures"][0]["source"]["type"] = []
        manifest["fixtures"][0]["expected_behavior"]["route"] = []
        self.assertTrue(VALIDATOR.validate_manifest(manifest))

    def test_verbatim_expectation_must_preserve_exact_input(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        fixture = next(item for item in manifest["fixtures"] if item["id"] == "unicode-kannada-word")
        fixture["expected_unicode_text"]["value"] = "ಕನ್ನಡ "
        self.assertTrue(any("verbatim-preservation output" in error for error in VALIDATOR.validate_manifest(manifest)))

    def test_verified_status_requires_a_human_review_record(self) -> None:
        manifest = copy.deepcopy(self.manifest)
        fixture = next(item for item in manifest["fixtures"] if item["id"] == "nudi-upstream-regression-pending")
        fixture["verification_status"] = "human_verified"
        fixture["human_verification"] = {"status": "verified", "record": None}
        self.assertTrue(any("complete human review record" in error for error in VALIDATOR.validate_manifest(manifest)))


if __name__ == "__main__":
    unittest.main()
