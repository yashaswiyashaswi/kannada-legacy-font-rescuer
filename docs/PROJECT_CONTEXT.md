# Project Context — Handover for Future AI Agents & Teammates

Use this document to orient quickly in a fresh conversation without re-discovering repository state or violating project constraints.

---

## 1. Current State Snapshot

- **Repository:** `https://github.com/yashaswiyashaswi/kannada-legacy-font-rescuer` (creation completed; collaborator invitations sent, acceptance not yet verified).
- **Active Integration Branch:** `develop` (created and pushed to `origin/develop`; `main` holds initial commit).
- **Current Phase:** **Milestone 1 — Phase 0 (Project Initialization — In Progress)**.
- **Completed So Far:**
  - Shared modular folder skeleton (`backend/app/converters/`, `backend/app/schemas/`, `backend/tests/`, `frontend/`, `data/`, `benchmarks/`, `scripts/`, `docs/`, `storage/`).
  - Minimal Python `__init__.py` markers (`backend/__init__.py`, `backend/app/__init__.py`, `backend/app/converters/__init__.py`, `backend/app/schemas/__init__.py`, `backend/tests/__init__.py`) and `.gitkeep` files.
  - Configuration template ([.env.example](../.env.example)) and directory-scoped [.gitignore](../.gitignore).
  - Verified Python virtual environment `.venv/` created via `py -3.13 -m venv .venv` (Python `3.13.5`, `pip 25.1.1`, excluded from Git via `.gitignore`).
- **In Progress / Pending:**
  - Documentation audit and corrections (in progress).
  - Shared foundation commit and push to `develop` (pending explicit developer approval).
  - External converter capability audit for Kannadi and ASCII2Unicode (pending).
  - `feature/conversion-engine` branch creation (pending).
- **What Does NOT Exist Yet:**
  - **Zero** installed external Python/Node/Rust packages.
  - **Zero** implemented application code (no FastAPI app, no React app, no PyMuPDF inspection, no Kannadi/ASCII2Unicode integration, no database, no OCR, no RAG).
  - **Zero** datasets, ground-truth samples, or AI model weights downloaded.

---

## 2. Current Developer Focus

- **Assigned Module:** **Conversion Engine** (`backend/app/converters/`).
- **Planned Feature Branch:** `feature/conversion-engine` (to be branched off `develop` after the shared foundation commit).
- **Immediate Next Steps (after Phase 0 foundation commit & push):**
  1. Conduct the external converter capability audit for **Kannadi** and **ASCII2Unicode** (Python `3.13.5` / Windows compatibility, APIs, licenses, and exact supported encodings across Nudi, Baraha, ShreeLipi, Akruti, etc.).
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
