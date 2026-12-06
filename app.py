"""Streamlit Dashboard for Kannada Legacy-Font Rescuer (Person 1: Classifier & UI).

Provides PDF upload, per-page classification (Clean, Legacy, Corrupted, Scanned),
document summary metrics, filterable page tables, detailed page inspection,
before/after text comparison with integration hooks for Persons 2 and 3, and
CSV/TXT downloads.
"""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path
from typing import Any, Callable

import pymupdf as fitz
import streamlit as st

from classifier.page_classifier import (
    ALL_LABELS,
    ClassificationThresholds,
    classify_document,
)
from classifier.pdf_extractor import (
    EmptyPDFError,
    InvalidPDFError,
    PDFExtractionError,
    PDFPasswordError,
    render_page_image,
)
from classifier.result_formatter import (
    format_extracted_text_export,
    generate_document_summary,
    prepare_text_comparison,
    results_to_dataframe,
    summary_to_dataframe,
)

# ---------------------------------------------------------------------------
# Integration Hooks for Teammates (Person 2 & Person 3)
# ---------------------------------------------------------------------------
# Person 2 (Conversion Engine):
#   from converter import convert  # Expected signature: convert(text: str, font: str) -> str
# Person 3 (Validator & OCR):
#   from validator import score    # Expected signature: score(text: str) -> Any
#   from ocr import ocr_page       # Expected signature: ocr_page(page) -> str
PERSON_2_CONVERTER: Callable[[str, str], str] | None = None
PERSON_3_SCORER: Callable[[str], Any] | None = None
PERSON_3_OCR: Callable[[Any], str] | None = None

st.set_page_config(
    page_title="Kannada Legacy-Font Rescuer",
    page_icon="📄",
    layout="wide",
    initial_sidebar_state="expanded",
)

CUSTOM_CSS = """
<style>
    .main-header {
        background: linear-gradient(135deg, #1E3A8A 0%, #2563EB 100%);
        color: #FFFFFF;
        padding: 1.4rem 1.8rem;
        border-radius: 12px;
        margin-bottom: 1.25rem;
        box-shadow: 0 2px 8px rgba(30, 58, 138, 0.14);
    }
    .main-header h1 {
        margin: 0;
        font-size: 1.85rem;
        font-weight: 700;
        color: #FFFFFF;
    }
    .main-header p {
        margin: 0.4rem 0 0 0;
        font-size: 0.98rem;
        color: #DBEAFE;
    }
    .status-badge {
        display: inline-block;
        padding: 0.25rem 0.7rem;
        border-radius: 999px;
        font-weight: 600;
        font-size: 0.85rem;
        border: 1px solid transparent;
    }
    .badge-clean {
        background-color: #DBEAFE;
        color: #1E40AF;
        border-color: #93C5FD;
    }
    .badge-legacy {
        background-color: #FEF3C7;
        color: #92400E;
        border-color: #FCD34D;
    }
    .badge-corrupted {
        background-color: #FEE2E2;
        color: #991B1B;
        border-color: #FCA5A5;
    }
    .badge-scanned {
        background-color: #E2E8F0;
        color: #334155;
        border-color: #CBD5E1;
    }
    .info-card {
        background-color: #FFFFFF;
        border: 1px solid #DBEAFE;
        border-radius: 10px;
        padding: 1rem 1.2rem;
        margin-bottom: 0.85rem;
    }
    div[data-testid="stMetric"] {
        background-color: #FFFFFF;
        border: 1px solid #DBEAFE;
        border-left: 4px solid #2563EB;
        padding: 0.8rem 1rem;
        border-radius: 10px;
    }
</style>
"""

st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


