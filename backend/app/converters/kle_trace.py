"""Opt-in, digest-pinned local omission sidecar for the original KLE adapter."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from threading import Thread, get_ident
from uuid import uuid4

from .kle_integrity import (
    PINNED_REVISION, VerifiedBundle, _assert_no_reparse_components,
    _read_regular_file, _windows_drive_type, sha256,
)
from .omission_trace import (
    MAX_TRACE_EVENTS, MAX_TRACE_INPUT, IgnoredEntryEvent, OmissionTrace,
    OmissionTraceState, request_fingerprint,
)

# The reviewed CE-E04.2 derivative is external and intentionally not bundled.
_REVIEWED_SHA256 = "f2625b346a2db58c0fdaa0f612065f2e679305686f767aa127cde64fc4eae11b"
_MAX_DERIVATIVE_BYTES = 16384
_MAX_REPLY_BYTES = 262144
_TRACE_TIMEOUT_SECONDS = 5
_IMPLEMENTATION = "ce-e04.2-reviewed-local-derivative-v1"

# A fixed isolated worker receives data and the already verified byte snapshot.
# Its loaded source/table are fixed by the parent. No raw input enters shell text.
_WORKER = r"""
import json, sys, types

def respond(payload):
    module = types.ModuleType("_reviewed_kle_trace")
    module.__file__ = "<reviewed KLE diagnostic derivative>"
    sys.modules[module.__name__] = module
    exec(compile(bytes.fromhex(payload["source"]), module.__file__, "exec"), module.__dict__)
    codes = list(bytes.fromhex(payload["input"]))
    events = []
    result = module.read(codes, module.Table(payload["table"]), **payload["options"], ignore_events=events)
    if len(events) > payload["event_limit"]:
        raise SystemExit(2)
    reply = json.dumps({
        "nonce": payload["nonce"], "association": payload["association"],
        "complete": True, "text": result.text, "unknown": result.unknown,
        "malformed": result.malformed, "clean": result.clean, "events": events, "event_count": len(events),
        "status": ("success_with_diagnostics" if result.unknown or result.malformed
                   or (codes and not result.text) else "success_no_reported_diagnostics"),
    }, ensure_ascii=True)
    if len(reply) + 2 > payload["reply_limit"]:
        raise SystemExit(2)
    print(reply, flush=True)

if len(sys.argv) == 2 and sys.argv[1] == "session":
    for _ in range(32):
        line = sys.stdin.buffer.readline(262145)
        if not line:
            break
        if len(line) > 262144 or not line.endswith(b"\n"):
            raise SystemExit(2)
        respond(json.loads(line))
else:
    respond(json.load(sys.stdin))
