# Conversion Engine Specification — Kannada Legacy-Font Rescuer

> **Status Notice** — CE-10 is checkpointed at `8b33935b9f8b95731aab856cc8a120c60b05d121`. CE-E04.3 adds opt-in KLE omission tracing and a manual-review hold. Team adoption, independent ground truth, Baraha-origin verification and deployment review remain open. Windows Application Control continues to block native Kannadi.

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
- **CE-07 handoff:** `CandidateGenerationResult` delivers unranked `GeneratedCandidate` records, `preserved_text`, `failed_attempts`, `skipped_attempts`, and `detection` evidence to CE-07 without scoring, selecting winners, normalizing text, or equating execution success or `PRESERVE` with linguistic accuracy.

## 2.6 CE-07.3 / CE-07.3B / CE-07.3D Deterministic Candidate Scorer

`backend/app/converters/candidate_scorer.py` implements pure, read-only, deterministic heuristic scoring over `CandidateGenerationResult` (`ScoringConfig`, `MetricBreakdown`, `CandidateScore`, `SpanScoringResult`, `CandidateScorer`, `DiagnosticChannelState`), preserving 1:1 candidate order, original text/normalization, and `score_is_calibrated = False`. Non-candidate dispositions return empty `candidate_scores` without converter execution. External validation callbacks remain downstream of CE-08. Broader linguistic and contextual residual heuristic refinement is deferred to CE-09. CE-07.3E independent static source review approved the scorer and its CE-07.3D safeguards (`12` focused tests passed with `0` final failures after earlier intermediate CE-07.3/CE-07.3B test-setup and post-base-chain fixes).

- **Provisional defaults, normalization and invariants.** `ScoringConfig` weights are `0.28` composition, `0.24` structural validity, `0.18` residual legacy, `0.12` adapter diagnostics, `0.08` length ratio, `0.06` content preservation, and `0.04` evidence consistency. These heuristic weights are uncalibrated. The configuration rejects booleans, non-numeric values, oversized integers, non-finite values, values outside `[0.0, 1.0]`, and sums differing from `1.0` beyond `1e-6`. The aggregate divides the weighted metric sum by the sum of applicable weights, excluding metrics whose value is `None`. It reports `applicable_weight_sum` as the applicable share of all configured weight. Both values use nine decimal places. A zero or rounded-zero applicable share yields a `0.0` score and leaves eligibility to the separate hard gates. `CandidateScore` checks diagnostic states against the retained converter result, and `SpanScoringResult` rechecks aggregate values, candidate order, and object identity against the original immutable generation result.
- **Metric formulas & applicability:**
  - *Composition (`0.28`):* Uses `unicodedata` + `U+0C80..U+0CFF`, excluding neutral digits, punctuation, whitespace, and joiners. Recognizes ordinary Latin letters (`"LATIN"` in Unicode name) and attached `U+0300..U+036F` combining marks (e.g., `José`, `Café`, `Jose\u0301`). `raw_kannada_composition = (K_letters + K_marks) / D_script` (`None` if `D_script == 0`, `0.0` if `K_letters == 0`). `kannada_composition` uses `K_letters + non_offending_marks` and excludes Latin letters/marks from denominator for `NUDI_B`/`KAN_ENG` (emitting informational `bilingual_latin_content_present`, not manual review, while penalizing/flagging unsupported non-Latin scripts as `unsupported_mixed_script_output` and keeping `K_letters == 0` ineligible).
  - *Structural validity (`0.24`):* Conservative Kannada-local checks over `D_kan + kannada_adjacent_joiners` (`None` if `D_kan == 0`): `max(0.0, 1.0 - len(offending_indices) / denominator)`. Supports valid conjuncts, composed/decomposed vowel signs (`0x0CBF+0x0CD5`, `0x0CC6+0x0CD5`, `0x0CC6+0x0CD6`, `0x0CC6+0x0CC2[+0x0CD5]`, `0x0CCA+0x0CD5`), legitimate `ZWJ`/`ZWNJ`, and non-Kannada joiners. Tracks valid sign chains so preceding invalid signs never validate subsequent signs. Severe codes (`unassigned_kannada_codepoint`, `orphan_dependent_vowel_sign`, `orphan_or_repeated_virama`, `orphan_nukta`, `orphan_post_base_sign`) independently force ineligibility; soft anomalies (`stray_kannada_joiner`, `repeated_post_base_sign`) remain review flags only (no automatic `< 0.50` hard rejection).
  - *Residual legacy (`0.18`):* `max(0.0, 1.0 - len(penalized) / non_ws_len)` (`None` for empty or whitespace-only output). Penalized positions include `U+FFFD`, non-whitespace C0/C1 controls, undefined CP1252 code points, and contextual legacy indicators. The contextual penalties require at least two flagged ASCII symbols adjacent to Kannada or at least three suspicious high-range CP1252 characters across the output. High-range detection excludes benign symbols and protects Latin letters with a Latin neighbor. Below these contextual thresholds the indicators produce informational warnings. Ordinary accented names, identifiers, currency, and punctuation are protected by the contextual checks and benign-symbol rules.
  - *Adapter diagnostics (`0.12`):* Preserves `None`/`()`/non-empty independently. Unavailable channels contribute `0.0` conservatively without excluding the metric. Coalesces overlapping intervals without set expansion, unifies strict-CP1252 1:1 byte/code-point positions, subtracts `structural_offending_indices` from coalesced `malformed_output` intervals via binary search, and flags out-of-bounds/unit-mismatched/CP1252-unencodable coordinates as `inconsistent_adapter_diagnostics` without silent clamping.
  - *Length ratio (`0.08`):* Weak heuristic on non-whitespace ratio `r = rec_nw / orig_nw` (`None` if `orig_nw == 0`): `1.0` on `[0.35, 2.0]`, linear decay outside, emitting advisory `suspicious_length_contraction` / `suspicious_length_expansion` review flags.
  - *Content preservation (`0.06`):* Mean of applicable sub-metrics (`None` if none apply): bounded whitespace (with `-0.25` edge-whitespace and ordered `\r\n`/`\r`/`\n` newline penalties; note whitespace counts cannot prove exact internal spacing), and linear-time positional matching (`matching_positions / max(len(A), len(B))`, not edit distance or verified data loss) over ordered `Nd` decimal digits and `.,;:?!()-/%\"'` punctuation. Emits advisory review flags (`digit_sequence_changed`, `zero_as_anusvara_digit_ambiguity` without anusvara compensation, `punctuation_sequence_changed`, `edge_whitespace_altered`, `newline_structure_altered`) without asserting verified loss.
  - *Evidence consistency (`0.04`):* Validates `candidate.encoding`/`supported_by` contract (`candidate_capability_mismatch`) and inspects `detection.evidence` (`baraha_alias_unverified`, `hint_without_registry_font_match`), returning `None` so routing satisfaction never inflates scores.
