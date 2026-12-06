"""Opt-in integration tests for the verified local ASCII2Unicode bundle."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

from backend.app.converters.ascii2unicode_adapter import ASCII2UnicodeAdapter
from backend.app.converters.ascii2unicode_integrity import verify_ascii2unicode_bundle
from backend.app.converters.schemas import (
    AdapterConversionStatus,
    ConverterRequest,
    InitializationStatus,
)


_INTEGRATION_ENABLED = os.environ.get("ASCII2UNICODE_INTEGRATION_TESTS") == "1"


@unittest.skipUnless(
    _INTEGRATION_ENABLED,
    "set ASCII2UNICODE_INTEGRATION_TESTS=1 to run verified-bundle checks",
)
class ASCII2UnicodeAdapterIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        root_value = os.environ.get("ASCII2UNICODE_ROOT")
        if not root_value:
            raise AssertionError("ASCII2UNICODE_ROOT must point to the authorized pinned bundle")
        root = Path(root_value)
        verify_ascii2unicode_bundle(root)
        cls.adapter = ASCII2UnicodeAdapter(
            enabled=True,
            bundle_root=root,
            python_executable=Path(sys.executable),
        )
        cls.initialization = cls.adapter.initialize()
        if cls.initialization.status is not InitializationStatus.READY:
            raise AssertionError(f"ASCII2Unicode initialization failed: {cls.initialization.error}")

    def test_empty_input(self) -> None:
        result = self.adapter.convert(ConverterRequest("", "nudi"))
        self.assertEqual(AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE, result.status)
        self.assertEqual("", result.recovered_text)

    def test_permitted_synthetic_nudi_mapping_tokens(self) -> None:
        """Pinned mapping-derived regression tokens, not independent ground truth."""
        cases = (("PÀ", "ಕ"), ("PÁ", "ಕಾ"), ("£À", "ನ"))
        for source, expected in cases:
            with self.subTest(source=source):
                result = self.adapter.convert(ConverterRequest(source, "nudi"))
                self.assertEqual(AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE, result.status)
                self.assertEqual(expected, result.recovered_text)
                self.assertEqual(source, result.original_text)

    def test_ascii_boundary_and_terminal_newline(self) -> None:
        source = "0123456789,.-!?"
        result = self.adapter.convert(ConverterRequest(source, "nudi"))
        self.assertEqual(AdapterConversionStatus.SUCCESS_DIAGNOSTICS_UNAVAILABLE, result.status)
        self.assertEqual(source, result.recovered_text)
        self.assertEqual(source, result.original_text)
        self.assertTrue(
            any(
                warning.code in {
                    "ascii2unicode_terminal_crlf_removed",
                    "ascii2unicode_terminal_lf_removed",
                }
                for warning in result.warnings
            )
        )

    def test_whitespace_is_not_adapter_trimmed_and_english_risk_is_visible(self) -> None:
        whitespace = self.adapter.convert(ConverterRequest(" PÀ ", "nudi"))
        self.assertEqual(" PÀ ", whitespace.original_text)
        self.assertEqual("ಕ", whitespace.recovered_text)
        self.assertTrue(
            any(warning.code == "ascii2unicode_strips_line_edge_whitespace" for warning in whitespace.warnings)
        )

        english = self.adapter.convert(ConverterRequest("CAT", "nudi"))
        self.assertEqual("ಅಂಖಿ", english.recovered_text)
        self.assertTrue(
            any(warning.code == "ascii2unicode_may_transform_english" for warning in english.warnings)
        )


if __name__ == "__main__":
    unittest.main()
