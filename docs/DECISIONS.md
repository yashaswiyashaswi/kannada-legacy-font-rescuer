# Architectural Decisions & Open Questions

This log records architectural decisions, environmental constraints, repository policies, and unresolved questions established during project initialization and subsequent implementation checkpoints.

---

## Decision 1 — Modular Pipeline with Schema-Driven Boundaries

- **Decision:** Structure `backend/app/` into isolated domain modules (`inspection/`, `classification/`, `converters/`, `validation/`, `ocr/`, `verification/`, `reconstruction/`, `rag/`, `services/`, `api/`) communicating through shared contracts in `backend/app/schemas/`.
- **Rationale:** Multiple team members and AI agents work on separate components concurrently. Strict boundaries prevent tight coupling and allow each engine to be benchmarked and tested independently.
- **Status:** Adopted as structural layout; concrete schemas are preliminary proposals pending team agreement.

## Decision 2 — Span-Level Support for Mixed Fonts & Encodings Within a Single Page

- **Decision:** Proposed integration contracts represent extracted text as ordered spans with per-span font metadata and bounding boxes (`ExtractedSpan`, `ConversionSpanInput`), in addition to page-level summaries. The Recovery Orchestrator owns final page-level routing and page assembly.
- **Rationale:** Real Kannada PDFs frequently mix legacy encodings (e.g., Nudi + ShreeLipi), clean Unicode, English numbers/dates, and scanned regions on the same page. Page-wide single-encoding assumptions would corrupt mixed pages.
- **Status:** Proposed in [docs/ARCHITECTURE.md](ARCHITECTURE.md) and [docs/CONVERSION_ENGINE.md](CONVERSION_ENGINE.md); requires team sign-off.

## Decision 3 — Kannadi Primary with Optional ASCII2Unicode Experiment

- **Decision:** Keep **Kannadi** as the proposed primary legacy-font converter. Treat **ASCII2Unicode** only as an optional experimental baseline for shared Nudi/Baraha inputs; do not describe it as an independent accuracy oracle. Converter-specific capabilities must be verified directly, and no guessed mapping tables may be added.
- **Rationale:** Candidate disagreement can help identify regression cases, but agreement is not proof of correctness. ASCII2Unicode has no diagnostics for unknown glyphs, transforms English, loses edge whitespace, and may fail on malformed sequences. Its upstream mapping is a shared Nudi/Baraha table, and no separately verified Baraha-origin fixture is available.
- **Status:** ASCII2Unicode runtime smoke and wrapper feasibility checks are complete for selected cases under Windows 11 / Python 3.13.5. General Windows support and conversion accuracy are unestablished. Its GPL-3.0-or-later license requires a separate legal/deployment review before production use. Kannadi v0.2.0 remains blocked locally by Windows Application Control.

## Decision 4 — Font Names Treated as Non-Authoritative Hints

- **Decision:** Treat PDF font names and encoding tags strictly as candidate hints rather than definitive proof of text encoding.
- **Rationale:** Subsetted, renamed, or custom-embedded PDF fonts regularly misrepresent the actual glyph-to-character mapping. Candidate ranking must rely on output validation rather than font names alone.
- **Status:** Mandatory architectural rule.

## Decision 5 — Heuristic Quality Scores vs. Calibrated Confidence Estimates

- **Decision:** Distinguish heuristic candidate quality scores from calibrated confidence estimates across all Conversion Engine and Orchestrator documentation and future schemas.
- **Rationale:**
  - Candidate scoring initially uses deterministic heuristics and structural validation signals, not empirical error models.
  - A heuristic quality score (e.g., `0.95`) must **not** be represented or interpreted as `95%` character accuracy.
  - Agreement between converters (e.g., Kannadi and ASCII2Unicode) is a supporting signal, not proof of correctness.
  - Acceptance/fallback thresholds require calibration and evaluation against verified ground truth.
  - Uncertain candidates must retain provenance and review flags; no fabricated accuracy scores or benchmark results are permitted.
- **Status:** Mandatory architectural and reporting rule.

## Decision 6 — Dataset Version-Control Policy

- **Decision:** Keep `data/manifests/`, `data/ground_truth/`, and `data/samples/` trackable in Git for dataset manifests, documentation, verified ground-truth text, and small legally redistributable test fixtures. Exclude private, restricted, downloaded, raw, and large datasets using dedicated ignored directories (`data/private/`, `data/restricted/`, `data/downloaded/`, `data/large/`, `data/raw/`, `data/tmp/`).
- **Rationale:** Blanket-ignoring all of `data/` would block reproducible manifests, verified ground truth, and lightweight CI test fixtures; blanket-tracking all data would risk committing copyrighted, private, or multi-gigabyte corpora.
- **Status:** Implemented in [.gitignore](../.gitignore).

