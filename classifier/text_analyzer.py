"""Kannada Unicode and Latin character analysis utilities (Person 1).

Provides rule-based character counting, Kannada/Latin ratio calculation, and
detection of stray Kannada vowel signs and suspicious text structures.

Limitations of rule-based checks:
    - Rule-based Unicode checks evaluate structural sequence validity (e.g. a
      dependent vowel sign preceded by a consonant), not dictionary semantics.
    - Legitimate archaic, Sanskritized, or decomposed (NFD) spellings may
      occasionally contain uncommon sequences, while grammatically wrong words
      with valid consonant+vowel structure will not be flagged as stray signs.
    - Legacy fonts (like Nudi/Baraha) often map Kannada glyphs onto ASCII/Latin
      codepoints, so Latin character counts reflect the underlying codepoints
      in the PDF text layer rather than visual appearance.
"""

from __future__ import annotations

import re
from typing import Any

# Kannada Unicode block: U+0C80 to U+0CFF
# Letters, signs, and marks excluding Kannada digits (U+0CE6..U+0CEF).
KANNADA_CHAR_PATTERN = re.compile(r"[\u0C80-\u0CE5\u0CF1-\u0CF3]")

# Independent vowels (U+0C85..U+0C94, U+0CE0..U+0CE1)
KANNADA_INDEPENDENT_VOWELS = frozenset(
    chr(cp)
    for cp in list(range(0x0C85, 0x0C8D))
    + list(range(0x0C8E, 0x0C91))
    + list(range(0x0C92, 0x0C95))
    + [0x0CE0, 0x0CE1]
)

# Consonants (U+0C95..U+0CB9, U+0CDE)
KANNADA_CONSONANTS = frozenset(
    chr(cp)
    for cp in list(range(0x0C95, 0x0CA9))
    + list(range(0x0CAA, 0x0CB4))
    + list(range(0x0CB5, 0x0CBA))
    + [0x0CDE]
)

# Dependent vowel signs / matras (U+0CBE..U+0CCC, U+0CE2..U+0CE3)
KANNADA_DEPENDENT_VOWEL_SIGNS = frozenset(
    chr(cp)
    for cp in list(range(0x0CBE, 0x0CC5))
    + list(range(0x0CC6, 0x0CC9))
    + list(range(0x0CCA, 0x0CCD))
    + [0x0CE2, 0x0CE3]
)

# Length marks used in NFD/decomposed Kannada vowel signs
KANNADA_LENGTH_MARKS = frozenset({"\u0CD5", "\u0CD6"})
VALID_LENGTH_MARK_PAIRS = frozenset(
    {
        ("\u0CBF", "\u0CD5"),  # ಿ + ೕ -> ೀ
        ("\u0CC6", "\u0CD5"),  # ೆ + ೕ -> ೇ
        ("\u0CCA", "\u0CD5"),  # ೊ + ೕ -> ೋ
        ("\u0CC6", "\u0CD6"),  # ೆ + ೖ -> ೈ
    }
)

KANNADA_VIRAMA = "\u0CCD"
KANNADA_NUKTA = "\u0CBC"
KANNADA_POST_VOWEL_MODIFIERS = frozenset({"\u0C81", "\u0C82", "\u0C83"})  # ಁ, ಂ, ಃ

# Latin alphabetic characters (Basic Latin + Latin-1 Supplement / Extended letters)
LATIN_CHAR_PATTERN = re.compile(r"[A-Za-z\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u024F]")

# Suspicious replacement / private-use / control characters (excluding \n, \r, \t)
REPLACEMENT_CHAR_PATTERN = re.compile(r"\uFFFD")
PRIVATE_USE_CHAR_PATTERN = re.compile(r"[\uE000-\uF8FF]")
CONTROL_CHAR_PATTERN = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")


def count_kannada_characters(text: str) -> int:
    """Count Kannada script characters (excluding whitespace, punctuation, and digits)."""
    if not text:
        return 0
    return len(KANNADA_CHAR_PATTERN.findall(text))


def count_latin_characters(text: str) -> int:
    """Count Latin alphabetic characters (excluding whitespace, punctuation, and digits)."""
    if not text:
        return 0
    return len(LATIN_CHAR_PATTERN.findall(text))