def _format_file_size(num_bytes: int) -> str:
    """Return a human-readable file size string."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _badge_html(classification: str) -> str:
    """Return styled HTML badge for a page classification label."""
    css_map = {
        "Clean": "badge-clean",
        "Legacy": "badge-legacy",
        "Corrupted": "badge-corrupted",
        "Scanned": "badge-scanned",
    }
    css_class = css_map.get(classification, "badge-scanned")
    return f'<span class="status-badge {css_class}">{classification}</span>'


def _render_page_on_demand(pdf_bytes: bytes, page_number: int, dpi: int = 150) -> Any:
    """Render a single page image from uploaded PDF bytes for UI preview."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        page = doc.load_page(page_number - 1)
        return render_page_image(page, dpi=dpi)
    finally:
        doc.close()


@st.cache_data(show_spinner=False)
def _analyze_uploaded_pdf(
    file_bytes: bytes,
    file_name: str,
    thresholds_dict: dict[str, Any],
) -> dict[str, Any]:
    """Write uploaded bytes to a temporary file, classify pages, and clean up."""
    thresholds = ClassificationThresholds(**thresholds_dict)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp_file:
            tmp_file.write(file_bytes)
            tmp_path = Path(tmp_file.name)

        result = classify_document(tmp_path, thresholds=thresholds, render_images="auto")
        result["file_name"] = file_name
        return result
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _render_sidebar() -> ClassificationThresholds:
    """Render sidebar navigation, thresholds, and module integration status."""
    st.sidebar.title("Navigation & Settings")
    st.sidebar.markdown(
        "Use the tabs in the main workspace to inspect page classifications, "
        "character metrics, before/after text comparison, and exports."
    )

    with st.sidebar.expander("Classification Thresholds", expanded=False):
        clean_min = st.slider(
            "Clean Kannada Min (%)",
            min_value=10.0,
            max_value=95.0,
            value=50.0,
            step=5.0,
            help="Minimum Kannada character percentage for standard Unicode Kannada pages.",
        )
        legacy_latin_min = st.slider(
            "Legacy Latin Min (%)",
            min_value=10.0,
            max_value=95.0,
            value=50.0,
            step=5.0,
            help="Minimum Latin percentage combined with legacy font indicators.",
        )
        min_chars_img = st.number_input(
            "Scanned Threshold (chars with image)",
            min_value=1,
            max_value=100,
            value=15,
            step=1,
            help="Pages with embedded images and fewer characters than this are classified as Scanned.",
        )
        min_stray = st.number_input(
            "Corrupted Min Stray Signs",
            min_value=1,
            max_value=20,
            value=2,
            step=1,
            help="Minimum stray vowel signs or misplaced marks on long pages to mark as Corrupted.",
        )

    st.sidebar.markdown("---")
    st.sidebar.subheader("Team Module Status")
    st.sidebar.success("Person 1 (Classifier & UI): Active")
    if PERSON_2_CONVERTER is not None:
        st.sidebar.success("Person 2 (Conversion): Connected")
    else:
        st.sidebar.info("Person 2 (Conversion): Awaiting integration")

    if PERSON_3_OCR is not None or PERSON_3_SCORER is not None:
        st.sidebar.success("Person 3 (Validator & OCR): Connected")
    else:
        st.sidebar.info("Person 3 (Validator & OCR): Awaiting integration")

    return ClassificationThresholds(
        min_meaningful_chars_with_image=int(min_chars_img),
        clean_kannada_min_pct=float(clean_min),
        legacy_latin_min_pct=float(legacy_latin_min),
        min_stray_count_for_corrupted=int(min_stray),
    )


