# Conversion Engine Specification — Kannada Legacy-Font Rescuer

> **Status Notice:** This document specifies preliminary page-level Conversion Engine contracts. Adapter-level Protocol/schemas, verified KLE and optional disabled-by-default ASCII2Unicode adapters, CE-05 font registry/evidence detector, and CE-06 bounded text-span candidate generation are implemented (CE-06.5 independent static source review approved; CE-06 Git checkpoint in progress). CE-07 scoring/selection and the page-level engine remain unimplemented. Static review, deterministic tests, and execution outcomes do not establish encoding certainty or independent linguistic accuracy. Kannadi v0.2.0 execution remains blocked locally by Windows Application Control; ASCII2Unicode remains experimental pending GPL-3.0-or-later deployment review; independent ground truth, Baraha-origin verification, and preliminary team contract sign-off remain open.

---

## 1. Assigned Ownership & Objectives

The **Conversion Engine** is the current developer's primary module (Milestone 2, Phase 5; branch `feature/conversion-engine`).

### Core Responsibilities

1. **Integrate Kannadi with Python** as the proposed long-term primary legacy-to-Unicode tool; its CLI remains blocked locally. The first implemented text-span backend is the separately attributed Open Kannada KLE Python reference adapter.
2. **Evaluate ASCII2Unicode** as an optional experimental baseline for canonical Nudi input only. It is not independent accuracy evidence or verified Baraha-origin coverage; use remains conditional on GPL-3.0-or-later licensing and deployment review.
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

The CE-02C development-fixture checkpoint is approved for the 16 project-authored cases; development readiness is not independent accuracy readiness. Independent ground-truth collection, human verification, and rights clearance remain separate outstanding evaluation work. CE-03.1 design, CE-03.2 implementation, CE-03.3A audit, and CE-03.3B final verification/Git checkpoint are complete. CE-04.3 ASCII2Unicode implementation, targeted corrections, and checkpoint are complete. CE-05 font registry and evidence-based span detection are implemented; CE-06 has not started. Kannadi CLI integration remains blocked locally by Windows Application Control.

## 2.2 CE-03.2 Adapter Implementation

The adapter-level API is implemented in:

- `backend/app/converters/schemas.py` — enums, immutable request/result dataclasses, diagnostic positions, warnings, and structured errors.
- `backend/app/converters/base_converter.py` — backend-independent `Converter` Protocol with explicit `initialize()` and `convert()` calls.
- `backend/app/converters/kle_integrity.py` — shared verifier for the exact pinned 23-file KLE bundle.
- `backend/app/converters/kle_adapter.py` — lazy, explicit KLE adapter with strict CP1252 input, five canonical layouts, and `baraha -> nudi` alias resolution.

These are adapter-level span contracts, not implementations or approvals of the preliminary page-level `ConversionRequest` and `ConversionResult` proposals below. The adapter performs no font detection, automatic encoding detection, candidate generation/scoring, OCR, PDF parsing, or page assembly.

### Initialization and configuration

`KleAdapter(bundle_root=...)` uses the explicit root when supplied; otherwise `initialize()` reads `KLE_ROOT`. It does not read the environment or load external code at module import time. Initialization is idempotent and caches its first result: `uninitialized`, `ready`, `unavailable`, or `failed`. Callers must initialize explicitly; `convert()` never initializes or executes external code implicitly.

The verifier checks the pinned manifest SHA-256 and all 23 expected files, including file size, SHA-256, Git blob SHA-1, and exact pinned source URL. It rejects unsafe manifest paths, symbolic links, Windows reparse points, UNC roots, and mapped network drives. It retains the verified bytes as a snapshot. The adapter compiles the verified `reference/kle.py` bytes directly (no `.pyc` loading), creates a unique temporary module name without changing global `sys.path`, and constructs KLE tables from the verified JSON bytes rather than reopening paths. The table constructor, canonical order, entries, longest-match lengths, and sign joins were compared with the pinned loader using verified snapshots. This prevents a post-verification path replacement from changing the code or tables consumed by the adapter.

Path identity is checked before and after each file read, and the opened file handle is compared with the path identity. A residual local TOCTOU boundary remains during filesystem open/read; the adapter assumes the configured bundle and its parent directories are controlled by the local operator. The manifest hash is the trust anchor, not a signature from the upstream publisher. Integrity checking is not a sandbox and does not prove that the pinned upstream code is harmless; it executes in-process after byte verification.