def calculate_kannada_latin_ratio(text: str) -> dict[str, float | int]:
    """Calculate Kannada vs Latin character counts and percentages.

    Whitespace, ordinary punctuation, and digits are ignored when computing
    the relevant character total and percentages.
    """
    kannada_count = count_kannada_characters(text)
    latin_count = count_latin_characters(text)
    total_relevant = kannada_count + latin_count

    if total_relevant == 0:
        return {
            "total_relevant_chars": 0,
            "kannada_count": 0,
            "latin_count": 0,
            "kannada_percentage": 0.0,
            "latin_percentage": 0.0,
        }

    kannada_pct = round((kannada_count / total_relevant) * 100, 2)
    latin_pct = round((latin_count / total_relevant) * 100, 2)

    return {
        "total_relevant_chars": total_relevant,
        "kannada_count": kannada_count,
        "latin_count": latin_count,
        "kannada_percentage": kannada_pct,
        "latin_percentage": latin_pct,
    }


def _is_valid_consonant_base(text: str, index: int) -> bool:
    """Return True if text[index] ends a Kannada consonant (optionally with Nukta)."""
    if index < 0:
        return False
    ch = text[index]
    if ch in KANNADA_CONSONANTS:
        return True
    if ch == KANNADA_NUKTA and index > 0 and text[index - 1] in KANNADA_CONSONANTS:
        return True
    return False


def _context_snippet(text: str, index: int, radius: int = 8) -> str:
    """Return a compact, single-line snippet around ``index`` for diagnostics."""
    start = max(0, index - radius)
    end = min(len(text), index + radius + 1)
    return text[start:end].replace("\n", " ").replace("\r", " ")


def detect_stray_vowel_signs(text: str) -> dict[str, Any]:
    """Detect stray Kannada dependent vowel signs, viramas, and misplaced modifiers.

    Checks whether each dependent vowel sign (matra) or length mark follows a
    valid Kannada consonant or NFD vowel-sign base rather than appearing at the
    start of text, after whitespace, after punctuation/Latin, or stacked
    invalidly. Also flags misplaced Anusvara/Visarga/Virama sequences.
    """
    if not text:
        return {
            "stray_vowel_sign_count": 0,
            "stray_after_whitespace_count": 0,
            "unattached_vowel_sign_count": 0,
            "misplaced_virama_count": 0,
            "misplaced_modifier_count": 0,
            "matches": [],
        }

    matches: list[dict[str, Any]] = []
    stray_after_whitespace = 0
    unattached_vowel_sign = 0
    misplaced_virama = 0
    misplaced_modifier = 0

    for idx, ch in enumerate(text):
        prev_ch = text[idx - 1] if idx > 0 else ""

        if ch in KANNADA_DEPENDENT_VOWEL_SIGNS:
            if not _is_valid_consonant_base(text, idx - 1):
                if idx == 0 or prev_ch.isspace():
                    reason = "Dependent vowel sign at start of text or after whitespace"
                    stray_after_whitespace += 1
                elif prev_ch == KANNADA_VIRAMA:
                    reason = "Dependent vowel sign immediately after Virama"
                    unattached_vowel_sign += 1
                elif prev_ch in KANNADA_DEPENDENT_VOWEL_SIGNS:
                    reason = "Stacked dependent vowel signs without intervening consonant"
                    unattached_vowel_sign += 1
                elif prev_ch in KANNADA_INDEPENDENT_VOWELS:
                    reason = "Dependent vowel sign attached to an independent vowel"
                    unattached_vowel_sign += 1
                else:
                    reason = "Dependent vowel sign without a preceding Kannada consonant"
                    unattached_vowel_sign += 1

                matches.append(
                    {
                        "index": idx,
                        "char": ch,
                        "codepoint": f"U+{ord(ch):04X}",
                        "category": "stray_vowel_sign",
                        "reason": reason,
                        "snippet": _context_snippet(text, idx),
                    }
                )

        elif ch in KANNADA_LENGTH_MARKS:
            if (prev_ch, ch) not in VALID_LENGTH_MARK_PAIRS:
                if idx == 0 or prev_ch.isspace():
                    stray_after_whitespace += 1
                    reason = "Kannada length mark at start of text or after whitespace"
                else:
                    unattached_vowel_sign += 1
                    reason = "Kannada length mark without valid base vowel sign"
                matches.append(
                    {
                        "index": idx,
                        "char": ch,
                        "codepoint": f"U+{ord(ch):04X}",
                        "category": "stray_length_mark",
                        "reason": reason,
                        "snippet": _context_snippet(text, idx),
                    }
                )

        elif ch == KANNADA_VIRAMA:
            if not _is_valid_consonant_base(text, idx - 1):
                misplaced_virama += 1
                matches.append(
                    {
                        "index": idx,
                        "char": ch,
                        "codepoint": f"U+{ord(ch):04X}",
                        "category": "misplaced_virama",
                        "reason": "Virama (halant) without a preceding Kannada consonant",
                        "snippet": _context_snippet(text, idx),
                    }
                )

        elif ch in KANNADA_POST_VOWEL_MODIFIERS:
            valid_prev = (
                _is_valid_consonant_base(text, idx - 1)
                or prev_ch in KANNADA_INDEPENDENT_VOWELS
                or prev_ch in KANNADA_DEPENDENT_VOWEL_SIGNS
                or prev_ch in KANNADA_LENGTH_MARKS
            )
            if not valid_prev:
                misplaced_modifier += 1
                matches.append(
                    {
                        "index": idx,
                        "char": ch,
                        "codepoint": f"U+{ord(ch):04X}",
                        "category": "misplaced_modifier",
                        "reason": "Anusvara/Visarga/Chandrabindu without valid preceding syllable",
                        "snippet": _context_snippet(text, idx),
                    }
                )

    stray_vowel_sign_count = stray_after_whitespace + unattached_vowel_sign

    return {
        "stray_vowel_sign_count": stray_vowel_sign_count,
        "stray_after_whitespace_count": stray_after_whitespace,
        "unattached_vowel_sign_count": unattached_vowel_sign,
        "misplaced_virama_count": misplaced_virama,
        "misplaced_modifier_count": misplaced_modifier,
        "matches": matches,
    }


