"""Page and document classification logic for Kannada PDFs (Person 1).

Classifies each PDF page into exactly one of four categories:
    - Clean: Readable Unicode Kannada text layer without significant corruption.
    - Legacy: Text layer using legacy non-Unicode Kannada font encoding.
    - Corrupted: Text layer with damaged/misplaced Kannada Unicode structures.
    - Scanned: No meaningful extractable text (page image available for OCR).

Classification relies on configurable rule-based thresholds combining font
metadata, Kannada/Latin Unicode character ratios, and structural Unicode
checks. Heuristic rules are explainable but not infallible; ambiguous cases
include an explicit explanation in the ``reason`` field.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from classifier.pdf_extractor import extract_pdf_info
from classifier.text_analyzer import analyze_text

LABEL_CLEAN = "Clean"
LABEL_LEGACY = "Legacy"
LABEL_CORRUPTED = "Corrupted"
LABEL_SCANNED = "Scanned"

ALL_LABELS = (LABEL_CLEAN, LABEL_LEGACY, LABEL_CORRUPTED, LABEL_SCANNED)

# Known legacy (non-Unicode) Kannada font name fragments (lowercase).
# Standard Unicode fonts like Tunga, Noto Sans Kannada, Nirmala UI, Kedage,
# Mallige, and Lohit Kannada are intentionally excluded.
DEFAULT_LEGACY_FONT_PATTERNS: tuple[str, ...] = (
    "nudi",
    "baraha",
    "brh",
    "shree-kan",
    "shreek",
    "shreelipi",
    "sreelipi",
    "anu",
    "kaveri",
    "kn-tt",
    "kannada-tt",
    "akruti",
    "aps-kan",
    "prakashak",
    "kalika",
    "bhashabharati",
)

# PDF embedded fonts frequently carry a 6-uppercase-letter subset tag: ABCDEF+FontName
_SUBSET_PREFIX_RE = re.compile(r"^[A-Z]{6}\+")

# Latin-1 Supplement characters commonly produced by legacy Kannada ASCII-mapped fonts
# (e.g., Nudi/Baraha glyphs such as À, £, ß, ª, ¥, ¨, ¸, ¤, ¦, §, ©, «, ¬, ®).
_LEGACY_EXTENDED_LATIN_RE = re.compile(r"[\u00A1-\u00FF]")


@dataclass(frozen=True)
class ClassificationThresholds:
    """Configurable thresholds controlling heuristic page classification.

    Attributes:
        min_meaningful_chars: Minimum non-whitespace characters required for a
            text-only page (without embedded images) to be treated as having a
            text layer rather than empty/scanned.
        min_meaningful_chars_with_image: Minimum non-whitespace characters
            required when embedded images are present; pages below this with
            images are treated as scanned (e.g. page numbers on scanned sheets).
        clean_kannada_min_pct: Minimum Kannada character percentage expected for
            predominantly Kannada Unicode pages.
        legacy_latin_min_pct: Minimum Latin percentage required (alongside legacy
            font indicators or legacy glyph patterns) to classify as Legacy.
        legacy_kannada_max_pct: Maximum Kannada Unicode percentage allowed when
            classifying a page as Legacy.
        legacy_extended_latin_min_ratio: Minimum ratio of Latin-1 Supplement
            characters (U+00A1..U+00FF) to total non-whitespace characters to
            flag legacy encoding even without a recognized legacy font name.
        min_stray_count_for_corrupted: Minimum stray vowel signs needed on a
            long page to trigger Corrupted even if the per-character rate is low.
        stray_ratio_for_corrupted: Minimum ratio of suspicious Kannada marks to
            total Kannada characters to trigger Corrupted when at least one
            suspicious mark is present.
    """

    min_meaningful_chars: int = 1
    min_meaningful_chars_with_image: int = 15
    clean_kannada_min_pct: float = 50.0
    legacy_latin_min_pct: float = 50.0
    legacy_kannada_max_pct: float = 25.0
    legacy_extended_latin_min_ratio: float = 0.08
    min_stray_count_for_corrupted: int = 2
    stray_ratio_for_corrupted: float = 0.02


def _normalize_font_name(font_name: str) -> str:
    """Strip PDF subset prefix (e.g., ABCDEF+Nudi01e -> nudi01e) and lowercase."""
    cleaned = _SUBSET_PREFIX_RE.sub("", font_name.strip())
    return cleaned.lower()


def find_legacy_font_matches(
    fonts: list[str],
    legacy_patterns: tuple[str, ...] = DEFAULT_LEGACY_FONT_PATTERNS,
) -> list[str]:
    """Return font names that match known legacy Kannada font patterns."""
    matches: list[str] = []
    for font in fonts:
        normalized = _normalize_font_name(font)
        if any(pattern in normalized for pattern in legacy_patterns):
            matches.append(font)
    return matches


def _count_legacy_extended_latin(text: str) -> int:
    """Count Latin-1 Supplement characters common in legacy-encoded PDF text."""
    return len(_LEGACY_EXTENDED_LATIN_RE.findall(text))


def classify_page(
    page_data: dict[str, Any],
    thresholds: ClassificationThresholds | None = None,
) -> dict[str, Any]:
    """Classify a single extracted PDF page into Clean, Legacy, Corrupted, or Scanned.

    Args:
        page_data: Dictionary returned per page by ``extract_pdf_info``, or a
            compatible dictionary with ``page_number``, ``text``, and ``fonts``.
        thresholds: Optional ``ClassificationThresholds`` instance.

    Returns:
        Structured classification result dictionary with label, reason,
        extracted text, fonts, ratio stats, and suspicious pattern details.
    """
    cfg = thresholds or ClassificationThresholds()

    page_number = int(page_data.get("page_number", 1))
    text = page_data.get("text") or ""
    fonts = list(page_data.get("fonts") or [])
    has_images = bool(page_data.get("has_images", False))
    image_count = int(page_data.get("image_count", 0))
    has_drawings = bool(page_data.get("has_drawings", False))
    page_image = page_data.get("page_image")

    non_ws_chars = int(
        page_data.get("non_whitespace_char_count", len("".join(text.split())))
    )
    char_count = int(page_data.get("char_count", len(text)))

    analysis = analyze_text(text)
    kannada_pct = float(analysis["kannada_percentage"])
    latin_pct = float(analysis["latin_percentage"])
    kannada_count = int(analysis["kannada_count"])
    total_relevant = int(analysis["total_relevant_chars"])

    stray_count = int(analysis["stray_vowel_sign_count"])
    total_suspicious = int(analysis["total_suspicious_count"])
    replacement_count = int(analysis["replacement_char_count"])
    pua_count = int(analysis["private_use_char_count"])
    control_count = int(analysis["control_char_count"])

    legacy_font_matches = find_legacy_font_matches(fonts)
    ext_latin_count = _count_legacy_extended_latin(text)
    ext_latin_ratio = (ext_latin_count / non_ws_chars) if non_ws_chars > 0 else 0.0

    # 1. Check for Scanned / no meaningful extractable text
    is_empty_text = non_ws_chars < cfg.min_meaningful_chars
    is_minimal_text_with_image = (
        has_images and non_ws_chars < cfg.min_meaningful_chars_with_image
    )

    if is_empty_text or is_minimal_text_with_image:
        if has_images and is_empty_text:
            reason = (
                f"No extractable text layer found and {image_count} embedded image(s) "
                "detected; page appears scanned and requires OCR."
            )
        elif has_images and is_minimal_text_with_image:
            reason = (
                f"Only {non_ws_chars} non-whitespace character(s) extracted alongside "
                f"{image_count} embedded image(s); page likely scanned and requires OCR."
            )
        elif has_drawings:
            reason = (
                "No extractable text layer found; vector drawings detected without "
                "selectable text. Visual inspection or OCR recommended."
            )
        else:
            reason = (
                "No extractable text layer and no embedded images detected "
                "(blank or empty page; grouped under Scanned for inspection)."
            )

        return _build_result(
            page_number=page_number,
            classification=LABEL_SCANNED,
            reason=reason,
            text=text,
            fonts=fonts,
            analysis=analysis,
            char_count=char_count,
            non_ws_chars=non_ws_chars,
            has_images=has_images,
            image_count=image_count,
            page_image=page_image,
            legacy_font_matches=legacy_font_matches,
        )

    # 2. Check for Corrupted Unicode / damaged text layer
    kannada_suspicious_count = (
        stray_count
        + int(analysis["misplaced_virama_count"])
        + int(analysis["misplaced_modifier_count"])
    )
    suspicious_kannada_ratio = (
        (kannada_suspicious_count / kannada_count) if kannada_count > 0 else 0.0
    )
    has_structural_kannada_corruption = (
        kannada_suspicious_count >= cfg.min_stray_count_for_corrupted
        or (
            kannada_suspicious_count >= 1
            and suspicious_kannada_ratio >= cfg.stray_ratio_for_corrupted
        )
    )
    has_encoding_corruption = (
        replacement_count > 0 or pua_count > 0 or control_count > 0
    )

    # Note: If a page uses PUA glyphs with a legacy font and has no Kannada Unicode,
    # it may be custom-encoded legacy font rather than broken Unicode; handle both clearly.
    if has_structural_kannada_corruption or (
        has_encoding_corruption and not (legacy_font_matches and kannada_count == 0)
    ):
        details = "; ".join(analysis["suspicious_patterns"]) or "damaged text structure"
        reason = (
            f"Text layer contains suspicious or damaged Unicode structures ({details})."
        )
        return _build_result(
            page_number=page_number,
            classification=LABEL_CORRUPTED,
            reason=reason,
            text=text,
            fonts=fonts,
            analysis=analysis,
            char_count=char_count,
            non_ws_chars=non_ws_chars,
            has_images=has_images,
            image_count=image_count,
            page_image=page_image,
            legacy_font_matches=legacy_font_matches,
        )

    # 3. Check for Legacy font encoding (font info + text ratio combined)
    has_legacy_latin_profile = (
        latin_pct >= cfg.legacy_latin_min_pct
        and kannada_pct <= cfg.legacy_kannada_max_pct
    )
    has_legacy_glyph_soup = (
        ext_latin_count >= 2
        and ext_latin_ratio >= cfg.legacy_extended_latin_min_ratio
        and kannada_pct <= cfg.legacy_kannada_max_pct
    )

    if legacy_font_matches and has_legacy_latin_profile:
        reason = (
            f"Legacy font(s) detected ({', '.join(legacy_font_matches)}) together with "
            f"high Latin ratio ({latin_pct:.1f}% Latin vs {kannada_pct:.1f}% Kannada Unicode), "
            "indicating legacy glyph-to-ASCII encoding."
        )
        return _build_result(
            page_number=page_number,
            classification=LABEL_LEGACY,
            reason=reason,
            text=text,
            fonts=fonts,
            analysis=analysis,
            char_count=char_count,
            non_ws_chars=non_ws_chars,
            has_images=has_images,
            image_count=image_count,
            page_image=page_image,
            legacy_font_matches=legacy_font_matches,
        )

    if has_legacy_glyph_soup:
        font_note = (
            f"with font(s) {', '.join(fonts)}" if fonts else "with no font metadata"
        )
        reason = (
            f"High Latin-1 extended glyph density ({ext_latin_count} character(s), "
            f"{ext_latin_ratio * 100:.1f}% of text) and low Kannada Unicode ({kannada_pct:.1f}%) "
            f"{font_note}; text strongly resembles legacy-encoded Kannada."
        )
        return _build_result(
            page_number=page_number,
            classification=LABEL_LEGACY,
            reason=reason,
            text=text,
            fonts=fonts,
            analysis=analysis,
            char_count=char_count,
            non_ws_chars=non_ws_chars,
            has_images=has_images,
            image_count=image_count,
            page_image=page_image,
            legacy_font_matches=legacy_font_matches,
        )

    # 4. Otherwise Clean (with explicit reasoning for edge/ambiguous cases)
    if kannada_pct >= cfg.clean_kannada_min_pct:
        if legacy_font_matches:
            reason = (
                f"Ambiguous font metadata ({', '.join(legacy_font_matches)}), but text "
                f"is {kannada_pct:.1f}% valid Kannada Unicode with {total_suspicious} "
                "suspicious mark(s); font name alone does not override valid Unicode."
            )
        elif total_suspicious > 0:
            reason = (
                f"Readable Unicode Kannada text ({kannada_pct:.1f}% Kannada) with minor "
                f"isolated anomalies ({total_suspicious}) below corruption threshold."
            )
        else:
            reason = (
                f"Readable Unicode Kannada text layer ({kannada_pct:.1f}% Kannada, "
                f"{latin_pct:.1f}% Latin) with no suspicious patterns detected."
            )
    elif kannada_count > 0:
        reason = (
            f"Mixed Unicode page ({kannada_pct:.1f}% Kannada, {latin_pct:.1f}% Latin) "
            "without legacy font or structural corruption indicators."
        )
    elif total_relevant == 0:
        reason = (
            "Text layer contains only digits, punctuation, or symbols without Kannada/Latin "
            "corruption; classified as Clean (ambiguous non-alphabetic page)."
        )
    else:
        reason = (
            f"Ambiguous non-Kannada Unicode text layer (0.0% Kannada, {latin_pct:.1f}% Latin) "
            "using standard font(s); no legacy Kannada font or corruption indicators found."
        )

    return _build_result(
        page_number=page_number,
        classification=LABEL_CLEAN,
        reason=reason,
        text=text,
        fonts=fonts,
        analysis=analysis,
        char_count=char_count,
        non_ws_chars=non_ws_chars,
        has_images=has_images,
        image_count=image_count,
        page_image=page_image,
        legacy_font_matches=legacy_font_matches,
    )


def _build_result(
    *,
    page_number: int,
    classification: str,
    reason: str,
    text: str,
    fonts: list[str],
    analysis: dict[str, Any],
    char_count: int,
    non_ws_chars: int,
    has_images: bool,
    image_count: int,
    page_image: Any,
    legacy_font_matches: list[str],
) -> dict[str, Any]:
    """Assemble a consistent page classification result dictionary."""
    return {
        "page_number": page_number,
        "classification": classification,
        "reason": reason,
        "extracted_text": text,
        "fonts": fonts,
        "legacy_font_matches": legacy_font_matches,
        "kannada_latin_ratio": {
            "total_relevant_chars": analysis["total_relevant_chars"],
            "kannada_count": analysis["kannada_count"],
            "latin_count": analysis["latin_count"],
            "kannada_percentage": analysis["kannada_percentage"],
            "latin_percentage": analysis["latin_percentage"],
        },
        "suspicious_info": {
            "stray_vowel_sign_count": analysis["stray_vowel_sign_count"],
            "misplaced_virama_count": analysis["misplaced_virama_count"],
            "misplaced_modifier_count": analysis["misplaced_modifier_count"],
            "replacement_char_count": analysis["replacement_char_count"],
            "private_use_char_count": analysis["private_use_char_count"],
            "control_char_count": analysis["control_char_count"],
            "total_suspicious_count": analysis["total_suspicious_count"],
            "suspicious_patterns": analysis["suspicious_patterns"],
            "stray_details": analysis["stray_details"],
        },
        "char_count": char_count,
        "non_whitespace_char_count": non_ws_chars,
        "has_images": has_images,
        "image_count": image_count,
        "page_image": page_image,
    }


def classify_document(
    pdf_path: str | Path,
    thresholds: ClassificationThresholds | None = None,
    render_images: str = "auto",
) -> dict[str, Any]:
    """Extract and classify every page of a PDF document."""
    cfg = thresholds or ClassificationThresholds()
    pdf_info = extract_pdf_info(
        pdf_path,
        render_images=render_images,
        low_text_threshold=cfg.min_meaningful_chars_with_image,
    )
    classified_pages = [
        classify_page(page_data, thresholds=cfg) for page_data in pdf_info["pages"]
    ]
    return {
        "file_name": pdf_info["file_name"],
        "file_path": pdf_info["file_path"],
        "page_count": pdf_info["page_count"],
        "pages": classified_pages,
        "thresholds": asdict(cfg),
    }