- **Diagnostics and eligibility.** Each diagnostic channel records `UNAVAILABLE` (`None`), `REPORTED_EMPTY` (empty tuple), or `REPORTED_ISSUES` (nonempty tuple). Coverage equals the number of available channels divided by two. The numeric diagnostic score is bounded by coverage and equals `0.0` when both channels are unavailable. Missing diagnostics leave conversion quality unverified. Hard ineligibility applies to invalid contracts, capability mismatch, empty or whitespace-only recovery from substantive input, zero Kannada letters in substantive output, severe structural codes, `U+FFFD` or non-whitespace C0/C1 controls, and inconsistent diagnostics. Review flags and informational warnings explain other observations. Review flags inform manual review, while informational warnings alone leave manual review off.

## 2.7 CE-07.4 Deterministic Candidate Selector and CE-07.5B Corrections

`backend/app/converters/candidate_selector.py` implements deterministic, read-only selection over `SpanScoringResult` (`SelectionOutcome`, `SelectionConfig`, `AdvisoryRecommendations`, `CandidateGroup`, `SelectionResult`, `CandidateSelector`) without converter re-execution, re-scoring, text mutation/normalization, OCR execution, or page-level routing, keeping `score_is_calibrated = False`.

- **Provisional thresholds & validation:** `SelectionConfig` defaults (`min_selection_score = 0.72`, `ambiguity_margin = 0.08`) are uncalibrated heuristics pending CE-09 evaluation; validation rejects `bool`, non-numeric values, oversized ints, `NaN`, non-finite floats, and values outside `[0.0, 1.0]` with 9-decimal rounding.
- **Disposition mapping.** `PRESERVED` yields `PRESERVED_INPUT` and keeps `preserved_text` verbatim, including empty strings and whitespace. It advises validation only when detection found Kannada and leaves OCR and manual review off. `ABSTAINED_UNCERTAIN`, `UNSUPPORTED_LAYOUT`, `UNKNOWN_LAYOUT`, and `NO_CANDIDATES_GENERATED` yield `ABSTAINED_DETECTION_UNCERTAIN`, `ABSTAINED_UNSUPPORTED_LAYOUT`, `ABSTAINED_UNKNOWN_LAYOUT`, and `NO_CANDIDATES` respectively. These outcomes advise OCR and manual review and leave validation off. `INVALID_INPUT` yields `INVALID_INPUT` with `preserved_text=None` and manual review as its only advisory flag. These six dispositions have no selected text or group. `CANDIDATES_GENERATED` proceeds through eligibility partitioning, exact-output grouping, ranking, and selection checks.
- **Eligibility, grouping & ranking:** Only `is_eligible` candidates participate in grouping; ineligible items (even sharing eligible text) are retained separately in `ineligible_candidates`. Eligible candidates are grouped by exact code-point `recovered_text` (no Unicode normalization/trimming/casefolding), retaining all `CandidateScore` identities in original order. `group_score = max(member.heuristic_score)` with zero agreement bonus. Representative tie-breakers: `(-heuristic_score, diagnostic_availability_rank [full<partial<unavailable], reported_diagnostic_count, candidate_index)`. Group ranking: `(-group_score, representative_availability_rank, representative.candidate_index)`.
- **Selection and advisories.** With no eligible groups the outcome is `NO_ELIGIBLE_CANDIDATES`. The top group must contain positively weighted applicable evidence and meet the minimum score. Otherwise it yields `REJECTED_LOW_SCORE`. With a second group, a distinct-output exact tie always yields `ABSTAINED_AMBIGUOUS_CANDIDATES`, even at zero ambiguity margin. A gap below the margin also yields abstention. Score equality passes for groups with evidence, and nonzero gap equality passes. `SELECTED` returns the top group's exact text, advises validation, and leaves OCR off. Review flags and missing diagnostic states from any selected-group member can require manual review. Unsuccessful candidate outcomes have no selected group or text, leave validation off, and recommend OCR and manual review. All candidate outcomes retain verbatim original text, ranked groups, ineligible candidates, and the original scoring and generation records.
- **Public construction invariants.** `SelectionResult` validates disposition, outcome, exact text, selected-group identity, complete partitioning by score object identity, and deterministic group ordering. `CandidateGroup` checks member eligibility, exact output, original candidate order, maximum score, and representative identity. The four CE-07.5B corrections passed independent static source review.
  - **B.1** checks the top group for a member with `applicable_weight_sum > 0.0` before the numerical threshold and ambiguity checks. A group without such a member yields `REJECTED_LOW_SCORE` even at a zero minimum. The result requires `no_applicable_scoring_evidence` and excludes the numerical failure reason `top_group_below_min_selection_score` for this case. Lower-ranked groups retain their position.
  - **B.2** requires every informational warning reason from the selected group, including non-representative members, alongside the required review reasons. Additional advisory reasons are permitted. Informational warnings alone leave manual review off.
  - **B.3** renders `info_warning:code(index:converter_id,...)` with lexicographically ordered codes and one reference per candidate per code in original candidate-index order. Distinct candidates sharing a converter ID retain separate references. The original warning tuples and adapter warning objects are preserved.
  - **B.4** checks the count and position-by-position identity of the ineligible subsequence from the original scores. Missing, duplicate, substituted, and reordered entries are rejected.