def analyze_text(text: str) -> dict[str, Any]:
    """Perform complete Kannada/Latin ratio and suspicious-pattern analysis on text."""
    safe_text = text or ""
    ratio = calculate_kannada_latin_ratio(safe_text)
    stray_info = detect_stray_vowel_signs(safe_text)

    replacement_char_count = len(REPLACEMENT_CHAR_PATTERN.findall(safe_text))
    private_use_char_count = len(PRIVATE_USE_CHAR_PATTERN.findall(safe_text))
    control_char_count = len(CONTROL_CHAR_PATTERN.findall(safe_text))

    suspicious_patterns: list[str] = []
    if stray_info["stray_after_whitespace_count"] > 0:
        suspicious_patterns.append(
            f"{stray_info['stray_after_whitespace_count']} vowel sign(s) after whitespace or at start"
        )
    if stray_info["unattached_vowel_sign_count"] > 0:
        suspicious_patterns.append(
            f"{stray_info['unattached_vowel_sign_count']} unattached/stacked vowel sign(s)"
        )
    if stray_info["misplaced_virama_count"] > 0:
        suspicious_patterns.append(
            f"{stray_info['misplaced_virama_count']} misplaced virama(s)"
        )
    if stray_info["misplaced_modifier_count"] > 0:
        suspicious_patterns.append(
            f"{stray_info['misplaced_modifier_count']} misplaced Anusvara/Visarga mark(s)"
        )
    if replacement_char_count > 0:
        suspicious_patterns.append(
            f"{replacement_char_count} Unicode replacement character(s) (U+FFFD)"
        )
    if private_use_char_count > 0:
        suspicious_patterns.append(
            f"{private_use_char_count} Private Use Area character(s)"
        )
    if control_char_count > 0:
        suspicious_patterns.append(
            f"{control_char_count} unexpected control character(s)"
        )

    total_suspicious_count = (
        stray_info["stray_vowel_sign_count"]
        + stray_info["misplaced_virama_count"]
        + stray_info["misplaced_modifier_count"]
        + replacement_char_count
        + private_use_char_count
        + control_char_count
    )

    return {
        "total_relevant_chars": ratio["total_relevant_chars"],
        "kannada_count": ratio["kannada_count"],
        "latin_count": ratio["latin_count"],
        "kannada_percentage": ratio["kannada_percentage"],
        "latin_percentage": ratio["latin_percentage"],
        "stray_vowel_sign_count": stray_info["stray_vowel_sign_count"],
        "misplaced_virama_count": stray_info["misplaced_virama_count"],
        "misplaced_modifier_count": stray_info["misplaced_modifier_count"],
        "replacement_char_count": replacement_char_count,
        "private_use_char_count": private_use_char_count,
        "control_char_count": control_char_count,
        "total_suspicious_count": total_suspicious_count,
        "suspicious_patterns": suspicious_patterns,
        "stray_details": stray_info["matches"],
    }
