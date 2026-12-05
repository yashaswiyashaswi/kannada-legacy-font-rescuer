# Development Task Tracker

Last updated: Phase 0 documentation audit on `develop`.

---

## Phase 0 Breakdown (Project Initialization — In Progress)

| Item | Status | Notes |
| :--- | :--- | :--- |
| Repository creation (`kannada-legacy-font-rescuer`) | Completed | Initialized with `README.md`, `.gitignore`, and `main` branch |
| Collaborator invitations | Sent | Acceptance not yet verified |
| `develop` branch setup | Completed | Created locally and pushed to `origin/develop` |
| Project scaffolding (`backend/`, `docs/`, `data/`, `.env.example`, `AGENTS.md`) | Completed | Minimal package markers and `.gitkeep` files only; no app logic |
| Python virtual environment (`.venv/`) | Completed & Verified | `py -3.13 -m venv .venv`; Python `3.13.5`, `pip 25.1.1`; ignored by `.gitignore`; no packages installed |
| Documentation audit and corrections | In Progress | UTF-8 check, routing, aligned contracts, scoring terminology, links |
| Shared foundation commit and push | Pending | Awaiting final developer review and explicit approval |
| External converter capability audit (Kannadi & ASCII2Unicode) | Pending | Deferred until after Phase 0 foundation commit |
| Conversion Engine feature branch (`feature/conversion-engine`) | Pending | To be branched off `develop` after Phase 0 completion |

---

## Milestone 1 — Foundation

| Phase | Task | Owner | Status | Notes |
| :--- | :--- | :--- | :--- | :--- |
| Phase 0 | Repository initialization, folder skeleton, `AGENTS.md`, core docs, `.env.example`, `.gitignore`, `.venv` verification | Current Developer | **In Progress** (TASK 001) | Documentation audit in progress; shared commit/push pending |
| Phase 1 | Dataset collection, manifests, ground truth & redistributable fixtures | Team | Not Started | Follow dataset version-control policy |
| Phase 2 | PDF Inspection Engine (`backend/app/inspection/`) | Teammate (TBD) | Not Started | Proposed: PyMuPDF |
| Phase 3 | Baseline benchmarking framework (`benchmarks/`) | Team | Not Started | Define metrics & baseline runs |

## Milestone 2 — Core Recovery

| Phase | Task | Owner | Status | Notes |
| :--- | :--- | :--- | :--- | :--- |
| Phase 4 | Page Classification Engine (`backend/app/classification/`) | Teammate (TBD) | Not Started | Classify page & mixed-span types |
| Phase 5 | Legacy Conversion Engine (`backend/app/converters/`) | **Current Developer** | Not Started | Pending capability audit & `feature/conversion-engine` branch |
| Phase 6 | Kannada Validation Engine (`backend/app/validation/`) | Teammate (TBD) | Not Started | Structural Unicode & syllable checks |
| Phase 7 | OCR Fallback Engine (`backend/app/ocr/`) | Teammate (TBD) | Not Started | Proposed: Tesseract Kannada + alternatives |

## Milestone 3 — Reliability

| Phase | Task | Owner | Status | Notes |
| :--- | :--- | :--- | :--- | :--- |
| Phase 8 | Vision-Language Verification (`backend/app/verification/`) | Teammate (TBD) | Not Started | Image vs. recovered text discrepancy check |
| Phase 9 | Confidence Scoring & Recovery Orchestration (`backend/app/services/`) | Teammate (TBD) | Not Started | Final routing, page assembly & calibrated scoring |
| Phase 10 | Searchable PDF Reconstruction (`backend/app/reconstruction/`) | Teammate (TBD) | Not Started | Accessible Unicode PDF generation |

## Milestone 4 — Application

| Phase | Task | Owner | Status | Notes |
| :--- | :--- | :--- | :--- | :--- |
| Phase 11 | Database & Storage layer (`backend/app/services/`, `storage/`) | Teammate (TBD) | Not Started | Metadata, artifacts, index references |
| Phase 12 | FastAPI Backend (`backend/app/api/`) | Teammate (TBD) | Not Started | REST API & background job orchestration |
| Phase 13 | React Frontend (`frontend/`) | Teammate (TBD) | Not Started | Upload, progress, diff viewer, chat |

## Milestone 5 — AI Intelligence

| Phase | Task | Owner | Status | Notes |
| :--- | :--- | :--- | :--- | :--- |
| Phase 14 | Page-Aware RAG Pipeline (`backend/app/rag/`) | Teammate (TBD) | Not Started | Chunking, embeddings, vector index |
| Phase 15 | Kannada Document Assistant (`backend/app/rag/`, `backend/app/api/`) | Teammate (TBD) | Not Started | Grounded Q&A with page citations |

## Milestone 6 — Product Completion

| Phase | Task | Owner | Status | Notes |
| :--- | :--- | :--- | :--- | :--- |
| Phase 16 | End-to-End Testing & Benchmarking (`backend/tests/`, `benchmarks/`) | Team | Not Started | Regression & accuracy evaluation |
| Phase 17 | Deployment, Licensing Audit & Final Docs | Team | Not Started | Production packaging & user documentation |
