"""Unit tests for classifier.text_analyzer."""

from __future__ import annotations

from classifier.text_analyzer import (
    analyze_text,
    calculate_kannada_latin_ratio,
    count_kannada_characters,
    count_latin_characters,
    detect_stray_vowel_signs,
)


def test_count_kannada_and_latin_characters() -> None:
    text = "ಕನ್ನಡ ಭಾಷೆ 123 Hello!"
    # ಕನ್ನಡ = 5, ಭಾಷೆ = 4 -> 9 Kannada characters (digits/space/punctuation excluded)
    assert count_kannada_characters(text) == 9
    assert count_latin_characters(text) == 5


def test_kannada_latin_ratio_ignores_whitespace_punctuation_digits() -> None:
    text = "ಕನ್ನಡ   2026!  ...  Test"
    ratio = calculate_kannada_latin_ratio(text)
    assert ratio["kannada_count"] == 5
    assert ratio["latin_count"] == 4
    assert ratio["total_relevant_chars"] == 9
    assert ratio["kannada_percentage"] == 55.56
    assert ratio["latin_percentage"] == 44.44


def test_valid_kannada_combining_sequences_not_flagged() -> None:
    valid_sentences = [
        "ಕನ್ನಡ ರಾಜ್ಯೋತ್ಸವದ ಶುಭಾಶಯಗಳು.",
        "ಬೆಂಗಳೂರು ಕರ್ನಾಟಕದ ರಾಜಧಾನಿ ಆಗಿದೆ.",
        "ಶ್ರೀ ಗೌರವ ಕ್ರೈಸ್ತ ಜ್ಞಾನ ಕ್ಷೇತ್ರ.",
        # Decomposed NFD vowel + length mark (ಕ + ೆ + ೕ)
        "ಕ\u0CC6\u0CD5ಳ",
    ]
    for sentence in valid_sentences:
        result = detect_stray_vowel_signs(sentence)
        assert result["stray_vowel_sign_count"] == 0, sentence
        assert result["misplaced_virama_count"] == 0, sentence
        assert result["misplaced_modifier_count"] == 0, sentence


def test_detect_stray_vowel_signs_and_suspicious_patterns() -> None:
    corrupted = "ಾ ಕನ್ನಡ ಿ ಪಠ್ಯ ಅಾ ಕ್ಾ ಂ"
    analysis = analyze_text(corrupted)

    # Stray signs: leading 'ಾ', after-space 'ಿ', after-independent-vowel 'ಾ', after-virama 'ಾ'
    assert analysis["stray_vowel_sign_count"] == 4
    assert analysis["misplaced_modifier_count"] == 1
    assert analysis["total_suspicious_count"] >= 5
    assert len(analysis["suspicious_patterns"]) >= 2


def test_replacement_char_detected_in_analysis() -> None:
    corrupted = "ಕನ್ನಡ \uFFFD ಪಠ್ಯ"
    analysis = analyze_text(corrupted)
    assert analysis["replacement_char_count"] == 1
    assert analysis["total_suspicious_count"] >= 1
