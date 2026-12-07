# System Architecture — Kannada Legacy-Font Rescuer

> **Status Notice:** The Conversion Engine implements its adapter contracts, span scoring and selection, and the CE-10 provisional classification handoff. The shared page contracts below still await teammate approval. Recovery orchestration, OCR execution, and final page assembly are outside the implemented Conversion Engine.

---

## 1. Architectural Overview

Kannada Legacy-Font Rescuer follows a modular, pipeline-oriented architecture designed so teammates can build, test, and benchmark individual engines independently against agreed schema contracts in `backend/app/schemas/`.

### Proposed 12-Component Stack

| # | Component | Proposed Technology | Planned Location | Status |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Web Frontend | React | `frontend/` | Proposed / Uninitialized |
| 2 | Backend API | FastAPI | `backend/app/api/` | Proposed / Unimplemented |
| 3 | PDF Inspection Engine | PyMuPDF | `backend/app/inspection/` | Proposed / Unimplemented |
| 4 | Page Classification Engine | Custom heuristics / rules | `backend/app/classification/` | Planned / Unimplemented |
| 5 | Legacy Conversion Engine | Pinned Open Kannada KLE reference adapter; future Kannadi and ASCII2Unicode adapters | `backend/app/converters/` | Adapter implemented; page-level engine unimplemented |
| 6 | Kannada Structural Validation Engine | Unicode script & syllable validator | `backend/app/validation/` | Planned / Unimplemented |
| 7 | OCR Fallback Engine | Tesseract Kannada & benchmarked alternatives | `backend/app/ocr/` | Proposed / Unimplemented |
| 8 | Vision-Language Verification | Open-source or API VLM (TBD) | `backend/app/verification/` | Proposed / Unimplemented |
| 9 | Confidence Scoring & Orchestration | Orchestrator service | `backend/app/services/` | Planned / Unimplemented |
| 10 | Searchable PDF Reconstruction | PDF overlay / synthesis (TBD) | `backend/app/reconstruction/` | Proposed / Unimplemented |
| 11 | Page-Aware RAG & Assistant | Vector index + LLM (TBD) | `backend/app/rag/` | Proposed / Unimplemented |
| 12 | Storage & Metadata | Local filesystem + DB (TBD) | `storage/`, `backend/app/services/` | Proposed / Unimplemented |

---

## 2. End-to-End Recovery Routing & Data Flow

The **Recovery Orchestrator** owns final per-page and per-span routing as well as final page assembly:

- **`clean_unicode`:** Preserve text verbatim and validate via the Kannada Structural Validation Engine.
- **`legacy_encoded`:** Route to the Legacy Conversion Engine, then validate candidates.
- **`corrupted_unicode`:** Route to validation, targeted recovery, or OCR fallback. **Corrupted Unicode must not automatically enter legacy conversion unless inspection/classification evidence supports a legacy encoding problem.**
- **`scanned`:** Route directly to the OCR Engine.
- **`mixed`:** Route through span-level classification and per-span recovery (preserving clean spans, converting legacy spans, running targeted OCR on raster/unconverted regions), with final page assembly owned by the Recovery Orchestrator.
- **`uncertain`:** Route based on accumulated evidence, OCR fallback, or manual review flagging.

