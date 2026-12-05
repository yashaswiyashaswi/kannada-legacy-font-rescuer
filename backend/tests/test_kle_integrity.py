"""Deterministic tests for pinned KLE bundle verification."""

from __future__ import annotations

import json
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from backend.app.converters import kle_integrity


class KleIntegrityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.contents = {
            relative: f"test bytes for {relative}".encode("utf-8")
            for relative in kle_integrity.EXPECTED_PATHS
        }
        self.manifest = self._manifest()
        self.manifest_bytes = json.dumps(self.manifest, separators=(",", ":")).encode("utf-8")
        (self.root / "download-manifest.json").write_bytes(self.manifest_bytes)
        for relative, content in self.contents.items():
            path = self.root.joinpath(*relative.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        self.hash_patch = mock.patch.object(
            kle_integrity,
            "MANIFEST_SHA256",
            kle_integrity.sha256(self.manifest_bytes),
        )
        self.hash_patch.start()
        self.addCleanup(self.hash_patch.stop)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _manifest(self) -> list[dict[str, object]]:
        records = []
        for relative, content in self.contents.items():
            blob = kle_integrity.git_blob_sha1(content)
            records.append(
                {
                    "path": relative,
                    "source_url": kle_integrity.PINNED_RAW_PREFIX + relative,
                    "size_bytes": len(content),
                    "sha256": kle_integrity.sha256(content),
                    "github_blob_sha": blob,
                    "calculated_git_blob_sha": blob,
                    "blob_match": True,
                }
            )
        return records

    def test_verifies_exact_23_file_snapshot(self) -> None:
        bundle = kle_integrity.verify_bundle(self.root)
        self.assertEqual(23, len(bundle.records))
        self.assertEqual(23, bundle.integrity["files_verified"])
        self.assertEqual(self.contents, dict(bundle.files))

    def test_manifest_hash_mismatch_is_rejected(self) -> None:
        with mock.patch.object(kle_integrity, "MANIFEST_SHA256", "0" * 64):
            with self.assertRaises(kle_integrity.IntegrityVerificationError) as raised:
                kle_integrity.verify_bundle(self.root)
        self.assertEqual("manifest_hash_mismatch", raised.exception.code)

    def test_file_tampering_is_rejected(self) -> None:
        (self.root / "reference" / "kle.py").write_bytes(b"tampered")
        with self.assertRaises(kle_integrity.IntegrityVerificationError) as raised:
            kle_integrity.verify_bundle(self.root)
        self.assertEqual("file_size_mismatch", raised.exception.code)

    def test_unsafe_relative_path_is_rejected(self) -> None:
        with self.assertRaises(kle_integrity.IntegrityVerificationError) as raised:
            kle_integrity._safe_relative_path(self.root, "../outside")
        self.assertEqual("unsafe_manifest_path", raised.exception.code)

    def test_reparse_path_is_rejected(self) -> None:
        error = kle_integrity.IntegrityVerificationError(
            "reparse_point_rejected",
            "synthetic reparse point",
        )
        with mock.patch.object(kle_integrity, "_assert_no_reparse_components", side_effect=error):
            with self.assertRaises(kle_integrity.IntegrityVerificationError) as raised:
                kle_integrity.verify_bundle(self.root)
        self.assertEqual("reparse_point_rejected", raised.exception.code)

    def test_windows_reparse_attribute_is_rejected(self) -> None:
        with mock.patch.object(
            Path,
            "lstat",
            return_value=SimpleNamespace(
                st_mode=stat.S_IFDIR,
                st_file_attributes=kle_integrity._FILE_ATTRIBUTE_REPARSE_POINT,
            ),
        ):
            with self.assertRaises(kle_integrity.IntegrityVerificationError) as raised:
                kle_integrity._assert_not_reparse(Path("bundle"))
        self.assertEqual("reparse_point_rejected", raised.exception.code)

    def test_missing_root_is_reported_as_unavailable(self) -> None:
        with self.assertRaises(kle_integrity.IntegrityVerificationError) as raised:
            kle_integrity.verify_bundle(self.root / "missing")
        self.assertEqual("bundle_path_unavailable", raised.exception.code)

    def test_mapped_network_root_is_rejected(self) -> None:
        with mock.patch.object(kle_integrity, "_windows_drive_type", return_value=4):
            with self.assertRaises(kle_integrity.IntegrityVerificationError) as raised:
                kle_integrity.verify_bundle(self.root)
        self.assertEqual("network_bundle_rejected", raised.exception.code)

    def test_unknown_drive_type_fails_closed(self) -> None:
        with mock.patch.object(kle_integrity, "_windows_drive_type", return_value=0):
            with self.assertRaises(kle_integrity.IntegrityVerificationError) as raised:
                kle_integrity.verify_bundle(self.root)
        self.assertEqual("network_drive_check_failed", raised.exception.code)


if __name__ == "__main__":
    unittest.main()
