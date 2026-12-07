# Development Task Tracker

CE-10 is checkpointed at `8b33935b9f8b95731aab856cc8a120c60b05d121` and completes the assigned reference implementation and handoff. Teammate adoption and human-verified ground truth remain pending.

---

## Phase 0 Breakdown (Project Initialization — Completed)

| Item | Status | Notes |
| :--- | :--- | :--- |
| Repository creation (`kannada-legacy-font-rescuer`) | Completed | Initialized with `README.md`, `.gitignore`, and `main` branch |
| Collaborator invitations | Sent | Acceptance not yet verified |
| `develop` branch setup | Completed | Created locally and pushed to `origin/develop` |
| Project scaffolding (`backend/`, `docs/`, `data/`, `.env.example`, `AGENTS.md`) | Completed | Minimal package markers and `.gitkeep` files only; no app logic |
| Python virtual environment (`.venv/`) | Completed & Verified | `py -3.13 -m venv .venv`; Python `3.13.5`, `pip 25.1.1`; ignored by `.gitignore`; no packages installed |
| Documentation audit and corrections | Completed | Routing, contracts, scoring terminology, and links synchronized |
| Shared foundation commit and push | Completed | Foundation commit `3c450d4f8ad3104be4cd7b1f370061b72a135399` pushed to `develop` |
| External converter capability audit (Kannadi & ASCII2Unicode) | Completed | CE-01 source-research findings approved; recorded in `docs/CONVERTER_RESEARCH.md` |
| Conversion Engine feature branch (`feature/conversion-engine`) | Completed | Created from the shared `develop` baseline; current working branch |
| Team contract approval | Unverified | Preliminary contracts remain pending team sign-off |
| Collaborator invitation acceptance | Unverified | No acceptance verification is recorded |
| CE-02A Kannadi CLI feasibility testing | Completed — blocked | Official v0.2.0 archive SHA-256 verified; executable NotSigned and blocked by Windows Application Control; no conversion or Python subprocess tests performed |
| CE-02A.1 Pure-Python legacy conversion fallback feasibility | Completed | Pinned source verified; 11 exact result comparisons comprise 8 conversion outputs and 3 preservation cases; 2 diagnostics and 5 detection spot checks passed; no production adapter implemented |
| CE-02A.2 Feasibility audit, corrections and reproducibility | Completed | Evidence audited; portable smoke harness verified; text-free summary and evaluation protocol added; no production implementation |

## Conversion Engine Task Sequence

