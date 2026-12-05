# Conversion Engine Specification — Kannada Legacy-Font Rescuer

> **Status Notice:** This document specifies the planned design and preliminary integration contracts for the **Conversion Engine** (`backend/app/converters/`). Implementation has **not** started yet, **Kannadi** and **ASCII2Unicode** have **not** been installed or audited, and their exact supported encodings must be verified before implementation.

---

## 1. Assigned Ownership & Objectives

The **Conversion Engine** is the current developer's primary module (Milestone 2, Phase 5; planned future branch `feature/conversion-engine`).

### Core Responsibilities

1. **Integrate Kannadi with Python** as the primary legacy-to-Unicode conversion tool (after verifying its API, supported encodings, Python/OS compatibility, and license).
2. **Integrate ASCII2Unicode** as an independent baseline converter for cross-checking and fallback comparison (after verifying its API, supported encodings, and license).
3. **Evaluate and verify converter-specific supported encodings**, targeting legacy encodings such as **Nudi**, **Baraha**, **ShreeLipi**, and **Akruti** only where directly supported and verified in each converter.
4. **Generate conversion candidates** across verified encodings and tools without relying blindly on font names.
5. **Evaluate and rank candidate outputs** using deterministic heuristics, linguistic/structural validation signals, and residual-artifact checks.
6. **Select the most reliable candidate** with full provenance, candidate outputs/references, and heuristic quality scores.
7. **Flag uncertain or failed conversions** for **OCR fallback** or **manual review**, preserving original text without misrepresenting unrecovered text as verified Unicode.

---

## 2. Design Principles & Domain Constraints

- **Font names are non-authoritative hints:** A PDF font named `Nudi-01-e` or `BRH_Kailash` is treated only as a prior hint; embedded/subsetted fonts may be misnamed or custom-encoded.
- **No invented mapping tables:** Do not hand-craft speculative Nudi/Baraha/ShreeLipi lookup tables. Leverage verified open-source libraries (Kannadi, ASCII2Unicode) after inspecting their actual implementations.
- **Strict module boundary:** The Conversion Engine must **not** perform PDF parsing (`PyMuPDF`), execute OCR (`Tesseract`), or manage file/database storage. The **Recovery Orchestrator** owns final page-level routing (e.g., ensuring `corrupted_unicode` does not automatically enter legacy conversion without legacy-encoding evidence) and final page assembly.
- **Multi-font and multi-encoding pages:** A single PDF page can contain multiple fonts and encodings (e.g., Nudi headings, Baraha body text, clean Unicode footnotes, and English numbers/acronyms). The engine supports ordered **span-level** conversion (`mixed_span_level`) while preserving span reading order and whitespace.
- **Preserve original content:** Clean Unicode spans, numbers, dates, punctuation, URLs, and English identifiers must be preserved verbatim. When conversion fails, original text must be preserved without misrepresenting it as verified Unicode.

---

## 3. Proposed Internal Pipeline

```mermaid
flowchart TD
    A["ConversionRequest (raw_text and/or ordered spans + metadata + hints)"] --> B["Validate Input Representation & Precedence"]
    B --> C["Span Grouping (Preserve Reading Order & Whitespace)"]
    C --> D{"Span Needs Conversion?"}
    D -->|skip_conversion / Non-Kannada / Clean| E["Preserve Verbatim (passthrough)"]
    D -->|Legacy-Encoded Candidate| F["Candidate Generation (Verified Encodings Only)"]

    F --> G["Primary: Kannadi"]
    F --> H["Baseline: ASCII2Unicode"]

    G --> I["Heuristic & Validation Scoring"]
    H --> I
    I <-->|ValidationRequest / ValidationResult| J["Kannada Structural Validation Engine"]

    I --> K{"Heuristic Quality Above Threshold?"}
    K -->|Yes| L["Select Candidate + Record Provenance"]
    K -->|No / Ambiguous / Unverified| M["Preserve Original Unverified + Set ocr_recommended / manual_review_required / conversion_failed"]

    E --> N["Assemble ConversionResult (Orchestrator Owns Final Page Assembly)"]
    L --> N
    M --> N
```

### Key Pipeline Stages (Planned)

1. **Input Validation & Precedence:**
   - Require at least one valid input representation (`raw_text` not `None`, or non-empty `spans`).
   - If both `spans` and `raw_text` are provided, **`spans` takes precedence** for span-level conversion and ordering; `raw_text` serves only as optional page context.
2. **Span Grouping & Preservation:**
   - Process spans in their exact input reading order (`span_id`, `block_index`, `line_index`, `span_index`).
   - Preserve whitespace, punctuation, numbers, dates, and spans marked `skip_conversion=True` verbatim.
3. **Converter-Verified Encoding Discovery:**
   - Combine optional hints from Inspection/Classification with the **verified** encoding list supported by each converter (Kannadi vs. ASCII2Unicode). Do not assume identical encoding coverage across tools before auditing them.
4. **Multi-Tool Candidate Generation:**
   - Run **Kannadi** and **ASCII2Unicode** across applicable encodings and retain candidate output text (or a retrievable reference) in `candidate_scores` for traceability.
5. **Heuristic Candidate Evaluation & Ranking:**
   - Candidate scoring initially uses deterministic heuristics and structural validation signals (from `backend/app/validation/`), residual unconverted ASCII checks, and optional secondary tie-breaking from font hints.
   - **Agreement between converters is a supporting signal, not proof of correctness.**
   - **Heuristic quality scores are not calibrated confidence estimates:** A heuristic score of `0.95` must **not** be represented or interpreted as `95%` character accuracy. Thresholds require evaluation against verified ground truth, and no fabricated accuracy scores or benchmark results are permitted.
