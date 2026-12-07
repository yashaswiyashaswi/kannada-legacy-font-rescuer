"""Deterministic evidence aggregation for text-span encoding candidates."""

from __future__ import annotations

import re

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum

from .font_registry import FontMatchStatus, FontRegistry, FontRegistryResult
from .schemas import CanonicalEncoding


class DetectionOutcome(str, Enum):
    PRESERVE = "preserve"
    CANDIDATE_GENERATION = "candidate_generation"
    UNCERTAIN = "uncertain"
    UNSUPPORTED_LAYOUT = "unsupported_layout"
    UNKNOWN_LAYOUT = "unknown_layout"
    INVALID_INPUT = "invalid_input"


@dataclass(frozen=True, slots=True)
class TextCharacteristics:
    is_empty: bool
    is_whitespace_only: bool
    has_kannada: bool
    has_ascii_letters: bool
    has_non_ascii: bool
    cp1252_representable: bool
    has_cp1252_extended: bool
    has_cp1252_latin1_extended: bool
    has_suspicious_cp1252_glyph_sequence: bool
    has_undefined_cp1252_characters: bool
    has_mixed_text_indicators: bool

    def __post_init__(self) -> None:
        if any(
            type(value) is not bool
            for value in (
                self.is_empty,
                self.is_whitespace_only,
                self.has_kannada,
                self.has_ascii_letters,
                self.has_non_ascii,
                self.cp1252_representable,
                self.has_cp1252_extended,
                self.has_cp1252_latin1_extended,
                self.has_suspicious_cp1252_glyph_sequence,
                self.has_undefined_cp1252_characters,
                self.has_mixed_text_indicators,
            )
        ):
            raise ValueError("text characteristics must be boolean values")


@dataclass(frozen=True, slots=True)
class DetectionEvidence:
    code: str
    source: str
    detail: str
    layout: CanonicalEncoding | None = None

    def __post_init__(self) -> None:
        if any(not isinstance(value, str) or not value for value in (self.code, self.source, self.detail)):
            raise ValueError("detection evidence requires code, source, and detail")
        if self.layout is not None and not isinstance(self.layout, CanonicalEncoding):
            raise ValueError("evidence layout must be a CanonicalEncoding or None")


@dataclass(frozen=True, slots=True)
class BackendCapability:
    converter_id: str
    supported_encodings: tuple[CanonicalEncoding, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.converter_id, str) or not self.converter_id:
            raise ValueError("backend capability requires a converter_id")
        if not isinstance(self.supported_encodings, tuple) or any(
            not isinstance(encoding, CanonicalEncoding) for encoding in self.supported_encodings
        ):
            raise ValueError("backend supported encodings must be an immutable tuple")
        if len(set(self.supported_encodings)) != len(self.supported_encodings):
            raise ValueError("backend supported encodings must be unique")


@dataclass(frozen=True, slots=True)
class EncodingCandidate:
    encoding: CanonicalEncoding
    evidence_codes: tuple[str, ...]
    supported_by: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.encoding, CanonicalEncoding):
            raise ValueError("candidate encoding must be canonical")
        if not isinstance(self.evidence_codes, tuple) or any(
            not isinstance(code, str) or not code for code in self.evidence_codes
        ):
            raise ValueError("candidate evidence codes must be an immutable tuple")
        if not isinstance(self.supported_by, tuple) or any(
            not isinstance(converter_id, str) or not converter_id for converter_id in self.supported_by
        ):
            raise ValueError("candidate backend identifiers must be an immutable tuple")


