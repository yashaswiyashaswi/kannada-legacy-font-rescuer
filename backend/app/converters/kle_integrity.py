"""Pinned Open Kannada reference-bundle verification."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Mapping


PINNED_REVISION = "bcbf7d9c74b900498c5856691a61f32feaf23b71"
PINNED_RAW_PREFIX = (
    "https://raw.githubusercontent.com/openkannada/legacy-encodings/"
    f"{PINNED_REVISION}/"
)
MANIFEST_SHA256 = "40ac42d1c28dd0ef5da950c4e995e2abfd6d725abe43ad9c2696280b0a170b43"
EXPECTED_PATHS = frozenset(
    {
        "reference/kle.py",
        "reference/adapter.py",
        "tables/layouts.json",
        "tables/fonts.json",
        "tables/json/nudi.json",
        "tables/json/akruti.json",
        "tables/json/shree-lipi.json",
        "tables/json/nudi-b.json",
        "tables/json/kan-eng.json",
        "LICENSE-MIT",
        "LICENSE-APACHE",
        "LICENSES/MIT.txt",
        "LICENSES/Apache-2.0.txt",
        "LICENSES/LicenseRef-Excerpts.txt",
        "NOTICE.md",
        "REUSE.toml",
        "conformance/cases/SOURCE.json",
        "conformance/cases/shree-lipi.tsv",
        "conformance/cases/kan-eng.tsv",
        "conformance/edge-cases.tsv",
        "conformance/cases/nudi.tsv",
        "conformance/cases/akruti.tsv",
        "conformance/cases/nudi-b.tsv",
    }
)
CANONICAL_LAYOUTS = ("nudi", "akruti", "shree-lipi", "nudi-b", "kan-eng")
RUNTIME_PATHS = frozenset(
    {
        "reference/kle.py",
        "tables/layouts.json",
        "tables/json/nudi.json",
        "tables/json/akruti.json",
        "tables/json/shree-lipi.json",
        "tables/json/nudi-b.json",
        "tables/json/kan-eng.json",
    }
)
_FILE_ATTRIBUTE_REPARSE_POINT = 0x0400


class IntegrityVerificationError(Exception):
    """A pinned bundle could not be established as an exact trusted snapshot."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class VerifiedFile:
    path: str
    size_bytes: int
    sha256: str
    git_blob_sha1: str
    verified: bool = True


@dataclass(frozen=True, slots=True)
class VerifiedBundle:
    root: Path
    files: Mapping[str, bytes]
    records: tuple[VerifiedFile, ...]
    manifest_sha256: str
    pinned_revision: str = PINNED_REVISION

    @property
    def integrity(self) -> dict[str, object]:
        return {
            "manifest_sha256": self.manifest_sha256,
            "pinned_revision": self.pinned_revision,
            "files_verified": len(self.records),
            "all_sha256_and_git_blob_checks_passed": True,
        }

    def manifest_records(self) -> list[dict[str, object]]:
        return [
            {
                "path": item.path,
                "size_bytes": item.size_bytes,
                "sha256": item.sha256,
                "git_blob_sha1": item.git_blob_sha1,
                "verified": item.verified,
            }
            for item in self.records
        ]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_blob_sha1(data: bytes) -> str:
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


def _identity(info: os.stat_result) -> tuple[int, int]:
    return info.st_dev, info.st_ino


def _windows_drive_type(root: Path) -> int | None:
    if os.name != "nt" or not root.drive:
        return None
    try:
        get_drive_type = ctypes.windll.kernel32.GetDriveTypeW
        get_drive_type.argtypes = [ctypes.c_wchar_p]
        get_drive_type.restype = ctypes.c_uint
        return get_drive_type(root.anchor)
    except (AttributeError, OSError) as exc:
        raise IntegrityVerificationError(
            "network_drive_check_failed",
            f"cannot establish whether bundle drive is local: {root.anchor}",
        ) from exc


