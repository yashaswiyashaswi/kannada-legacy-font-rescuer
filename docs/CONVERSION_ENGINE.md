# Conversion Engine Specification — Kannada Legacy-Font Rescuer

> **Status Notice:** This document specifies the planned design and preliminary integration contracts for the **Conversion Engine** (`backend/app/converters/`). No production converter adapter or engine implementation exists. Kannadi v0.2.0 passed archive integrity verification but its executable was blocked by Windows Application Control, so Kannadi CLI integration remains incomplete. The pinned Open Kannada Python reference is a separately attributed feasibility-tested backend, not the Kannadi CLI. ASCII2Unicode passed selected external-process feasibility checks, but remains an optional experimental baseline pending licensing and deployment review; those checks do not establish accuracy or general Windows support.

---

## 1. Assigned Ownership & Objectives

The **Conversion Engine** is the current developer's primary module (Milestone 2, Phase 5; planned future branch `feature/conversion-engine`).

### Core Responsibilities

1. **Integrate Kannadi with Python** as the primary legacy-to-Unicode conversion tool (after verifying its API, supported encodings, Python/OS compatibility, and license).
2. **Evaluate ASCII2Unicode** as an optional experimental baseline for shared Nudi/Baraha inputs. It is not independent accuracy evidence; production integration is conditional on GPL-3.0-or-later licensing and deployment review.
3. **Evaluate and verify converter-specific supported encodings**, targeting legacy encodings such as **Nudi**, **Baraha**, **ShreeLipi**, and **Akruti** only where directly supported and verified in each converter.
4. **Generate conversion candidates** across verified encodings and tools without relying blindly on font names.
5. **Evaluate and rank candidate outputs** using deterministic heuristics, linguistic/structural validation signals, and residual-artifact checks.
6. **Select the most reliable candidate** with full provenance, candidate outputs/references, and heuristic quality scores.
7. **Flag uncertain or failed conversions** for **OCR fallback** or **manual review**, preserving original text without misrepresenting unrecovered text as verified Unicode.

---

## 2. Design Principles & Domain Constraints

- **Font names are non-authoritative hints:** A PDF font named `Nudi-01-e` or `BRH_Kailash` is treated only as a prior hint; embedded/subsetted fonts may be misnamed or custom-encoded. Neither a font name nor a detection heuristic proves the encoding.
- **No invented mapping tables:** Do not hand-craft speculative Nudi/Baraha/ShreeLipi lookup tables. Leverage verified open-source libraries (Kannadi, ASCII2Unicode) after inspecting their actual implementations.
- **Strict module boundary:** The Conversion Engine must **not** perform PDF parsing (`PyMuPDF`), execute OCR (`Tesseract`), or manage file/database storage. The **Recovery Orchestrator** owns final page-level routing (e.g., ensuring `corrupted_unicode` does not automatically enter legacy conversion without legacy-encoding evidence) and final page assembly.
- **Multi-font and multi-encoding pages:** A single PDF page can contain multiple fonts and encodings (e.g., Nudi headings, Baraha body text, clean Unicode footnotes, and English numbers/acronyms). The proposed contract supports ordered **span-level** conversion (`mixed_span_level`) while preserving span reading order and whitespace; this behavior has not been implemented.
- **Preserve original content:** Clean Unicode spans, numbers, dates, punctuation, URLs, and English identifiers must be preserved verbatim. When conversion fails, original text must be preserved without misrepresenting it as verified Unicode.
- **Diagnostic cleanliness is not linguistic correctness:** A backend `clean` flag only means no unknown glyphs or malformed sequences were reported under that backend's rules. It does not establish that the output is valid or correct Kannada.
- **Correlated backend evidence:** The Open Kannada Python reference is a separate backend with distinct provenance, but its mapping data are related to Kannadi's. Agreement between them is not an independent accuracy baseline; independent evaluation requires human-verified ground truth.

## 2.1 Development Fixture and Provenance Status

The initial fixture manifest is [`data/manifests/conversion_fixtures.json`](../data/manifests/conversion_fixtures.json); its schema is checked by the standard-library [`scripts/validate_conversion_fixtures.py`](../scripts/validate_conversion_fixtures.py). It distinguishes independently verified legacy data, upstream source-derived regressions, external-only upstream references, project-authored edge cases, clean Unicode, English, mixed spans, and malformed/unsupported input.

Expected output status distinguishes an exact string (including an intentionally empty string) from a pending proposal, an unspecified output, and an output withheld because its source is external. The manifest declares CP1252 for its raw byte representations; the validator strictly decodes bytes, checks text/byte agreement, and allows undefined bytes only when rejection is expected. Mixed cases keep ordered, typed spans. The validator checks IDs, category and encoding identifiers, provenance, verification states, owner-gated regression use, and eligibility constraints. It does not run a converter or validate malformed inputs as Kannada.

The project owner approved the 16 project-authored fixtures for development, preservation, routing, and safety testing. The five KLE items remain external reference pointers only; their raw conformance excerpts and expected outputs are not redistributed. The Nudi pair is documented in Kannadi tests at pinned revision `5012ae055f0d7aa00094b17f9dcc43b0c92fa95e`; source attribution records MIT OR Apache-2.0. This source label does not establish original-document encoding provenance, and the fixture remains approval-gated until its separate fixture-use and attribution requirements are resolved. There are zero human-verified fixtures and zero independent accuracy-eligible fixtures. Independent ground-truth collection remains outstanding. Baraha has no separately verified origin sample; the Nudi alias is not Baraha evidence.

The CE-02C development-fixture checkpoint is approved for the 16 project-authored cases; development readiness is not independent accuracy readiness. Independent ground-truth collection, human verification, and rights clearance remain separate outstanding evaluation work. CE-03 is the next task and has not started. No production adapter exists, and Kannadi CLI integration remains blocked locally by Windows Application Control.