## Decision 7 — Directory-Specific `.gitignore` Exclusions

- **Decision:** Exclude runtime storage (`storage/*` preserving `storage/.gitkeep`), generated benchmark outputs (`benchmarks/outputs/`, `benchmarks/results/`, `benchmarks/reports/`), AI model directories (`models/`, `weights/`, `checkpoints/`, `.huggingface/`, `.cache/`), and frontend build/dependency folders (`frontend/node_modules/`, `frontend/dist/`, etc.) using directory-specific rules rather than broad global file-extension bans.
- **Rationale:** Broad global extension ignores (such as `*.pdf`, `*.txt`, `*.json`, `*.bin`) can inadvertently hide legitimate test fixtures, schemas, or documentation assets.
- **Status:** Implemented in [.gitignore](../.gitignore).

## Decision 8 — Verified Windows Environment & Packaging Discipline

- **Decision:** Standardize Phase 0/1 verification on the verified `.venv/` environment and document its constraints without bypassing Windows security policies:
  - `py -3.13 -m venv .venv` created `.venv/` cleanly.
  - `.\.venv\Scripts\python.exe --version` verified as **Python 3.13.5**.
  - `.\.venv\Scripts\python.exe -m pip --version` verified as **pip 25.1.1** inside `.venv/`.
  - `git check-ignore -v .venv/` verified that `.venv/` is excluded from Git by [.gitignore](../.gitignore).
  - No external project dependencies are installed.
  - Rust, Cargo, and GitHub CLI (`gh`) remain unrecognized; Windows Application Control restrictions remain unchanged.
  - Future dependency installations require explicit authorization and an exact, verified package name, using the existing project virtual environment.
- **Rationale:** Establishes a reproducible, policy-compliant Python environment across sessions while keeping initialization dependency-free.
- **Status:** Verified and documented in [AGENTS.md](../AGENTS.md).

## Decision 9 — Pure-Python Fallback After Blocked Native CLI

- **Decision:** The pure-Python Open Kannada Legacy Encodings reference reader is the proposed fallback for the blocked Kannadi CLI v0.2.0 executable. It must remain a distinct backend with separate provenance rather than being labeled as a Kannadi CLI conversion.
- **Rationale:** The official Kannadi Windows executable passed archive integrity verification but was unsigned and blocked by Windows Application Control before execution. The pinned legacy-encodings repository provides standard-library-only Python source and JSON tables and requires no Rust or native extensions.
- **Status:** At the feasibility checkpoint, validation against pinned source at `bcbf7d9c74b900498c5856691a61f32feaf23b71` produced 11 exact output comparisons (8 conversion outputs and 3 preservation cases), 2 diagnostic checks, and 5 detection spot checks under Python 3.13.5. These are regression checks, not accuracy estimates. CE-03.2 later added the adapter, now audited in CE-03.3A. Keep this backend's provenance separate from Kannadi CLI; the mapping data are related and not an independent baseline.

## Decision 10 — Separate Backend Provenance and Independent Evaluation

- **Decision:** Treat Kannadi CLI and the Open Kannada Python reference as distinct backends with explicit provenance. Do not count their agreement as independent verification. `clean` means only that the reference reader reported no unknown glyphs or malformed ranges; it does not establish linguistically correct Kannada.
- **Rationale:** The Python reference uses related mapping data and algorithmic assumptions. Conformance outputs sourced from Kannadi are useful for regression, but independent accuracy claims require human-verified Unicode ground truth from document-disjoint evaluation data.
- **Status:** Adopted for feasibility reporting and future evaluation. The KLE reference adapter and disabled-by-default experimental ASCII2Unicode Nudi adapter are implemented; neither establishes independent accuracy. An evaluation dataset remains unimplemented.

## Decision 11 — Fixture Provenance, Use Approval, and Human Verification

