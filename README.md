# kannada-legacy-font-rescuer
An intelligent Kannada document recovery system that converts legacy-encoded, corrupted and scanned PDFs into searchable Unicode documents using font conversion, OCR, AI verification and RAG.

---

## Project Status

> **Current Phase:** Milestone 2 — Phase 5 (Legacy Conversion) on `feature/conversion-engine`.
>
> CE-01 through CE-06 are committed. The CE-07 checkpoint covers the text-span scorer and selector, the independently reviewed CE-07.5B.1–B.4 corrections, and CE-07.5B.5 documentation and verification. CE-07.5C final independent static review is approved, including the accepted C.1 and C.2 documentation corrections. CE-07.6 is the current Git checkpoint operation. CE-08 has not started and requires separate authorization. Scoring weights, scores, and selection thresholds remain provisional and uncalibrated. Independent accuracy evaluation and page-level orchestration remain pending. Kannadi CLI v0.2.0 remains blocked locally by Windows Application Control, and ASCII2Unicode requires explicit enablement and GPL-3.0-or-later deployment review.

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
5. **Legacy Conversion Engine (assigned scope)** — Provides KLE and optional ASCII2Unicode adapters, encoding-evidence detection, bounded text-span candidate generation, and deterministic heuristic scoring and selection. External validation, OCR routing, and unified page-level integration remain downstream. See [the conversion engine specification](docs/CONVERSION_ENGINE.md).
6. **Kannada Structural Validation Engine** — Validates Unicode Kannada script structure, syllable formation, and character sequences.
7. **OCR Fallback Engine (proposed: Tesseract Kannada & benchmarked alternatives)** — Fallback text recognition for scanned, mixed, or failed-conversion pages.
8. **Vision-Language Verification Engine** — Compares original rendered page images against recovered text to detect discrepancies.
9. **Confidence Scoring & Recovery Orchestration** — Aggregates per-page and per-span signals to select the safest recovery path.
10. **Searchable PDF Reconstruction** — Produces accessible, searchable Unicode PDF outputs while preserving original document content.
11. **Page-Aware RAG Pipeline & Kannada Document Assistant** — Enables grounded Q&A over recovered documents with page provenance.
12. **Storage** — Persists original documents, recovered artifacts, processing metadata, and vector indexes.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for module boundaries, Mermaid diagrams, and preliminary module integration contract proposals.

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
