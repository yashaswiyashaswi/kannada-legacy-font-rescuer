"""Pinned ASCII2Unicode source-bundle verification."""

from __future__ import annotations

import ctypes
import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Mapping


UPSTREAM_REPOSITORY = "https://github.com/aravindavk/ascii2unicode"
PINNED_REVISION = "6d53b9bae48c089bb9e5776b01c55b505005841f"
RAW_PREFIX = f"https://raw.githubusercontent.com/aravindavk/ascii2unicode/{PINNED_REVISION}/"
PINNED_FILES: Mapping[str, Mapping[str, int | str]] = MappingProxyType(
    {
        "knconverter": MappingProxyType(
            {
                "size_bytes": 17534,
                "git_blob_sha1": "76fbca7310ebfe935245fb0c93cfabc335f2aa09",
                "sha256": "94bb8421e0e3179ff2a51e11880dca4baace8f28aecb06914b6dc0d661834a7d",
            }
        ),
        "COPYING": MappingProxyType(
            {
                "size_bytes": 783,
                "git_blob_sha1": "dac6c108346c618faa145dbc1b09fb422fddc4f8",
                "sha256": "0dbaf6215e42f9f8ecd230b6f6897bf445cae20e6aeb29ef8fa038317ea0c472",
            }
        ),
        "README.md": MappingProxyType(
            {
                "size_bytes": 921,
                "git_blob_sha1": "38f843fce3dbcd4d330b61f87d9db5e95b08d58e",
                "sha256": "e8e519a2e4b3d590ecef5b5fcdfba404485bee722a524f2c22e2a9f9ff4aead6",
            }
        ),
    }
)

_FILE_ATTRIBUTE_REPARSE_POINT = 0x0400


class IntegrityVerificationError(Exception):
    """A pinned source bundle could not be verified."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class VerifiedFile:
    path: str
    size_bytes: int
    sha256: str
    git_blob_sha1: str


@dataclass(frozen=True, slots=True)
class VerifiedAscii2UnicodeBundle:
    root: Path
    files: Mapping[str, bytes]
    records: tuple[VerifiedFile, ...]
    pinned_revision: str = PINNED_REVISION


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
            f"symbolic links and Windows reparse points are not allowed: {path}",
        )
    return info


def _assert_no_reparse_components(path: Path) -> None:
    for component in reversed((*path.parents, path)):
        _assert_not_reparse(component)


def _safe_relative_path(root: Path, relative_path: str) -> Path:
    parsed = PurePosixPath(relative_path)
    if (
        not relative_path
        or parsed.is_absolute()
        or "\\" in relative_path
        or ":" in relative_path
        or any(part in ("", ".", "..") for part in parsed.parts)
    ):
        raise IntegrityVerificationError("unsafe_bundle_path", f"unsafe pinned path: {relative_path!r}")
    path = root.joinpath(*parsed.parts)
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise IntegrityVerificationError("unsafe_bundle_path", "pinned path escapes the bundle root") from exc
    _assert_no_reparse_components(path)
    return path


def _read_regular_file(path: Path, expected_size: int) -> bytes:
    before = _assert_not_reparse(path)
    if not stat.S_ISREG(before.st_mode):
        raise IntegrityVerificationError("not_a_regular_file", f"bundle entry is not a regular file: {path}")
    if before.st_size != expected_size:
        raise IntegrityVerificationError("file_size_mismatch", f"size mismatch for {path.name}")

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
            raise IntegrityVerificationError("bundle_file_changed", f"bundle file changed while opening: {path}")
        attributes = getattr(opened, "st_file_attributes", 0)
        if attributes & _FILE_ATTRIBUTE_REPARSE_POINT:
            raise IntegrityVerificationError("reparse_point_rejected", f"opened file is a reparse point: {path}")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            data = stream.read(expected_size + 1)
        after = _assert_not_reparse(path)
        if _identity(opened) != _identity(after):
            raise IntegrityVerificationError("bundle_file_changed", f"bundle file changed while reading: {path}")
        return data
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def verify_ascii2unicode_bundle(
    root: str | os.PathLike[str],
) -> VerifiedAscii2UnicodeBundle:
    """Verify all pinned files and retain the exact bytes for later execution."""
    supplied_root = Path(root)
    if not supplied_root.is_absolute():
        raise IntegrityVerificationError("bundle_root_not_absolute", "bundle root must be an absolute path")
    if ".." in supplied_root.parts:
        raise IntegrityVerificationError(
            "unsafe_bundle_root",
            "bundle root must not contain parent-directory traversal components",
        )
    bundle_root = Path(os.path.abspath(os.fspath(supplied_root)))
    if bundle_root.drive.startswith("\\\\"):
        raise IntegrityVerificationError("network_bundle_rejected", "UNC bundle roots are not supported")
    drive_type = _windows_drive_type(bundle_root)
    if drive_type == 4:
        raise IntegrityVerificationError("network_bundle_rejected", "mapped network bundle roots are not supported")
    if drive_type is not None and drive_type not in (2, 3, 5, 6):
        raise IntegrityVerificationError(
            "network_drive_check_failed",
            f"cannot establish that bundle drive is local: {bundle_root.anchor}",
        )
    _assert_no_reparse_components(bundle_root)
    try:
        root_info = bundle_root.stat()
    except OSError as exc:
        raise IntegrityVerificationError("bundle_path_unavailable", f"bundle root is unavailable: {bundle_root}") from exc
    if not stat.S_ISDIR(root_info.st_mode):
        raise IntegrityVerificationError("bundle_not_directory", f"bundle root is not a directory: {bundle_root}")

    repository_root = Path(__file__).resolve().parents[3]
    try:
        bundle_root.relative_to(repository_root)
    except ValueError:
        pass
    else:
        raise IntegrityVerificationError("bundle_inside_repository", "external source bundle must remain outside the repository")

    files: dict[str, bytes] = {}
    records: list[VerifiedFile] = []
    for relative_path, expected in PINNED_FILES.items():
        path = _safe_relative_path(bundle_root, relative_path)
        expected_size = expected["size_bytes"]
        if type(expected_size) is not int:
            raise IntegrityVerificationError("invalid_integrity_pins", f"invalid pinned size for {relative_path}")
        data = _read_regular_file(path, expected_size)
        actual_size = len(data)
        actual_sha256 = sha256(data)
        actual_blob = git_blob_sha1(data)
        if actual_size != expected_size:
            raise IntegrityVerificationError("file_size_mismatch", f"size mismatch for {relative_path}")
        if actual_sha256 != expected["sha256"]:
            raise IntegrityVerificationError("file_hash_mismatch", f"SHA-256 mismatch for {relative_path}")
        if actual_blob != expected["git_blob_sha1"]:
            raise IntegrityVerificationError("git_blob_mismatch", f"Git blob ID mismatch for {relative_path}")
        files[relative_path] = data
        records.append(VerifiedFile(relative_path, actual_size, actual_sha256, actual_blob))

    return VerifiedAscii2UnicodeBundle(
        root=bundle_root,
        files=MappingProxyType(files),
        records=tuple(records),
    )