```mermaid
flowchart TD
    A["React Frontend (Upload & Review)"] --> B["FastAPI Backend API"]
    B --> C["Recovery Orchestrator (Final Routing & Page Assembly)"]
    C --> D["PDF Inspection Engine (PyMuPDF)"]
    D --> E["Page Classification Engine"]
    E -->|PageClassificationResult| C

    C -->|clean_unicode: preserve & validate| H["Kannada Validation Engine"]
    C -->|legacy_encoded| F["Legacy Conversion Engine"]
    C -->|corrupted_unicode: validate / targeted recovery| H
    C -->|corrupted_unicode with legacy evidence| F
    C -->|scanned| G["OCR Engine (Tesseract Kannada)"]
    C -->|mixed: span-level routing| S["Span-Level Dispatch (Preserve / Convert / OCR)"]
    C -->|uncertain: evidence-based routing| U["OCR Fallback or Manual Review"]

    S --> H
    S --> F
    S --> G

    F <-->|Candidate Validation| H
    F -->|ocr_recommended or conversion_failed| G
    G --> H

    C --> I["Vision-Language Verification"]
    I --> J["Confidence Scoring & Final Assembly"]
    J -->|manual_review_required| A
    J --> K["Searchable PDF Reconstruction"]
    J --> L["Page-Aware RAG Indexing"]
    K --> M["Storage (Original, Recovered PDF, Results)"]
    L --> M
    A <-->|Grounded Q&A| N["Kannada Document Assistant"]
    N --> L
```

---

## 3. Planned Backend Module Layout

```text
backend/
├── __init__.py
├── app/
│   ├── __init__.py
│   ├── api/              # (Planned) FastAPI routes, upload/status/chat endpoints
│   ├── inspection/       # (Planned) PyMuPDF span, font, image, bbox extraction
│   ├── classification/   # (Planned) Page & span category classification
│   ├── converters/       # Converter Protocol, adapter schemas, pinned KLE adapter
│   ├── validation/       # (Planned) Kannada Unicode & syllable validation
│   ├── ocr/              # (Planned) Tesseract Kannada & fallback OCR runners
│   ├── verification/     # (Planned) Rendered image vs. text VLM verification
│   ├── reconstruction/   # (Planned) Searchable Unicode PDF generation
│   ├── rag/              # (Planned) Page-aware chunking, indexing & assistant
│   ├── services/         # (Planned) Orchestrator, confidence scoring, storage
│   └── schemas/          # (Reserved) Agreed Pydantic/dataclass contracts
└── tests/                # Unit, contract, and integration tests
```

---

## 4. Module Boundaries & Responsibilities

