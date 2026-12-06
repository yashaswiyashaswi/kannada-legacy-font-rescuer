"""Synthetic deterministic tests for evidence aggregation without conversion."""

from __future__ import annotations

import unittest
from unittest import mock

from backend.app.converters.ascii2unicode_adapter import ASCII2UnicodeAdapter
from backend.app.converters.encoding_detector import DetectionOutcome, EncodingDetector
from backend.app.converters.kle_adapter import KleAdapter
from backend.app.converters.schemas import CanonicalEncoding, InitializationStatus


class EncodingDetectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.kle = KleAdapter()
        self.ascii = ASCII2UnicodeAdapter()
        self.detector = EncodingDetector(converters=(self.kle, self.ascii))

    def test_non_ascii_hints_are_not_folded_into_supported_aliases(self) -> None:
        for hint in ("nudi\u2603", "\u212aanEng", "baraha\u2603"):
            with self.subTest(hint=hint):
                result = self.detector.detect("legacy", encoding_hint=hint)
                self.assertIs(result.outcome, DetectionOutcome.UNCERTAIN)
                self.assertIn("malformed_or_unrecognized_metadata", result.reason_codes)
                self.assertFalse(result.candidates)

    def test_empty_and_whitespace_are_preserved_exactly(self) -> None:
        for text in ("", " \t\r\n"):
            with self.subTest(text=repr(text)):
                result = self.detector.detect(text, font_metadata="Nudi 01 e")
                self.assertEqual(DetectionOutcome.PRESERVE, result.outcome)
                self.assertEqual(text, result.original_text)
                self.assertEqual((), result.candidates)

    def test_ordinary_ascii_english_and_unicode_kannada_are_preserved_not_certified(self) -> None:
        english = self.detector.detect("Quarterly report 2026")
        self.assertEqual(DetectionOutcome.PRESERVE, english.outcome)

        kannada_text = "ಕನ್ನಡ"
        kannada = self.detector.detect(kannada_text)
        self.assertEqual(DetectionOutcome.PRESERVE, kannada.outcome)
        self.assertEqual(kannada_text, kannada.original_text)
        evidence = next(item for item in kannada.evidence if item.code == "unicode_kannada_codepoints")
        self.assertIn("not validated", evidence.detail)

    def test_ascii_with_recognized_font_only_generates_a_candidate(self) -> None:
        text = "LegacyA"
        result = self.detector.detect(text, font_metadata={"font_name": "Nudi 01 e", "is_embedded": True})
        self.assertEqual(DetectionOutcome.CANDIDATE_GENERATION, result.outcome)
        self.assertEqual(text, result.original_text)
        self.assertEqual((CanonicalEncoding.NUDI,), tuple(item.encoding for item in result.candidates))
        self.assertEqual(("openkannada-kle-reference", "ascii2unicode-knconverter"), result.candidates[0].supported_by)

    def test_metadata_encoding_name_is_a_hint_and_baraha_alias_stays_ambiguous(self) -> None:
        metadata_hint = self.detector.detect("legacy", font_metadata={"encoding_name": "akruti"})
        self.assertEqual(DetectionOutcome.CANDIDATE_GENERATION, metadata_hint.outcome)
        self.assertEqual(CanonicalEncoding.AKRUTI, metadata_hint.candidates[0].encoding)

        baraha = self.detector.detect("legacy", font_metadata="Baraha Kannada")
        self.assertEqual(DetectionOutcome.UNCERTAIN, baraha.outcome)
        self.assertEqual(CanonicalEncoding.NUDI, baraha.candidates[0].encoding)
        self.assertTrue(baraha.font_matches[0].ambiguous)

        explicit_baraha = self.detector.detect("legacy", encoding_hint="baraha")
        self.assertEqual(DetectionOutcome.UNCERTAIN, explicit_baraha.outcome)
        self.assertEqual(CanonicalEncoding.NUDI, explicit_baraha.candidates[0].encoding)
        self.assertIn("baraha_alias_hint", tuple(item.code for item in explicit_baraha.evidence))

    def test_ascii_with_unknown_font_is_uncertain_not_defaulted_to_nudi(self) -> None:
        result = self.detector.detect("LegacyA", font_metadata="Mystery Kannada")
        self.assertEqual(DetectionOutcome.UNCERTAIN, result.outcome)
        self.assertEqual((), result.candidates)
        self.assertEqual("unknown_font_with_ascii_text", result.reason_codes[0])

    def test_ascii_or_cp1252_alone_does_not_create_a_candidate(self) -> None:
        self.assertEqual((), self.detector.detect("ordinary ASCII").candidates)
        extended = self.detector.detect("café")
        self.assertEqual(DetectionOutcome.UNKNOWN_LAYOUT, extended.outcome)
        self.assertEqual((), extended.candidates)
        self.assertTrue(extended.text_characteristics.cp1252_representable)

    def test_unicode_and_legacy_indicators_are_uncertain(self) -> None:
        result = self.detector.detect("ಕನ್ನಡ LegacyA", font_metadata="Nudi 01 e")
        self.assertEqual(DetectionOutcome.UNCERTAIN, result.outcome)
        self.assertEqual("mixed_unicode_and_legacy_indicators", result.reason_codes[0])
        self.assertTrue(result.text_characteristics.has_mixed_text_indicators)
        self.assertEqual(CanonicalEncoding.NUDI, result.candidates[0].encoding)

        mixed_without_font = self.detector.detect("ಕನ್ನಡ English")
        self.assertEqual(DetectionOutcome.UNCERTAIN, mixed_without_font.outcome)
        self.assertEqual((), mixed_without_font.candidates)

    def test_cp1252_representability_is_separate_from_extended_byte_detection(self) -> None:
        euro = self.detector.detect("Price €")
        trademark = self.detector.detect("Brand ™")
        smart_quotes = self.detector.detect("“quoted”")
        latin1 = self.detector.detect("café")
        for result in (euro, trademark, smart_quotes, latin1):
            self.assertTrue(result.text_characteristics.cp1252_representable)
        self.assertTrue(euro.text_characteristics.has_cp1252_extended)
        self.assertTrue(trademark.text_characteristics.has_cp1252_extended)
        self.assertTrue(smart_quotes.text_characteristics.has_cp1252_extended)
        self.assertFalse(latin1.text_characteristics.has_cp1252_extended)
        self.assertFalse(self.detector.detect("€").text_characteristics.has_mixed_text_indicators)

    def test_unicode_codepoints_do_not_create_cp1252_extended_detection(self) -> None:
        for text in ("é", "ÿ", "\u0080", "\u00a0"):
            with self.subTest(text=repr(text)):
                result = self.detector.detect(text)
                self.assertFalse(result.text_characteristics.has_cp1252_extended)

    def test_mixed_kannada_and_cp1252_extended_text_is_uncertain(self) -> None:
        result = self.detector.detect("ಕನ್ನಡ €", font_metadata="Nudi 01 e")
        self.assertEqual(DetectionOutcome.UNCERTAIN, result.outcome)
        self.assertTrue(result.text_characteristics.has_mixed_text_indicators)
        self.assertTrue(result.text_characteristics.has_cp1252_extended)

        for glyph in ("À", "£", "ß"):
            with self.subTest(glyph=glyph):
                result = self.detector.detect(f"ಕನ್ನಡ {glyph}")
                self.assertEqual(DetectionOutcome.UNCERTAIN, result.outcome)
                self.assertTrue(result.text_characteristics.has_cp1252_latin1_extended)
                self.assertTrue(result.text_characteristics.has_mixed_text_indicators)
                self.assertEqual((), result.candidates)

    def test_latin1_suspicious_sequence_requires_uncertain_routing_under_exclusions(self) -> None:
        suspicious = self.detector.detect("À£ß", font_metadata="Nudi Unicode")
        self.assertEqual(DetectionOutcome.UNCERTAIN, suspicious.outcome)
        self.assertTrue(suspicious.text_characteristics.has_cp1252_latin1_extended)
        self.assertTrue(suspicious.text_characteristics.has_suspicious_cp1252_glyph_sequence)
        self.assertIn(
            "suspicious_text_with_font_exclusion",
            suspicious.reason_codes,
        )

        ordinary_latin1 = self.detector.detect("café", font_metadata="Nudi Unicode")
        self.assertEqual(DetectionOutcome.PRESERVE, ordinary_latin1.outcome)

    def test_undefined_cp1252_characters_are_reported_separately(self) -> None:
        for text in ("\u0081", "\u008d", "\u008f", "\u0090", "\u009d"):
            with self.subTest(text=repr(text)):
                result = self.detector.detect(text)
                self.assertFalse(result.text_characteristics.cp1252_representable)
                self.assertTrue(result.text_characteristics.has_undefined_cp1252_characters)
                self.assertFalse(result.text_characteristics.has_cp1252_extended)

    def test_layout_hint_with_incompatible_text_is_uncertain_and_retains_hint(self) -> None:
        result = self.detector.detect("ಕನ್ನಡ", encoding_hint="nudi")
        self.assertEqual(DetectionOutcome.UNCERTAIN, result.outcome)
        self.assertEqual("text_incompatible_with_cp1252_adapters", result.reason_codes[0])
        self.assertEqual((CanonicalEncoding.NUDI,), tuple(item.encoding for item in result.candidates))
        self.assertIn("cp1252_incompatible_text", tuple(item.code for item in result.evidence))
        self.assertEqual("ಕನ್ನಡ", result.original_text)

    def test_malformed_font_result_is_uncertain_for_ascii_text(self) -> None:
        result = self.detector.detect("LegacyA", font_metadata="ABCDE+Nudi 01 e")
        self.assertEqual(DetectionOutcome.UNCERTAIN, result.outcome)
        self.assertEqual("malformed_font_metadata", result.reason_codes[0])
        self.assertEqual("LegacyA", result.original_text)
        self.assertEqual("malformed", result.font_matches[0].status.value)

    def test_unicode_and_non_kannada_exclusions_preserve_only_safe_text(self) -> None:
        unicode_font = self.detector.detect("ಕನ್ನಡ", font_metadata="Nudi Unicode")
        self.assertEqual(DetectionOutcome.PRESERVE, unicode_font.outcome)

        non_kannada = self.detector.detect("Text 2026", font_metadata="BRH Devanagari")
        self.assertEqual(DetectionOutcome.PRESERVE, non_kannada.outcome)

        contradictory = self.detector.detect("ಕನ್ನಡ", font_metadata="BRH Devanagari")
        self.assertEqual(DetectionOutcome.UNCERTAIN, contradictory.outcome)

        suspicious = self.detector.detect("\u0081", font_metadata="Nudi Unicode")
        self.assertEqual(DetectionOutcome.UNCERTAIN, suspicious.outcome)

    def test_conflicting_explicit_and_metadata_hints_remain_unresolved(self) -> None:
        result = self.detector.detect("legacy", encoding_hint="akruti", metadata_encoding_hint="nudi")
        self.assertEqual(DetectionOutcome.UNCERTAIN, result.outcome)
        self.assertEqual(
            (CanonicalEncoding.NUDI, CanonicalEncoding.AKRUTI),
            tuple(item.encoding for item in result.candidates),
        )

    def test_conflicting_font_metadata_is_not_silently_precedenced(self) -> None:
        result = self.detector.detect(
            "legacy",
            font_metadata={"font_name": "Nudi 01 e", "base_font": "AkrutiKndPadma"},
        )
        self.assertEqual(DetectionOutcome.UNCERTAIN, result.outcome)
        self.assertEqual(
            (CanonicalEncoding.NUDI, CanonicalEncoding.AKRUTI),
            tuple(item.encoding for item in result.candidates),
        )

    def test_unsupported_layout_stays_out_of_candidates(self) -> None:
        result = self.detector.detect("legacy text", font_metadata="Shree-Kan-0851")
        self.assertEqual(DetectionOutcome.UNSUPPORTED_LAYOUT, result.outcome)
        self.assertEqual((), result.candidates)
        unicode_text = self.detector.detect("ಕನ್ನಡ", font_metadata="Shree-Kan-0851")
        self.assertEqual(DetectionOutcome.UNCERTAIN, unicode_text.outcome)

    def test_bad_metadata_and_hints_are_uncertain(self) -> None:
        malformed_metadata = self.detector.detect("abc", font_metadata=17)
        self.assertEqual(DetectionOutcome.UNCERTAIN, malformed_metadata.outcome)
        invalid_hint = self.detector.detect("abc", encoding_hint="custom-unknown-layout")
        self.assertEqual(DetectionOutcome.UNCERTAIN, invalid_hint.outcome)

    def test_candidate_order_is_deterministic_deduplicated_and_backend_support_is_capability_only(self) -> None:
        result = self.detector.detect("legacy", encoding_hint=("kan-eng", "nudi", "baraha", "nudi"))
        self.assertEqual(DetectionOutcome.UNCERTAIN, result.outcome)
        self.assertEqual(
            (CanonicalEncoding.NUDI, CanonicalEncoding.KAN_ENG),
            tuple(item.encoding for item in result.candidates),
        )
        self.assertEqual(("openkannada-kle-reference", "ascii2unicode-knconverter"), result.candidates[0].supported_by)
        self.assertEqual(("openkannada-kle-reference",), result.candidates[1].supported_by)
        self.assertEqual(InitializationStatus.UNINITIALIZED, self.kle.initialization_result.status)
        self.assertEqual(InitializationStatus.UNINITIALIZED, self.ascii.initialization_result.status)
        self.assertEqual(
            {CanonicalEncoding.NUDI, CanonicalEncoding.AKRUTI, CanonicalEncoding.SHREE_LIPI,
             CanonicalEncoding.NUDI_B, CanonicalEncoding.KAN_ENG},
            set(result.backend_capabilities[0].supported_encodings),
        )

    def test_detection_never_initializes_or_executes_backends(self) -> None:
        with (
            mock.patch.object(self.kle, "initialize", side_effect=AssertionError("unexpected initialize")),
            mock.patch.object(self.kle, "convert", side_effect=AssertionError("unexpected convert")),
            mock.patch.object(self.ascii, "initialize", side_effect=AssertionError("unexpected initialize")),
            mock.patch.object(self.ascii, "convert", side_effect=AssertionError("unexpected convert")),
        ):
            result = self.detector.detect("legacy", font_metadata="Nudi 01 e")
        self.assertEqual(DetectionOutcome.CANDIDATE_GENERATION, result.outcome)

    def test_invalid_text_type_is_structured(self) -> None:
        result = self.detector.detect(b"not text")
        self.assertEqual(DetectionOutcome.INVALID_INPUT, result.outcome)
        self.assertEqual(("invalid_text_type",), result.reason_codes)


if __name__ == "__main__":
    unittest.main()