def _assert_not_reparse(path: Path) -> os.stat_result:
    try:
        info = path.lstat()
    except OSError as exc:
        raise IntegrityVerificationError(
            "bundle_path_unavailable",
            f"cannot inspect bundle path {path}: {exc}",
        ) from exc
    attributes = getattr(info, "st_file_attributes", 0)
    if stat.S_ISLNK(info.st_mode) or attributes & _FILE_ATTRIBUTE_REPARSE_POINT:
        raise IntegrityVerificationError(
            "reparse_point_rejected",
            f"symbolic links and Windows reparse points are not allowed in the bundle: {path}",
        )
    return info


def _assert_no_reparse_components(path: Path) -> None:
    for component in reversed((*path.parents, path)):
        _assert_not_reparse(component)


def _read_regular_file(path: Path, *, max_bytes: int | None = None) -> bytes:
    before = _assert_not_reparse(path)
    if not stat.S_ISREG(before.st_mode):
        raise IntegrityVerificationError("not_a_regular_file", f"bundle entry is not a regular file: {path}")

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise IntegrityVerificationError(
            "bundle_file_unavailable",
            f"cannot open bundle file {path}: {exc}",
        ) from exc

    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or _identity(before) != _identity(opened):
            raise IntegrityVerificationError(
                "bundle_file_changed",
                f"bundle file changed while being opened: {path}",
            )
        attributes = getattr(opened, "st_file_attributes", 0)
        if attributes & _FILE_ATTRIBUTE_REPARSE_POINT:
            raise IntegrityVerificationError(
                "reparse_point_rejected",
                f"opened bundle file is a Windows reparse point: {path}",
            )
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            data = stream.read() if max_bytes is None else stream.read(max_bytes + 1)
        if max_bytes is not None and len(data) > max_bytes:
            raise IntegrityVerificationError("file_size_limit", "verified file exceeds its size bound")
        after = _assert_not_reparse(path)
        if _identity(opened) != _identity(after):
            raise IntegrityVerificationError(
                "bundle_file_changed",
                f"bundle file changed while being read: {path}",
            )
        return data
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _safe_relative_path(root: Path, relative_path: str) -> Path:
    parsed = PurePosixPath(relative_path)
    if (
        parsed.is_absolute()
        or "\\" in relative_path
        or ":" in relative_path
        or any(part in ("", ".", "..") for part in parsed.parts)
    ):
        raise IntegrityVerificationError("unsafe_manifest_path", f"unsafe path in manifest: {relative_path!r}")
    path = root.joinpath(*parsed.parts)
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise IntegrityVerificationError(
            "unsafe_manifest_path",
            f"manifest path escapes the configured directory: {relative_path}",
        ) from exc
    _assert_no_reparse_components(path)
    return path