Initialization is serialized and idempotent. Callers must wait for initialization to finish before converting; a concurrent `convert()` can observe the uninitialized state and return `NOT_INITIALIZED`. No general thread-safety guarantee is made for concurrent conversions; callers should serialize them unless their backend's concurrency behavior is independently established.

### Result and diagnostic semantics

Adapter statuses describe execution and diagnostic availability—not linguistic accuracy:

- `SUCCESS_NO_REPORTED_DIAGNOSTICS`: backend diagnostic classes were available and empty.
- `SUCCESS_WITH_DIAGNOSTICS`: at least one backend or adapter diagnostic was recorded.
- `SUCCESS_DIAGNOSTICS_UNAVAILABLE`: at least one backend diagnostic class was unavailable and none was reported.
- Failure statuses always carry `recovered_text=None` and a structured error.

The result preserves exact original text for every valid string request. Effective options record both KLE defaults (`zero_as_anusvara=True`, `kannada_digits=False`) and accepted overrides. Unsupported options and non-boolean values are rejected. Unknown positions remain input-code indices; malformed ranges remain half-open output-code-point coordinates, with the original backend payload retained.

The public adapter-facing classes are `ConverterRequest`, `ConverterResult`, and `InitializationResult`; the common `Converter` Protocol exposes `converter_id`, `backend_version`, `backend_revision`, `supported_encodings`, `initialize()`, and `convert(request)`. Requests carry `raw_text`, explicit `encoding`, and an options mapping. Options are recursively snapshotted into immutable values so later caller mutations cannot change the request. Runtime type errors become structured invalid-input results.

`ConverterResult` records converter identity/version/revision, initialization status, requested and resolved encoding, execution status, exact original and recovered text, effective options, `unknown_glyphs`, `malformed_output`, adapter-level diagnostics, warnings, structured error, and integrity state. A diagnostic field is `None` when unavailable and an empty tuple only when supported and empty. Adapter-level empty-output diagnostics are distinct from backend unknown/malformed reports.

Empty input can return an empty successful output after initialization and encoding resolution. Non-empty input producing empty output returns an explicit adapter diagnostic and warning; it is not labelled diagnostic-free success. Existing Unicode, English, and mixed spans must be routed/preserved by the future orchestrator and must not be blindly passed to this strict-CP1252 legacy adapter.

### Accepted KLE limitations

KLE NFC-normalizes syllable output and may drop table entries marked `ignore` without reporting per-glyph diagnostics. Every non-empty conversion exposes structured **backend-capability** warnings for these behaviors. Such a warning is not evidence that the specific input lost information; the adapter does not invent per-glyph removal diagnostics and does not claim lossless conversion. A separate investigation remains open to trace ignore-rule matches and detect information loss reliably.

### Tests

Deterministic tests require no external bundle:

```powershell
.\.venv\Scripts\python.exe -m unittest backend.tests.test_base_converter backend.tests.test_kle_integrity backend.tests.test_kle_adapter -v
```

Integration tests are opt-in and require the authorized pinned bundle:

```powershell
$env:KLE_ROOT = 'C:\path\to\legacy-encodings-bcbf7d9'
$env:KLE_INTEGRATION_TESTS = '1'
.\.venv\Scripts\python.exe -m unittest backend.tests.test_kle_adapter_integration -v
```

They test empty/whitespace behavior, per-layout samples derived at test time from verified mapping tables, and a test-authored byte sequence used to compare unknown/malformed diagnostics against direct KLE calls. These are synthetic compatibility cases, not project-authored mapping evidence or independent ground truth. They do not execute the approval-gated Nudi regression or the five external-only manifest references.

**CE-03.2/CE-03.3B status:** adapter implementation, production-code audit, final verification, and Git checkpoint are complete. CE-04.3 ASCII2Unicode adapter implementation, targeted corrections, and Git checkpoint are complete. KLE ignore-rule tracing, Kannadi CLI integration, independent ground-truth collection, and the page-level engine remain outstanding.

## 2.3 CE-04.3 ASCII2Unicode Adapter

