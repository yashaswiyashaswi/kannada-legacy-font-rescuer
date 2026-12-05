# Architectural Decisions & Open Questions

This log records initial architectural decisions, environmental constraints, repository policies, and unresolved questions established during Phase 0 initialization.

---

## Decision 1 — Modular Pipeline with Schema-Driven Boundaries

- **Decision:** Structure `backend/app/` into isolated domain modules (`inspection/`, `classification/`, `converters/`, `validation/`, `ocr/`, `verification/`, `reconstruction/`, `rag/`, `services/`, `api/`) communicating through shared contracts in `backend/app/schemas/`.
- **Rationale:** Multiple team members and AI agents work on separate components concurrently. Strict boundaries prevent tight coupling and allow each engine to be benchmarked and tested independently.
- **Status:** Adopted as structural layout; concrete schemas are preliminary proposals pending team agreement.

## Decision 2 — Span-Level Support for Mixed Fonts & Encodings Within a Single Page

- **Decision:** Proposed integration contracts represent extracted text as ordered spans with per-span font metadata and bounding boxes (`ExtractedSpan`, `ConversionSpanInput`), in addition to page-level summaries. The Recovery Orchestrator owns final page-level routing and page assembly.
- **Rationale:** Real Kannada PDFs frequently mix legacy encodings (e.g., Nudi + ShreeLipi), clean Unicode, English numbers/dates, and scanned regions on the same page. Page-wide single-encoding assumptions would corrupt mixed pages.
- **Status:** Proposed in [docs/ARCHITECTURE.md](ARCHITECTURE.md) and [docs/CONVERSION_ENGINE.md](CONVERSION_ENGINE.md); requires team sign-off.

## Decision 3 — Dual-Tool Conversion Strategy (Kannadi Primary + ASCII2Unicode Baseline)

- **Decision:** Propose **Kannadi** as the primary legacy-font converter and **ASCII2Unicode** as an independent baseline for candidate comparison and verification, without writing custom guessed mapping tables. Converter-specific supported encodings must be verified directly before implementation.
- **Rationale:** Using an independent baseline guards against silent mapping regressions or unsupported encoding blind spots, while prohibiting unverified manual mapping tables protects linguistic accuracy.
- **Status:** Proposed; external package APIs, supported encodings, licenses, and Windows/Python compatibility remain unverified until the external converter capability audit.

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
  - Future package installations (when permitted in implementation phases) should use `.\.venv\Scripts\python.exe -m pip install PACKAGE_NAME`.
- **Rationale:** Establishes a reproducible, policy-compliant Python environment across sessions while keeping initialization dependency-free.
- **Status:** Verified and documented in [AGENTS.md](../AGENTS.md).

---

## Unresolved Questions (Requiring Team Agreement / Investigation)

1. **Contract Sign-Off:** Do all module owners agree on the preliminary fields, precedence rules, and span-assembly ownership for `PageInspectionResult`, `PageClassificationResult`, `ConversionRequest`/`ConversionResult`, `ValidationResult`, `OcrResult`, and `DocumentRecoveryResult`?
2. **Kannadi & ASCII2Unicode Capability Audit:** How are Kannadi and ASCII2Unicode packaged and invoked on Windows under Python 3.13.5 (pure Python, subprocess, or native bindings—noting Rust/Cargo is unrecognized), what are their exact licenses, and which encodings (Nudi, Baraha, ShreeLipi, Akruti, etc.) does each converter actually support?
3. **Validation Coupling:** Should the Conversion Engine invoke the Validation Engine directly via an injected validator interface/callback, or should candidate scoring live inside the Conversion Engine using shared validation helpers?
4. **OCR & VLM Stack Selection:** Beyond Tesseract Kannada, which open-source OCR engines and vision-language models satisfy local/offline or budget constraints?
5. **Database & Vector Store Selection:** Will Phase 11/14 use SQLite/PostgreSQL and FAISS/Chroma/Qdrant?
6. **PDF Reconstruction Library:** Which open-source PDF writer/overlay approach best preserves visual pages while injecting accurate, accessible Kannada Unicode text layers?
7. **Threshold Calibration:** What verified ground-truth corpus size and evaluation metrics will be used to calibrate conversion quality thresholds and confidence estimates in Phase 3 / Phase 5 / Phase 9?