- **Verification history.** The initial CE-07.4 run recorded 9 selector and 12 scorer tests passing, with 172 passing and 9 skipped out of 181 discovered. The CE-07.5B.5 run and remaining CE-07 steps are recorded in the [evaluation protocol](EVALUATION_PROTOCOL.md#ce-075b5-deterministic-verification).

---

## 2.8 CE-08 Unified Span Conversion

Import `ConversionEngine`, `SpanConversionRequest`, `OrderedSpanInput`, `OrderedSpanResult`, and `BoundingBox` from `backend.app.converters`. The engine accepts a sequence of caller-owned `Converter` instances and keyword-only `generation_config`, `scoring_config`, and `selection_config`. These use the existing stage types and defaults. The caller initializes adapters explicitly and supplies a generation allowlist, which defaults to empty. ASCII2Unicode also requires explicit enablement at the adapter. The generator retains strict CP1252 checks and per-span call limits of eight by default and sixteen at most.

`SpanConversionRequest(raw_text, font_metadata=None, encoding_hint=None, metadata_encoding_hint=None, converter_options=None)` is shallowly frozen. Keep nested input objects stable during execution. Changes made before the call are visible. Metadata and hints are borrowed for detection, while the generator validates and snapshots options for execution.

```python
from backend.app.converters import ConversionEngine, OrderedSpanInput, SpanConversionRequest

engine = ConversionEngine()
span = SpanConversionRequest("Catalogue 42\n")
selection = engine.convert_span(span)
ordered = engine.convert_spans((
    OrderedSpanInput("heading", span, (10, 20, 120, 35)),
    OrderedSpanInput("note", SpanConversionRequest("Already readable.")),
))
```

The example uses the default empty registration and allowlist. `convert_span()` returns the actual `SelectionResult` for every disposition, including preservation and invalid text. `preserved_text` retains valid input verbatim. `selected_text` is present only for `SELECTED`. Nested scoring and generation results retain detection evidence, candidate identities, ranked groups, unsuccessful attempts, skips, diagnostics, warnings and advisories. Validation, OCR, and manual-review flags are recommendations for the caller.

- A wrong request envelope raises `TypeError`. Structurally invalid options raise `ValueError` before text detection. A non-string value with valid options yields `INVALID_INPUT`, and malformed font metadata or hints follow the detector's existing routing. Invalid stage configuration and unregistered allowlist IDs raise `ValueError`. Unexpected internal exceptions propagate, while the generator retains its existing containment of ordinary adapter failures.
- `convert_spans()` accepts a tuple of `OrderedSpanInput` and returns an ordered tuple of `OrderedSpanResult(span_id, selection, bbox)`. An empty tuple returns an empty tuple. Input and result envelopes validate their fields at construction. Batch preflight rechecks all input envelopes and rejects blank or exact duplicate IDs. Valid IDs are preserved exactly.
- `BoundingBox` is a tuple of four built-in integers or finite floats, excluding booleans. A box is optional. The engine preserves coordinate values, types and order. The caller owns geometric validity, page units and coordinate conventions.
- Before the first conversion call, batch preflight validates and snapshots all options through `CandidateGenerator.validate_and_snapshot_options()`. Normal generation uses the same method. This covers structural option errors and registered converter IDs. Adapter-specific option semantics are checked during attempts.
- Dispatch is sequential and non-transactional. Each span has an independent attempt budget. An unexpected exception stops dispatch and propagates, with earlier adapter calls possibly already executed. There is no partial successful batch return. The caller retains original metadata using the span ID and owns span boundaries, separators, final routing and page assembly. The facade performs no PDF parsing, OCR, external validation, or database access.

### Limitations register and CE-09 audit

The audit covered adapter schemas and lifecycle, font registry and detector, generation, scoring and selection, ordered conversion, fixture validation, and the feasibility tooling. The rows below distinguish software closure from claims that require backend, deployment, or linguistic evidence.

| Limitation and classification | Evidence and user-visible impact | Mitigation and status | Remaining action, owner, and release effect |
|---|---|---|---|
| Descriptor read errors and identity/capability drift (software defect and defensive hardening) | Regression reproduced a getter exception escaping registration and generation, and a changed revision yielding an accepted candidate. | **Resolved and regression-tested.** Registration captures validated descriptor values for the detector and allowlist. A bad or changed descriptor before dispatch is a skip. Drift observed on return invalidates the response and consumes the attempt. `KeyboardInterrupt` propagates. | Adapter owners must provide stable descriptors. Revalidation is limited to observed reads and gives no concurrent mutation guarantee. Software checkpoint can proceed. |
| Contradictory failure, skip, and diagnostic records (contract defect) | A manually constructed failed attempt accepted an unrelated error. Non-routed results could claim unrelated skips. A false empty-output diagnostic on nonempty recovery could trigger rejection. | **Resolved and regression-tested.** Retained errors must match by value, skip records must agree with the route, and an adapter empty-output diagnostic must agree with the actual successful text pair. | Adapter owners should preserve matching structured values. Valid historical responses remain supported. |
| Malformed hints and incidental font substrings (routing defects) | Non-ASCII hints could become valid aliases when characters were folded or discarded. An embedded `unicode` substring could suppress review by acting as an exclusion. | **Resolved and regression-tested.** Non-ASCII hints remain malformed. Explicit Unicode tokens and the established Arial Unicode case preserve exclusion behavior. Ambiguous substrings produce unknown font evidence and stay outside legacy matching. | Conversion maintainers can revisit case boundaries and documented aliases when authentic samples supply evidence. |
| Kannada structural heuristics and residual legacy indicators (heuristic limitations) | Reviewed local vowel, virama, conjunct, joiner, post-base and residual checks against the synthetic regressions. Isolated and repeated symbols can be ambiguous, including in bilingual text. The reported Telugu fixture did not reproduce: the leading-dependent-sign fixture already contains Kannada U+0CBF. | **Deferred pending independent evidence.** Fixture bytes are preserved. Bounded positional heuristics and safe routing remain. Defaults and metric formulas are unchanged. | Kannada reviewers and conversion maintainers should measure error cases and revise rules only with evidence. Structural validity cannot establish linguistic correctness. |
| Missing metadata and mixed-span context (team integration decision) | The benchmark observed one mismatch for the missing-metadata fixture. Bare ASCII without legacy evidence takes the preservation route, whereas the fixture expects review. | **Pending team approval.** Preserve English handling and avoid guessing a layout. The runner reports the mismatch. | Classification and orchestration owners should forward an actual ambiguity signal. The span checkpoint can proceed. |
| KLE normalization, omission, and correlated mappings (external backend limit) | Capability warnings report NFC assembly and possible unreported ignored entries. The opt-in sidecar captures matched input ranges and compares raw output and ordinary diagnostics against the original reader. | **Opt-in review hold.** Trace-disabled operation retains the generic warning and existing selection behavior. A validated ignore event or a required incomplete trace holds selection and retains recovery evidence. | Authenticate source rendering and review linguistic significance separately. KLE/Kannadi agreement cannot establish independent accuracy. |
| ASCII2Unicode output and diagnostics (external backend and distribution limits) | The subprocess wrapper removes one terminal line ending under its policy. The origin of the line ending cannot be inferred from stdout. Backend diagnostic channels are unavailable. | **Mitigated.** The observation warning now identifies stdout and the adapter policy. Optional enablement and subprocess isolation remain in place. | Team or legal review of GPL-3.0-or-later deployment and distribution is pending. Subprocess isolation does not settle licensing. |
| Native Kannadi execution (environment restriction) | Windows Application Control blocked the native CLI. No new binary or toolchain was downloaded or executed. | **Blocked by environment.** The verified KLE reference remains the supported primary path. | Environment owner can arrange an authorized execution environment or approved binary and rerun verification. Native deployment claims remain blocked. |
| Ground truth, separate Baraha origin, and calibration (independent evaluation requirement) | The fixture validator reports six pending human reviews and zero independent accuracy-eligible records. Benchmark eligibility excludes synthetic, gated, and mapping-derived references. | **Deferred pending independent evidence.** The runner reports unavailable accuracy and preserves provisional, uncalibrated defaults. | Kannada reviewers, data owners, and evaluation maintainers must establish reviewed and rights-cleared references, verify Baraha separately, and calibrate against an independent split. |
| Preliminary page-level contracts (team integration decision) | The CE-10 bridge wraps the span interface with optional page context and advisory handoffs. Final routing and page assembly remain caller-owned. | **Pending team approval.** The checked reference interface lives in `backend.app.converters`. | Teammate owners must agree on geometry, classifier mappings, validation and OCR semantics, and final assembly before adopting shared contracts. |

**Compatibility.** The `Converter` protocol still specifies a frozen set of canonical encodings. Registration accepts a set or frozen set of actual `CanonicalEncoding` values and snapshots them. Strings, lists, and non-canonical members are rejected rather than treated as capabilities. Use a new registration if an adapter's identity, version, revision, or capability set legitimately changes. A retained failure response and its attempt must carry equal error values. These checks leave valid initialized adapters and the facade signatures unchanged.

#### Dependency and distribution register

| Component | Recorded licensing and distribution status |
|---|---|
| Kannadi | Source and bindings are MIT OR Apache-2.0. The native CLI also bundles a CC-BY-SA-4.0 typing model. Docs are CC-BY-4.0. Separate government excerpts carry their own restrictions. Native execution is blocked in the current environment. |
| Open Kannada legacy-encodings reference | Reference reader, code and mapping tables are MIT OR Apache-2.0. Specification and prose are CC-BY-4.0. Government document excerpts are separately restricted. Preserve applicable notices for any future approved redistribution. |
| ASCII2Unicode | GPL-3.0-or-later. Keep the converter external and explicitly enabled. Deployment and distribution remain pending review. |
| Other converter references | The recorded legacy Unicode JS/Node reference is GPL-3.0-or-later and reference-only. No third-party code or mapping data was added in CE-09. |

Licensing evidence is recorded in [Converter Research](CONVERTER_RESEARCH.md). The register records evidence and review status rather than legal clearance.

See [CE-08 deterministic verification](EVALUATION_PROTOCOL.md#ce-08-deterministic-verification) for executed checks and counts.

## 2.8.1 CE-E04.3 KLE omission tracing

KLE can consume a matched ignore entry without emitting text or reporting an unknown or malformed diagnostic. Longest matching and syllable context determine whether the reader takes that branch. For example, an Akruti hint caused synthetic `1-2` to become `12`. In Shree-Lipi, `24 C2` is a longer rule that shadows the singleton `24` ignore. Byte membership alone would misidentify the longer match.

### Configuration and integrity

Tracing is off by default. Callers can opt in by constructing `KleAdapter(bundle_root, trace_config=KleTraceConfig(derivative_path))`, calling `initialize()`, and explicitly allowlisting the adapter through `CandidateGenerationConfig` when using the engine. Import `KleAdapter` from `backend.app.converters.kle_adapter` and `KleTraceConfig` from `backend.app.converters.kle_trace`. A deployment must obtain specific permission to use the reviewed derivative. Supply an absolute local path to the private file with its original `LICENSE-MIT` and `NOTICE.md` alongside it. The derivative's reviewed SHA-256 is `f2625b346a2db58c0fdaa0f612065f2e679305686f767aa127cde64fc4eae11b`. This hash is fixed in the implementation. No derivative, bundle, table files or diagnostic corpus are distributed by the project.

Initialization verifies the ordinary pinned KLE bundle independently. The sidecar checks the derivative and notices, snapshots the verified bytes and runs the snapshot in an isolated Python worker using the current interpreter. The worker has a five-second timeout, a 4,096-byte input limit, a 256-event limit and a 256 KiB reply limit. The authoritative reader always supplies conversion output. Missing or modified derivative files, absent notices, worker timeouts, oversized requests and invalid or incomplete replies leave no trusted trace events. A bad derivative does not make the original reader unavailable. Inspect `ConverterResult.omission_trace.state` and its bounded reason for the diagnostic outcome. When retrying with a corrected configuration, construct and initialize a new adapter.

### Trace and review semantics

| State | Meaning |
| --- | --- |
| `available_empty` | The trace completed with parity and reported no matched ignore events. Existing safety gates still apply. |
| `available_events` | The trace completed with parity and retained one or more matched ignore events. Their linguistic significance is unresolved. |
| `unavailable` | Tracing is disabled or the request never reached the configured trace path. |
| `failed` | A required trace could not initialize, complete or validate. |
| `inconsistent` | The diagnostic reply belonged to another attempt or differed from authoritative text, ordinary diagnostics, clean flag or status. |

Evidence carries backend and implementation identity, revision, layout, digests and request association. Each event records exact matched input codes and a half-open input-code range, with a zero-based index into the verified table. Those positions have no mapped output offsets. The original reader's returned Unicode and NFC behavior remain intact. The pre-NFC sequence is unavailable. Default logs do not include trace hex or raw source.

With tracing configured, a matched ignore event or required trace failure holds span selection and requires manual review. Grouping by equivalent output cannot hide the hold. `SelectionResult.preserved_text` keeps the original text and `advisory_candidates` keeps authoritative suggestions and their evidence. On a hold, `selected_text` and the handoff's `provisional_text` are empty of any selected recovery. A caller may present those suggestions for review. Final approval remains caller-owned. The existing heuristic weights, score minimum `0.72`, and ambiguity margin `0.08` are unchanged. Trace-disabled operation reports `unavailable` and retains prior behavior, including the possibility of undetected ignores.

### Verification scope and cost

The opt-in regression gate is `KLE_TRACE_INTEGRATION_TESTS=1`. It also needs `KLE_ROOT` and `KLE_TRACE_DERIVATIVE`, with the private accepted register and observations beside the derivative for exact replay. These variables only configure the test. The production path uses the explicit constructor configuration above. Replaying 38 paired cases and two adapter boundary checks reproduced 16 events with the recorded coordinates and preserved authoritative results. The former high-scoring Nudi partial-ignore selection now holds with source and recovery retained. The deterministic tests use project-owned doubles and do not require bundles.

A Windows Python 3.13.5 bounded run over the 38 synthetic controls measured median adapter latency of 0.064 ms without trace and 413 ms with trace. The latter includes a fresh isolated Python process per request. The trace option is therefore best suited to targeted review on this host. The run kept 18 existing manual-review cases, escalated 5 and left 15 unaffected by the review decision. None supplies a population estimate. Upstream event transport or another reviewed low-overhead design, authentic source evidence, reviewer burden and deployment clearance remain open.

## 2.9 CE-10 Provisional Classification Handoff

Import `ClassifiedPage`, `ClassifiedSpan`, `PageHandoff`, `SpanHandoff`, `HandoffRoute`, `ValidationStatus`, and `handoff_page` from `backend.app.converters`. These reference contracts belong to this module and await teammate adoption.

```python
from backend.app.converters import (
    ClassifiedPage, ClassifiedSpan, ConversionEngine, OrderedSpanInput,
    SpanConversionRequest, handoff_page,
)

source = SpanConversionRequest(" ಕನ್ನಡ\r\n")
span = ClassifiedSpan(OrderedSpanInput("s1", source, (0, 10, 100, 25)), "clean_unicode")
page = ClassifiedPage((span,), "clean_unicode", document_id="demo", page_number=1)
result = handoff_page(ConversionEngine(), page)
assert result.spans[0].original_text == source.raw_text
```

### Inputs and routing

- `ClassifiedPage(spans, page_class=None, document_id=None, page_number=None, classification_metadata=None)` contains a tuple of unique, caller-ordered span IDs and optional document context. `page_number` is positive and 1-based when supplied. An empty scanned page can recommend OCR without a synthetic text span.
- `ClassifiedSpan(span, span_class=None, routing_recommendation=None, classification_metadata=None)` wraps the existing `OrderedSpanInput` with the caller's `SpanConversionRequest`. Keep borrowed metadata stable while running. The bridge retains metadata and source objects by identity. Opaque classification metadata is retained for audit. Route decisions use the explicit fields and the CE-09 detection rules.
- Page labels are `clean_unicode`, `legacy_encoded`, `mixed`, `corrupted_unicode`, `scanned`, and `uncertain`. Span labels are the same except that `non_kannada` replaces `mixed`. Known recommendations are `preserve_and_validate`, `convert`, `validate_or_ocr`, `ocr_fallback`, and `manual_review`. Missing or malformed labels hold the span for review. Explicit OCR and manual-review recommendations veto conversion. A replacement character in the source triggers an OCR advisory when a prior veto has not routed the span. Clean, non-Kannada, corrupted, scanned, and uncertain text never receives a legacy conversion call through the bridge.
- Legacy dispatch requires a `legacy_encoded` span on a `legacy_encoded` or `mixed` page with compatible routing. An explicit positive `has_tounicode` font flag holds a legacy span for review. CE-09 still evaluates raw font evidence, span-local hints, strict CP1252 compatibility, availability, and eligibility. A delegated span whose engine outcome is `PRESERVED_INPUT` adds a `legacy_layout_not_established` review reason. A non-Kannada classification can preserve legitimate accented text with only generic unknown-font or CP1252 uncertainty. Conflicting legacy evidence remains a review condition. Nothing inherits page-global hints.
- Only the legacy subset enters `ConversionEngine.convert_spans()`. The engine still preflights converter options and enforces its empty default allowlist, caller-owned explicit initialization, READY state, descriptor checks, per-span budgets, and selection gates. Invalid raw text produces an explicit invalid-input route and retains the unmodified request. Invalid public containers can raise `TypeError` or `ValueError` before dispatch. Unexpected exceptions propagate under the existing non-transactional batch contract.

### Downstream contract

| Consumer | Use of the handoff |
|---|---|
| Validation | `SpanHandoff.provisional_text` is the selected candidate, if any. A missing `validation_status` means no outcome was supplied. External callers may report `PASSED`, `FAILED`, or `UNAVAILABLE` via `with_validation()` on a selected candidate only. Failure and unavailability add manual review. Passing keeps the same provisional text and preserves existing review flags. Preserved text with Kannada evidence receives a validation advisory without a conversion candidate. |
| OCR | Read `span.advisory.ocr_recommended` and `page.ocr_recommended` with the original page and span metadata. These flags request downstream consideration. OCR execution and its results belong to a separate authorized component. |
| Review | Inspect `span.advisory.reasons`, the original classification, read-only detection evidence where applicable, and the complete `SelectionResult` when delegated. The result retains converter attempts, alternatives, ineligible candidates, warnings and tri-state diagnostics. |
| Reconstruction | Consume `PageHandoff.spans` in caller order. Each `SpanHandoff.source` retains the unchanged input ID, bounding box, raw request and metadata. Use `original_text` for unresolved valid text and handle invalid inputs explicitly. Coordinate interpretation, final acceptance, separators, page assembly and PDF reconstruction remain downstream. |

### Setup and troubleshooting

Use the existing Python 3.13 virtual environment from the repository root. Run `scripts/demo_conversion_handoff.py` through that interpreter to see eight synthetic cases, including selection and failure. The demo initializes and allowlists its own fake adapter, writes JSON lines to stdout, and requires no converter bundles. [Verification commands](EVALUATION_PROTOCOL.md#ce-10-handoff-verification)

- For a missing candidate, inspect the bridge reason and then the nested detection and skip records. Confirm the caller supplied compatible page and span classes, a recognized layout hint or font, and an explicitly allowlisted READY adapter.
- For conflicted or malformed evidence, preserve the source and seek corroboration. Adding an encoding hint to force selection can introduce an incorrect conversion.
- If an external check is missing, retain the pending state. Coordinate review, OCR handoff, and acceptance with the orchestrator. The span interface supplies candidate text and provenance without granting approval.
- Keep KLE and its limitations distinct from native Kannadi, keep optional ASCII2Unicode external and subject to licensing review, and retain raw text even when an adapter normalizes or omits output. Independent Kannada references and separate Baraha-origin evidence are required before calibration or linguistic claims. [Limitations and licensing register](#limitations-register-and-ce-09-audit)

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
   - The implemented scorer uses internal span-local heuristics. External structural validation, OCR execution, and unified page-level conversion remain downstream integration work.
   - Kannadi and the related Open Kannada reference share mapping provenance, so identical outputs provide correlated evidence. CE-07 assigns no agreement bonus.
   - Backend diagnostics describe backend observations. Independent linguistic evaluation requires human-verified ground truth.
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

## Final enhancement handoff and private PDF evaluation

The repository contains the conversion engine and a classification-to-conversion bridge. It has no authorized PDF extraction implementation or OCR runtime. The reference entry point accepts extracted-span JSON and reads the original PDF only to check the SHA-256 and PDF header. It keeps pages and spans ordered, preserves the unmodified source, font metadata, supplied geometry, classification and byte-evidence descriptors, and exports candidate provenance, raw authoritative recoveries, diagnostic states, omission ranges, abstention reasons, manual review and OCR recommendations. It does not reassemble a PDF or approve any conversion. Treat caller metadata as claims until reviewed.

### Upcoming PDF workflow

Use an authorized extraction and classification tool to capture each span. Preserve source bytes as a separate descriptor when available. PDF content-stream bytes, legacy encoding bytes and CP1252 re-encoding of extracted text can represent different layers. Do not synthesize original bytes from extracted text. Use the actual SHA-256 from `Get-FileHash -LiteralPath $pdf -Algorithm SHA256`, lowercased in the packet. Keep the PDF, packet and outputs outside Git. The output directory must be a new local directory outside the repository with an existing parent.

The input shape below uses placeholders. Replace them with the actual evidence. Unknown classification can use `uncertain` to route through review. Geometry, hints, classification metadata and source bytes are optional. When provided, `bbox` is a four-number array in the caller's declared coordinate system. Record units and origin in `extraction_provenance` or `classification_metadata`.

```json
{
  "version": 1,
  "document_id": "caller-provided-id",
  "document_sha256": "<actual lowercase SHA-256>",
  "extraction_provenance": "<tool, version, extraction coordinate system and ownership>",
  "pages": [{
    "page_number": 1,
    "page_class": "uncertain",
    "spans": [{
      "span_id": "p1-s1",
      "span_class": "uncertain",
      "raw_text": "<exact extracted text>",
      "font_metadata": {"font_name": "<observed font>", "authoring_software": "<documented authoring claim>"}
    }]
  }]
}
```

Optional byte evidence uses `"source_bytes": {"hex": "...", "provenance": "..."}`. Only supply `encoding_hint` or `metadata_encoding_hint` when you have separate layout evidence. A Baraha authoring label and font name supply no layout confirmation. Conflicting or ambiguous legacy evidence stays in review.

From the repository root, assign `$pdf`, `$spans`, `$out`, `$kle` and `$derivative` to the actual authorized local paths, then run:

```powershell
& ./.venv/Scripts/python.exe -B scripts/evaluate_extracted_pdf.py --pdf $pdf --spans $spans --kle-root $kle --trace-derivative $derivative --output-dir $out --authorized-local-input
```

The private UTF-8 outputs are `report.json` and `summary.md`. The summary excludes raw and recovered text. The JSON contains both and requires local access controls. Failure to match the PDF digest stops the run. If approved tracing is unavailable, use `--without-trace` explicitly instead of `--trace-derivative`. That run supplies no omission protection. A trace-required failure still holds affected recovery for review. This harness has been contract-tested with artificial extracted records. A real PDF has not been supplied or run.

### Teammate adoption checks

- Agree on page and span identity, order, font provenance and geometry units. Provide source-byte descriptors only when extraction actually exposes those bytes.
- Keep the existing `handoff_page()` contract and treat selected text as provisional. Honor review and OCR flags, including holds with authoritative suggestions and no selected text.
- Keep outputs local. Escalate missing references, source evidence, unavailable traces and unsupported layouts to the appropriate owner. Verify any independent reference in a separate evaluation workflow.
- The existing `scripts/demo_conversion_handoff.py` demonstrates the synthetic team bridge. The extracted-span harness provides a local reference entry point. Actual teammate approval remains external.

### Bounded trace worker reuse

Trace-disabled calls are unchanged. Existing callers that do not use an explicit scope still use one isolated worker per request. A synchronous caller may enter `with adapter.trace_session():` for at most 32 requests. The harness scopes up to 16 spans at a time. The worker has bounded request/reply framing and the same five-second per-request timeout, 4,096-byte per-input cap, 256-event cap and 256 KiB per-reply cap. Every reply must pass its own nonce, association and raw parity guards. Invalid or inconsistent evidence closes the session and holds affected recovery. The next scope starts a fresh process. Scope exit kills and reaps the worker, including on caller exceptions. No worker is enabled persistently.

The reviewed characterization runner compares disabled, one-shot and scoped trace behavior on the same pinned synthetic controls. Startup remains visible in tail latency. See the evaluation protocol for its invocation and evidence boundaries.
