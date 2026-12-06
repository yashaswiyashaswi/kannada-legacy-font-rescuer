# AGENTS.md — Shared Guidelines for AI Coding Agents

This file defines mandatory rules, environment constraints, and collaboration boundaries for all AI coding agents working in `kannada-legacy-font-rescuer`.

---

## 1. Repository & Branch Discipline

- **Always inspect existing files** before modifying or creating anything.
- **Verify the active Git branch** (`git branch`, `git status`) before making changes.
- **Branch conventions:**
  - `main`: Stable, tested releases only.
  - `develop`: Shared integration branch.
  - `feature/<module>`: Feature branches per responsibility (e.g., `feature/conversion-engine`). Integrate via pull requests.
- **Never commit or push changes** without explicit developer approval.
- **Preserve existing Git history**, useful documentation, and existing `.gitignore` rules.

---

## 2. Scope & Integrity Rules

1. **One assigned task at a time.** Do not implement unrelated modules or speculative abstractions outside your assigned task.
2. **Distinguish proposed vs. verified.** Clearly separate proposed technologies (PyMuPDF, FastAPI, React, Kannadi, ASCII2Unicode, Tesseract, etc.) from verified, installed, and tested implementations. Never claim a dependency is installed, integrated, or tested unless directly observed in the current workspace.
3. **Do not invent legacy font mapping tables.** Rely on verified external tools/libraries (and inspect their actual capabilities/APIs before integration).
4. **Verify external library capabilities before integration.** Check APIs, supported encodings, Python compatibility, and licensing before writing adapters.
5. **Do not fabricate test results, benchmarks, or accuracy scores.** Only report exact outputs from commands run after your final edit.
6. **Prefer free and open-source technologies.** Review dependency licences before redistribution or bundling.
7. **Write tests alongside actual implementations.** Every implemented module must include unit/integration tests under `backend/tests/` (or frontend equivalents).
8. **Document assumptions and unresolved issues** in [docs/DECISIONS.md](docs/DECISIONS.md) or the relevant module documentation.

---

## 3. Domain & Safety Rules

- **Preserve original document content.** Never silently rewrite, normalize away, or alter proper names, dates, monetary amounts, or identifiers.
- **Treat font names as hints, not definitive encoding evidence.** A font named `Nudi...` or `Baraha...` may be subsetted, misnamed, custom-remapped, or mixed with Unicode on the same page.
- **Account for mixed-encoding pages.** A single PDF page can contain multiple fonts, legacy encodings, clean Unicode, and rasterized regions simultaneously.
- **Treat uploaded document content as untrusted data.** Never execute embedded scripts/macros or interpolate raw PDF text into shell commands, prompts without delimiters, or unsafe parsers.

---

## 4. Development Environment Constraints (Windows)

Agents operating in this workspace must respect the verified environment baseline (do not make assumptions or workarounds that violate security policies):

- **OS:** Windows.
- **Python & Virtual Environment (Verified):**
  - Base interpreter: `py -3.13` resolves to Python `3.13.5`.
  - Project virtual environment `.venv/` has been created (`py -3.13 -m venv .venv`) and verified as excluded from Git via `.gitignore` (`git check-ignore -v .venv/`).
  - Inside `.venv/`: `.\.venv\Scripts\python.exe --version` reports `Python 3.13.5`, and `.\.venv\Scripts\python.exe -m pip --version` reports `pip 25.1.1`.
  - No external project dependencies are installed yet.
  - Windows Application Control restrictions remain unchanged (blocking direct `pip.exe` execution outside sanctioned invocations).
  - **Future package installation pattern (when explicitly authorized in later implementation phases):**
    ```powershell
    .\.venv\Scripts\python.exe -m pip install PACKAGE_NAME
    ```
- **Available tools:** Git, Node.js, npm.
- **Currently unrecognized tools:** Rust, Cargo, GitHub CLI (`gh`).
- **Strictly prohibited without explicit user instruction:**
  - Modifying or disabling Windows security policies or Application Control.
  - Modifying system `PATH`.
  - Installing dependencies or recreating virtual environments during initialization/documentation tasks.

---

## 5. Dataset & Version-Control Rules

- **Trackable in Git:**
  - Dataset manifests (`data/manifests/`)
  - Verified ground-truth text (`data/ground_truth/`)
  - Dataset documentation
  - Small, legally redistributable test fixtures (`data/samples/`)
- **Ignored by Git (never commit):**
  - Private, restricted, downloaded, raw, or large datasets (`data/private/`, `data/restricted/`, `data/downloaded/`, `data/large/`, `data/raw/`, `data/tmp/`)
  - Runtime uploads, recovered files, and vector indexes (`storage/`)
  - Local secrets (`.env`, `.env.*`, `secrets/`)
  - Local model weights/caches (`models/`, `weights/`, `checkpoints/`, `.huggingface/`, `.cache/`)
  - Generated benchmark outputs (`benchmarks/outputs/`, `benchmarks/results/`, `benchmarks/reports/`)

---

## 6. Module Ownership Reference

| Module | Planned Location | Status |
| :--- | :--- | :--- |
| PDF Inspection Engine | `backend/app/inspection/` | Planned (unimplemented) |
| Page Classification Engine | `backend/app/classification/` | Planned (unimplemented) |
| Conversion Engine (**Current Developer**) | `backend/app/converters/` | Adapter-level KLE and optional ASCII2Unicode implementations; page-level engine unimplemented |
| Kannada Validation Engine | `backend/app/validation/` | Planned (unimplemented) |
| OCR Fallback Engine | `backend/app/ocr/` | Planned (unimplemented) |
| Vision-Language Verification | `backend/app/verification/` | Planned (unimplemented) |
| Searchable PDF Reconstruction | `backend/app/reconstruction/` | Planned (unimplemented) |
| RAG Pipeline & Assistant | `backend/app/rag/` | Planned (unimplemented) |
| Orchestration, Scoring & Storage Services | `backend/app/services/` | Planned (unimplemented) |
| FastAPI Endpoints | `backend/app/api/` | Planned (unimplemented) |
| Shared Contracts / Schemas | `backend/app/schemas/` | Reserved (unimplemented) |
| React Frontend | `frontend/` | Planned (uninitialized) |