@dataclass(frozen=True, slots=True)
class EncodingDetectionResult:
    original_text: str | None
    outcome: DetectionOutcome
    reason_codes: tuple[str, ...]
    text_characteristics: TextCharacteristics | None
    font_matches: tuple[FontRegistryResult, ...]
    candidates: tuple[EncodingCandidate, ...]
    evidence: tuple[DetectionEvidence, ...]
    backend_capabilities: tuple[BackendCapability, ...]

    def __post_init__(self) -> None:
        if self.original_text is not None and not isinstance(self.original_text, str):
            raise ValueError("original_text must be a string or None")
        if not isinstance(self.outcome, DetectionOutcome):
            raise ValueError("outcome must be a DetectionOutcome")
        if self.outcome is DetectionOutcome.INVALID_INPUT:
            if (
                self.original_text is not None
                or self.text_characteristics is not None
                or self.candidates
                or self.font_matches
                or self.evidence
            ):
                raise ValueError("invalid input results cannot contain text characteristics or candidates")
        elif self.original_text is None or self.text_characteristics is None:
            raise ValueError("valid input results require original text and characteristics")
        if not all(
            isinstance(value, tuple)
            for value in (self.reason_codes, self.font_matches, self.candidates, self.evidence, self.backend_capabilities)
        ):
            raise ValueError("detection collections must be immutable tuples")
        if self.outcome is DetectionOutcome.CANDIDATE_GENERATION and not self.candidates:
            raise ValueError("candidate-generation outcomes require at least one candidate")
        if self.outcome is DetectionOutcome.UNSUPPORTED_LAYOUT and self.candidates:
            raise ValueError("unsupported-layout outcomes cannot contain conversion candidates")
        if self.outcome in (DetectionOutcome.PRESERVE, DetectionOutcome.UNKNOWN_LAYOUT) and self.candidates:
            raise ValueError(f"{self.outcome.value} outcomes cannot contain conversion candidates")
        if any(not isinstance(code, str) or not code for code in self.reason_codes):
            raise ValueError("reason_codes must contain non-empty strings")
        if any(not isinstance(item, FontRegistryResult) for item in self.font_matches):
            raise ValueError("font_matches must contain FontRegistryResult values")
        if any(not isinstance(item, EncodingCandidate) for item in self.candidates):
            raise ValueError("candidates must contain EncodingCandidate values")
        if any(not isinstance(item, DetectionEvidence) for item in self.evidence):
            raise ValueError("evidence must contain DetectionEvidence values")
        if any(not isinstance(item, BackendCapability) for item in self.backend_capabilities):
            raise ValueError("backend_capabilities must contain BackendCapability values")
        if len({candidate.encoding for candidate in self.candidates}) != len(self.candidates):
            raise ValueError("candidate encodings must be unique")


_LAYOUT_ORDER = {encoding: index for index, encoding in enumerate(CanonicalEncoding)}
_LAYOUT_ALIASES = {
    "baraha": CanonicalEncoding.NUDI,
    "nudi": CanonicalEncoding.NUDI,
    "akruti": CanonicalEncoding.AKRUTI,
    "shree-lipi": CanonicalEncoding.SHREE_LIPI,
    "shreelipi": CanonicalEncoding.SHREE_LIPI,
    "nudi-b": CanonicalEncoding.NUDI_B,
    "nudib": CanonicalEncoding.NUDI_B,
    "kan-eng": CanonicalEncoding.KAN_ENG,
    "kaneng": CanonicalEncoding.KAN_ENG,
}
_KANNADA_START = 0x0C80
_KANNADA_END = 0x0CFF
_CP1252_UNDEFINED_CODEPOINTS = frozenset({0x0081, 0x008D, 0x008F, 0x0090, 0x009D})