The optional ASCII2Unicode adapter is implemented in `backend/app/converters/ascii2unicode_adapter.py`; its pinned source verifier is `backend/app/converters/ascii2unicode_integrity.py`. The adapter is disabled by default and supports only canonical Nudi. It does not expose a Baraha alias: upstream documentation mentions Baraha, but no Baraha-origin fixture has been independently verified.

`ASCII2UNICODE_ENABLED`, `ASCII2UNICODE_ROOT`, `ASCII2UNICODE_PYTHON`, and `ASCII2UNICODE_TIMEOUT_SECONDS` configure the adapter. An explicit constructor value takes precedence over its environment variable; absent enablement remains false, and no default bundle path is used. The current Python interpreter is used unless a trusted absolute interpreter is configured. The adapter verifies the pinned `knconverter`, `COPYING`, and `README.md` byte sizes, SHA-256 values, and Git blob IDs before use, then runs the verified script-byte snapshot in a temporary directory with isolated Python mode, binary pipes, strict CP1252 input, strict UTF-8 output, and a bounded timeout. No downloads or bundled converter code are used.

Input is capped at 1,048,576 Unicode code points before CP1252 encoding and 1 MiB of encoded bytes; `ASCII2UNICODE_MAX_INPUT_CHARS` and `ASCII2UNICODE_MAX_INPUT_BYTES` may lower but not raise those limits. Combined captured stdout/stderr is accepted up to 4 MiB; its cap is checked after capture and is not a hard memory bound. Initialization is explicit, serialized, idempotent, and cached; conversion waits for initialization already in progress, but never initializes implicitly. The initialization lock is released before subprocess execution. The adapter does not detect encodings, fall back, process mixed spans, score candidates, or assemble pages.

The backend strips line-edge whitespace, can transform English as legacy text, and supplies no unknown-glyph or malformed-output diagnostics. Successful results therefore use `SUCCESS_DIAGNOSTICS_UNAVAILABLE` unless nonempty input produces empty semantic output, which receives an adapter diagnostic. Exactly one terminal CLI CRLF/LF is removed and recorded as a warning; other output whitespace is not trimmed. Failures return `recovered_text=None` with a structured error. Temporary snapshots and integrity checks reduce accidental source substitution but do not sandbox the code or remove trust in the local filesystem and configured Python interpreter. GPL-3.0-or-later deployment review and independent accuracy evaluation remain outstanding.

The CE-04.3 deterministic suite discovered 112 tests: 103 passed and 9 opt-in integration tests were skipped. With authorized KLE and ASCII2Unicode integrations enabled, all 112 tests passed with no skips. The fixture validator verified 22 manifest records. Tests use controlled runners or permitted synthetic integration cases; the owner-gated Nudi regression and external-only KLE fixtures are not used. These results establish adapter compatibility only, not independent linguistic accuracy.

## 2.4 CE-05 Font Registry and Evidence-Based Detection

`backend/app/converters/font_registry.py` exposes `FontRegistry.lookup(font_name) -> FontRegistryResult`. Results preserve the raw name and report its normalized form, `FontMatchStatus`, optional canonical layout hint, matched rule, evidence source, subset-prefix status, legacy-font indication, and ambiguity. Only an exact six-uppercase-letter PDF subset prefix followed by `+` is removed. Matching is ASCII-only, separator-insensitive, case-insensitive, anchored, and intentionally narrower than a general font detector.

Rules derive from the verified Kannadi font/layout research in `docs/CONVERTER_RESEARCH.md`: `Nudi 01 e` and `BRH Kannada` hint Nudi; `NudiB-Akshar` hints Nudi-B; `Kan-EngPraja` hints Kan-Eng; `AkrutiKndPadma` hints Akruti; and `Shree-Kan-0850` hints Shree-Lipi. `Shree-Kan-0851` is recognized as legacy but unsupported. Unicode-labelled fonts and BRH names containing documented non-Kannada script names are excluded. Unfamiliar Akruti names remain unknown. Baraha is only an ambiguous alias to Nudi; this is not evidence of Baraha-origin coverage. No external font table or code is copied.