| Task | Scope | Status | Notes |
| :--- | :--- | :--- | :--- |
| CE-01 | Converter capability research | Completed | Source-level research recorded in `docs/CONVERTER_RESEARCH.md` |
| CE-02A | Kannadi CLI feasibility | Investigated — blocked locally | v0.2.0 archive integrity passed; unsigned executable blocked by Windows Application Control; no CLI conversion test |
| CE-02A.1 | Pure-Python fallback feasibility | Completed | Pinned Open Kannada reference ran locally; separate backend provenance; no adapter |
| CE-02A.2 | Corrections and reproducibility | Completed | Corrective checkpoint complete; not production implementation |
| CE-02B.1 | ASCII2Unicode runtime preparation | Completed | Pinned source contract reviewed; no runtime execution in preparation |
| CE-02B.2A | Pinned source acquisition | Completed | Three files verified and retained outside the repository |
| CE-02B.2B | Runtime feasibility | Completed | Selected supported, exploratory, and wrapper tests ran; no accuracy claim or verified Baraha-origin fixture |
| CE-02B.3 | Audit and reproducibility checkpoint | Completed, reviewed, committed and pushed | Portable harness and aggregate summary added; no production adapter |
| CE-02B | ASCII2Unicode feasibility | Technically Complete | GPL-3.0-or-later deployment review remains open; Windows support is not generally established |
| CE-02C.1 | Development fixture preparation and corrections | Approved for development | 16 project-authored runnable fixtures; one upstream Nudi regression remains approval-gated; five external-only KLE pointers; zero verified or accuracy-eligible fixtures |
| CE-02C.2 | Independent ground-truth collection and human verification | Outstanding | Separate evaluation-readiness work; requires authentic encoding-origin evidence, linguistic review, and usage-rights decisions |
| CE-02C | Development-fixture checkpoint | Approved | Development readiness only; independent accuracy readiness remains outstanding |
| CE-03 | Converter interface and primary adapter | Completed | CE-03.1 design, CE-03.2 implementation, and CE-03.3A audit complete; final CE-03.3B verification: deterministic 73 discovered / 68 passed / 5 skipped; integration-enabled 73 passed |
| CE-03.1 | Read-only converter interface and KLE adapter design | Completed | Approved with mandatory corrections |
| CE-03.2 | Common adapter schemas, Protocol, KLE integrity verifier/adapter, tests, and documentation | Implemented; verification complete | No page-level engine or accuracy claim |
| CE-03.3A | Production converter code audit, corrections and verification | Completed | Corrected schema invariants, loader cleanup, and status documentation |
| CE-03.3B | Final verification and Git checkpoint | Completed | Deterministic discovery: 73 discovered, 68 passed, 5 integration tests skipped; integration-enabled discovery: 73 passed, 0 skipped |
| CE-04 | ASCII2Unicode adapter | Implemented; verification complete | Optional experimental, disabled by default; GPL-3.0-or-later deployment review remains open |
| CE-04.1 | Read-only adapter design | Completed | Approved design; canonical Nudi only and no Baraha-origin coverage claim |
| CE-04.2 | Adapter implementation and verification | Completed | CE-04.3 targeted corrections verified: 103 deterministic passed / 9 integration skipped; authorized combined suite 112 passed; no independent accuracy claim |
| CE-04.3 | Targeted review corrections and Git checkpoint | Completed | 112 deterministic discovered / 103 passed / 9 integration skipped; authorized combined suite 112 passed; independent review approved |
| CE-05 | Font registry and evidence-based encoding detection | Completed | Committed at `3eb8deafd8e16442eeacda73ce4feed4c2e31ab5`; deterministic 143 discovered / 134 passed / 9 integration skipped / 0 failed |
| CE-06 | Candidate generation | Completed | Committed at `c666e15e2264e4d79cec6e3189ea95a520de9cc8`; caller-owned lifecycle, fail-closed allowlist, internal detector, `CANDIDATE_GENERATION`-only execution, bounded attempts (default 8 / max 16), validated provenance/invariants, `ConverterResult` reuse, raw-text fallback |
| CE-07.3 | Candidate scorer (through CE-07.3E) | Approved by independent static review | `backend/app/converters/candidate_scorer.py` and `backend/tests/test_candidate_scorer.py`; CE-07.3E approved CE-07.3D safeguards (`12/12` focused passed; earlier intermediate test-setup/post-base-chain failures resolved); broader linguistic/contextual residual refinement deferred to CE-09 |
| CE-07.4 | Candidate selector | Implemented | Exact-text grouping with maximum member score, deterministic tie-breakers, uncalibrated `0.72` minimum and `0.08` margin, and exact-tie abstention even at zero margin. Initial verification passed 9 focused selector tests and 172 of 181 discovered tests, with 9 skips. |
| CE-07.5B.1–B.4 | Targeted selector corrections | Approved by independent static review | Zero-evidence rejection, required informational warning reasons, per-candidate warning-reference deduplication, and ineligible candidate identity ordering. |
| CE-07.5B.5 | Documentation and deterministic verification | Executed | 29 focused passed. Full discovery ran 189 tests with 180 passes, 9 skips, 0 failures and 0 errors. The fixture validator confirmed 22 records and zero accuracy-eligible records. |
| CE-07.5C | Final combined independent static review | Approved | C.1 and C.2 documentation corrections accepted. |
| CE-07.6 | Git checkpoint | Complete | `4eba05c65894f55e04247762556a0a101034b69a` |
| CE-08.1–CE-08.2 | Read-only design and refinement | Approved | Span facade first, then ordered processing with shared preflight. |
| CE-08.3A–CE-08.3B | Unified Conversion Engine | Implemented | Single-span and ordered-span APIs reuse the existing stages and preserve full provenance. |
| CE-08.4–CE-08.5 | Verification, self-review and documentation | Complete | 15 focused engine and validator tests passed. Full discovery passed 195 of 204 tests with 9 opt-in integration skips. |
| CE-08.6 | Git checkpoint | Complete | `cdf3969ef492e999d4317c79226fbe9a6ff631df` |
| CE-09.1–CE-09.4 | Robustness audit and corrections | Verified | Descriptor, retained-error, skip, diagnostic, and routing regressions covered. |
| CE-09.5–CE-09.7 | Benchmark, evidence protocols, and verification | Complete | Development benchmark executed. Independent metrics unavailable with zero eligible records. See `docs/EVALUATION_PROTOCOL.md`. |
| CE-09.8 | Documentation and Git checkpoint | Complete | `3cc60ae58f4dadadd83ae4e1bc643ead77c2379c` |
| CE-10 | Conversion Engine handover | Reference implementation checkpointed | Provisional classification bridge, downstream advisories, synthetic examples and regression coverage. Shared contract approval remains pending. |
| CE-E04.1–E04.2 | Omission characterization and prototype | Accepted | Bounded synthetic controls established the runtime loss mechanism and tested matched-branch instrumentation. |
| CE-E04.3 | Opt-in omission trace and review safeguard | Implemented | Reviewed local sidecar, strict parity and trace-aware review holds. Trace disabled by default and external derivative stays private. |
| CE-E05 | Next enhancement | Awaiting authorization | Review lower-overhead upstream trace options and independently eligible ground-truth requirements. |

