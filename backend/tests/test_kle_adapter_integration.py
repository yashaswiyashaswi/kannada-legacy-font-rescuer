"""Opt-in parity checks against the verified local KLE bundle."""

from __future__ import annotations

import json
import os
import unittest
import unicodedata
from pathlib import Path

from backend.app.converters.kle_adapter import KleAdapter
from backend.app.converters.kle_integrity import CANONICAL_LAYOUTS, verify_bundle
from backend.app.converters.schemas import (
    AdapterConversionStatus,
    CanonicalEncoding,
    ConverterRequest,
    DiagnosticPositionUnit,
    InitializationStatus,
)


_INTEGRATION_ENABLED = os.environ.get("KLE_INTEGRATION_TESTS") == "1"


@unittest.skipUnless(_INTEGRATION_ENABLED, "set KLE_INTEGRATION_TESTS=1 to run verified-bundle checks")
class KleAdapterIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        root = os.environ.get("KLE_ROOT")
        if not root:
            raise AssertionError("KLE_ROOT must point to the authorized pinned bundle")
        bundle = verify_bundle(Path(root))
        cls.adapter = KleAdapter()
        cls.initialization = cls.adapter.initialize()
        if cls.initialization.status is not InitializationStatus.READY:
            raise AssertionError(f"KLE initialization failed: {cls.initialization.error}")
        cls.bundle_files = bundle.files

    def test_all_five_canonical_layouts_support_nonempty_synthetic_parity(self) -> None:
        for layout in CANONICAL_LAYOUTS:
            with self.subTest(layout=layout):
                request_text = self._synthetic_input(layout)
                expected = self.adapter._backend.read(
                    list(request_text.encode("cp1252", errors="strict")),
                    self.adapter._tables[layout],
                    zero_as_anusvara=True,
                    kannada_digits=False,
                )
                actual = self.adapter.convert(ConverterRequest(request_text, layout))
                self.assertIn(
                    actual.status,
                    {
                        AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS,
                        AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS,
                    },
                )
                self.assertEqual(expected.text, actual.recovered_text)
                self.assertEqual(list(expected.unknown), [item.backend_payload for item in actual.unknown_glyphs])
                self.assertEqual(
                    [tuple(item) for item in expected.malformed],
                    [item.backend_payload for item in actual.malformed_output],
                )
                self.assertEqual(request_text, actual.original_text)

    def test_baraha_alias_matches_canonical_nudi_without_claiming_origin(self) -> None:
        request_text = self._synthetic_input("nudi")
        canonical = self.adapter.convert(ConverterRequest(request_text, "nudi"))
        alias = self.adapter.convert(ConverterRequest(request_text, "baraha"))
        self.assertEqual(CanonicalEncoding.NUDI, alias.resolved_encoding)
        self.assertEqual(canonical.recovered_text, alias.recovered_text)
        self.assertEqual(canonical.unknown_glyphs, alias.unknown_glyphs)
        self.assertEqual(canonical.malformed_output, alias.malformed_output)

    def test_unknown_and_malformed_diagnostics_match_verified_upstream_api(self) -> None:
        request_text = bytes((0x00, 0x41)).decode("cp1252", errors="strict")
        expected = self.adapter._backend.read(
            list(request_text.encode("cp1252", errors="strict")),
            self.adapter._tables["nudi"],
            zero_as_anusvara=True,
            kannada_digits=False,
        )
        actual = self.adapter.convert(ConverterRequest(request_text, "nudi"))
        self.assertEqual([0], expected.unknown)
        self.assertEqual([(1, 2)], expected.malformed)
        self.assertEqual(AdapterConversionStatus.SUCCESS_WITH_DIAGNOSTICS, actual.status)
        self.assertEqual(expected.text, actual.recovered_text)
        self.assertEqual(request_text, actual.original_text)
        self.assertEqual(expected.unknown, [item.backend_payload for item in actual.unknown_glyphs])
        self.assertEqual(
            [tuple(item) for item in expected.malformed],
            [item.backend_payload for item in actual.malformed_output],
        )
        self.assertEqual(DiagnosticPositionUnit.INPUT_CODE_INDEX, actual.unknown_glyphs[0].position.unit)
        self.assertEqual(DiagnosticPositionUnit.OUTPUT_CODE_POINT, actual.malformed_output[0].position.unit)
        self.assertEqual((1, 2), (actual.malformed_output[0].position.start, actual.malformed_output[0].position.end))

    def test_approved_empty_and_whitespace_fixtures(self) -> None:
        manifest_path = Path(__file__).resolve().parents[2] / "data" / "manifests" / "conversion_fixtures.json"
        with manifest_path.open(encoding="utf-8") as manifest_file:
            fixtures = json.load(manifest_file)["fixtures"]
        selected = {
            item["id"]: item
            for item in fixtures
            if item["id"] in {"synthetic-empty-text", "synthetic-whitespace-only"}
        }
        self.assertEqual({"synthetic-empty-text", "synthetic-whitespace-only"}, set(selected))

        empty_text = selected["synthetic-empty-text"]["input"]["raw_unicode_text"]
        empty_result = self.adapter.convert(ConverterRequest(empty_text, "nudi"))
        self.assertEqual("", empty_result.recovered_text)
        self.assertEqual(AdapterConversionStatus.SUCCESS_NO_REPORTED_DIAGNOSTICS, empty_result.status)

        whitespace = selected["synthetic-whitespace-only"]["input"]["raw_unicode_text"]
        whitespace_result = self.adapter.convert(ConverterRequest(whitespace, "nudi"))
        direct = self.adapter._backend.read(
            list(whitespace.encode("cp1252", errors="strict")),
            self.adapter._tables["nudi"],
            zero_as_anusvara=True,
            kannada_digits=False,
        )
        self.assertEqual(direct.text, whitespace_result.recovered_text)
        self.assertEqual(whitespace, whitespace_result.original_text)

    def test_reports_observed_normalization_without_assuming_identity(self) -> None:
        request_text = self._synthetic_input("nudi")
        direct = self.adapter._backend.read(
            list(request_text.encode("cp1252", errors="strict")),
            self.adapter._tables["nudi"],
            zero_as_anusvara=True,
            kannada_digits=False,
        )
        result = self.adapter.convert(ConverterRequest(request_text, "nudi"))
        self.assertEqual(direct.text, result.recovered_text)
        self.assertEqual(unicodedata.normalize("NFC", direct.text), result.recovered_text)
        self.assertNotEqual(request_text, result.recovered_text)
        self.assertTrue(any(warning.code == "kle_normalizes_syllables_to_nfc" for warning in result.warnings))
        self.assertEqual(request_text, result.original_text)

    def _synthetic_input(self, layout: str) -> str:
        document = json.loads(self.bundle_files[f"tables/json/{layout}.json"].decode("utf-8"))
        for entry in document["entries"]:
            if entry["kind"] not in {"letter", "base", "literal"}:
                continue
            codes = bytes(int(code, 16) for code in entry["codes"])
            try:
                text = codes.decode("cp1252", errors="strict")
            except UnicodeDecodeError:
                continue
            if text:
                return text
        self.fail(f"no CP1252-representable synthetic table entry found for {layout}")


if __name__ == "__main__":
    unittest.main()
