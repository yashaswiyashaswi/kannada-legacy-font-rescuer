"""Structural interface shared by text-span converter adapters."""

from __future__ import annotations

from typing import Protocol

from .schemas import (
    CanonicalEncoding,
    ConverterRequest,
    ConverterResult,
    InitializationResult,
)


class Converter(Protocol):
    """Explicitly initialized backend for one legacy text span.

    Implementations must not initialize or load external code implicitly from
    ``convert``. Conversion may invoke a backend verified during initialization.
    Callers initialize explicitly and pass a selected encoding on every request.
    """

    @property
    def converter_id(self) -> str: ...

    @property
    def backend_version(self) -> str | None: ...

    @property
    def backend_revision(self) -> str | None: ...

    @property
    def supported_encodings(self) -> frozenset[CanonicalEncoding]: ...

    @property
    def initialization_result(self) -> InitializationResult: ...

    def initialize(self) -> InitializationResult: ...

    def convert(self, request: ConverterRequest) -> ConverterResult: ...
