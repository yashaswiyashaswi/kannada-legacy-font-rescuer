"""Synthetic, deterministic tests for evidence-backed font-name lookup."""

from __future__ import annotations

import unittest

from backend.app.converters.font_registry import (
    FontMatchStatus,
    FontRegistry,
    SubsetPrefixStatus,
)
from backend.app.converters.schemas import CanonicalEncoding


class FontRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = FontRegistry()

    def test_verified_representative_patterns_cover_all_supported_layouts(self) -> None:
        cases = (
            ("Nudi 01 e", CanonicalEncoding.NUDI),
            ("BRH Kannada", CanonicalEncoding.NUDI),
            ("AkrutiKndPadma", CanonicalEncoding.AKRUTI),
            ("Shree-Kan-0850", CanonicalEncoding.SHREE_LIPI),
            ("NudiB-Akshar", CanonicalEncoding.NUDI_B),
            ("Kan-EngPraja", CanonicalEncoding.KAN_ENG),
        )
        for name, layout in cases:
            with self.subTest(name=name):
                result = self.registry.lookup(name)
                self.assertEqual(FontMatchStatus.MATCHED, result.status)
                self.assertEqual(layout, result.layout_hint)
                self.assertTrue(result.matched_rule)
                self.assertIn("CONVERTER_RESEARCH.md", result.evidence_source)

    def test_pdf_subset_prefix_is_removed_only_when_exactly_six_uppercase_letters(self) -> None:
        valid = self.registry.lookup("ABCDEF+Nudi 01 e")
        self.assertEqual("ABCDEF+Nudi 01 e", valid.original_font_name)
        self.assertEqual("ABCDEF", valid.subset_prefix)
        self.assertEqual(SubsetPrefixStatus.STRIPPED, valid.subset_prefix_status)
        self.assertEqual(CanonicalEncoding.NUDI, valid.layout_hint)

        for malformed in ("ABCDE+Nudi 01 e", "abcdef+Nudi 01 e", "ABCDEFG+Nudi 01 e", "ABC123+Nudi 01 e"):
            with self.subTest(name=malformed):
                result = self.registry.lookup(malformed)
                self.assertEqual(FontMatchStatus.MALFORMED, result.status)
                self.assertEqual(SubsetPrefixStatus.MALFORMED, result.subset_prefix_status)
                self.assertIsNone(result.layout_hint)

    def test_case_and_separator_normalization_preserves_raw_name(self) -> None:
        result = self.registry.lookup("nUdI__01---E")
        self.assertEqual("nUdI__01---E", result.original_font_name)
        self.assertEqual("nudi01e", result.normalized_name)
        self.assertEqual(CanonicalEncoding.NUDI, result.layout_hint)
        self.assertEqual(CanonicalEncoding.KAN_ENG, self.registry.lookup("kan-engpraja").layout_hint)

    def test_brh_lowercase_and_separators_match_immediate_prefix_only(self) -> None:
        for name in ("BRH Kannada", "BRH-Kannada", "brh kannada", "brh-kannada", "brhKannada"):
            with self.subTest(name=name):
                result = self.registry.lookup(name)
                self.assertEqual(FontMatchStatus.MATCHED, result.status)
                self.assertEqual(CanonicalEncoding.NUDI, result.layout_hint)
        for name in ("BRHythmic", "brhythmic", "BRHym"):
            with self.subTest(name=name):
                self.assertEqual(FontMatchStatus.UNKNOWN, self.registry.lookup(name).status)

    def test_baraha_is_only_an_ambiguous_nudi_alias(self) -> None:
        result = self.registry.lookup("Baraha Kannada")
        self.assertEqual(CanonicalEncoding.NUDI, result.layout_hint)
        self.assertTrue(result.ambiguous)
        self.assertEqual("baraha_layout_alias", result.matched_rule)

    def test_non_kannada_brh_and_unicode_names_are_excluded_before_legacy_rules(self) -> None:
        non_kannada = self.registry.lookup("BRH Devanagari")
        self.assertEqual(FontMatchStatus.EXCLUDED_NON_KANNADA, non_kannada.status)
        self.assertIsNone(non_kannada.layout_hint)

        unicode_font = self.registry.lookup("Nudi Unicode")
        self.assertEqual(FontMatchStatus.EXCLUDED_UNICODE, unicode_font.status)
        self.assertIsNone(unicode_font.layout_hint)
        self.assertEqual(
            FontMatchStatus.EXCLUDED_UNICODE,
            self.registry.lookup("ArialUnicodeMS").status,
        )
        self.assertEqual(
            FontMatchStatus.EXCLUDED_UNICODE,
            self.registry.lookup("arialunicodems").status,
        )
        self.assertEqual(FontMatchStatus.UNKNOWN, self.registry.lookup("Noto Sans Kannada").status)

    def test_shree_lipi_unsupported_and_unfamiliar_akruti_names_are_not_promoted(self) -> None:
        self.assertEqual(
            CanonicalEncoding.SHREE_LIPI,
            self.registry.lookup("Shree-Kan-0850abc").layout_hint,
        )
        unsupported_shree = self.registry.lookup("Shree-Kan-0851")
        self.assertEqual(FontMatchStatus.UNSUPPORTED_LAYOUT, unsupported_shree.status)
        self.assertTrue(unsupported_shree.legacy_font_indicated)
        self.assertIsNone(unsupported_shree.layout_hint)
        self.assertEqual(
            FontMatchStatus.UNSUPPORTED_LAYOUT,
            self.registry.lookup("Shree-Kan-08500").status,
        )

        self.assertEqual(FontMatchStatus.UNKNOWN, self.registry.lookup("AkrutiKndPadmini").status)
        self.assertEqual(FontMatchStatus.UNKNOWN, self.registry.lookup("AkrutiSomethingElse").status)

    def test_matching_is_anchored_and_does_not_use_broad_substrings(self) -> None:
        for unrelated in (
            "NotNudi 01 e",
            "Nudixty",
            "Font BRHythmic",
            "KanEngagement",
            "KanEngagement-Regular",
            "KanEngagement Bold",
            "KanEngPraja",
            "CustomNonunicodeFont",
            "NudiAksharNonunicode",
        ):
            with self.subTest(name=unrelated):
                self.assertEqual(FontMatchStatus.UNKNOWN, self.registry.lookup(unrelated).status)

    def test_missing_empty_and_malformed_metadata_are_safe(self) -> None:
        self.assertEqual(FontMatchStatus.MISSING, self.registry.lookup(None).status)
        self.assertEqual(FontMatchStatus.EMPTY, self.registry.lookup(" \t").status)
        malformed = self.registry.lookup({"font_name": "Nudi 01 e"})
        self.assertEqual(FontMatchStatus.MALFORMED, malformed.status)
        self.assertEqual("dict", malformed.metadata_type)
        self.assertEqual(FontMatchStatus.UNKNOWN, self.registry.lookup("unfamiliar").status)


if __name__ == "__main__":
    unittest.main()
