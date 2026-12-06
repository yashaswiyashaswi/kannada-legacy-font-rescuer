"""Conservative project-owned PDF font-name hints based on verified research."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from .schemas import CanonicalEncoding


_VALID_SUBSET_PREFIX = re.compile(r"^([A-Z]{6})\+(.+)$")
_POSSIBLE_SUBSET_PREFIX = re.compile(r"^([A-Za-z0-9]{1,8})\+")
_FONT_TOKEN_PATTERN = re.compile(
    r"[A-Z]+(?=[A-Z][a-z]|[0-9]|$)|[A-Z]?[a-z]+|[0-9]+|[A-Z]+"
)
_OTHER_SCRIPT_TOKENS = frozenset(
    {
        "devanagari",
        "sanskrit",
        "hindi",
        "marathi",
        "tamil",
        "telugu",
        "malayalam",
        "bengali",
        "gujarati",
        "gurmukhi",
    }
)


class FontMatchStatus(str, Enum):
    MISSING = "missing"
    EMPTY = "empty"
    MALFORMED = "malformed"
    MATCHED = "matched"
    UNSUPPORTED_LAYOUT = "unsupported_layout"
    EXCLUDED_UNICODE = "excluded_unicode"
    EXCLUDED_NON_KANNADA = "excluded_non_kannada"
    UNKNOWN = "unknown"


class SubsetPrefixStatus(str, Enum):
    NONE = "none"
    STRIPPED = "stripped"
    MALFORMED = "malformed"


@dataclass(frozen=True, slots=True)
class FontRegistryResult:
    original_font_name: str | None
    normalized_name: str | None
    status: FontMatchStatus
    layout_hint: CanonicalEncoding | None
    matched_rule: str | None
    evidence_source: str
    subset_prefix: str | None = None
    subset_prefix_status: SubsetPrefixStatus = SubsetPrefixStatus.NONE
    legacy_font_indicated: bool = False
    ambiguous: bool = False
    metadata_type: str | None = None

    def __post_init__(self) -> None:
        if self.original_font_name is not None and not isinstance(self.original_font_name, str):
            raise ValueError("original_font_name must be a string or None")
        if self.normalized_name is not None and not isinstance(self.normalized_name, str):
            raise ValueError("normalized_name must be a string or None")
        if not isinstance(self.status, FontMatchStatus):
            raise ValueError("status must be a FontMatchStatus")
        if self.layout_hint is not None and not isinstance(self.layout_hint, CanonicalEncoding):
            raise ValueError("layout_hint must be a CanonicalEncoding or None")
        if not isinstance(self.evidence_source, str) or not self.evidence_source:
            raise ValueError("evidence_source must not be empty")
        if self.matched_rule is not None and not isinstance(self.matched_rule, str):
            raise ValueError("matched_rule must be a string or None")
        if not isinstance(self.subset_prefix_status, SubsetPrefixStatus):
            raise ValueError("subset_prefix_status must be a SubsetPrefixStatus")
        if type(self.legacy_font_indicated) is not bool or type(self.ambiguous) is not bool:
            raise ValueError("legacy-font and ambiguity indicators must be booleans")
        if self.status is FontMatchStatus.MATCHED and (self.layout_hint is None or not self.matched_rule):
            raise ValueError("matched font results require a layout and rule")
        if self.status is FontMatchStatus.UNSUPPORTED_LAYOUT and self.layout_hint is not None:
            raise ValueError("unsupported font results cannot claim a supported layout")
        if self.status not in (FontMatchStatus.MATCHED,) and self.layout_hint is not None:
            raise ValueError("only matched font results can contain a layout hint")


class FontRegistry:
    """Maps narrow, documented font patterns to candidate layout hints."""

    evidence_source = "docs/CONVERTER_RESEARCH.md: verified Kannadi font/layout behavior"

    def lookup(self, font_name: object) -> FontRegistryResult:
        if font_name is None:
            return self._result(None, None, FontMatchStatus.MISSING, "font_name_missing")
        if not isinstance(font_name, str):
            return self._result(
                None,
                None,
                FontMatchStatus.MALFORMED,
                "font_name_not_string",
                metadata_type=type(font_name).__name__,
            )
        if not font_name.strip():
            return self._result(font_name, "", FontMatchStatus.EMPTY, "font_name_empty")

        match = _VALID_SUBSET_PREFIX.fullmatch(font_name)
        subset_prefix = match.group(1) if match else None
        prefix_status = SubsetPrefixStatus.STRIPPED if match else SubsetPrefixStatus.NONE
        match_name = match.group(2) if match else font_name
        if not match:
            possible_prefix = _POSSIBLE_SUBSET_PREFIX.match(font_name)
            if possible_prefix:
                return self._result(
                    font_name,
                    self._normalize(font_name),
                    FontMatchStatus.MALFORMED,
                    "malformed_pdf_subset_prefix",
                    subset_prefix=possible_prefix.group(1),
                    subset_prefix_status=SubsetPrefixStatus.MALFORMED,
                    legacy_font_indicated=False,
                )

        normalized = self._normalize(match_name)
        tokens = tuple(token.casefold() for token in _FONT_TOKEN_PATTERN.findall(match_name))
        if not normalized:
            return self._result(
                font_name,
                normalized,
                FontMatchStatus.MALFORMED,
                "font_name_has_no_ascii_match_characters",
                subset_prefix=subset_prefix,
                subset_prefix_status=prefix_status,
            )

        if "unicode" in normalized:
            explicit_unicode = normalized == "arialunicodems" or (
                "unicode" in tokens and "nonunicode" not in normalized
            )
            return self._result(
                font_name,
                normalized,
                FontMatchStatus.EXCLUDED_UNICODE if explicit_unicode else FontMatchStatus.UNKNOWN,
                "unicode_font_name" if explicit_unicode else "ambiguous_unicode_font_marker",
                subset_prefix=subset_prefix,
                subset_prefix_status=prefix_status,
            )
        other_script = None
        if normalized.startswith("brh"):
            other_script = next(
                (token for token in sorted(_OTHER_SCRIPT_TOKENS) if token in normalized),
                None,
            )
        if other_script is not None:
            return self._result(
                font_name,
                normalized,
                FontMatchStatus.EXCLUDED_NON_KANNADA,
                f"non_kannada_script:{other_script}",
                subset_prefix=subset_prefix,
                subset_prefix_status=prefix_status,
            )

        rules = (
            ("nudi_b_akshar_prefix", "nudibakshar", CanonicalEncoding.NUDI_B),
            ("nudi_numbered_prefix", None, CanonicalEncoding.NUDI),
            ("nudi_akshar_prefix", "nudiakshar", CanonicalEncoding.NUDI),
            ("kan_eng_prefix", "kaneng", CanonicalEncoding.KAN_ENG),
            ("akruti_knd_padma_prefix", "akrutikndpadma", CanonicalEncoding.AKRUTI),
            ("shree_kan_0850_prefix", None, CanonicalEncoding.SHREE_LIPI),
            ("brh_prefix", "brh", CanonicalEncoding.NUDI),
        )
        for rule, prefix, layout in rules:
            if rule == "nudi_numbered_prefix":
                matched = re.match(r"^nudi[0-9]{2}", normalized) is not None
            elif rule == "shree_kan_0850_prefix":
                matched = normalized.startswith("shreekan0850") and not re.match(r"^shreekan0850[0-9]", normalized)
            elif rule == "kan_eng_prefix":
                matched = self._has_font_prefix(match_name, "kaneng") or self._has_font_prefix(
                    match_name,
                    "kanengpraja",
                )
            elif prefix is not None:
                matched = self._has_font_prefix(match_name, prefix)
            else:
                matched = False
            if matched:
                return self._result(
                    font_name,
                    normalized,
                    FontMatchStatus.MATCHED,
                    rule,
                    layout,
                    subset_prefix,
                    prefix_status,
                    legacy_font_indicated=True,
                )

        if self._has_font_prefix(match_name, "shreekan") and re.match(r"^shreekan[0-9]+", normalized):
            return self._result(
                font_name,
                normalized,
                FontMatchStatus.UNSUPPORTED_LAYOUT,
                "shree_kan_numbered_unsupported_variant",
                subset_prefix=subset_prefix,
                subset_prefix_status=prefix_status,
                legacy_font_indicated=True,
            )
        if tokens and tokens[0] == "baraha":
            return self._result(
                font_name,
                normalized,
                FontMatchStatus.MATCHED,
                "baraha_layout_alias",
                CanonicalEncoding.NUDI,
                subset_prefix,
                prefix_status,
                legacy_font_indicated=True,
                ambiguous=True,
            )
        return self._result(
            font_name,
            normalized,
            FontMatchStatus.UNKNOWN,
            "no_verified_font_rule",
            subset_prefix=subset_prefix,
            subset_prefix_status=prefix_status,
        )

    @staticmethod
    def _normalize(value: str) -> str:
        return "".join(character.lower() for character in value if character.isascii() and character.isalnum())

    @staticmethod
    def _has_font_prefix(value: str, prefix: str) -> bool:
        normalized = "".join(
            character.lower()
            for character in value
            if character.isascii() and character.isalnum()
        )
        if not normalized.startswith(prefix):
            return False
        if len(normalized) == len(prefix):
            return True
        consumed = 0
        prefix_end_index = 0
        for index, character in enumerate(value):
            if character.isascii() and character.isalnum():
                consumed += 1
                if consumed == len(prefix):
                    prefix_end_index = index + 1
                    break
        if prefix_end_index >= len(value):
            return True
        suffix = value[prefix_end_index:]
        if suffix and not suffix[0].isalnum():
            return True
        if suffix and suffix[0].isdigit():
            return True
        if suffix and suffix[0].isascii() and suffix[0].isupper():
            return True
        return False

    def _result(
        self,
        original: str | None,
        normalized: str | None,
        status: FontMatchStatus,
        rule: str,
        layout: CanonicalEncoding | None = None,
        subset_prefix: str | None = None,
        subset_prefix_status: SubsetPrefixStatus = SubsetPrefixStatus.NONE,
        *,
        legacy_font_indicated: bool = False,
        ambiguous: bool = False,
        metadata_type: str | None = None,
    ) -> FontRegistryResult:
        return FontRegistryResult(
            original_font_name=original,
            normalized_name=normalized,
            status=status,
            layout_hint=layout,
            matched_rule=rule,
            evidence_source=self.evidence_source,
            subset_prefix=subset_prefix,
            subset_prefix_status=subset_prefix_status,
            legacy_font_indicated=legacy_font_indicated,
            ambiguous=ambiguous,
            metadata_type=metadata_type,
        )