`backend/app/converters/encoding_detector.py` exposes immutable `TextCharacteristics`, `DetectionEvidence`, `EncodingCandidate`, `BackendCapability`, and `EncodingDetectionResult` values through `EncodingDetector.detect(raw_text, *, font_metadata=None, encoding_hint=None, metadata_encoding_hint=None)`. The result preserves `original_text`, separates characteristics from evidence, gives deterministic deduplicated layout candidates, and reports per-candidate `supported_by` backend IDs plus declared backend capabilities. Capability is not availability; the detector reads `supported_encodings` only and never initializes or executes adapters.

Conflicting canonical hints, malformed metadata or subset prefixes, mixed Unicode/legacy indicators, incompatible CP1252 text, or ambiguous font aliases produce `UNCERTAIN`; conflicts are recorded and never silently precedence-resolved. Empty/whitespace input and ordinary Unicode/non-Kannada content with a documented Unicode or scoped non-Kannada BRH exclusion can produce `PRESERVE`. Unicode Kannada without conflicting evidence is preserved, but code-point presence is not a structural or correctness validation. ASCII-only text without contradictory evidence is preserved; unknown or malformed font metadata remains uncertain.

CP1252 handling is separated: `cp1252_representable` describes strict whole-string encoding, while `has_cp1252_extended` identifies only valid characters encoded in bytes `0x80-0x9F` (for example Euro, trademark, and smart quotes). Unicode Latin-1 code points are not treated as CP1252 extended bytes merely because they occupy U+0080-U+00FF. Undefined CP1252 code points are reported separately. Layout hints with text that is not whole-string CP1252 representable retain the hints but produce uncertainty rather than direct candidate recommendation. Unsupported Shree-Lipi variants and unknown-layout text never become Nudi by default. No text conversion or normalization, OCR, page assembly, scoring, or confidence probability is produced.

CE-05.4 adds `has_cp1252_latin1_extended` for valid CP1252 characters encoded in `0xA0-0xFF` and `has_suspicious_cp1252_glyph_sequence` for repeated high-range glyph evidence. These indicators join mixed Kannada/CP1252 detection independently of whole-string CP1252 representability and remain suspicious indicators rather than confirmed legacy encoding. Synthetic mixed samples using Kannada plus `À`, `£`, or `ß` are uncertain without font metadata. Font exclusions do not preserve suspicious sequences; for example `À£ß` under `Nudi Unicode` is uncertain, while ordinary text such as `café` can preserve as ordinary content without linguistic certification.

Independent static source review approved CE-05.4; this approval is not a linguistic or independent accuracy validation. Agent verification passed **31/31 focused tests**. Final deterministic discovery ran **143 tests: 134 passed, 9 opt-in integrations skipped, 0 failures**. The fixture validator passed **22 fixture records**. Compilation of 4 changed Python files and tracked/untracked whitespace checks passed. CE-05 tests use project-authored synthetic names and text and contain no gated or external fixture literals. Suspicious 0xA0-0xFF detection uses a total glyph count of at least three, not a consecutive-sequence requirement. Prefix matching also retains capitalization-dependent concatenated suffix boundaries. Detection outcomes remain routing hints, not encoding confirmation or linguistic validation. CE-06 must not interpret `PRESERVE` as proof of extraction correctness; it must independently preserve span order/text, handle mixed encodings, and validate converted output. Font names and these candidates remain non-authoritative.

## 2.5 CE-06 Bounded Candidate Generation

`backend/app/converters/candidate_generator.py` implements deterministic, fail-closed text-span candidate generation over registered `Converter` instances (`CandidateGenerator`, `CandidateGenerationConfig`, `CandidateGenerationResult`, `GenerationDisposition`, `GeneratedCandidate`, `FailedAttempt`, `SkippedAttempt`, `GenerationWarning`). The `Converter` Protocol in `backend/app/converters/base_converter.py` exposes read-only `initialization_result: InitializationResult`, and `KleAdapter.initialization_result` synchronizes reads with `_initialization_lock`.