6. **Selection, Unsuccessful Conversion Handling & Flags:**
   - If a candidate meets threshold criteria, record `recovered_text`, `selected_quality_score`, `candidate_scores`, and `provenance`.
   - If conversion fails (`conversion_failed=True`), set `recovered_text=None` (so unsuccessful output is never misrepresented as verified Unicode), retain `preserved_original_text` verbatim, preserve provenance/candidate evaluations, and set top-level `ocr_recommended` and/or `manual_review_required` flags.

---

## 4. Integration Boundaries

| Neighbor Module | Direction | Interaction Summary |
| :--- | :--- | :--- |
| **PDF Inspection Engine** | Upstream (via Orchestrator) | Supplies raw extracted span text, `FontMetadata`, `ToUnicode` flags, encoding metadata, and bounding boxes. |
| **Page Classification Engine** | Upstream (via Orchestrator) | Supplies `page_class`, legacy-encoding evidence flags, and per-span non-authoritative `encoding_hints`. |
| **Kannada Validation Engine** | Peer / Helper | Evaluates candidate Unicode strings for structural Kannada validity and returns `ValidationResult`. |
| **OCR Engine** | Downstream Fallback (via Orchestrator) | Triggered by the Orchestrator when `ocr_recommended=True` or `conversion_failed=True`; never invoked by the Conversion Engine directly. |
| **Recovery Orchestrator** | Caller / Coordinator | Owns final routing (including guarding `corrupted_unicode` from automatic legacy conversion), invokes Conversion Engine, and owns **final page assembly**. |

---

## 5. Preliminary Input & Output Contract (Proposed — Requires Team Agreement)

> [!IMPORTANT]
> This contract is a **preliminary documentation proposal** aligned with [docs/ARCHITECTURE.md](ARCHITECTURE.md). It requires team review and sign-off before concrete schemas are implemented in `backend/app/schemas/`.

### Proposed Input (`ConversionRequest`)

- `document_id`: `str` — document identifier for traceability.
- `page_number`: `int` — 1-based page index.
- `raw_text`: `Optional[str]` — optional raw extracted text for uniform text input.
- `spans`: `Optional[list[ConversionSpanInput]]` — optional ordered list of span inputs in reading order for multi-font / multi-encoding pages, each containing:
  - `span_id`: `str`
  - `raw_text`: `str` (whitespace preserved)
  - `font_metadata`: `Optional[FontMetadata]` (`font_name`, `base_font`, `is_embedded`, `is_subset`, `has_tounicode`, `encoding_name`, `font_flags`)
  - `bbox`: `Optional[list[float]]` (`[x0, y0, x1, y1]`)
  - `encoding_hints`: `list[str]` (non-authoritative hints)
  - `skip_conversion`: `bool` (default `False`)
- **Input Requirement & Precedence:** At least one of `raw_text` (non-`None`) or `spans` (non-empty) must be supplied. When both are present, **`spans` takes precedence**.
- `font_metadata`: `Optional[FontMetadata]` — optional page-level summary font metadata when `spans` is omitted.
- `page_info`: `dict` — e.g., `total_pages`, `page_class`, `has_multiple_fonts`, `has_multiple_encodings`, `language_context`.
- `encoding_hints`: `list[str]` — optional page-level non-authoritative candidate encoding hints (e.g., `["nudi", "baraha", "shreelipi"]`).

### Proposed Output (`ConversionResult`)

- `document_id`: `str` — document identifier for traceability.
- `page_number`: `int` — 1-based page index.
- `recovered_text`: `Optional[str]` — recovered Unicode text when conversion succeeds; `None` if `conversion_failed=True` so unrecovered text is never misrepresented as verified Unicode.
- `preserved_original_text`: `Optional[str]` — verbatim original input text preserved when conversion fails or passes through unverified.
- `span_results`: `list[ConversionSpanResult]` — ordered per-span outputs preserving reading order and whitespace (`span_id`, `original_text`, `recovered_text`, `selected_encoding`, `conversion_method`, `quality_score`, `ocr_recommended`, `manual_review_required`, `conversion_failed`, `warnings`).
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
- `selected_quality_score`: `Optional[float]` (`0.0`–`1.0` heuristic quality score of the selected candidate)
- `warnings`: `list[str]` — structured warning messages/codes.
- `provenance`: `dict` — converter library versions, verified supported encodings per tool, candidate ranking summary, hints used, and span-to-method audit trail.
- `ocr_recommended`: `bool` — top-level boolean (`True` when OCR fallback should run).
- `manual_review_required`: `bool` — top-level boolean (`True` when ambiguous candidates or partial failures require human inspection).
- `conversion_failed`: `bool` — top-level boolean (`True` when no usable Unicode conversion could be produced).

---

## 6. Pre-Implementation Verification Checklist

Before writing conversion code on `feature/conversion-engine`:

1. **Kannadi capability audit:** Verify Python `3.13.5` / Windows compatibility inside `.venv/`, Python API vs. CLI invocation, exact supported encodings (Nudi, Baraha, ShreeLipi, Akruti, etc.), and open-source license.
2. **ASCII2Unicode capability audit:** Verify package/repository source, Python `3.13.5` / Windows compatibility, exact supported encodings, API/CLI behavior, and license.
3. **Team contract alignment:** Confirm `ConversionRequest` / `ConversionResult` and peer contracts in `backend/app/schemas/` with Inspection, Classification, Validation, OCR, and Orchestration owners.
4. **Ground-truth evaluation readiness:** Obtain small, legally redistributable legacy-encoded test fixtures and verified ground truth (`data/samples/`, `data/ground_truth/`) or local private evaluation files (`data/private/`) to calibrate quality thresholds empirically.
