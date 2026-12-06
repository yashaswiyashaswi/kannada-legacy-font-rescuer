# kannada-legacy-font-rescuer
An intelligent Kannada document recovery system that converts legacy-encoded, corrupted and scanned PDFs into searchable Unicode documents using font conversion, OCR, AI verification and RAG.

---

## Person 1 Module — Classifier & UI

This branch (`feature/classifier-ui`) implements **Person 1's independent module**: PDF extraction, Kannada Unicode / Latin ratio analysis, stray vowel-sign detection, 4-way page classification, result formatting, and the Streamlit inspection dashboard.

### Responsibilities
- Extract per-page text, PDF text-dictionary font names, character counts, image indicators, and page previews using **PyMuPDF (`fitz`)**.
- Compute Kannada Unicode vs. Latin character ratios (ignoring whitespace, ordinary punctuation, and digits).
- Detect stray Kannada dependent vowel signs, misplaced viramas/modifiers, and replacement/corrupted characters while respecting valid Kannada Unicode combining sequences.
- Classify every PDF page into **Clean**, **Legacy**, **Corrupted**, or **Scanned** with explainable reasoning and configurable thresholds.
- Provide a clean blue-and-white **Streamlit** dashboard with summary metrics, filterable page tables, page-level previews, a before/after text comparison interface, and CSV/TXT downloads.

---

## Folder Structure

```text
kannada-legacy-font-rescuer/
│
├── classifier/
│   ├── __init__.py
│   ├── pdf_extractor.py
│   ├── text_analyzer.py
│   ├── page_classifier.py
│   └── result_formatter.py
│
├── tests/
│   ├── test_pdf_extractor.py
│   ├── test_text_analyzer.py
│   └── test_page_classifier.py
│
├── sample_pdfs/
│   └── .gitkeep
│
├── app.py
├── requirements.txt
├── README.md
├── .gitignore
└── .streamlit/
    └── config.toml
```

---

## Installation

Requires **Python 3.10 or later**.

```bash
pip install -r requirements.txt
```

## Running the Streamlit Application

```bash
streamlit run app.py
```

## Running Tests

```bash
python -m pytest tests/ -v
```

---

## Classification Logic & Configurable Thresholds

Every page receives exactly one label via `classify_page()` in `classifier/page_classifier.py`, controlled by `ClassificationThresholds`:

1. **Scanned**: Pages with no meaningful extractable text (`non_whitespace_char_count < min_meaningful_chars`, or fewer than `min_meaningful_chars_with_image` characters when embedded images are present). Page images are rendered for downstream OCR.
2. **Corrupted**: Pages with an existing text layer containing stray Kannada dependent vowel signs (e.g., after whitespace, at text start, after virama, or stacked), misplaced viramas/Anusvara/Visarga, Unicode replacement characters (`U+FFFD`), or unexpected Private Use / control characters above configured thresholds.
3. **Legacy**: Pages where **both** font metadata (`Nudi`, `Baraha`, `BRH`, `Shree-Lipi`, `Anu`, `Kaveri`, etc.) and high Latin / low Kannada Unicode ratios (or high Latin-1 extended glyph density typical of ASCII-mapped Kannada fonts) indicate legacy font encoding. Font names alone never force a `Legacy` label when valid Kannada Unicode text is present.
4. **Clean**: Pages with readable Kannada Unicode text and no significant suspicious patterns (or standard non-Kannada Unicode pages, which are clearly explained in the `reason` field).

---

## Known Limitations

- **Rule-based heuristics are not infallible**: Unicode sequence checks validate structural syllable rules (e.g., dependent vowel signs following consonants) rather than dictionary correctness or grammar.
- **Ambiguous non-Kannada pages**: Pure English or numeric pages without legacy Kannada font indicators fall back to `Clean` with an explicit ambiguity explanation in `reason`.
- **Decomposed / archaic text**: Uncommon Sanskritized conjuncts or atypical Unicode encodings may produce edge cases; thresholds can be adjusted in `ClassificationThresholds` or the Streamlit sidebar.
- **Real-world PDF validation**: Unit tests validate synthetic PyMuPDF documents and rule logic; full accuracy should be benchmarked against your team's real legacy Kannada PDF corpus in `sample_pdfs/`.

---

## Integration Points for Teammates

Person 1's module is intentionally independent of the conversion, OCR, and AI QA engines:

- **Person 2 — Conversion Engine**:
  - Expected function: `convert(text: str, font: str) -> str`
  - Connect via `PERSON_2_CONVERTER` in `app.py` or pass `converter=convert` to `classifier.result_formatter.prepare_text_comparison()`.
- **Person 3 — Validator & OCR**:
  - Expected functions: `score(text: str)` and `ocr_page(page)`
  - Connect via `PERSON_3_SCORER` and `PERSON_3_OCR` in `app.py`, or pass `scorer=score` to `prepare_text_comparison()`.
  - Scanned pages expose rendered `PIL.Image.Image` previews via `page["page_image"]` and `classifier.pdf_extractor.render_page_image()`.