- **Caller-owned lifecycle:** Callers construct, configure, and explicitly call `initialize()` on adapters. `CandidateGenerator` uses `inspect.getattr_static` to verify Protocol attributes without evaluating `initialization_result` at construction time, builds `EncodingDetector` internally from the registered converters, rejects duplicate `converter_id`s and externally injected detection/detector state, never calls `initialize()`, never reads environment variables, and never directly launches subprocesses. Ordinary exceptions from `initialization_result` during eligibility checks are contained as `SkippedAttempt` (`initialization_state_exception`) without consuming attempt budget (`BaseException` propagates); `InitializationResult` `converter_id`, `backend_version`, and `backend_revision` must match the registered converter (`initialization_identity_mismatch` skip otherwise).
- **Fail-closed enablement:** `CandidateGenerationConfig.enabled_converter_ids` defaults to an empty `frozenset()`, so empty registrations or default allowlists execute zero conversions (`NO_CANDIDATES_GENERATED`). Unknown allowlist IDs and malformed configurations are rejected. Optional `ascii2unicode-knconverter` is never implicitly enabled.
- **Abstention and CP1252 boundaries:** Only `DetectionOutcome.CANDIDATE_GENERATION` executes adapters (requiring strict CP1252 representability, supported canonical layout, allowlist enablement, and `InitializationStatus.READY`). `PRESERVE`, `UNCERTAIN` (including Baraha alias ambiguity, mixed Unicode/legacy indicators, conflicting hints, CP1252-incompatible text, and malformed metadata), `UNSUPPORTED_LAYOUT`, `UNKNOWN_LAYOUT`, and `INVALID_INPUT` perform zero `convert()` calls while preserving `original_text` verbatim as `preserved_text` fallback (`None` on `INVALID_INPUT`).
- **Deterministic ordering, budget, and validation:** Eligible attempts execute in `(CanonicalEncoding enum order, registered converter order)` up to `max_attempts_per_span` (default `8`, hard maximum `16`). Failed adapter results and caught `Exception`s consume budget (while `BaseException` control-flow events propagate); skipped attempts do not, and budget-exceeded pairs are recorded as `SkippedAttempt`. Request `converter_options` reject non-string top-level option names and are validated and snapshotted via `ConverterRequest` before execution. Adapter responses are validated against the validated initialization snapshot (`converter_id`, `backend_version`, `backend_revision`, applicable `integrity_verified` for `READY` outcomes, requested/resolved encoding, and `original_text`), reusing immutable `ConverterResult` objects without deduplicating identical outputs across backends and preserving tri-state diagnostics (`()`, non-empty, `None`) and capability warnings. `CandidateGenerationResult` and `FailedAttempt` enforce consistency between contained candidates/failures, enclosing `original_text`, detected encodings, and attempt identity.
- **CE-07 handoff:** `CandidateGenerationResult` delivers unranked `GeneratedCandidate` records, `preserved_text`, `failed_attempts`, `skipped_attempts`, and `detection` evidence to CE-07 without scoring, selecting winners, normalizing text, or equating execution success or `PRESERVE` with linguistic accuracy. CE-06.5 passed independent static source review (CE-06 Git checkpoint is the current operation); agent-reported verification: `78` focused tests passed; `160` deterministic tests discovered (`151` passed, `9` opt-in integrations skipped, `0` failures); `22` fixture records validated. Static review and deterministic tests do not establish independent linguistic accuracy. CE-07 scoring and selection has not started.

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
    F --> H["Open Kannada KLE reference adapter (implemented, audited, and verified)"]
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
- `provenance`: `dict` — converter identity and version/revision, verified supported encodings per backend, candidate ranking summary, hints used, and span-to-method audit trail. The Open Kannada reference must never be reported as a Kannadi CLI result. Note: the implemented adapter `converter_id` strings are `"openkannada-kle-reference"` and `"ascii2unicode-knconverter"`, whereas the preliminary page-level `tool` / `conversion_method` strings above (`"kannadi"`, `"open-kannada-reference"`, `"ascii2unicode"`) remain unapproved placeholders pending team contract sign-off.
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
5. **Reference backend boundary:** The Open Kannada Python reference passed feasibility checks and has an audited, verified production text-span adapter. Keep its provenance distinct from Kannadi CLI; a shared mapping lineage means their agreement does not establish independent accuracy.

6. **ASCII2Unicode boundary:** Keep the pinned GPL-3.0-or-later script and its notices outside this repository. The optional adapter strictly validates CP1252 input, uses a bounded subprocess timeout, rejects undecodable UTF-8 output, and surfaces nonzero exits and stderr presence. It removes at most one terminal CLI line ending; it does not preserve edge whitespace that the backend itself strips. Do not promise English or mixed-span preservation, Baraha-specific behavior, or general Windows support.