def verify_bundle(root: Path) -> VerifiedBundle:
    """Verify all 23 pinned files and retain their verified byte snapshot."""
    bundle_root = Path(os.path.abspath(os.fspath(root)))
    if bundle_root.drive.startswith("\\\\"):
        raise IntegrityVerificationError("network_bundle_rejected", "network bundle roots are not supported")
    drive_type = _windows_drive_type(bundle_root)
    if drive_type == 4:
        raise IntegrityVerificationError("network_bundle_rejected", "mapped network bundle roots are not supported")
    if drive_type is not None and drive_type not in (2, 3, 5, 6):
        raise IntegrityVerificationError(
            "network_drive_check_failed",
            f"cannot establish that bundle drive is local: {bundle_root.anchor}",
        )
    _assert_no_reparse_components(bundle_root)
    root_info = bundle_root.stat()
    if not stat.S_ISDIR(root_info.st_mode):
        raise IntegrityVerificationError("bundle_unavailable", f"bundle root is not a directory: {bundle_root}")

    manifest_path = bundle_root / "download-manifest.json"
    try:
        manifest_bytes = _read_regular_file(manifest_path)
    except IntegrityVerificationError as exc:
        if exc.code == "bundle_file_unavailable":
            raise IntegrityVerificationError(
                "bundle_manifest_unavailable",
                f"pinned integrity manifest is unavailable: {manifest_path}",
            ) from exc
        raise
    actual_manifest_hash = sha256(manifest_bytes)
    if actual_manifest_hash != MANIFEST_SHA256:
        raise IntegrityVerificationError(
            "manifest_hash_mismatch",
            "download-manifest.json does not match the reviewed manifest "
            f"(expected SHA-256 {MANIFEST_SHA256}, got {actual_manifest_hash})",
        )

    try:
        manifest = json.loads(manifest_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IntegrityVerificationError("invalid_manifest", f"invalid download manifest JSON: {exc}") from exc
    if not isinstance(manifest, list) or len(manifest) != len(EXPECTED_PATHS):
        raise IntegrityVerificationError(
            "invalid_manifest",
            f"expected exactly {len(EXPECTED_PATHS)} manifest records",
        )

    records: list[VerifiedFile] = []
    files: dict[str, bytes] = {}
    seen_paths: set[str] = set()
    for entry in manifest:
        if not isinstance(entry, dict):
            raise IntegrityVerificationError("invalid_manifest", "manifest records must be JSON objects")
        relative_path = entry.get("path")
        if not isinstance(relative_path, str) or relative_path in seen_paths:
            raise IntegrityVerificationError(
                "invalid_manifest",
                f"invalid or duplicate manifest path: {relative_path!r}",
            )
        seen_paths.add(relative_path)
        if relative_path not in EXPECTED_PATHS:
            raise IntegrityVerificationError(
                "unexpected_manifest_path",
                f"unexpected manifest path: {relative_path}",
            )
        expected_url = PINNED_RAW_PREFIX + relative_path
        if entry.get("source_url") != expected_url:
            raise IntegrityVerificationError(
                "unpinned_source_url",
                f"source URL is not pinned to {PINNED_REVISION}: {relative_path}",
            )

        path = _safe_relative_path(bundle_root, relative_path)
        data = _read_regular_file(path)
        actual_git_blob = git_blob_sha1(data)
        expected_size = entry.get("size_bytes")
        expected_sha256 = entry.get("sha256")
        expected_blob = entry.get("github_blob_sha")
        recorded_blob = entry.get("calculated_git_blob_sha")
        if type(expected_size) is not int or len(data) != expected_size:
            raise IntegrityVerificationError("file_size_mismatch", f"size mismatch for {relative_path}")
        if not isinstance(expected_sha256, str) or sha256(data) != expected_sha256:
            raise IntegrityVerificationError("file_hash_mismatch", f"SHA-256 mismatch for {relative_path}")
        if actual_git_blob != expected_blob or actual_git_blob != recorded_blob:
            raise IntegrityVerificationError("git_blob_mismatch", f"Git blob ID mismatch for {relative_path}")
        if entry.get("blob_match") is not True:
            raise IntegrityVerificationError(
                "git_blob_mismatch",
                f"manifest records a failed Git blob comparison for {relative_path}",
            )

        records.append(
            VerifiedFile(
                path=relative_path,
                size_bytes=len(data),
                sha256=sha256(data),
                git_blob_sha1=actual_git_blob,
            )
        )
        files[relative_path] = data

    if seen_paths != EXPECTED_PATHS:
        missing = sorted(EXPECTED_PATHS - seen_paths)
        extra = sorted(seen_paths - EXPECTED_PATHS)
        raise IntegrityVerificationError(
            "manifest_path_set_mismatch",
            f"unexpected manifest paths; missing={missing}, extra={extra}",
        )
    if len(records) != 23:
        raise IntegrityVerificationError("manifest_path_set_mismatch", "pinned bundle must contain exactly 23 files")

    return VerifiedBundle(
        root=bundle_root,
        files=MappingProxyType(files),
        records=tuple(records),
        manifest_sha256=actual_manifest_hash,
    )