def main() -> None:
    """Run the Kannada Legacy-Font Rescuer Streamlit application."""
    st.markdown(
        """
        <div class="main-header">
            <h1>Kannada Legacy-Font Rescuer</h1>
            <p>Intelligent PDF page diagnostics, Kannada Unicode analysis, and recovery inspection dashboard (Person 1: Classifier &amp; UI)</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    thresholds = _render_sidebar()

    if "recovered_texts" not in st.session_state:
        st.session_state["recovered_texts"] = {}
    if "active_file_hash" not in st.session_state:
        st.session_state["active_file_hash"] = None

    # A. Home / Upload Section
    st.subheader("Upload PDF Document")
    uploaded_file = st.file_uploader(
        "Choose a Kannada PDF file to analyze",
        type=["pdf"],
        help="Only .pdf files are supported. Encrypted or invalid PDFs will show a clear diagnostic message.",
    )

    if uploaded_file is None:
        st.info(
            "Upload a PDF document above to inspect page-level classifications "
            "(Clean, Legacy, Corrupted, or Scanned), font metadata, and Kannada/Latin ratios."
        )
        with st.expander("How the 4-way page classification works"):
            st.markdown(
                """
                - **Clean**: Readable Kannada Unicode text layer without significant structural anomalies.
                - **Legacy**: Text layer using legacy non-Unicode Kannada fonts (e.g., Nudi, Baraha, Shree-Lipi) combined with high Latin/extended-Latin character ratios.
                - **Corrupted**: Existing text layer containing stray Kannada vowel signs, misplaced viramas/modifiers, or replacement characters.
                - **Scanned**: No meaningful extractable text layer; page image is rendered for downstream OCR (Person 3).
                """
            )
        return

    file_name = uploaded_file.name
    file_bytes = uploaded_file.getvalue()
    file_size = len(file_bytes)

    if not file_name.lower().endswith(".pdf"):
        st.error(
            f"Unsupported file type for '{file_name}'. Please upload a valid PDF (.pdf) file."
        )
        return

    if file_size == 0:
        st.error(f"The uploaded file '{file_name}' is empty (0 bytes).")
        return

    file_hash = hashlib.sha256(file_bytes).hexdigest()
    if st.session_state["active_file_hash"] != file_hash:
        st.session_state["active_file_hash"] = file_hash
        st.session_state["recovered_texts"] = {}

    meta_col1, meta_col2 = st.columns([3, 1])
    with meta_col1:
        st.markdown(f"**Uploaded File:** `{file_name}`")
    with meta_col2:
        st.markdown(f"**File Size:** `{_format_file_size(file_size)}`")

    thresholds_dict = {
        "min_meaningful_chars": thresholds.min_meaningful_chars,
        "min_meaningful_chars_with_image": thresholds.min_meaningful_chars_with_image,
        "clean_kannada_min_pct": thresholds.clean_kannada_min_pct,
        "legacy_latin_min_pct": thresholds.legacy_latin_min_pct,
        "legacy_kannada_max_pct": thresholds.legacy_kannada_max_pct,
        "legacy_extended_latin_min_ratio": thresholds.legacy_extended_latin_min_ratio,
        "min_stray_count_for_corrupted": thresholds.min_stray_count_for_corrupted,
        "stray_ratio_for_corrupted": thresholds.stray_ratio_for_corrupted,
    }

    try:
        with st.spinner("Extracting text, font metadata, and classifying pages..."):
            doc_results = _analyze_uploaded_pdf(file_bytes, file_name, thresholds_dict)
    except PDFPasswordError as exc:
        st.error(f"Password-Protected PDF: {exc}")
        return
    except EmptyPDFError as exc:
        st.error(f"Empty PDF: {exc}")
        return
    except InvalidPDFError as exc:
        st.error(f"Invalid PDF: {exc}")
        return
    except PDFExtractionError as exc:
        st.error(f"PDF Processing Error: {exc}")
        return
    except Exception as exc:
        st.error(f"Unexpected error while processing '{file_name}': {exc}")
        return

    summary = generate_document_summary(doc_results, file_name=file_name)
    results_df = results_to_dataframe(doc_results)
    summary_df = summary_to_dataframe(summary)
    pages = doc_results["pages"]

    # B. Document Summary
    st.markdown("---")
    st.subheader("Document Summary")
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Total Pages", summary["total_pages"])
    m2.metric("Clean Pages", summary["clean_pages"])
    m3.metric("Legacy Pages", summary["legacy_pages"])
    m4.metric("Corrupted Pages", summary["corrupted_pages"])
    m5.metric("Scanned Pages", summary["scanned_pages"])

    tab_overview, tab_details, tab_compare, tab_export = st.tabs(
        [
            "Classification Table",
            "Page Details",
            "Before / After Comparison",
            "Downloads & Integration",
        ]
    )

    # C. Page-wise Classification Table
    with tab_overview:
        st.subheader("Page-wise Classification Table")
        selected_categories = st.multiselect(
            "Filter by Classification Category",
            options=list(ALL_LABELS),
            default=list(ALL_LABELS),
        )
        filtered_df = results_df[results_df["Classification"].isin(selected_categories)]
        st.dataframe(
            filtered_df,
            use_container_width=True,
            hide_index=True,
        )
        if filtered_df.empty:
            st.warning("No pages match the selected classification filter.")

    # D. Page Details
    with tab_details:
        st.subheader("Page-Level Inspection")
        page_options = {
            f"Page {p['page_number']} — {p['classification']}": p for p in pages
        }
        selected_label = st.selectbox(
            "Select a page to inspect",
            options=list(page_options.keys()),
        )
        selected_page = page_options[selected_label]

        d_left, d_right = st.columns([3, 2])
        with d_left:
            st.markdown(
                f"#### Page {selected_page['page_number']} &nbsp; "
                f"{_badge_html(selected_page['classification'])}",
                unsafe_allow_html=True,
            )
            st.markdown(f"**Reason:** {selected_page['reason']}")
            fonts_display = ", ".join(selected_page["fonts"]) or "None detected"
            st.markdown(f"**Detected Fonts:** `{fonts_display}`")
            if selected_page["legacy_font_matches"]:
                st.warning(
                    "Legacy font name pattern(s) matched: "
                    + ", ".join(selected_page["legacy_font_matches"])
                )

            ratio = selected_page["kannada_latin_ratio"]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Kannada %", f"{ratio['kannada_percentage']:.1f}%")
            c2.metric("Latin %", f"{ratio['latin_percentage']:.1f}%")
            c3.metric("Kannada Chars", ratio["kannada_count"])
            c4.metric("Latin Chars", ratio["latin_count"])

            suspicious = selected_page["suspicious_info"]
            st.markdown("**Suspicious Text Structure Analysis**")
            if suspicious["suspicious_patterns"]:
                for pattern_msg in suspicious["suspicious_patterns"]:
                    st.markdown(f"- {pattern_msg}")
                if suspicious["stray_details"]:
                    with st.expander("View detected suspicious character positions"):
                        st.dataframe(
                            suspicious["stray_details"],
                            use_container_width=True,
                            hide_index=True,
                        )
            else:
                st.success("No suspicious Kannada Unicode patterns detected on this page.")

            st.markdown("**Extracted Text**")
            st.text_area(
                "Extracted text layer",
                value=selected_page["extracted_text"] or "[No extractable text on this page]",
                height=240,
                disabled=True,
                key=f"detail_text_{selected_page['page_number']}",
                label_visibility="collapsed",
            )

        with d_right:
            st.markdown("**Rendered Page Preview**")
            preview_image = selected_page.get("page_image")
            if preview_image is None:
                if st.checkbox(
                    "Render preview image for this page",
                    value=selected_page["classification"] == "Scanned",
                    key=f"render_chk_{selected_page['page_number']}",
                ):
                    preview_image = _render_page_on_demand(
                        file_bytes, selected_page["page_number"]
                    )
            if preview_image is not None:
                st.image(
                    preview_image,
                    caption=f"Page {selected_page['page_number']} ({selected_page['classification']})",
                    use_container_width=True,
                )
            else:
                st.info(
                    "Page preview is automatically pre-rendered for Scanned/low-text pages. "
                    "Check the box above to render this page."
                )

    # E. Before / After Text Comparison
    with tab_compare:
        st.subheader("Before / After Text Comparison")
        st.info(
            "Conversion and OCR belong to Persons 2 and 3. When Person 2's "
            "`convert(text, font)` module is connected, recovered Unicode text appears "
            "automatically. Until then, you can supply or paste sample recovered text "
            "below to test the comparison interface."
        )

        comp_page_num = st.selectbox(
            "Select Page for Comparison",
            options=[p["page_number"] for p in pages],
            format_func=lambda n: (
                f"Page {n} ({pages[n - 1]['classification']})"
            ),
            key="compare_page_select",
        )
        current_page = pages[comp_page_num - 1]
        current_fonts = ", ".join(current_page["fonts"]) or "None"
        st.caption(
            f"Classification: **{current_page['classification']}** | "
            f"Detected Font(s): `{current_fonts}`"
        )

        existing_manual = st.session_state["recovered_texts"].get(comp_page_num, "")
        manual_input = st.text_area(
            "Supply Recovered Unicode Text (Integration / Test Input for Selected Page)",
            value=existing_manual,
            height=120,
            placeholder="Paste recovered Unicode text from Person 2's converter or Person 3's OCR to preview side-by-side...",
            key=f"manual_recovered_{comp_page_num}",
        )
        if manual_input.strip():
            st.session_state["recovered_texts"][comp_page_num] = manual_input
        elif comp_page_num in st.session_state["recovered_texts"]:
            del st.session_state["recovered_texts"][comp_page_num]

        comparisons = prepare_text_comparison(
            doc_results,
            converter=PERSON_2_CONVERTER,
            recovered_texts=st.session_state["recovered_texts"],
            scorer=PERSON_3_SCORER,
        )
        comp_entry = comparisons[comp_page_num - 1]

        before_col, after_col = st.columns(2)
        with before_col:
            st.markdown("##### Before: Original Extracted Text")
            st.text_area(
                "Original extracted text",
                value=comp_entry["original_text"] or "[No extractable text]",
                height=280,
                disabled=True,
                key=f"before_view_{comp_page_num}",
                label_visibility="collapsed",
            )
        with after_col:
            st.markdown("##### After: Recovered Unicode Text")
            st.caption(f"Source: {comp_entry['recovery_source']}")
            st.text_area(
                "Recovered Unicode text",
                value=(
                    comp_entry["recovered_text"]
                    if comp_entry["recovered_text"] is not None
                    else "[Recovered text not yet supplied — connect Person 2 convert(text, font) or enter sample text above]"
                ),
                height=280,
                disabled=True,
                key=f"after_view_{comp_page_num}",
                label_visibility="collapsed",
            )
            if comp_entry["validation_score"] is not None:
                st.markdown(
                    f"**Person 3 Validation Score:** `{comp_entry['validation_score']}`"
                )

    # F. Download Results & Integration Info
    with tab_export:
        st.subheader("Download Results")
        base_stem = Path(file_name).stem

        dl1, dl2, dl3 = st.columns(3)
        with dl1:
            st.download_button(
                label="Download Page Classification (CSV)",
                data=results_df.to_csv(index=False).encode("utf-8"),
                file_name=f"{base_stem}_page_classification.csv",
                mime="text/csv",
                use_container_width=True,
            )
        with dl2:
            st.download_button(
                label="Download Document Summary (CSV)",
                data=summary_df.to_csv(index=False).encode("utf-8"),
                file_name=f"{base_stem}_document_summary.csv",
                mime="text/csv",
                use_container_width=True,
            )
        with dl3:
            extracted_txt = format_extracted_text_export(doc_results)
            st.download_button(
                label="Download Extracted Page Text (TXT)",
                data=extracted_txt.encode("utf-8"),
                file_name=f"{base_stem}_extracted_text.txt",
                mime="text/plain",
                use_container_width=True,
            )

        st.markdown("---")
        st.subheader("Integration Interfaces for Teammates")
        st.markdown(
            """
            - **Person 2 — Conversion Engine:** Expected signature `convert(text: str, font: str) -> str`
              (connected via `PERSON_2_CONVERTER` in `app.py` or `prepare_text_comparison(..., converter=convert)`).
            - **Person 3 — Validator & OCR:** Expected signatures `score(text: str)` and `ocr_page(page)`
              (connected via `PERSON_3_SCORER` / `PERSON_3_OCR` in `app.py`).
            """
        )


if __name__ == "__main__":
    main()
