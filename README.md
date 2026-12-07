# kannada-legacy-font-rescuer
An intelligent Kannada document recovery system that converts legacy-encoded, corrupted and scanned PDFs into searchable Unicode documents using font conversion, OCR, AI verification and RAG.

---

## Project Status

> **Current Phase:** Milestone 2 — Phase 5 (Legacy Conversion) on `feature/conversion-engine`.
>
> CE-09 is checkpointed at `3cc60ae58f4dadadd83ae4e1bc643ead77c2379c`. CE-10 completes the assigned Conversion Engine implementation and adds a tested, provisional classification handoff. The CE-10 Git checkpoint and teammate adoption remain pending. Scoring and selection thresholds are uncalibrated. Independent linguistic evaluation and full page recovery remain open. Windows Application Control blocks native Kannadi v0.2.0, and optional ASCII2Unicode requires GPL-3.0-or-later deployment review.

---

## Problem Statement

Many historical, academic, and government Kannada PDF documents rely on legacy 8-bit/ASCII-mapped font encodings such as **Nudi**, **Baraha**, **ShreeLipi**, and **Akruti**. While these files may render visually in a PDF viewer using embedded glyphs, their underlying text layer frequently extracts as unrelated Latin characters, misordered Kannada codepoints, or corrupted Unicode sequences. Other documents consist purely of scanned images without a usable text layer. As a result, they cannot be reliably searched, copied, indexed, translated, screen-read, or processed by modern AI systems.

## Project Objective

Build a modular, open-source-first intelligent document recovery system that transforms problematic Kannada PDFs into accurate, searchable, accessible Unicode documents with page-level provenance, confidence scoring, and a page-aware Kannada RAG assistant.

---

## Proposed System Architecture

The text-span components under the Legacy Conversion Engine are implemented. The remaining application components are proposed. Converter feasibility checks and synthetic regression tests establish software behavior only.

1. **Frontend (proposed: React)** — Document upload, progress tracking, recovery analysis, side-by-side comparison, and AI interaction.
2. **Backend API & Orchestration (proposed: FastAPI)** — REST API endpoints and recovery workflow orchestration.
3. **PDF Inspection Engine (proposed: PyMuPDF)** — Extraction of text spans, font metadata, images, bounding boxes, and document metadata.
4. **Page Classification Engine** — Categorizes pages as clean Unicode, legacy-encoded, corrupted Unicode, scanned, mixed, or uncertain.
5. **Legacy Conversion Engine (assigned scope)** — `ConversionEngine` detects encoding evidence and generates, scores, and selects span candidates. The provisional `handoff_page()` bridge gates conversion on caller classifications and returns original spans, candidate provenance, and downstream advisories. [Conversion Engine handover](docs/CONVERSION_ENGINE.md#29-ce-10-provisional-classification-handoff)
6. **Kannada Structural Validation Engine** — Validates Unicode Kannada script structure, syllable formation, and character sequences.
7. **OCR Fallback Engine (proposed: Tesseract Kannada & benchmarked alternatives)** — Fallback text recognition for scanned, mixed, or failed-conversion pages.
8. **Vision-Language Verification Engine** — Compares original rendered page images against recovered text to detect discrepancies.
9. **Confidence Scoring & Recovery Orchestration** — Aggregates per-page and per-span signals to select the safest recovery path.
10. **Searchable PDF Reconstruction** — Produces accessible, searchable Unicode PDF outputs while preserving original document content.
11. **Page-Aware RAG Pipeline & Kannada Document Assistant** — Enables grounded Q&A over recovered documents with page provenance.
12. **Storage** — Persists original documents, recovered artifacts, processing metadata, and vector indexes.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for module boundaries, Mermaid diagrams, and preliminary module integration contract proposals.

## Run the conversion handoff example

From the repository root, use the existing Python 3.13 project environment. The example and deterministic tests use the standard library and synthetic adapters.

```powershell
.\.venv\Scripts\python.exe -B scripts\demo_conversion_handoff.py
.\.venv\Scripts\python.exe -B -m unittest backend.tests.test_classification_handoff
```

If the example fails to import the project, confirm the working directory and interpreter. For real adapter setup, check readiness and the explicit allowlist first. A selected result is provisional and needs downstream validation or review. [Setup and troubleshooting](docs/CONVERSION_ENGINE.md#setup-and-troubleshooting)

---

## Repository Structure

```text
kannada-legacy-font-rescuer/
├── .env.example              # Secret-free configuration template
├── .gitignore                # Git exclusion rules (Python, Node, storage, private data, models)
├── AGENTS.md                 # Mandatory guidelines for AI coding agents
├── README.md                 # Project overview and quick reference
├── backend/
│   ├── __init__.py
│   ├── app/
│   │   ├── __init__.py       # Documents backend module layout
│   │   ├── converters/       # Common adapter contracts and pinned KLE adapter
│   │   └── schemas/          # Shared data contracts location (unimplemented)
│   └── tests/                # Fixture validator and converter adapter tests
├── benchmarks/               # Benchmark scripts and configurations (outputs ignored)
├── data/
│   ├── ground_truth/         # Verified ground-truth text (trackable)
│   ├── manifests/            # Dataset manifests and metadata (trackable)
│   └── samples/              # Small legally redistributable test fixtures (trackable)
├── docs/
│   ├── ARCHITECTURE.md       # System architecture, diagrams & proposed contracts
│   ├── CONVERSION_ENGINE.md  # Conversion Engine design & integration boundaries
│   ├── DECISIONS.md          # Architectural decisions, rationale & open questions
│   ├── PROJECT_CONTEXT.md    # Handover context for AI agents & teammates
│   ├── PROJECT_VISION.md     # Problem statement, vision & intended outcomes
│   ├── ROADMAP.md            # Milestones 1–6 and Phases 0–17
│   └── TASKS.md              # Shared task tracker
├── frontend/                 # Proposed React frontend location (uninitialized)
├── scripts/                  # Developer utility scripts location
└── storage/                  # Runtime artifacts & indexes (contents ignored)
```

---

## Dataset Version-Control Policy

- **Eligible for version control:** Dataset manifests (`data/manifests/`), verified ground-truth text (`data/ground_truth/`), dataset documentation, and small legally redistributable test fixtures (`data/samples/`).
- **Excluded from version control:** Private, restricted, downloaded, raw, and large datasets must be placed in dedicated ignored directories (`data/private/`, `data/restricted/`, `data/downloaded/`, `data/large/`, `data/raw/`, `data/tmp/`).

---

## Git Workflow

- `main` — Stable, tested application releases.
- `develop` — Shared integration branch (active baseline).
- `feature/<module-name>` — Individual feature branches (e.g., `feature/conversion-engine`), integrated via pull requests into `develop`.

---

## Documentation Index

- [AGENTS.md](AGENTS.md) — Rules and environment notes for AI coding agents
- [docs/PROJECT_VISION.md](docs/PROJECT_VISION.md) — Vision, problem statement, and outcomes
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Proposed architecture, boundaries, and integration contracts
- [docs/CONVERSION_ENGINE.md](docs/CONVERSION_ENGINE.md) — Conversion Engine scope and candidate pipeline
- [docs/ROADMAP.md](docs/ROADMAP.md) — Phased project roadmap
- [docs/DECISIONS.md](docs/DECISIONS.md) — Architecture decision log and open questions
- [docs/TASKS.md](docs/TASKS.md) — Milestone and phase task tracker
- [docs/PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md) — Onboarding context for future sessions
