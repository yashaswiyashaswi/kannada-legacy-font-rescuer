"""Bounded local evidence I/O shared by the conversion-engine tools."""

import hashlib
import json
import re
from pathlib import Path

from backend.app.converters.kle_integrity import IntegrityVerificationError, _windows_drive_type


MAX_ARTIFACT = 128 * 1024 * 1024
SHA256 = re.compile(r"[0-9a-f]{64}")


def local_path(path: Path) -> Path:
    def remote(candidate):
        try:
            return candidate.drive.startswith("\\") or _windows_drive_type(candidate) == 4
        except IntegrityVerificationError as exc:
            raise ValueError("could not verify local evidence drive") from exc
    if remote(path):
        raise ValueError("network paths are outside the local evidence contract")
    resolved = path.resolve(strict=True)
    if remote(resolved):
        raise ValueError("network paths are outside the local evidence contract")
    return resolved


def digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    remaining = MAX_ARTIFACT
    with local_path(path).open("rb") as stream:
        while chunk := stream.read(65536):
            remaining -= len(chunk)
            if remaining < 0:
                raise ValueError("source artifact exceeds the byte limit")
            digest.update(chunk)
    return digest.hexdigest()


def require_keys(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() or value.keys() - set(required) - set(optional):
        raise ValueError("invalid record keys")


def nonblank(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 4096


def require_sha256(value):
    if not isinstance(value, str) or not SHA256.fullmatch(value):
        raise ValueError("expected a lowercase SHA-256 digest")
    return value


def read_object(path: Path):
    with local_path(path).open("rb") as stream:
        raw = stream.read(2_097_153)
    if len(raw) > 2_097_152:
        raise ValueError("JSON input exceeds the byte limit")
    def unique_object(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("duplicate JSON field")
        return value

    def reject_constant(_value):
        raise ValueError("non-finite JSON constant")

    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object, parse_constant=reject_constant)