- **Decision:** Keep independent verified fixtures, upstream source-derived regressions, external-only upstream references, project-authored safety cases, and preservation/malformed cases explicitly separate in `data/manifests/conversion_fixtures.json`. Gate source-derived regression execution on project-owner approval. A proposed or upstream-documented output is not independent ground truth unless a human verification record and source/rights evidence exist.
- **Rationale:** Converter-derived mappings and upstream case labels can support compatibility/regression checks but do not establish independent accuracy. Expected output must distinguish an intentionally empty string from an absent or withheld value; original legacy bytes and exact text/whitespace must remain inspectable.
- **Status:** The 22-record manifest and standard-library validator distinguish 16 owner-approved project-authored runnable development cases, one Kannadi-source-documented Nudi regression still gated on separate fixture-use and attribution requirements, and five external-only KLE pointers. The source pair is attributed to the pinned Kannadi test files and MIT OR Apache-2.0 source license evidence; its original-document encoding origin remains unverified. No fixture is human-verified or independent accuracy-eligible. The CE-02C development-fixture checkpoint is approved; independent ground-truth collection and rights review remain separate outstanding evaluation work. The CE-03.2 adapter was audited in CE-03.3A and verified/checkpointed in CE-03.3B.

## Decision 12 — Adapter-Level Converter Protocol and Results

- **Decision:** Implement a standard-library `typing.Protocol` and adapter-level request/result schemas under `backend/app/converters/`. Keep these separate from the preliminary page-level `ConversionRequest` and `ConversionResult` proposals. Require explicit, idempotent initialization and explicit encoding selection; represent unavailable diagnostics as `None`, preserve exact valid input, record effective options and structured errors, and never return recovered text on failure.
- **Rationale:** The first adapters need a minimal backend-independent boundary without approving or coupling to page assembly, font detection, candidate generation, scoring, or OCR. Result statuses describe execution and diagnostic availability, not linguistic accuracy.
- **Status:** CE-03.1 design, CE-03.2 implementation, CE-03.3A audit, and CE-03.3B final verification/Git checkpoint are complete. The page-level contracts remain preliminary and unapproved.

## Decision 13 — Pinned KLE Adapter Integrity and Known Output Limitations

- **Decision:** The Open Kannada KLE adapter verifies the pinned 23-file bundle before loading code, compiles verified source bytes without bytecode loading or global import-path changes, and builds mapping tables from the verified JSON snapshot. The adapter reports the backend's NFC normalization and unreported `ignore`-entry behavior as general capability warnings, preserves original input, and does not claim lossless conversion.
- **Rationale:** Reopening source/table paths after verification could consume changed files. KLE's documented normalization and ignore behavior can change output without a corresponding per-glyph diagnostic; this must not be confused with evidence of a specific loss event or with `SUCCESS_NO_REPORTED_DIAGNOSTICS` as an accuracy claim.
- **Status:** CE-03.2 implementation, CE-03.3A audit, and CE-03.3B final verification/Git checkpoint are complete. Path checks reduce but do not eliminate a local verification-to-use race; the configured bundle and parent directories remain within the local operator's trust boundary. Integrity checking is not a sandbox or proof that upstream code is harmless.
- **Follow-up investigation:** Determine whether KLE ignore-entry matches can be traced reliably without reimplementing its decoder, and whether such tracing can identify actual information loss. Do not fabricate per-glyph removal diagnostics before that investigation is complete.

---

## Decision 14 — Bounded, Fail-Closed Text-Span Candidate Generation (CE-06)

- **Decision:** Implement `CandidateGenerator` in `backend/app/converters/candidate_generator.py` with caller-owned adapter initialization, a read-only `initialization_result` property on `Converter` Protocol (with synchronized `KleAdapter.initialization_result`), static attribute checks in `__init__`, validated initialization identity/version/revision snapshots and lifecycle exception containment, internal `EncodingDetector` construction, fail-closed empty `enabled_converter_ids` allowlist, strict `DetectionOutcome.CANDIDATE_GENERATION`-only execution, deterministic `(CanonicalEncoding, converter)` ordering, bounded conversion calls (default `8`, hard max `16`), upfront string-key validation and `ConverterRequest` option snapshotting, full response provenance/integrity validation, and strengthened `CandidateGenerationResult`/`FailedAttempt` invariants over reused `ConverterResult` objects without scoring or selection.
- **Rationale:** Keeps candidate generation strictly read-only with respect to lifecycle and environment, prevents unsafe whole-span conversion of mixed/conflicting/uncertain/Baraha-aliased/CP1252-incompatible spans, preserves separate backend provenance for identical outputs, prevents mismatched initialization/response metadata or inconsistent results from reaching CE-07, and cleanly separates candidate execution (CE-06) from heuristic validation/ranking (CE-07). Note: implemented adapter IDs (`"openkannada-kle-reference"`, `"ascii2unicode-knconverter"`) remain distinct from preliminary placeholder `tool` names in unapproved page-level contracts.
- **Status:** CE-06 is committed at `c666e15e2264e4d79cec6e3189ea95a520de9cc8`. The CE-07 scorer and selector consume its span-level results. Native Kannadi execution, GPL-3.0-or-later deployment review, independent ground truth, Baraha-origin verification, and preliminary team contract sign-off remain open.

