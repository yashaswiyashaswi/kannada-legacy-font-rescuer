# Project Context — Handover for Future AI Agents & Teammates

Use this document to orient quickly in a fresh conversation without re-discovering repository state or violating project constraints.

---

## 1. Current State Snapshot

- **Repository:** `https://github.com/yashaswiyashaswi/kannada-legacy-font-rescuer` (creation completed; collaborator invitations sent, acceptance not yet verified).
- **Shared Integration Branch:** `develop` (created and pushed to `origin/develop`; `main` holds the initial commit).
- **Current Working Branch:** `feature/conversion-engine` (created from the shared foundation).
- **Project Phase:** **Milestone 2 — Phase 5 (Legacy Conversion)** with the CE-08 single-span and ordered-span facade implemented.
- **Previous Git checkpoint:** CE-09 committed descriptor and result hardening plus reproducible evaluation on `feature/conversion-engine` (`3cc60ae58f4dadadd83ae4e1bc643ead77c2379c`).
- **Current Conversion Engine Task** — CE-E04.3 adds opt-in, reviewed KLE omission tracing and a source-preserving selection hold. CE-10 is checkpointed at `8b33935b9f8b95731aab856cc8a120c60b05d121`. [Omission contract and verification](CONVERSION_ENGINE.md#281-ce-e043-kle-omission-tracing)
- **Foundation Commit:** `3c450d4f8ad3104be4cd7b1f370061b72a135399`.
- **Primary Coding Agent:** Codex leads development on `feature/conversion-engine` following earlier handoffs from GitHub Copilot and Antigravity.
- **Completed So Far:**
  - Shared modular folder skeleton (`backend/app/converters/`, `backend/app/schemas/`, `backend/tests/`, `frontend/`, `data/`, `benchmarks/`, `scripts/`, `docs/`, `storage/`).
  - Minimal Python `__init__.py` markers (`backend/__init__.py`, `backend/app/__init__.py`, `backend/app/converters/__init__.py`, `backend/app/schemas/__init__.py`, `backend/tests/__init__.py`) and `.gitkeep` files.
  - Configuration template ([.env.example](../.env.example)) and directory-scoped [.gitignore](../.gitignore).
  - Verified Python virtual environment `.venv/` created via `py -3.13 -m venv .venv` (Python `3.13.5`, `pip 25.1.1`, excluded from Git via `.gitignore`).
  - Shared foundation committed and pushed to `develop`.
  - CE-01 external-converter source-research completed and approved.
  - Kannadi and ASCII2Unicode findings preserved in [docs/CONVERTER_RESEARCH.md](CONVERTER_RESEARCH.md).
- **Completed Feasibility Work:**
  - CE-02A: official Kannadi v0.2.0 archive SHA-256 verified; its NotSigned executable was blocked before execution by Windows Application Control, so no CLI conversions ran.
  - CE-02A.1: pinned Open Kannada Python reference and tables verified; 11/11 result comparisons passed (8 conversion outputs plus 3 preservation cases), 2/2 diagnostic assertions passed, and 5/5 detection spot checks matched under Python 3.13.5. These are regression checks, not general accuracy measurements.
  - Open Kannada's Python reference is a separate backend that shares related mapping data with Kannadi; agreement between them is not independent accuracy evidence.
- **ASCII2Unicode Feasibility:** The pinned `knconverter`, `COPYING`, and `README.md` passed independent byte-size, Git blob, and SHA-256 verification. Selected runtime and wrapper checks passed under Windows 11 / Python 3.13.5. Results document English/mixed-text corruption, whitespace loss, missing diagnostics, malformed-sequence failures, and silently discarded undefined CP1252 bytes. No independent accuracy or separately verified Baraha-origin coverage was established. Keep the GPL-3.0-or-later source and raw results outside the repository.
- **CE-04.3 ASCII2Unicode review corrections:** Initialization-state reads are synchronized, over-limit character input is rejected before encoding, expected interpreter-resolution errors are structured, and bundle-root traversal components are rejected. Final verification discovered 112 deterministic tests (103 passed, 9 integration tests skipped); the authorized combined suite passed all 112 with no skips. The 22-record fixture manifest validated. GPL deployment review, general Windows support, and independent accuracy remain outstanding.
- **CE-05.4 Font Registry and Detector Corrections:** `FontRegistry.lookup()` preserves raw font names and emits explainable hints from documented Kannadi font patterns. Malformed prefixes remain malformed evidence; matching is anchored and does not let separators in unrelated suffixes create a prefix match. `_has_font_prefix()` now treats an immediate separator or uppercase/digit suffix boundary as valid, so lowercase and separated BRH names match while `KanEngagement-Regular` and `KanEngagement Bold` remain unknown. `EncodingDetector.detect()` separates strict CP1252 representability, valid 0x80-0x9F and 0xA0-0xFF indicators, suspicious high-range sequences, and undefined code points. Kannada plus synthetic `À`, `£`, or `ß` is mixed evidence even when whole-string CP1252 representability differs. Font exclusions do not preserve suspicious sequences. Independent static source review approved CE-05.4. Agent verification passed 31 focused tests; deterministic discovery ran 143 tests (134 passed, 9 skipped, 0 failures); 22 fixture records validated. Suspicious 0xA0-0xFF detection uses a total count threshold of three, not consecutiveness, and prefix matching retains capitalization-dependent concatenated suffix boundaries. Hints do not confirm encoding or linguistic validity, `supported_by` is not availability, and no adapter is initialized or executed. CE-06 must not interpret `PRESERVE` as proof of extraction correctness.
- **Completed Corrective Work:** Added a project-owned standard-library reproducibility harness that validates pinned external files before execution, requires an explicit external results path, records exact stream bytes, and optionally compares shared Nudi cases with the pinned KLE reader. The aggregate summary and evaluation protocol are repository-safe. This was the state before CE-03.2.
- **CE-03.1/CE-03.2/CE-03.3A/CE-03.3B:** Design and implementation are complete; the production-code audit and corrections are complete, and the final Git checkpoint has been verified. Deterministic backend discovery: 73 discovered, 68 passed, 5 opt-in integration tests skipped, 0 failures. With integration enabled against the authorized bundle: 73 passed, 0 skipped, 0 failures. The pinned 23-file KLE bundle verified. These are compatibility checks, not independent linguistic accuracy. The adapter does not establish lossless conversion or general concurrent-conversion safety; Kannadi CLI integration and the page-level engine remain outstanding.
- **CE-02C Development Fixtures:** The 22-record manifest contains 16 owner-approved project-authored preservation/routing/safety fixtures, one source-documented Kannadi Nudi pair still gated on separate fixture-use and attribution requirements, and five external-only KLE pointers. The Nudi pair is pinned to Kannadi revision `5012ae055f0d7aa00094b17f9dcc43b0c92fa95e`; its source license is documented as MIT OR Apache-2.0, but it does not establish original-document encoding provenance. No source excerpts were copied, no fixture is human-verified, and none is independently accuracy-eligible. Independent ground-truth collection remains outstanding.
- **CE-06.3 / CE-06.5 Bounded Candidate Generation:** Added `backend/app/converters/candidate_generator.py` and exported public types in `backend/app/converters/__init__.py`. Added read-only `initialization_result` to `Converter` Protocol (`base_converter.py`), updated test fakes, and synchronized `KleAdapter.initialization_result` under `_initialization_lock`. `CandidateGenerator` inspects lifecycle attributes via `inspect.getattr_static` without invoking `initialization_result` during construction, constructs `EncodingDetector` internally from registered converters, enforces caller-owned initialization, validates `InitializationResult` identity/version/revision and contains ordinary `initialization_result` exceptions as skipped attempts without consuming budget, enforces fail-closed `enabled_converter_ids` (default empty; optional `ascii2unicode-knconverter` never implicitly enabled), enforces strict CP1252 and `CANDIDATE_GENERATION`-only execution (`0` `convert()` calls for `PRESERVE`, `UNCERTAIN`, `UNSUPPORTED_LAYOUT`, `UNKNOWN_LAYOUT`, `INVALID_INPUT`), enforces deterministic ordering and bounded attempts (default `8`, hard max `16`), validates non-string option keys and snapshots `ConverterRequest` options upfront, validates response identity/version/revision/applicable integrity/text against the initialization snapshot, and enforces `CandidateGenerationResult` and `FailedAttempt` consistency invariants without scoring or selection. Independent static source review approved CE-06.5; agent-reported verification: `78` focused passed; `160` discovered, `151` passed, `9` opt-in integrations skipped, `0` failures; `22` fixtures validated. Static review and deterministic tests do not establish independent linguistic accuracy.
- **CE-07.3 / CE-07.3B / CE-07.3D / CE-07.3E Deterministic Candidate Scorer:** Added `backend/app/converters/candidate_scorer.py` (`ScoringConfig`, `MetricBreakdown`, `CandidateScore`, `SpanScoringResult`, `CandidateScorer`, `DiagnosticChannelState`) and `backend/tests/test_candidate_scorer.py`, exported from `backend/app/converters/__init__.py`. Computes pure, uncalibrated 9-decimal heuristic scores over `CandidateGenerationResult` with normalized applicable-weight scoring (rounded zero `applicable_weight_sum` forces `0.0` score), non-`None` `adapter_diagnostics: float` invariant (`0.0` when both channels unavailable), oversized-int rejection, Latin/combining-mark bilingual handling (`NUDI_B`, `KAN_ENG`), conservative contextual residual rules, chain-aware Kannada structural checks, linear-time positional heuristics, coalesced interval coverage, ordered CR/LF checks, and cross-contract invariants. Earlier intermediate CE-07.3/CE-07.3B runs surfaced test-setup routing issues and a repeated post-base sign chain bug that were fixed; CE-07.3E independent static review approved the scorer. Broader linguistic and contextual residual heuristic refinement is deferred to CE-09.
- **CE-07.4 Deterministic Candidate Selector:** Added `backend/app/converters/candidate_selector.py` (`SelectionOutcome`, `SelectionConfig`, `AdvisoryRecommendations`, `CandidateGroup`, `SelectionResult`, `CandidateSelector`) and `backend/tests/test_candidate_selector.py`, exported from `backend/app/converters/__init__.py`. Maps all seven CE-06 dispositions to ten outcomes with verbatim `preserved_text`, partitions eligible vs ineligible candidates without discarding shared-text ineligible items, groups eligible items by exact code-point `recovered_text` (`group_score = max`), ranks deterministically without agreement bonuses, abstains on `< 0.72` threshold, `< 0.08` margin, or exact distinct-output ties even at `0.0` margin, and preserves all group provenance plus group-wide review flags across non-representative members without promoting informational warnings to manual review (`9/9` focused selector tests passed; `12/12` focused scorer tests passed; `181` deterministic tests discovered: `172` passed, `9` opt-in integrations skipped, `0` failures).
- **CE-07.5B checkpoint:** The selector rejects a top group without positive applicable weight, requires all selected-group informational warnings, deduplicates rendered warning references per candidate and code, and validates the original ineligible candidate identity sequence. The combined focused run passed 29 tests. Full deterministic discovery ran 189 tests with 180 passes and 9 opt-in skips. See the [evaluation protocol](EVALUATION_PROTOCOL.md#ce-075b5-deterministic-verification).
- **CE-08 interface and verification.** `ConversionEngine` returns the existing selection result for single spans and preserves caller order and metadata boundaries in batches. Batch option preflight uses the generator's public validator. The focused engine and validator run passed 15 tests, and full discovery passed 195 of 204 tests with 9 expected integration skips. [API, ownership, and limits](CONVERSION_ENGINE.md#28-ce-08-unified-span-conversion)
- **CE-09 checkpoint:** Descriptor drift, retained-result consistency, malformed hints, incidental font exclusions, and diagnostic semantics are covered by deterministic regressions. The benchmark separates development behavior from independent accuracy. [Benchmark and eligibility](EVALUATION_PROTOCOL.md#ce-09-benchmark-and-evidence-rules)
- **CE-10 contribution:** Teammates can call `handoff_page()` with classified ordered spans and receive exact source metadata, engine provenance, provisional candidates, and validation, OCR, or review advisories. The assigned contribution is implemented. Classifier mapping, validation and OCR integration, geometry, final assembly, GPL deployment review, separate Baraha-origin verification, and independent ground truth remain open. [Handover](CONVERSION_ENGINE.md#29-ce-10-provisional-classification-handoff)
- **Pending Verification / Approval:**
  - Team approval of the preliminary module contracts.
  - Collaborator invitation acceptance.
  - Authorized compatible environment for actual Kannadi CLI integration; the current executable is blocked by Windows Application Control.
  - GPL-3.0-or-later legal/deployment review before any ASCII2Unicode production use.
  - Separate fixture-use and attribution resolution before executing the upstream Nudi regression.
  - Independent ground-truth collection, authentic encoding-origin evidence, linguistic verification, and usage-rights review remain outstanding; development-fixture approval does not establish evaluation readiness.
- **What Does NOT Exist Yet:**
  - **Zero** installed external project dependencies.
  - Native Kannadi CLI integration and page-level orchestration remain pending. CE-08 composes the existing stages for single and ordered spans, while ASCII2Unicode remains experimental and requires explicit enablement.
  - No FastAPI app, React app, PDF inspection, database, OCR, or RAG implementation.
  - No project evaluation dataset, human-verified ground-truth set, or AI model weights have been added. The small development fixture manifest is not an evaluation dataset. Pinned KLE conformance files remain external and are not independent project ground truth.

---

## 2. Current Developer Focus

- **Assigned Module:** **Conversion Engine** (`backend/app/converters/`).
- **Current Working Branch:** `feature/conversion-engine`.
- **Immediate Next Step:**
  1. Review the CE-E04.3 verification before authorizing further enhancement work. Evaluate lower-overhead trace transport and human-reviewed ground truth separately.
  2. Keep the Open Kannada Python reference distinct from Kannadi CLI provenance and do not claim independent accuracy from converter agreement.
  3. Independent evaluation readiness remains open; no human-verified fixture or independent accuracy-eligible case exists.
- **Later Conversion Engine Steps:**
  1. Have classifier and orchestrator owners review and adopt the provisional ordered-span contract.
  2. Review and finalize preliminary module integration contracts in [docs/ARCHITECTURE.md](ARCHITECTURE.md) and [docs/CONVERSION_ENGINE.md](CONVERSION_ENGINE.md) with teammates.
  3. Coordinate with Phase 1 (Dataset Collection) so redistributable test fixtures (`data/samples/`) and verified ground truth (`data/ground_truth/`) or local private test PDFs (`data/private/`) are available to evaluate and calibrate thresholds.

---

## 3. Critical Environment & Policy Reminders

- **OS:** Windows.
- **Verified Python Environment:**
  - `.venv/` created with `py -3.13 -m venv .venv`.
  - `.\.venv\Scripts\python.exe --version` -> `Python 3.13.5`.
  - `.\.venv\Scripts\python.exe -m pip --version` -> `pip 25.1.1`.
  - Dependency installation requires explicit authorization and an exact, verified package name.
- **Toolchain:** Git, Node.js, and npm are available. Rust, Cargo, and `gh` remain unrecognized. Windows Application Control restrictions remain unchanged.
- **Non-Negotiable Rules:**
  - Never disable or bypass Windows security policies or modify system `PATH`.
  - Never fabricate conversion mappings, accuracy percentages, benchmarks, or test results; distinguish heuristic quality scores from calibrated confidence estimates.
  - Never claim proposed technologies are installed or verified unless directly observed.
  - Never commit private/restricted datasets, `.venv/`, or secrets; use `data/private/`, `data/restricted/`, `data/downloaded/`, `data/large/`, `storage/`, and `.env`.
  - Never commit or push without explicit developer approval.

### Final enhancement follow-up

The accepted CE-E04.3 checkpoint is `3add8318deca12d090dbc4d7ffd55f1983868c17`. Later work adds scoped reuse for the reviewed trace worker, Baraha intake checks, independent and calibration evaluation infrastructure, and a private extracted-span evaluation harness. The original reader, thresholds, handoff semantics and fixture classifications remain in place. Actual Baraha verification, independent references, real-PDF execution, native Kannadi approval, redistribution decisions and teammate adoption depend on external evidence. See the final enhancement sections of the conversion, converter research and evaluation documents.
