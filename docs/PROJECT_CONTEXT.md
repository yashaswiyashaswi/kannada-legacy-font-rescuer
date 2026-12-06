# Project Context — Handover for Future AI Agents & Teammates

Use this document to orient quickly in a fresh conversation without re-discovering repository state or violating project constraints.

---

## 1. Current State Snapshot

- **Repository:** `https://github.com/yashaswiyashaswi/kannada-legacy-font-rescuer` (creation completed; collaborator invitations sent, acceptance not yet verified).
- **Shared Integration Branch:** `develop` (created and pushed to `origin/develop`; `main` holds the initial commit).
- **Current Working Branch:** `feature/conversion-engine` (created from the shared foundation).
- **Project Phase:** **Milestone 2 — Phase 5 (Legacy Conversion; adapters and CE-05 text-span detection implemented)**.
- **Latest completed Git checkpoint:** CE-04.3 ASCII2Unicode targeted review corrections, committed on `feature/conversion-engine`; CE-05 is awaiting the final Git checkpoint.
- **Current Conversion Engine Task:** **CE-05 font registry and evidence-based text-span detection are implemented and independently approved for static source review; CE-06 has not started**.
- **Foundation Commit:** `3c450d4f8ad3104be4cd7b1f370061b72a135399`.
- **Primary Coding Agent:** GitHub Copilot has taken over from Antigravity, whose credits were exhausted.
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
- **Next task:** Complete the approved CE-05 Git checkpoint, then await approval before CE-06 candidate generation. Keep page-level contracts preliminary and unapproved. GPL-3.0-or-later deployment review remains outstanding, and Kannadi CLI integration remains blocked locally by Windows Application Control.
- **Pending Verification / Approval:**
  - Team approval of the preliminary module contracts.
  - Collaborator invitation acceptance.
  - Authorized compatible environment for actual Kannadi CLI integration; the current executable is blocked by Windows Application Control.
  - GPL-3.0-or-later legal/deployment review before any ASCII2Unicode production use.
  - Separate fixture-use and attribution resolution before executing the upstream Nudi regression.
  - Independent ground-truth collection, authentic encoding-origin evidence, linguistic verification, and usage-rights review remain outstanding; development-fixture approval does not establish evaluation readiness.
- **What Does NOT Exist Yet:**
  - **Zero** installed external project dependencies.
  - No completed Kannadi CLI integration, candidate conversion/scoring, or page-level Conversion Engine. CE-05 detection produces hints only. ASCII2Unicode is an experimental adapter only and remains disabled by default.
  - No FastAPI app, React app, PDF inspection, database, OCR, or RAG implementation.
  - No project evaluation dataset, human-verified ground-truth set, or AI model weights have been added. The small development fixture manifest is not an evaluation dataset. Pinned KLE conformance files remain external and are not independent project ground truth.

---

## 2. Current Developer Focus

- **Assigned Module:** **Conversion Engine** (`backend/app/converters/`).
- **Current Working Branch:** `feature/conversion-engine`.
- **Immediate Next Step:**
  1. CE-05 is implemented; await independent review/checkpoint approval before CE-06.
  2. Keep the Open Kannada Python reference distinct from Kannadi CLI provenance and do not claim independent accuracy from converter agreement.
  3. Independent evaluation readiness remains open; no human-verified fixture or independent accuracy-eligible case exists.
- **Later Conversion Engine Steps:**
  1. Apply the completed CE-01 capability findings when implementing converter adapters.
  2. Review and finalize preliminary module integration contracts in [docs/ARCHITECTURE.md](ARCHITECTURE.md) and [docs/CONVERSION_ENGINE.md](CONVERSION_ENGINE.md) with teammates.
  3. Coordinate with Phase 1 (Dataset Collection) so redistributable test fixtures (`data/samples/`) and verified ground truth (`data/ground_truth/`) or local private test PDFs (`data/private/`) are available to evaluate and calibrate thresholds.

---

## 3. Critical Environment & Policy Reminders

- **OS:** Windows.
- **Verified Python Environment:**
  - `.venv/` created with `py -3.13 -m venv .venv`.
  - `.\.venv\Scripts\python.exe --version` -> `Python 3.13.5`.
  - `.\.venv\Scripts\python.exe -m pip --version` -> `pip 25.1.1`.
  - Future package installation pattern (only when authorized in implementation phases):
    `.\.venv\Scripts\python.exe -m pip install PACKAGE_NAME`
- **Toolchain:** Git, Node.js, and npm are available. Rust, Cargo, and `gh` remain unrecognized. Windows Application Control restrictions remain unchanged.
- **Non-Negotiable Rules:**
  - Never disable or bypass Windows security policies or modify system `PATH`.
  - Never fabricate conversion mappings, accuracy percentages, benchmarks, or test results; distinguish heuristic quality scores from calibrated confidence estimates.
  - Never claim proposed technologies are installed or verified unless directly observed.
  - Never commit private/restricted datasets, `.venv/`, or secrets; use `data/private/`, `data/restricted/`, `data/downloaded/`, `data/large/`, `storage/`, and `.env`.
  - Never commit or push without explicit developer approval.