---

## Decision 15 — Deterministic, Read-Only Heuristic Candidate Scorer (CE-07.3)

- **Decision:** Implement `CandidateScorer` in `backend/app/converters/candidate_scorer.py` as a pure, read-only evaluator returning `SpanScoringResult` (`score_is_calibrated = False`) with frozen, slotted contracts (`ScoringConfig`, `MetricBreakdown`, `CandidateScore`, `DiagnosticChannelState`), provisional uncalibrated weights (`0.28`, `0.24`, `0.18`, `0.12`, `0.08`, `0.06`, `0.04`), 9-decimal rounding, and no external validation callbacks or text normalization/mutation.
- **Rationale:** Distinguishes `NOT_APPLICABLE` metrics (`None`, excluded from `applicable_weight_sum`; zero sum -> `0.0`) from `UNAVAILABLE` diagnostic channels (explicit conservative `0.0` channel contribution without dropping the `0.12` weight); preserves `raw_kannada_composition` alongside bilingual-layout (`NUDI_B`, `KAN_ENG`) composition; enforces conservative Kannada-local structural rules (composed/decomposed vowel signs, valid conjuncts, Kannada-specific vs unrelated joiners); coalesces overlapping diagnostic intervals, unifies input byte and code-point coordinates where strict CP1252 encoding provides a one-to-one mapping, and subtracts structural offending positions from `malformed_output` diagnostic coverage; validates diagnostic coordinates against strict CP1252/output lengths without silent clamping; preserves ordered digit/punctuation/whitespace signals with `zero_as_anusvara` ambiguity warnings; treats `evidence_consistency` as a contract check (`None` metric); and enforces hard ineligibility gates (`invalid_candidate_contract`, `empty_recovery_for_substantive_input`, `no_kannada_letters_in_recovered_output`, severe structural defects, `U+FFFD`/controls, `inconsistent_adapter_diagnostics`) that cannot be overridden by high aggregate scores. Future CE-07.4 selection must preserve all identical-output group provenance and retain important warnings/flags from non-representative members.
- **Status:** CE-07.3E independent static source review approved CE-07.3/CE-07.3B/CE-07.3D (`backend/tests/test_candidate_scorer.py`: `12/12` focused passed after earlier intermediate test-setup and post-base-chain fixes). All scores remain uncalibrated heuristic indicators; broader linguistic and contextual residual heuristic refinement is deferred to CE-09.

---

## Decision 16 — Deterministic, Provenance-Preserving Candidate Selector (CE-07.4)