class EncodingDetector:
    """Collects routing hints without initializing or invoking a converter."""

    def __init__(self, *, font_registry: FontRegistry | None = None, converters: Sequence[object] = ()) -> None:
        self._font_registry = font_registry or FontRegistry()
        capabilities: list[BackendCapability] = []
        seen_ids: set[str] = set()
        for converter in converters:
            try:
                converter_id = getattr(converter, "converter_id", None)
                supported = getattr(converter, "supported_encodings", None)
            except Exception as exc:
                raise ValueError("could not read converter capabilities") from exc
            if not isinstance(converter_id, str) or not converter_id:
                raise ValueError("converter capabilities require a non-empty converter_id")
            if converter_id in seen_ids:
                raise ValueError(f"duplicate converter capability: {converter_id}")
            try:
                encodings = tuple(sorted(set(supported), key=lambda encoding: _LAYOUT_ORDER[encoding]))
            except (TypeError, KeyError) as exc:
                raise ValueError(f"invalid supported_encodings for {converter_id}") from exc
            if any(not isinstance(encoding, CanonicalEncoding) for encoding in encodings):
                raise ValueError(f"invalid supported_encodings for {converter_id}")
            capabilities.append(BackendCapability(converter_id, encodings))
            seen_ids.add(converter_id)
        self._backend_capabilities = tuple(capabilities)

    def detect(
        self,
        raw_text: object,
        *,
        font_metadata: object = None,
        encoding_hint: object = None,
        metadata_encoding_hint: object = None,
    ) -> EncodingDetectionResult:
        if not isinstance(raw_text, str):
            return self._result(None, DetectionOutcome.INVALID_INPUT, ("invalid_text_type",), None, (), (), ())
        characteristics = self._characteristics(raw_text)
        font_names, metadata_hints, malformed_metadata = self._read_font_metadata(font_metadata)
        authoring_software = font_metadata.get("authoring_software") if isinstance(font_metadata, Mapping) else None
        malformed_metadata |= authoring_software is not None and not isinstance(authoring_software, str)
        baraha_origin = isinstance(authoring_software, str) and bool(
            re.match(r"^baraha(?:\b|\d)", authoring_software.strip(), re.ASCII | re.IGNORECASE)
        )
        font_matches = tuple(self._font_registry.lookup(name) for name in font_names)
        hint_values = self._flatten_hints(encoding_hint)
        metadata_values = self._flatten_hints(metadata_encoding_hint) + tuple(
            item for value in metadata_hints for item in self._flatten_hints(value)
        )
        hints, invalid_hints = self._parse_hints(hint_values + metadata_values)

        evidence: list[DetectionEvidence] = []
        for font_match in font_matches:
            evidence.append(
                DetectionEvidence(
                    f"font_{font_match.status.value}",
                    "font_registry",
                    f"{font_match.original_font_name!r}: {font_match.matched_rule}",
                    font_match.layout_hint,
                )
            )
        for source, values in (("explicit_encoding_hint", hint_values), ("metadata_encoding_hint", metadata_values)):
            for value in values:
                parsed, _ = self._parse_hint(value)
                is_baraha_alias = self._is_baraha_alias(value)
                evidence.append(
                    DetectionEvidence(
                        "baraha_alias_hint" if is_baraha_alias else source,
                        source,
                        (
                            f"Baraha alias hint {value!r} resolves to Nudi; it does not verify Baraha origin."
                            if is_baraha_alias
                            else f"hint {value!r}" + (f" resolves to {parsed.value}" if parsed else " is unrecognized")
                        ),
                        parsed,
                    )
                )
        if baraha_origin:
            evidence.append(DetectionEvidence(
                "declared_baraha_origin", "authoring_software",
                "Declared Baraha authoring provenance requires independent layout evidence.",
            ))
        evidence.extend(self._text_evidence(characteristics))

        font_layouts = {
            result.layout_hint
            for result in font_matches
            if result.status is FontMatchStatus.MATCHED and result.layout_hint is not None
        }
        all_layouts = font_layouts.union(hints)
        conflicts = len(all_layouts) > 1
        font_conflict = len(font_layouts) > 1
        candidates = self._candidates(all_layouts, evidence)
        has_unsupported_font = any(item.status is FontMatchStatus.UNSUPPORTED_LAYOUT for item in font_matches)
        has_ambiguous_font = any(item.ambiguous for item in font_matches) or any(
            self._is_baraha_alias(value) for value in hint_values + metadata_values
        )
        has_unknown_font = any(item.status is FontMatchStatus.UNKNOWN for item in font_matches)
        has_malformed_font = any(item.status is FontMatchStatus.MALFORMED for item in font_matches)
        has_unicode_exclusion = any(
            item.status is FontMatchStatus.EXCLUDED_UNICODE for item in font_matches
        )
        has_non_kannada_exclusion = any(
            item.status is FontMatchStatus.EXCLUDED_NON_KANNADA for item in font_matches
        )
        has_exclusion = any(
            item.status in (FontMatchStatus.EXCLUDED_UNICODE, FontMatchStatus.EXCLUDED_NON_KANNADA)
            for item in font_matches
        )
        has_suspicious_extraction = (
            characteristics.has_suspicious_cp1252_glyph_sequence
            or characteristics.has_undefined_cp1252_characters
        )

        if malformed_metadata or invalid_hints:
            outcome, reason = DetectionOutcome.UNCERTAIN, "malformed_or_unrecognized_metadata"
        elif has_malformed_font:
            outcome, reason = DetectionOutcome.UNCERTAIN, "malformed_font_metadata"
        elif conflicts or font_conflict:
            outcome, reason = DetectionOutcome.UNCERTAIN, "conflicting_layout_evidence"
        elif characteristics.is_empty or characteristics.is_whitespace_only:
            outcome, reason = DetectionOutcome.PRESERVE, "empty_or_whitespace_text"
        elif has_exclusion and has_suspicious_extraction:
            outcome, reason = DetectionOutcome.UNCERTAIN, "suspicious_text_with_font_exclusion"
        elif has_exclusion and candidates:
            outcome, reason = DetectionOutcome.UNCERTAIN, "font_exclusion_conflicts_with_layout_hint"
        elif has_unsupported_font and candidates:
            outcome, reason = DetectionOutcome.UNCERTAIN, "unsupported_font_conflicts_with_layout_hint"
        elif characteristics.has_mixed_text_indicators:
            outcome, reason = DetectionOutcome.UNCERTAIN, "mixed_unicode_and_legacy_indicators"
        elif candidates and not characteristics.cp1252_representable:
            outcome, reason = DetectionOutcome.UNCERTAIN, "text_incompatible_with_cp1252_adapters"
        elif characteristics.has_undefined_cp1252_characters:
            outcome, reason = DetectionOutcome.UNCERTAIN, "cp1252_undefined_characters"
        elif has_unsupported_font and characteristics.has_kannada:
            outcome, reason = DetectionOutcome.UNCERTAIN, "unicode_text_with_unsupported_font_hint"
        elif has_unsupported_font and not candidates:
            outcome, reason = DetectionOutcome.UNSUPPORTED_LAYOUT, "recognized_legacy_font_without_supported_layout"
        elif has_non_kannada_exclusion and characteristics.has_kannada:
            outcome, reason = DetectionOutcome.UNCERTAIN, "non_kannada_font_conflicts_with_kannada_text"
        elif has_exclusion and not candidates:
            outcome, reason = DetectionOutcome.PRESERVE, "font_exclusion_evidence"
        elif has_ambiguous_font and candidates:
            outcome, reason = DetectionOutcome.UNCERTAIN, "ambiguous_font_alias"
        elif baraha_origin and (candidates or not characteristics.has_kannada):
            outcome, reason = DetectionOutcome.UNCERTAIN, "baraha_origin_layout_unverified"
        elif candidates:
            if characteristics.has_kannada:
                outcome, reason = DetectionOutcome.UNCERTAIN, "unicode_kannada_conflicts_with_legacy_hint"
            else:
                outcome, reason = DetectionOutcome.CANDIDATE_GENERATION, "legacy_layout_hint_requires_validation"
        elif has_unknown_font and characteristics.has_ascii_letters:
            outcome, reason = DetectionOutcome.UNCERTAIN, "unknown_font_with_ascii_text"
        elif characteristics.has_kannada and not characteristics.has_cp1252_extended:
            outcome, reason = DetectionOutcome.PRESERVE, "unicode_kannada_present_structure_unchecked"
        elif characteristics.has_ascii_letters and not characteristics.has_non_ascii:
            outcome, reason = DetectionOutcome.PRESERVE, "no_legacy_encoding_evidence"
        elif characteristics.has_cp1252_extended or characteristics.has_cp1252_latin1_extended:
            outcome, reason = DetectionOutcome.UNKNOWN_LAYOUT, "cp1252_text_without_layout_evidence"
        elif characteristics.has_non_ascii and characteristics.cp1252_representable:
            outcome, reason = DetectionOutcome.UNKNOWN_LAYOUT, "cp1252_text_without_layout_evidence"
        elif has_unknown_font:
            outcome, reason = DetectionOutcome.UNKNOWN_LAYOUT, "font_not_in_verified_registry"
        else:
            outcome, reason = DetectionOutcome.PRESERVE, "no_legacy_encoding_evidence"

        if characteristics.has_mixed_text_indicators:
            evidence.append(
                DetectionEvidence(
                    "mixed_text_indicators",
                    "text_characteristics",
                    "Unicode Kannada and Latin/CP1252 indicators coexist; span boundaries are unavailable.",
                )
            )
        if characteristics.has_cp1252_latin1_extended:
            evidence.append(
                DetectionEvidence(
                    "cp1252_latin1_extended_characters",
                    "text_characteristics",
                    "Valid CP1252 0xA0-0xFF mapped characters are present; this does not confirm legacy encoding.",
                )
            )
        if characteristics.has_suspicious_cp1252_glyph_sequence:
            evidence.append(
                DetectionEvidence(
                    "suspicious_cp1252_glyph_sequence",
                    "text_characteristics",
                    "A repeated CP1252 0xA0-0xFF glyph sequence is suspicious, not confirmed legacy text.",
                )
            )
        if characteristics.has_undefined_cp1252_characters:
            evidence.append(
                DetectionEvidence(
                    "cp1252_undefined_characters",
                    "text_characteristics",
                    "Text contains characters undefined in the Windows-1252 mapping.",
                )
            )
        if candidates and not characteristics.cp1252_representable:
            evidence.append(
                DetectionEvidence(
                    "cp1252_incompatible_text",
                    "text_characteristics",
                    "Whole-string strict CP1252 encoding failed; direct conversion is not recommended.",
                )
            )
        evidence.append(
            DetectionEvidence(
                reason,
                "detector",
                self._reason_detail(reason),
            )
        )
        if outcome is DetectionOutcome.PRESERVE:
            candidates = ()
        return self._result(
            raw_text,
            outcome,
            (reason,),
            characteristics,
            font_matches,
            candidates,
            tuple(evidence),
        )

    @staticmethod
    def _characteristics(text: str) -> TextCharacteristics:
        has_kannada = any(_KANNADA_START <= ord(character) <= _KANNADA_END for character in text)
        has_ascii_letters = any(character.isascii() and character.isalpha() for character in text)
        has_non_ascii = any(not character.isascii() for character in text)
        try:
            str.encode(text, "cp1252", errors="strict")
            cp1252_representable = True
        except UnicodeEncodeError:
            cp1252_representable = False
        has_cp1252_extended = False
        has_cp1252_latin1_extended = False
        cp1252_latin1_count = 0
        for character in text:
            try:
                encoded = character.encode("cp1252", errors="strict")
            except UnicodeEncodeError:
                continue
            if len(encoded) == 1 and 0x80 <= encoded[0] <= 0x9F:
                has_cp1252_extended = True
            if len(encoded) == 1 and 0xA0 <= encoded[0] <= 0xFF:
                has_cp1252_latin1_extended = True
                cp1252_latin1_count += 1
        has_undefined_cp1252_characters = any(
            ord(character) in _CP1252_UNDEFINED_CODEPOINTS for character in text
        )
        has_mixed = has_kannada and (
            has_ascii_letters or has_cp1252_extended or has_cp1252_latin1_extended
        )
        has_suspicious_cp1252_glyph_sequence = cp1252_latin1_count >= 3
        return TextCharacteristics(
            is_empty=text == "",
            is_whitespace_only=text != "" and text.isspace(),
            has_kannada=has_kannada,
            has_ascii_letters=has_ascii_letters,
            has_non_ascii=has_non_ascii,
            cp1252_representable=cp1252_representable,
            has_cp1252_extended=has_cp1252_extended,
            has_cp1252_latin1_extended=has_cp1252_latin1_extended,
            has_suspicious_cp1252_glyph_sequence=has_suspicious_cp1252_glyph_sequence,
            has_undefined_cp1252_characters=has_undefined_cp1252_characters,
            has_mixed_text_indicators=has_mixed,
        )

    @staticmethod
    def _read_font_metadata(metadata: object) -> tuple[tuple[object, ...], tuple[object, ...], bool]:
        if metadata is None:
            return (), (), False
        if isinstance(metadata, str):
            return (metadata,), (), False
        if not isinstance(metadata, Mapping):
            return (), (), True
        fonts: list[object] = []
        hints: list[object] = []
        malformed = False
        for key in ("font_name", "base_font"):
            if key in metadata:
                value = metadata[key]
                fonts.append(value)
                malformed = malformed or not isinstance(value, (str, type(None)))
        if "encoding_name" in metadata:
            hints.append(metadata["encoding_name"])
            malformed = malformed or not isinstance(
                metadata["encoding_name"],
                (str, CanonicalEncoding, type(None), tuple, list),
            )
        return tuple(fonts), tuple(hints), malformed

    @staticmethod
    def _flatten_hints(value: object) -> tuple[object, ...]:
        if value is None:
            return ()
        if isinstance(value, (tuple, list)):
            return tuple(value)
        return (value,)

    @staticmethod
    def _parse_hint(value: object) -> tuple[CanonicalEncoding | None, bool]:
        if isinstance(value, CanonicalEncoding):
            return value, False
        if not isinstance(value, str) or not value.isascii():
            return None, True
        normalized = "".join(
            character
            for character in value.casefold()
            if (character.isascii() and character.isalnum()) or character == "-"
        )
        return _LAYOUT_ALIASES.get(normalized), normalized not in _LAYOUT_ALIASES

    @staticmethod
    def _is_baraha_alias(value: object) -> bool:
        return isinstance(value, str) and value.isascii() and "".join(
            character.lower() for character in value if character.isascii() and character.isalnum()
        ) == "baraha"

    def _parse_hints(self, values: tuple[object, ...]) -> tuple[set[CanonicalEncoding], bool]:
        parsed: set[CanonicalEncoding] = set()
        invalid = False
        for value in values:
            encoding, is_invalid = self._parse_hint(value)
            if encoding is not None:
                parsed.add(encoding)
            invalid = invalid or is_invalid
        return parsed, invalid

    def _candidates(
        self,
        layouts: set[CanonicalEncoding],
        evidence: list[DetectionEvidence],
    ) -> tuple[EncodingCandidate, ...]:
        candidates: list[EncodingCandidate] = []
        for layout in sorted(layouts, key=lambda item: _LAYOUT_ORDER[item]):
            codes = tuple(dict.fromkeys(item.code for item in evidence if item.layout is layout))
            supported_by = tuple(
                capability.converter_id
                for capability in self._backend_capabilities
                if layout in capability.supported_encodings
            )
            candidates.append(EncodingCandidate(layout, codes, supported_by))
        return tuple(candidates)

    @staticmethod
    def _text_evidence(characteristics: TextCharacteristics) -> tuple[DetectionEvidence, ...]:
        evidence: list[DetectionEvidence] = []
        if characteristics.is_empty:
            evidence.append(DetectionEvidence("empty_text", "text_characteristics", "Input is empty."))
        elif characteristics.is_whitespace_only:
            evidence.append(
                DetectionEvidence("whitespace_only_text", "text_characteristics", "Input contains whitespace only.")
            )
        if characteristics.has_kannada:
            evidence.append(
                DetectionEvidence(
                    "unicode_kannada_codepoints",
                    "text_characteristics",
                    "Kannada-block code points are present; Unicode structure and correctness are not validated.",
                )
            )
        if characteristics.has_ascii_letters:
            evidence.append(
                DetectionEvidence(
                    "ascii_letters_present",
                    "text_characteristics",
                    "ASCII letters are present; this alone does not establish language or encoding.",
                )
            )
        if characteristics.has_cp1252_extended:
            evidence.append(
                DetectionEvidence(
                    "cp1252_extended_characters",
                    "text_characteristics",
                    "Valid CP1252 0x80-0x9F mapped characters are present; this alone does not establish legacy encoding.",
                )
            )
        if characteristics.has_undefined_cp1252_characters:
            evidence.append(
                DetectionEvidence(
                    "cp1252_undefined_characters",
                    "text_characteristics",
                    "Undefined Windows-1252 code points are present.",
                )
            )
        return tuple(evidence)

    @staticmethod
    def _reason_detail(reason: str) -> str:
        return {
            "legacy_layout_hint_requires_validation": "Layout evidence proposes candidate generation, not a confirmed encoding.",
            "unicode_kannada_present_structure_unchecked": "Preserve input; Kannada block presence does not establish structural validity.",
            "unknown_font_with_ascii_text": "ASCII text and an unrecognized font do not identify a legacy layout.",
            "conflicting_layout_evidence": "Conflicting hints remain unresolved; no precedence silently selects a layout.",
            "recognized_legacy_font_without_supported_layout": "A legacy font pattern is recognized, but no supported layout rule matches it.",
            "cp1252_text_without_layout_evidence": "CP1252 representability is not sufficient to select a legacy layout.",
            "text_incompatible_with_cp1252_adapters": "A layout hint is retained, but whole-text strict CP1252 incompatibility prevents direct current-adapter candidate recommendation.",
            "malformed_font_metadata": "Malformed font/subset metadata is retained as uncertainty and is not promoted to a layout hint.",
            "cp1252_undefined_characters": "Undefined Windows-1252 characters are suspicious extracted data, not a legacy layout confirmation.",
            "non_kannada_font_conflicts_with_kannada_text": "A scoped non-Kannada BRH exclusion conflicts with Kannada text.",
        }.get(reason, "No conversion or text modification was performed.")

    def _result(
        self,
        text: str | None,
        outcome: DetectionOutcome,
        reasons: tuple[str, ...],
        characteristics: TextCharacteristics | None,
        fonts: tuple[FontRegistryResult, ...],
        candidates: tuple[EncodingCandidate, ...],
        evidence: tuple[DetectionEvidence, ...],
    ) -> EncodingDetectionResult:
        return EncodingDetectionResult(
            original_text=text,
            outcome=outcome,
            reason_codes=reasons,
            text_characteristics=characteristics,
            font_matches=fonts,
            candidates=candidates,
            evidence=evidence,
            backend_capabilities=self._backend_capabilities,
        )