"""


@dataclass(frozen=True, slots=True)
class KleTraceConfig:
    """Explicit caller opt-in to the reviewed, privately stored file."""

    derivative_path: str | os.PathLike[str]


def _run_worker(payload: dict) -> dict:
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", _WORKER],
        input=json.dumps(payload, ensure_ascii=True).encode("ascii"),
        capture_output=True, timeout=_TRACE_TIMEOUT_SECONDS, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0 or result.stderr or len(result.stdout) > _MAX_REPLY_BYTES:
        raise ValueError("diagnostic worker did not return a bounded success reply")
    reply = json.loads(result.stdout)
    if not isinstance(reply, dict):
        raise ValueError("diagnostic worker reply must be an object")
    return reply


class _TraceSession:
    """One caller-owned bounded worker. A failed channel is never reused."""

    def __init__(self):
        self.process = None
        self.remaining = 32
        self.owner = get_ident()

    def close(self):
        process, self.process = self.process, None
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=_TRACE_TIMEOUT_SECONDS)
            process.stdin.close()
            process.stdout.close()

    def request(self, payload):
        if get_ident() != self.owner or self.remaining == 0:
            raise ValueError("bounded trace session exhausted")
        if self.process is None:
            self.process = subprocess.Popen(
                [sys.executable, "-I", "-B", "-X", "utf8", "-c", _WORKER, "session"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        process = self.process
        self.remaining -= 1
        frame = json.dumps(payload, ensure_ascii=True).encode("ascii") + b"\n"
        if len(frame) > 262144:
            raise ValueError("trace frame exceeds the session limit")
        response = []

        def exchange():
            try:
                process.stdin.write(frame)
                process.stdin.flush()
                response.append(process.stdout.readline(_MAX_REPLY_BYTES + 1))
            except OSError:
                return

        io = Thread(target=exchange, daemon=True)
        io.start()
        io.join(_TRACE_TIMEOUT_SECONDS)
        if io.is_alive():
            # Kill first to release a blocked pipe, then reap and close it.
            process.kill()
            io.join(_TRACE_TIMEOUT_SECONDS)
            raise subprocess.TimeoutExpired("KLE trace session", _TRACE_TIMEOUT_SECONDS)
        if not response or len(response[0]) > _MAX_REPLY_BYTES or not response[0].endswith(b"\n"):
            raise ValueError("truncated or oversized trace frame")
        reply = json.loads(response[0])
        if not isinstance(reply, dict):
            raise ValueError("trace frame must be a JSON object")
        return reply


def _failure(state: OmissionTraceState, reason: str) -> OmissionTrace:
    return OmissionTrace(state=state, required=True, reason=reason)


def _matches_authoritative(
    reply: dict, text: str, unknown: list[int], malformed: list[list[int]], status: str,
) -> bool:
    # JSON comparison preserves exact text and distinguishes integers from booleans.
    observed = [reply["text"], reply["unknown"], reply["malformed"], reply["clean"], reply["status"]]
    return json.dumps(observed) == json.dumps([text, unknown, malformed, not (unknown or malformed), status])


class KleTraceSidecar:
    """Verified snapshot and per-request trace transport."""

    def __init__(self, config: KleTraceConfig, bundle: VerifiedBundle):
        path = Path(config.derivative_path)
        if (
            not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\")
            or _windows_drive_type(path.parent) == 4
        ):
            raise ValueError("sidecar requires an absolute, local, non-traversing path")
        _assert_no_reparse_components(path)
        if path.stat().st_size > _MAX_DERIVATIVE_BYTES:
            raise ValueError("sidecar source exceeds the reviewed size bound")
        source = _read_regular_file(path, max_bytes=_MAX_DERIVATIVE_BYTES)
        if sha256(source) != _REVIEWED_SHA256 or bundle.pinned_revision != PINNED_REVISION:
            raise ValueError("sidecar source or original revision is not the reviewed artifact")
        for name in ("LICENSE-MIT", "NOTICE.md"):
            if _read_regular_file(path.with_name(name), max_bytes=_MAX_DERIVATIVE_BYTES) != bundle.files[name]:
                raise ValueError("sidecar attribution does not match the verified bundle")
        self._source_hex = source.hex()
        self._tables = {name: raw for name, raw in bundle.files.items() if name.startswith("tables/json/")}
        self._session = ContextVar("kle_trace_session", default=None)

    @contextmanager
    def session(self):
        """Reuse a worker for at most 32 requests in a synchronous caller scope."""
        if self._session.get() is not None:
            raise ValueError("nested KLE trace sessions are unsupported")
        session = _TraceSession()
        token = self._session.set(session)
        try:
            yield
        finally:
            self._session.reset(token)
            session.close()

    def trace(
        self, backend_id: str, layout: str, encoded: bytes, options: tuple,
        text: str, unknown: list[int], malformed: list[list[int]], status: str,
    ) -> OmissionTrace:
        if len(encoded) > MAX_TRACE_INPUT:
            return _failure(OmissionTraceState.FAILED, "input_limit")
        table_bytes = self._tables[f"tables/json/{layout}.json"]
        table = json.loads(table_bytes)
        table_digest = sha256(table_bytes)
        fingerprint = request_fingerprint(backend_id, PINNED_REVISION, layout, encoded, options)
        association = [backend_id, PINNED_REVISION, layout, _IMPLEMENTATION, _REVIEWED_SHA256, table_digest, fingerprint]
        nonce = uuid4().hex
        session_var = getattr(self, "_session", None)
        session = session_var.get() if session_var is not None else None
        valid_reply = False
        try:
            reply = (session.request if session is not None else _run_worker)({
                "source": self._source_hex, "table": table, "input": encoded.hex(),
                "options": dict(options), "nonce": nonce, "association": association,
                "event_limit": MAX_TRACE_EVENTS, "reply_limit": _MAX_REPLY_BYTES,
            })
            if reply.keys() != {
                "nonce", "association", "complete", "text", "unknown", "malformed", "clean", "events",
                "event_count", "status",
            } or (
                reply["complete"] is not True
                or not isinstance(reply["events"], list)
                or type(reply["event_count"]) is not int
                or reply["event_count"] != len(reply["events"])
            ):
                return _failure(OmissionTraceState.FAILED, "incomplete_reply")
            if reply["nonce"] != nonce or reply["association"] != association:
                return _failure(OmissionTraceState.INCONSISTENT, "request_association")
            if not _matches_authoritative(reply, text, unknown, malformed, status):
                return _failure(OmissionTraceState.INCONSISTENT, "conversion_parity")
            events = self._validate_events(reply["events"], table["entries"], encoded)
            trace = OmissionTrace(
                state=OmissionTraceState.AVAILABLE_EVENTS if events else OmissionTraceState.AVAILABLE_EMPTY,
                required=True, backend_id=backend_id, backend_revision=PINNED_REVISION, layout=layout,
                implementation_id=_IMPLEMENTATION, implementation_sha256=_REVIEWED_SHA256, table_sha256=table_digest,
                request_sha256=fingerprint, events=events,
            )
            valid_reply = True
            return trace
        except subprocess.TimeoutExpired:
            return _failure(OmissionTraceState.FAILED, "timeout")
        except (OSError, ValueError, TypeError, KeyError):
            return _failure(OmissionTraceState.FAILED, "invalid_or_unavailable_trace")
        finally:
            if session is not None and not valid_reply:
                session.remaining = 0
                session.close()

    @staticmethod
    def _validate_events(records: object, entries: list, encoded: bytes) -> tuple[IgnoredEntryEvent, ...]:
        if not isinstance(records, list) or len(records) > MAX_TRACE_EVENTS:
            raise ValueError("event collection exceeds the trace bound or has invalid shape")
        rules = {tuple(int(c, 16) for c in entry["codes"]): (i, entry["kind"]) for i, entry in enumerate(entries)}
        events = []
        for start, end, codes, syllable_open in records:
            if (
                type(start) is not int or type(end) is not int
                or not 0 <= start < end <= len(encoded)
                or not isinstance(codes, list)
                or any(type(c) is not int or not 0 <= c <= 255 for c in codes)
                or bytes(codes) != encoded[start:end]
                or type(syllable_open) is not bool
            ):
                raise ValueError("event coordinates do not match the request")
            index, kind = rules[tuple(codes)]
            if kind != "ignore":
                raise ValueError("event does not identify an ignore table entry")
            events.append(IgnoredEntryEvent(start, end, bytes(codes).hex().upper(), index))
        return tuple(events)