- **Decision:** Implement `CandidateSelector` in `backend/app/converters/candidate_selector.py` as a pure, read-only selector over `SpanScoringResult` with frozen, slotted contracts (`SelectionOutcome`, `SelectionConfig`, `AdvisoryRecommendations`, `CandidateGroup`, `SelectionResult`), provisional uncalibrated thresholds (`min_selection_score = 0.72`, `ambiguity_margin = 0.08`), 9-decimal rounding, and `score_is_calibrated = False`.
- **Rationale:** Maps all seven CE-06 dispositions explicitly (`PRESERVED` with verbatim `""`/whitespace `preserved_text` and Kannada-only validation advisory; fallback dispositions with OCR + manual review advisories; `INVALID_INPUT` with `preserved_text=None` and manual review without OCR). Partitions eligible and ineligible candidates completely; groups eligible outputs by exact code-point `recovered_text` with `group_score = max` (never boosting scores for converter agreement); applies deterministic representative/group tie-breakers while always abstaining on distinct-output ties even when `ambiguity_margin == 0.0`; and propagates the union of review flags across **all** group members (including non-representative members) into `advisory.manual_review_required` and traceable `reasons` without promoting informational warnings to manual review.
- **Reviewed corrections.** CE-07.5B.1 rejects a top group without positively weighted applicable evidence using a dedicated advisory reason. B.2 requires all selected-group informational warning reasons while allowing additional reasons and preserving the existing manual-review policy. B.3 deduplicates rendered references per candidate and warning code while retaining the original warning objects. B.4 requires the ineligible scores in their original order and by object identity. See the [selector specification](CONVERSION_ENGINE.md#27-ce-074-deterministic-candidate-selector-and-ce-075b-corrections).
- **Status.** The initial CE-07.4 run passed 9 focused selector tests and 172 of 181 discovered tests, with 9 opt-in integrations skipped. CE-07.5B.1–B.4 passed independent static source review. The [CE-07.5B.5 verification](EVALUATION_PROTOCOL.md#ce-075b5-deterministic-verification) passed 29 focused tests and 180 of 189 discovered tests, with 9 opt-in integrations skipped. CE-07.5C final independent static review is approved, including the accepted C.1 and C.2 documentation corrections. CE-07.6 was checkpointed at `4eba05c65894f55e04247762556a0a101034b69a`. Windows Application Control still blocks native Kannadi, and ASCII2Unicode GPL-3.0-or-later review, independent ground truth, Baraha-origin verification, and team contract approval remain open. Broader heuristic refinement is deferred to CE-09.

---

## Decision 17 — Unified Span Conversion Facade (CE-08)

- **Decision.** `ConversionEngine.convert_span()` composes the generator, scorer, and selector and returns their existing `SelectionResult`. `convert_spans()` validates all envelopes and snapshots all options before sequential dispatch through the same facade.
- **Rationale.** The shared generator validator prevents structural option errors in later spans from causing earlier adapter calls. Caller-owned adapters, existing configuration, result identity, and advisory semantics remain intact. The ordered path preserves boundaries and coordinates while leaving page assembly with the orchestrator.
- **Status.** CE-08 was checkpointed at `cdf3969ef492e999d4317c79226fbe9a6ff631df`. CE-09 hardens descriptor and result consistency underneath the existing facade. [Implemented contract](CONVERSION_ENGINE.md#28-ce-08-unified-span-conversion)

## Decision 18 — Separate Software Behavior From Independent Evaluation (CE-09)

- **Decision.** Keep adapter routing anchored to a validated registration snapshot and use structured skips or failures when runtime descriptors disagree. Benchmark software behavior using fake adapters and treat independent predictions as a separate measurement against explicitly eligible references.
- **Rationale.** Registration evidence can become stale before or during a call, and synthetic or correlated outputs cannot establish linguistic accuracy. The benchmark reports missing evidence and zero denominators explicitly.
- **Status.** CE-09 is checkpointed at `3cc60ae58f4dadadd83ae4e1bc643ead77c2379c`. Independent Kannada ground truth, calibration, deployment review, and team contract approval remain outstanding. [Evaluation protocol](EVALUATION_PROTOCOL.md#ce-09-benchmark-and-evidence-rules)

## Decision 19 — Classification Gates and Downstream Advisories (CE-10)

- **Decision.** Keep the provisional handoff inside the Conversion Engine package. Accept caller-supplied page and span classifications and dispatch only eligible legacy spans to the existing ordered API. Retain the original envelopes and the actual CE-09 selection records.
- **Rationale.** Page classification alone cannot authorize whole-page conversion. The explicit legacy route, contradictory-evidence holds, and unchanged engine gates prevent speculative conversion. Validation outcomes are reported separately and candidates remain provisional. The bridge provides OCR advisories and source metadata to the caller for final routing and assembly.
- **Status.** The reference interface has deterministic coverage. The Git checkpoint and teammate adoption remain pending. [Public interface and ownership](CONVERSION_ENGINE.md#29-ce-10-provisional-classification-handoff)

---

## Unresolved Questions (Requiring Team Agreement / Investigation)

1. **Contract Sign-Off:** Do all module owners agree on the preliminary fields, precedence rules, and span-assembly ownership for `PageInspectionResult`, `PageClassificationResult`, `ConversionRequest`/`ConversionResult`, `ValidationResult`, `OcrResult`, and `DocumentRecoveryResult`?
2. **Converter Runtime Path:** What authorized compatible environment can verify actual Kannadi integration? The local v0.2.0 executable is blocked; do not retry or bypass Windows Application Control. The separately attributed Python reference adapter is implemented but shares related mappings.
3. **Validation Coupling:** Should the Conversion Engine invoke the Validation Engine directly via an injected validator interface/callback, or should candidate scoring live inside the Conversion Engine using shared validation helpers?
4. **OCR & VLM Stack Selection:** Beyond Tesseract Kannada, which open-source OCR engines and vision-language models satisfy local/offline or budget constraints?
5. **Database & Vector Store Selection:** Will Phase 11/14 use SQLite/PostgreSQL and FAISS/Chroma/Qdrant?
6. **PDF Reconstruction Library:** Which open-source PDF writer/overlay approach best preserves visual pages while injecting accurate, accessible Kannada Unicode text layers?
7. **Threshold Calibration:** What verified ground-truth corpus size and evaluation metrics will be used to calibrate conversion quality thresholds and confidence estimates in Phase 3 / Phase 5 / Phase 9?