---

## 3. Proposed Internal Pipeline

```mermaid
flowchart TD
    A["ConversionRequest (raw_text and/or ordered spans + metadata + hints)"] --> B["Validate Input Representation & Precedence"]
    B --> C["Span Grouping (Preserve Reading Order & Whitespace)"]
    C --> D{"Span Needs Conversion?"}
    D -->|skip_conversion / Non-Kannada / Clean| E["Preserve Verbatim (passthrough)"]
    D -->|Legacy-Encoded Candidate| F["Candidate Generation (Verified Encodings Only)"]

    F --> G["Planned primary: Kannadi CLI (integration incomplete)"]
    F --> H["Separate backend: Open Kannada Python reference (feasibility tested; no adapter)"]
    F --> J["Optional experimental baseline: ASCII2Unicode (feasibility tested; deployment review pending)"]
    G --> I["Heuristic & Validation Scoring"]
    H --> I
    J --> I
    I <-->|ValidationRequest / ValidationResult| V["Kannada Structural Validation Engine"]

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
   - Combine optional hints from Inspection/Classification with the **verified** encoding list supported by each backend. Do not assume identical encoding coverage across tools.
4. **Multi-Backend Candidate Generation:**
   - Run only approved, available backends across applicable encodings and retain each candidate's backend identity, version/revision, and diagnostics.
   - Keep Kannadi CLI, the Open Kannada Python reference, and ASCII2Unicode as separate backend identities. The Python reference and Kannadi share related mapping data and cannot be treated as independent accuracy baselines.
5. **Heuristic Candidate Evaluation & Ranking:**
   - Candidate scoring initially uses deterministic heuristics and structural validation signals (from `backend/app/validation/`), residual unconverted ASCII checks, and optional secondary tie-breaking from font hints.
   - **Agreement between converters is a supporting signal, not proof of correctness.** In particular, agreement between Kannadi and the related Open Kannada reference is correlated evidence, not independent confirmation.
   - A backend's `clean` diagnostic status does not guarantee linguistically correct Unicode Kannada.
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
- `conversion_method`: `"kannadi"` | `"open-kannada-reference"` | `"ascii2unicode"` | `"mixed_span_level"` | `"passthrough"` | `"failed"`
- `candidate_scores`: `list[CandidateEvaluation]` — each containing:
  - `tool`: `"kannadi"` | `"open-kannada-reference"` | `"ascii2unicode"`
  - `encoding`: `str`
  - `candidate_text`: `Optional[str]` (or `output_ref`: `Optional[str]` — retrievable reference to candidate output)
  - `quality_score`: `float` (`0.0`–`1.0` heuristic quality score, **not** calibrated accuracy)
  - `validation_score`: `Optional[float]` (`0.0`–`1.0`)
  - `residual_ascii_ratio`: `Optional[float]`
  - `notes`: `list[str]`
- `selected_quality_score`: `Optional[float]` (`0.0`–`1.0` heuristic quality score of the selected candidate)
- `warnings`: `list[str]` — structured warning messages/codes.
- `provenance`: `dict` — converter identity and version/revision, verified supported encodings per backend, candidate ranking summary, hints used, and span-to-method audit trail. The Open Kannada reference must never be reported as a Kannadi CLI result.
- `ocr_recommended`: `bool` — top-level boolean (`True` when OCR fallback should run).
- `manual_review_required`: `bool` — top-level boolean (`True` when ambiguous candidates or partial failures require human inspection).
- `conversion_failed`: `bool` — top-level boolean (`True` when no usable Unicode conversion could be produced).

---

## 6. Pre-Implementation Verification Checklist

Before writing conversion code on `feature/conversion-engine`:

1. **Kannadi integration:** Source capability research is complete. The official v0.2.0 Windows executable passed archive integrity verification but was blocked by Windows Application Control before it could run. Actual Kannadi integration remains outstanding for an authorized compatible environment; do not retry or bypass policy.
2. **ASCII2Unicode feasibility:** Selected smoke and wrapper checks passed under Windows 11 / Python 3.13.5; results and limitations are recorded in [docs/CONVERTER_RESEARCH.md](CONVERTER_RESEARCH.md) and [docs/EVALUATION_PROTOCOL.md](EVALUATION_PROTOCOL.md). English and mixed text are corrupted, edge sequences can fail, whitespace is stripped, unknown input can pass without diagnostics, and invalid CP1252 bytes can be discarded. Its GPL-3.0-or-later license requires deployment review; subprocess isolation does not settle obligations.
3. **Team contract alignment:** Confirm `ConversionRequest` / `ConversionResult` and peer contracts in `backend/app/schemas/` with Inspection, Classification, Validation, OCR, and Orchestration owners.
4. **Independent evaluation readiness:** Obtain legally usable, human-verified Unicode ground truth with document-level train/calibration/test separation. Follow [docs/EVALUATION_PROTOCOL.md](EVALUATION_PROTOCOL.md). Upstream conformance expectations are regression fixtures, not independent accuracy evidence.
5. **Reference backend boundary:** The Open Kannada Python reference passed feasibility checks, but no production adapter exists. Keep its provenance distinct from Kannadi CLI; a shared mapping lineage means their agreement does not establish independent accuracy.

6. **ASCII2Unicode boundary:** Keep the pinned GPL-3.0-or-later script and its notices outside this repository. A future wrapper must validate CP1252 strictly before launch, use a bounded subprocess timeout, preserve captured bytes and line endings, reject undecodable UTF-8 output, and surface nonzero exit/stderr. Do not promise English or mixed-span preservation, Baraha-specific behavior, or general Windows support from the current smoke tests.