- **PDF Inspection Engine (`inspection/`):** Parses untrusted PDF bytes, extracts raw text at span/line/block granularity, captures font descriptors (`font_name`, `base_font`, `is_embedded`, `is_subset`, `has_tounicode`, `encoding_name`, `font_flags`), bounding boxes, and image coverage ratios, and renders page images when requested. Performs no font conversion or classification decisions.
- **Page Classification Engine (`classification/`):** Inspects extracted page/span features to assign a page category (`clean_unicode`, `legacy_encoded`, `corrupted_unicode`, `scanned`, `mixed`, `uncertain`) and per-span classifications—explicitly detecting when **multiple fonts and encodings coexist on the same page**. Does not perform conversion or OCR.
- **Legacy Conversion Engine (`converters/`)** provides the adapter protocol and the implemented CE-08 span facade, which generates, scores, and selects candidates for one span or a caller-ordered batch. The facade returns span results and advisory flags. The Recovery Orchestrator owns final routing and page assembly. PDF parsing, validation integration, and OCR execution belong to their respective modules. The page-level contracts below still require team approval. [Implemented span API](CONVERSION_ENGINE.md#28-ce-08-unified-span-conversion)
- **Kannada Structural Validation Engine (`validation/`):** Evaluates any Unicode Kannada string (whether direct PDF text, converted candidate, or OCR output) for valid Kannada Unicode block ranges (`U+0C80–U+0CFF`), syllable (`akshara`) structure, virama/halant ordering, and malformed sequences.
- **OCR Engine (`ocr/`):** Executes OCR on full page images or specific bounding-box regions when pages are scanned, corrupted without usable recovery, mixed with raster regions, or flagged by the Orchestrator for OCR fallback.
- **Recovery Orchestrator (`services/`):** Owns **final routing decisions** and **final page assembly**. Coordinates inspection, classification, conversion, validation, OCR fallback, and VLM verification; preserves whitespace, reading order, and non-legacy tokens; distinguishes heuristic quality scores from calibrated confidence estimates; and surfaces low-confidence or failed segments for manual review.

---

## 5. Preliminary Module Integration Contracts (Proposed — Requires Team Agreement)

> [!IMPORTANT]
> The input/output contracts below are preliminary team proposals. Shared schemas in `backend/app/schemas/` still require team agreement. The implemented CE-10 reference types live in `backend.app.converters`. They accept caller-supplied classifications and return ordered span results and advisory flags. [CE-10 bridge contract](CONVERSION_ENGINE.md#29-ce-10-provisional-classification-handoff)

### Multi-Font / Multi-Encoding Page Design Principle

A single PDF page frequently contains:
- Mixed scripts (Kannada legacy font spans + English/ASCII Latin labels, numbers, dates, or tables),
- Multiple legacy encodings on the same page (e.g., headings in ShreeLipi, body text in Nudi), or
- Mixed clean Unicode spans alongside legacy-encoded spans and raster images.

Therefore, page-level contracts carry **ordered text spans** in reading order with per-span font metadata and bounding boxes so downstream engines can route and process spans independently while the Recovery Orchestrator preserves whitespace and owns final page assembly.

```mermaid
flowchart LR
    I["Inspection Engine"] -->|PageInspectionResult| C["Classification Engine"]
    C -->|PageClassificationResult| O["Recovery Orchestrator"]
    O -->|ConversionRequest| V["Conversion Engine"]
    V <-->|ValidationRequest / ValidationResult| K["Kannada Validation Engine"]
    V -->|ConversionResult| O
    O -->|OcrRequest| R["OCR Engine"]
    R -->|OcrResult| O
    O -->|ValidationRequest| K
```

### 5.1 PDF Inspection Engine (`inspection/`)

- **Proposed Input (`InspectionRequest`):**
  - `document_id`: `str`
  - `pdf_path`: `str` (or controlled storage reference; treated as untrusted input)
  - `page_numbers`: `Optional[list[int]]` (1-based page indices; all pages if omitted)
  - `render_dpi`: `Optional[int]` (optional render resolution when page images are needed)
- **Proposed Output (`DocumentInspectionResult` / `PageInspectionResult`):**
  - `document_id`: `str`, `total_pages`: `int`, `pdf_metadata`: `dict`
  - Per page (`PageInspectionResult`):
    - `document_id`: `str`, `page_number`: `int` (1-based)
    - `page_width`: `float`, `page_height`: `float`
    - `spans`: `list[ExtractedSpan]` in reading order:
      - `span_id`: `str`, `block_index`: `int`, `line_index`: `int`, `span_index`: `int`
      - `raw_text`: `str` (exact extracted string, unmodified, whitespace preserved)
      - `bbox`: `list[float]` (`[x0, y0, x1, y1]`)
      - `font_metadata`: `FontMetadata` (`font_name`, `base_font`, `is_embedded`, `is_subset`, `has_tounicode`, `encoding_name`, `font_flags`)
    - `images`: `list[dict]` (`bbox`, `width`, `height`, `coverage_ratio`)
    - `image_coverage_ratio`: `float` (`0.0`–`1.0`)
    - `rendered_image_path`: `Optional[str]`
    - `warnings`: `list[str]`

### 5.2 Page Classification Engine (`classification/`)

- **Proposed Input (`ClassificationRequest`):**
  - `page`: `PageInspectionResult`
- **Proposed Output (`PageClassificationResult`):**
  - `document_id`: `str`, `page_number`: `int`
  - `page_class`: `"clean_unicode"` | `"legacy_encoded"` | `"corrupted_unicode"` | `"scanned"` | `"mixed"` | `"uncertain"`
  - `classification_score`: `float` (`0.0`–`1.0`, heuristic classification signal—not calibrated accuracy)
  - `has_multiple_fonts`: `bool`
  - `has_multiple_encodings`: `bool`
  - `has_legacy_encoding_evidence`: `bool` (used by Orchestrator to decide whether `corrupted_unicode` warrants targeted legacy conversion)
  - `span_classifications`: `list[SpanClassification]` (aligned to `ExtractedSpan.span_id`):
    - `span_id`: `str`
    - `span_class`: `"clean_unicode"` | `"legacy_encoded"` | `"corrupted_unicode"` | `"non_kannada"` | `"uncertain"`
    - `encoding_hints`: `list[str]` (non-authoritative candidate hints, e.g., `["nudi"]`, `["baraha"]`)
    - `routing_recommendation`: `"preserve_and_validate"` | `"convert"` | `"validate_or_ocr"` | `"ocr_fallback"` | `"manual_review"`
  - `reasons`: `list[str]`

### 5.3 Conversion Engine (`converters/` — Assigned Scope)

- **Proposed Input (`ConversionRequest`):**
  - `document_id`: `str`
  - `page_number`: `int` (1-based)
  - `raw_text`: `Optional[str]` — optional uniform text input.
  - `spans`: `Optional[list[ConversionSpanInput]]` — optional ordered list of span inputs in reading order (`span_id`, `raw_text`, `font_metadata`, `bbox`, `encoding_hints`, `skip_conversion`).
  - **Input Representation & Precedence Rule:** At least one valid input representation (`raw_text` is not `None`, or `spans` is non-empty) is required. When both `spans` and `raw_text` are supplied, **`spans` takes precedence** for span-level conversion and ordering, while `raw_text` serves only as optional page context.
  - `font_metadata`: `Optional[FontMetadata]` — optional page-level summary font metadata when `spans` is omitted.
  - `page_info`: `dict` — page context (`total_pages`, `page_class`, `has_multiple_fonts`, `has_multiple_encodings`, `language_context`).
  - `encoding_hints`: `list[str]` — optional page-level non-authoritative encoding hints (e.g., `["nudi", "baraha", "shreelipi"]`).
- **Proposed Output (`ConversionResult`):**
  - `document_id`: `str`
  - `page_number`: `int`
  - `recovered_text`: `Optional[str]` — assembled Unicode text for the requested batch when conversion succeeds; `None` when `conversion_failed=True` so unsuccessful output is never misrepresented as verified Unicode.
  - `preserved_original_text`: `Optional[str]` — verbatim original input text preserved when conversion fails or spans are passed through unverified, without altering proper names, numbers, dates, or whitespace.
  - `span_results`: `list[ConversionSpanResult]` — ordered per-span outputs preserving span order and whitespace (`span_id`, `original_text`, `recovered_text`, `selected_encoding`, `conversion_method`, `quality_score`, `ocr_recommended`, `manual_review_required`, `conversion_failed`, `warnings`).
  - `candidate_encodings`: `list[str]` — encodings evaluated across converter-verified capabilities.
  - `conversion_method`: `"kannadi"` | `"ascii2unicode"` | `"mixed_span_level"` | `"passthrough"` | `"failed"`
  - `candidate_scores`: `list[CandidateEvaluation]` — each containing:
    - `tool`: `"kannadi"` | `"ascii2unicode"`
    - `encoding`: `str`
    - `candidate_text`: `Optional[str]` (or `output_ref`: `Optional[str]` — retrievable reference to candidate output)
    - `quality_score`: `float` (`0.0`–`1.0` heuristic quality score, **not** calibrated accuracy)
    - `validation_score`: `Optional[float]` (`0.0`–`1.0`)
    - `residual_ascii_ratio`: `Optional[float]`
    - `notes`: `list[str]`
  - `selected_quality_score`: `Optional[float]` (`0.0`–`1.0` heuristic quality score of the selected output)
  - `warnings`: `list[str]`
  - `provenance`: `dict` — converter library versions, verified supported encodings per tool, candidate rankings, hints used, and span-to-method trace.
  - `ocr_recommended`: `bool` (top-level boolean)
  - `manual_review_required`: `bool` (top-level boolean)
  - `conversion_failed`: `bool` (top-level boolean)

### 5.4 Kannada Validation Engine (`validation/`)

- **Proposed Input (`ValidationRequest`):**
  - `text`: `str`
  - `context`: `Optional[dict]` (`source_stage`: `"inspection"` | `"conversion"` | `"ocr"`, `preserve_mixed_english`: `bool`)
- **Proposed Output (`ValidationResult`):**
  - `is_valid_kannada`: `bool`
  - `structural_score`: `float` (`0.0`–`1.0`, structural heuristic score)
  - `kannada_char_ratio`: `float` (`0.0`–`1.0`)
  - `residual_ascii_ratio`: `float` (`0.0`–`1.0`)
  - `invalid_sequence_count`: `int`
  - `anomalies`: `list[dict]` (`{offset, length, issue_type, snippet}`)
  - `warnings`: `list[str]`

### 5.5 OCR Engine (`ocr/`)

- **Proposed Input (`OcrRequest`):**
  - `document_id`: `str`
  - `page_number`: `int`
  - `page_image_path`: `str`
  - `regions`: `Optional[list[list[float]]]` (optional bounding boxes `[x0, y0, x1, y1]` for partial/mixed-page OCR)
  - `languages`: `list[str]` (e.g., `["kan", "eng"]`)
  - `engine_preference`: `Optional[str]` (proposed: `"tesseract"`)
- **Proposed Output (`OcrResult`):**
  - `document_id`: `str`
  - `page_number`: `int`
  - `ocr_text`: `str`
  - `region_results`: `Optional[list[dict]]` (`{bbox, text, engine_score}`)
  - `mean_engine_score`: `float` (`0.0`–`1.0`, OCR engine's raw reported confidence/score)
  - `engine_name`: `str`, `engine_version`: `str`
  - `warnings`: `list[str]`

### 5.6 Recovery Orchestrator (`services/`)

- **Proposed Input (`RecoveryJobRequest`):**
  - `document_id`: `str`
  - `source_pdf_path`: `str`
  - `options`: `dict` (e.g., VLM verification toggle, OCR fallback policy)
- **Proposed Output (`DocumentRecoveryResult`):**
  - `document_id`: `str`, `status`: `str`
  - `pages`: `list[PageRecoveryResult]`:
    - `page_number`: `int`, `page_class`: `str`
    - `final_text`: `Optional[str]` (assembled by the Orchestrator from preserved spans, converted spans, and/or OCR outputs; `None` if unrecoverable)
    - `recovery_strategy`: `"preserve_and_validate"` | `"legacy_conversion"` | `"ocr_fallback"` | `"mixed_span_level"` | `"manual_review_only"`
    - `heuristic_quality_score`: `Optional[float]` (`0.0`–`1.0`)
    - `calibrated_confidence`: `Optional[float]` (`0.0`–`1.0`; populated only once calibrated against verified ground truth)
    - `validation_summary`: `dict`, `verification_summary`: `dict`
    - `provenance`: `dict` (full trace across inspection, classification, conversion, validation, OCR, and verification)
    - `needs_manual_review`: `bool`
    - `warnings`: `list[str]`

---

## 6. Scoring & Confidence Terminology

- **Heuristic Candidate Quality Scores** (Conversion Engine / Validation Engine) use deterministic heuristics and structural Kannada checks. A heuristic score such as `0.95` must **never** be represented or interpreted as `95%` character accuracy.
- **Calibrated Confidence Estimates** require empirical evaluation and threshold calibration against verified ground truth in later benchmarking phases.
- **Supporting Signals Only:** Font names are non-authoritative hints, and agreement between Kannadi and ASCII2Unicode is a supporting signal—not proof of correctness.

---

## 7. Security & Trust Boundaries

1. **Untrusted Document Boundary:** Uploaded PDFs and extracted strings are untrusted. Inspection and conversion must handle malformed encodings, control characters, and oversized payloads safely without executing dynamic code.
2. **Content Preservation Boundary:** Normalization or post-processing must never silently alter proper names, dates, numeric amounts, or official identifiers.
3. **Storage & Secret Boundary:** Original uploads, intermediate page renders, and API keys must never enter Git version control.
