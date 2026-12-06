"""Deterministic tests for pinned ASCII2Unicode bundle verification."""

from __future__ import annotations

import stat
import tempfile
import unittest
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from unittest import mock

from backend.app.converters import ascii2unicode_integrity as integrity


class ASCII2UnicodeIntegrityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.contents = {
            "knconverter": b"synthetic script bytes",
            "COPYING": b"synthetic license bytes",
            "README.md": b"synthetic readme bytes",
        }
        self.pins = {
            name: {
                "size_bytes": len(data),
                "sha256": integrity.sha256(data),
                "git_blob_sha1": integrity.git_blob_sha1(data),
            }
            for name, data in self.contents.items()
        }
        for name, data in self.contents.items():
            (self.root / name).write_bytes(data)
        self.pins_patch = mock.patch.object(integrity, "PINNED_FILES", MappingProxyType(self.pins))
        self.pins_patch.start()
        self.addCleanup(self.pins_patch.stop)

    def test_verifies_three_files_and_returns_immutable_byte_snapshot(self) -> None:
        bundle = integrity.verify_ascii2unicode_bundle(self.root)
        self.assertEqual(self.contents, dict(bundle.files))
        self.assertEqual({"knconverter", "COPYING", "README.md"}, {record.path for record in bundle.records})
        with self.assertRaises(TypeError):
            bundle.files["knconverter"] = b"changed"

    def test_size_hash_and_git_blob_mismatches_are_rejected(self) -> None:
        for field, value, expected_code in (
            ("size_bytes", 0, "file_size_mismatch"),
            ("sha256", "0" * 64, "file_hash_mismatch"),
            ("git_blob_sha1", "0" * 40, "git_blob_mismatch"),
        ):
            with self.subTest(field=field):
                pins = {name: dict(pin) for name, pin in self.pins.items()}
                pins["knconverter"][field] = value
                with mock.patch.object(integrity, "PINNED_FILES", pins):
                    with self.assertRaises(integrity.IntegrityVerificationError) as raised:
                        integrity.verify_ascii2unicode_bundle(self.root)
                self.assertEqual(expected_code, raised.exception.code)

    def test_oversized_file_is_rejected_before_full_read(self) -> None:
        pins = {name: dict(pin) for name, pin in self.pins.items()}
        pins["knconverter"]["size_bytes"] = 1
        with mock.patch.object(integrity, "PINNED_FILES", pins):
            with self.assertRaises(integrity.IntegrityVerificationError) as raised:
                integrity.verify_ascii2unicode_bundle(self.root)
        self.assertEqual("file_size_mismatch", raised.exception.code)

    def test_unsafe_pinned_relative_path_is_rejected(self) -> None:
        with mock.patch.object(
            integrity,
            "PINNED_FILES",
            {"../outside": {"size_bytes": 1, "sha256": "0", "git_blob_sha1": "0"}},
        ):
            with self.assertRaises(integrity.IntegrityVerificationError) as raised:
                integrity.verify_ascii2unicode_bundle(self.root)
        self.assertEqual("unsafe_bundle_path", raised.exception.code)

    def test_relative_root_is_rejected(self) -> None:
        with self.assertRaises(integrity.IntegrityVerificationError) as raised:
            integrity.verify_ascii2unicode_bundle(Path("."))
        self.assertEqual("bundle_root_not_absolute", raised.exception.code)

    def test_parent_traversal_component_is_rejected_before_normalization(self) -> None:
        supplied_root = self.root / "child" / ".."
        with self.assertRaises(integrity.IntegrityVerificationError) as raised:
            integrity.verify_ascii2unicode_bundle(supplied_root)
        self.assertEqual("unsafe_bundle_root", raised.exception.code)

    def test_missing_root_is_reported_as_unavailable(self) -> None:
        with self.assertRaises(integrity.IntegrityVerificationError) as raised:
            integrity.verify_ascii2unicode_bundle(self.root / "missing")
        self.assertEqual("bundle_path_unavailable", raised.exception.code)

    def test_network_drive_is_rejected(self) -> None:
        with mock.patch.object(integrity, "_windows_drive_type", return_value=4):
            with self.assertRaises(integrity.IntegrityVerificationError) as raised:
                integrity.verify_ascii2unicode_bundle(self.root)
        self.assertEqual("network_bundle_rejected", raised.exception.code)

    def test_symbolic_link_and_reparse_attributes_are_rejected(self) -> None:
        cases = (
            SimpleNamespace(st_mode=stat.S_IFLNK, st_file_attributes=0),
            SimpleNamespace(
                st_mode=stat.S_IFREG,
                st_file_attributes=integrity._FILE_ATTRIBUTE_REPARSE_POINT,
            ),
        )
        for fake_info in cases:
            with self.subTest(mode=fake_info.st_mode, attributes=fake_info.st_file_attributes):
                with mock.patch.object(Path, "lstat", return_value=fake_info):
                    with self.assertRaises(integrity.IntegrityVerificationError) as raised:
                        integrity._assert_not_reparse(self.root / "knconverter")
                self.assertEqual("reparse_point_rejected", raised.exception.code)

    def test_unsafe_repository_local_bundle_is_rejected(self) -> None:
        repository_root = Path(integrity.__file__).resolve().parents[3]
        with self.assertRaises(integrity.IntegrityVerificationError) as raised:
            integrity.verify_ascii2unicode_bundle(repository_root)
        self.assertEqual("bundle_inside_repository", raised.exception.code)


if __name__ == "__main__":
    unittest.main()
