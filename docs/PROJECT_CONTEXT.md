# Project Context — Handover for Future AI Agents & Teammates

Use this document to orient quickly in a fresh conversation without re-discovering repository state or violating project constraints.

---

## 1. Current State Snapshot

- **Repository:** `https://github.com/yashaswiyashaswi/kannada-legacy-font-rescuer` (creation completed; collaborator invitations sent, acceptance not yet verified).
- **Shared Integration Branch:** `develop` (created and pushed to `origin/develop`; `main` holds the initial commit).
- **Current Working Branch:** `feature/conversion-engine` (created from the shared foundation).
- **Project Phase:** **Milestone 2 — Phase 5 (Conversion Engine feasibility; production implementation has not started)**.
- **Latest Conversion Engine Task:** **CE-02B.3 — ASCII2Unicode final audit and reproducibility (completed; awaiting review)**.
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
- **Completed Corrective Work:** Added a project-owned standard-library reproducibility harness that validates pinned external files before execution, requires an explicit external results path, records exact stream bytes, and optionally compares shared Nudi cases with the pinned KLE reader. The aggregate summary and evaluation protocol are repository-safe. No production adapter exists.
- **Pending Verification / Approval:**
  - Team approval of the preliminary module contracts.
  - Collaborator invitation acceptance.
  - Authorized compatible environment for actual Kannadi CLI integration; the current executable is blocked by Windows Application Control.
  - GPL-3.0-or-later legal/deployment review before any ASCII2Unicode production use.
  - Rights review and human-verified ground truth before CE-02C evaluation fixtures; CE-02C has not started.
- **What Does NOT Exist Yet:**
  - **Zero** installed external Python/Node/Rust packages.
  - **Zero** production converter implementation (no Kannadi/ASCII2Unicode integration or candidate-generation code).
  - **Zero** implemented application code (no FastAPI app, no React app, no PyMuPDF inspection, no database, no OCR, no RAG).
  - No project evaluation dataset, verified ground-truth set, or AI model weights have been added. The minimal pinned KLE conformance files used for feasibility remain outside the repository and are not independent human-verified ground truth.

---

## 2. Current Developer Focus

- **Assigned Module:** **Conversion Engine** (`backend/app/converters/`).
- **Current Working Branch:** `feature/conversion-engine`.
- **Immediate Next Step:**
  1. Review the completed CE-02B.3 reproducibility checkpoint; do not begin CE-02C or production adapter work without explicit direction.
  2. Keep the Open Kannada Python reference distinct from Kannadi CLI provenance and do not claim independent accuracy from converter agreement.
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
