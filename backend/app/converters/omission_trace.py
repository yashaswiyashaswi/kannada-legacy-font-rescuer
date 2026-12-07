"""Immutable case-specific omission evidence, separate from adapter status."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from enum import StrEnum


MAX_TRACE_INPUT = 4096
MAX_TRACE_EVENTS = 256
_SHA256 = re.compile(r"[0-9a-f]{64}")
_HEX = re.compile(r"(?:[0-9A-F]{2})+")


class OmissionTraceState(StrEnum):
    AVAILABLE_EMPTY = "available_empty"
    AVAILABLE_EVENTS = "available_events"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"
    INCONSISTENT = "inconsistent"


def request_fingerprint(
    backend_id: str, revision: str, layout: str, encoded: bytes, options: tuple
) -> str:
    """Bind evidence to input codes and effective execution context."""
    context = json.dumps([backend_id, revision, layout, sorted(options)], ensure_ascii=True)
    return hashlib.sha256(context.encode("ascii") + b"\0" + encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class IgnoredEntryEvent:
    start: int
    end: int
    matched_hex: str
    rule_index: int
    event_type: str = field(default="matched_ignored_entry", init=False)
    coordinate_system: str = field(default="input_code_index", init=False)
    emitted_text: bool = field(default=False, init=False)
    linguistic_significance: str = field(default="unresolved", init=False)

    def __post_init__(self) -> None:
        if type(self.start) is not int or type(self.end) is not int or not 0 <= self.start < self.end <= MAX_TRACE_INPUT:
            raise ValueError("ignored-entry event requires a bounded half-open input range")
        if (
            not isinstance(self.matched_hex, str)
            or len(self.matched_hex) != 2 * (self.end - self.start)
            or not _HEX.fullmatch(self.matched_hex)
        ):
            raise ValueError("matched hexadecimal codes must match the width of the input range")
        if type(self.rule_index) is not int or self.rule_index < 0:
            raise ValueError("rule index must identify a verified table entry")


@dataclass(frozen=True, slots=True)
class OmissionTrace:
    state: OmissionTraceState = OmissionTraceState.UNAVAILABLE
    required: bool = False
    reason: str | None = None
    backend_id: str | None = None
    backend_revision: str | None = None
    layout: str | None = None
    implementation_id: str | None = None
    implementation_sha256: str | None = None
    table_sha256: str | None = None
    request_sha256: str | None = None
    events: tuple[IgnoredEntryEvent, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.state, OmissionTraceState) or type(self.required) is not bool:
            raise ValueError("invalid omission trace state or policy")
        if not isinstance(self.events, tuple) or len(self.events) > MAX_TRACE_EVENTS:
            raise ValueError("trace events must be an immutable bounded collection")
        provenance = (
            self.backend_id, self.backend_revision, self.layout, self.implementation_id, self.implementation_sha256,
            self.table_sha256, self.request_sha256,
        )
        if self.state in (OmissionTraceState.AVAILABLE_EMPTY, OmissionTraceState.AVAILABLE_EVENTS):
            if not self.required or self.reason is not None:
                raise ValueError("complete trace requires the tracing policy and no failure reason")
            if (self.state is OmissionTraceState.AVAILABLE_EVENTS) != bool(self.events):
                raise ValueError("trace state does not match event presence")
            if any(not isinstance(value, str) or not value.strip() for value in provenance[:4]):
                raise ValueError("trace backend, revision, layout and implementation identity are required")
            if any(not isinstance(value, str) or not _SHA256.fullmatch(value) for value in provenance[4:]):
                raise ValueError("trace requires valid implementation, table and request digests")
            previous_end = 0
            for event in self.events:
                if not isinstance(event, IgnoredEntryEvent) or event.start < previous_end:
                    raise ValueError("trace events must be ordered and nonoverlapping")
                previous_end = event.end
        else:
            if self.events or any(value is not None for value in provenance):
                raise ValueError("incomplete traces cannot contain trusted events or provenance")
            if self.state is not OmissionTraceState.UNAVAILABLE and not self.required:
                raise ValueError("failure states require enabled tracing")
            if (self.required and (not isinstance(self.reason, str) or not self.reason.strip())) or (
                not self.required and self.reason is not None
            ):
                raise ValueError("required incomplete trace must have a reason")

    @property
    def requires_review(self) -> bool:
        return self.required and self.state is not OmissionTraceState.AVAILABLE_EMPTY

    def validate_request(
        self, backend_id: str, revision: str | None, layout: str | None,
        original_text: str | None, options: tuple, *, succeeded: bool,
    ) -> None:
        if self.state not in (OmissionTraceState.AVAILABLE_EMPTY, OmissionTraceState.AVAILABLE_EVENTS):
            return
        if not succeeded or (self.backend_id, self.backend_revision, self.layout) != (backend_id, revision, layout):
            raise ValueError("trace does not belong to this successful converter result")
        if original_text is None or len(original_text) > MAX_TRACE_INPUT:
            raise ValueError("trace requires bounded original CP1252 text")
        encoded = original_text.encode("cp1252", errors="strict")
        if self.request_sha256 != request_fingerprint(backend_id, revision, layout, encoded, options):
            raise ValueError("trace does not belong to this input and effective options")
        if any(encoded[event.start:event.end].hex().upper() != event.matched_hex for event in self.events):
            raise ValueError("trace event codes do not match the original input")