---

## Milestone 1 — Foundation

| Phase | Task | Owner | Status | Notes |
| :--- | :--- | :--- | :--- | :--- |
| Phase 0 | Repository initialization, folder skeleton, `AGENTS.md`, core docs, `.env.example`, `.gitignore`, `.venv` verification | Current Developer | **Completed** | Foundation committed and pushed; shared integration branch remains `develop` |
| Phase 1 | Dataset collection, manifests, ground truth & redistributable fixtures | Team | Not Started | Follow dataset version-control policy |
| Phase 2 | PDF Inspection Engine (`backend/app/inspection/`) | Teammate (TBD) | Not Started | Proposed: PyMuPDF |
| Phase 3 | Baseline benchmarking framework (`benchmarks/`) | Team | Not Started | Define metrics & baseline runs |

## Milestone 2 — Core Recovery

| Phase | Task | Owner | Status | Notes |
| :--- | :--- | :--- | :--- | :--- |
| Phase 4 | Page Classification Engine (`backend/app/classification/`) | Teammate (TBD) | Not Started | Classify page & mixed-span types |
| Phase 5 | Legacy Conversion Engine (`backend/app/converters/`) | **Current Developer** | In Progress | CE-09 software verified for checkpoint. Native Kannadi remains blocked. GPL review, independent ground truth, Baraha-origin verification, and team contract approval remain open. |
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

## Final Conversion Engine enhancement readiness

| Milestone | Technical status | External dependency |
| --- | --- | --- |
| CE-E04.3 and scoped transport | Accepted safeguard reused; opt-in bounded worker session added | Reviewed local diagnostic snapshot required. Lifecycle remains scoped to the caller batch. |
| CE-E05 | Origin-aware uncertainty and intake contract implemented | Authentic Baraha artifacts, permission, layout evidence and independent review |
| CE-E06 | Independent evidence register, offline identity path and metrics implemented | Eligible reviewed references remain absent |
| CE-E07 | Family-disjoint calibration evaluation and risk reporting implemented | Sufficient held-out data and independently fitted probability model |
| CE-E08 | Verified technical and license boundaries documented | Owner/license review, model notice and native runtime approval |
| CE-E09 | Existing handoff, reference demo and extracted-span harness ready for integration | Teammate approval and real source PDF plus extracted spans |
