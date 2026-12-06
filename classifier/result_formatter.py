"""Result formatting and team-integration helpers (Person 1).

Formats page classification outputs into Pandas DataFrames, document-level
summaries, exportable text reports, and before/after comparison records ready
for integration with Person 2 (Conversion Engine) and Person 3 (Validator & OCR).
"""

from __future__ import annotations

from typing import Any, Callable

import pandas as pd

from classifier.page_classifier import ALL_LABELS

# Type hints for external team-member integration hooks
ConverterFn = Callable[[str, str], str]  # Person 2: convert(text, font) -> unicode_text
ScorerFn = Callable[[str], Any]  # Person 3: score(text)
OcrFn = Callable[[Any], str]  # Person 3: ocr_page(page)


def _extract_pages_list(results: dict[str, Any] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize either a document result dict or a page-result list to a list."""
    if isinstance(results, dict):
        return list(results.get("pages", []))
    return list(results)


def count_classifications(
    results: dict[str, Any] | list[dict[str, Any]],
) -> dict[str, int]:
    """Count pages in each classification category (Clean, Legacy, Corrupted, Scanned)."""
    counts = {label: 0 for label in ALL_LABELS}
    for page in _extract_pages_list(results):
        label = page.get("classification")
        if label in counts:
            counts[label] += 1
    return counts


def results_to_dataframe(
    results: dict[str, Any] | list[dict[str, Any]],
) -> pd.DataFrame:
    """Convert page-wise classification results into a Pandas DataFrame."""
    pages = _extract_pages_list(results)
    rows: list[dict[str, Any]] = []

    for page in pages:
        ratio = page.get("kannada_latin_ratio", {})
        suspicious = page.get("suspicious_info", {})
        fonts = page.get("fonts") or []

        rows.append(
            {
                "Page": int(page.get("page_number", 0)),
                "Classification": page.get("classification", ""),
                "Font Names": ", ".join(fonts) if fonts else "None",
                "Kannada (%)": float(ratio.get("kannada_percentage", 0.0)),
                "Latin (%)": float(ratio.get("latin_percentage", 0.0)),
                "Suspicious Vowel Signs": int(
                    suspicious.get("stray_vowel_sign_count", 0)
                ),
                "Total Suspicious": int(suspicious.get("total_suspicious_count", 0)),
                "Characters": int(page.get("non_whitespace_char_count", 0)),
                "Reason": page.get("reason", ""),
            }
        )

    columns = [
        "Page",
        "Classification",
        "Font Names",
        "Kannada (%)",
        "Latin (%)",
        "Suspicious Vowel Signs",
        "Total Suspicious",
        "Characters",
        "Reason",
    ]
    return pd.DataFrame(rows, columns=columns)


def generate_document_summary(
    results: dict[str, Any] | list[dict[str, Any]],
    file_name: str | None = None,
) -> dict[str, Any]:
    """Build a structured document-level summary dictionary."""
    pages = _extract_pages_list(results)
    counts = count_classifications(pages)
    total_pages = (
        int(results.get("page_count", len(pages)))
        if isinstance(results, dict)
        else len(pages)
    )
    resolved_name = (
        file_name
        or (results.get("file_name") if isinstance(results, dict) else None)
        or "Uploaded PDF"
    )

    kannada_percentages = [
        float(p.get("kannada_latin_ratio", {}).get("kannada_percentage", 0.0))
        for p in pages
    ]
    avg_kannada_pct = (
        round(sum(kannada_percentages) / len(kannada_percentages), 2)
        if kannada_percentages
        else 0.0
    )

    return {
        "file_name": resolved_name,
        "total_pages": total_pages,
        "clean_pages": counts["Clean"],
        "legacy_pages": counts["Legacy"],
        "corrupted_pages": counts["Corrupted"],
        "scanned_pages": counts["Scanned"],
        "average_kannada_percentage": avg_kannada_pct,
        "category_counts": counts,
    }


def summary_to_dataframe(summary: dict[str, Any]) -> pd.DataFrame:
    """Convert a document-level summary dict into a Pandas DataFrame for display/CSV."""
    rows = [
        {"Metric": "File Name", "Value": summary.get("file_name", "")},
        {"Metric": "Total Pages", "Value": summary.get("total_pages", 0)},
        {"Metric": "Clean Pages", "Value": summary.get("clean_pages", 0)},
        {"Metric": "Legacy Pages", "Value": summary.get("legacy_pages", 0)},
        {"Metric": "Corrupted Pages", "Value": summary.get("corrupted_pages", 0)},
        {"Metric": "Scanned Pages", "Value": summary.get("scanned_pages", 0)},
        {
            "Metric": "Average Kannada (%)",
            "Value": summary.get("average_kannada_percentage", 0.0),
        },
    ]
    return pd.DataFrame(rows)


def prepare_text_comparison(
    results: dict[str, Any] | list[dict[str, Any]],
    converter: ConverterFn | None = None,
    recovered_texts: dict[int, str] | None = None,
    scorer: ScorerFn | None = None,
) -> list[dict[str, Any]]:
    """Prepare before/after text comparison entries for each page.

    Does NOT perform legacy-font conversion or OCR itself. Recovered Unicode text
    is obtained only from:
        1. ``recovered_texts`` (mapping of ``page_number -> unicode_text``), or
        2. Person 2's ``converter(text, font)`` hook when provided.
    Optional Person 3 ``scorer(text)`` can also be attached without modifying
    Person 1's classification logic.
    """
    pages = _extract_pages_list(results)
    supplied_map = recovered_texts or {}
    comparisons: list[dict[str, Any]] = []

    for page in pages:
        page_num = int(page.get("page_number", 0))
        original_text = page.get("extracted_text", "")
        fonts = page.get("fonts") or []
        primary_font = fonts[0] if fonts else ""
        classification = page.get("classification", "")

        recovered_text: str | None = None
        source = "Not yet supplied (awaiting Person 2 / Person 3 integration)"

        if page_num in supplied_map and supplied_map[page_num] is not None:
            recovered_text = supplied_map[page_num]
            source = "Supplied input"
        elif converter is not None and original_text:
            recovered_text = converter(original_text, primary_font)
            source = "Person 2 converter hook"

        validation_score = (
            scorer(recovered_text)
            if (scorer is not None and recovered_text)
            else None
        )

        comparisons.append(
            {
                "page_number": page_num,
                "classification": classification,
                "primary_font": primary_font,
                "fonts": fonts,
                "original_text": original_text,
                "recovered_text": recovered_text,
                "recovery_source": source,
                "validation_score": validation_score,
            }
        )

    return comparisons


def format_extracted_text_export(
    results: dict[str, Any] | list[dict[str, Any]],
) -> str:
    """Format extracted text across all pages into a downloadable plain-text report."""
    pages = _extract_pages_list(results)
    sections: list[str] = []
    for page in pages:
        page_num = page.get("page_number", "?")
        label = page.get("classification", "Unknown")
        fonts = ", ".join(page.get("fonts") or []) or "None"
        text = page.get("extracted_text", "") or "[No extractable text]"
        sections.append(
            f"=== Page {page_num} | Classification: {label} | Fonts: {fonts} ===\n{text}"
        )
    return "\n\n".join(sections)
