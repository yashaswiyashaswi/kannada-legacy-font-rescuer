# Development Roadmap — Kannada Legacy-Font Rescuer

> **Note:** All technologies referenced across future phases are proposed architectural choices unless explicitly marked complete.

---

## Milestone 1 — Foundation

- **Phase 0: Project Initialization** *(Completed)*
  - Initialize shared directory structure, package markers, `.gitignore` exclusions, `.env.example`, `AGENTS.md`, and core architecture/planning documentation on `develop`. **Completed.**
- **Phase 1: Dataset Collection**
  - Gather representative legacy-encoded, corrupted Unicode, clean Unicode, scanned, and mixed Kannada PDFs.
  - Create dataset manifests (`data/manifests/`), verified ground-truth text (`data/ground_truth/`), and small legally redistributable fixtures (`data/samples/`), keeping restricted/private/large corpora in ignored directories.
- **Phase 2: PDF Inspection**
  - Implement PDF inspection engine (proposed: PyMuPDF) to extract text spans, font metadata, bounding boxes, embedded images, and document metadata.
- **Phase 3: Baseline Benchmarking**
  - Establish evaluation metrics (e.g., character/word accuracy against ground truth) and record baseline failure modes across raw PDF extraction and initial baseline tools.

---

## Milestone 2 — Core Recovery

- **Phase 4: Page Classification**
  - Implement page classification engine to categorize pages into `clean_unicode`, `legacy_encoded`, `corrupted_unicode`, `scanned`, `mixed`, and `uncertain`.
- **Phase 5: Legacy Conversion** *(Current Developer Assignment)*
  - CE-03.1 design, CE-03.2 implementation, and CE-03.3A audit are complete. CE-03.3B final verification passed: 73 deterministic tests (68 passed, 5 integration tests skipped) and 73 integration-enabled tests passed. This is separate from Kannadi CLI integration and does not establish independent accuracy.
  - Actual Kannadi CLI integration remains outstanding; v0.2.0 passed archive integrity verification but is blocked locally by Windows Application Control. ASCII2Unicode remains an optional experimental baseline.
  - ASCII2Unicode passed selected runtime smoke checks only; it is not an accuracy measure or independent oracle, and GPL-3.0-or-later deployment review remains open.
  - Support candidate generation only across verified encodings; preserve provenance and diagnostics and flag uncertain or failed spans/pages for OCR or manual review.
- **Phase 6: Kannada Validation**
  - Implement Kannada structural validation engine (Unicode range checks, grapheme/syllable structure, invalid virama/vowel-sign sequence detection).
- **Phase 7: OCR Fallback**
  - Integrate OCR fallback (proposed: Tesseract Kannada and benchmarked alternatives) for scanned, mixed, or conversion-failed regions.

---

## Milestone 3 — Reliability

- **Phase 8: Vision-Language Verification**
  - Implement vision-language verification comparing rendered page images with recovered text to detect visual/textual discrepancies.
- **Phase 9: Confidence Scoring**
  - Implement unified confidence scoring and recovery orchestration combining classification, conversion scores, validation checks, OCR confidence, and verification signals.
- **Phase 10: Searchable PDF Reconstruction**
  - Reconstruct searchable, accessible Unicode PDFs preserving visual fidelity, original content, and accurate text overlays.

---

## Milestone 4 — Application

- **Phase 11: Database and Storage**
  - Design and implement persistence for original documents, recovered artifacts, page results, audit/provenance logs, and vector index references.
- **Phase 12: FastAPI Backend**
  - Implement FastAPI service exposing upload, status polling, recovery inspection, comparison, and assistant endpoints.
- **Phase 13: Frontend**
  - Build React UI for PDF upload, real-time progress tracking, side-by-side original vs. recovered page comparison, confidence review, and AI chat.

---

## Milestone 5 — AI Intelligence

- **Phase 14: RAG Pipeline**
  - Implement page-aware chunking, embeddings, and vector indexing over recovered Kannada Unicode text with page provenance.
- **Phase 15: Kannada Document Assistant**
  - Build conversational Kannada/bilingual Q&A grounded in retrieved document pages with explicit source citations.

---

## Milestone 6 — Product Completion

- **Phase 16: Testing and Benchmarking**
  - Expand end-to-end integration tests, regression suites, and full-pipeline recovery benchmarks.
- **Phase 17: Deployment and Documentation**
  - Finalize deployment packaging, user guides, licensing audit, and operational documentation.

---

## Conversion Engine Task Sequence

This CE sequence is finer-grained than the project milestones above; completing a feasibility task does not mean the production Phase 5 engine is implemented.

| Task | Scope | Status |
| :--- | :--- | :--- |
| CE-01 | Converter capability research | Completed |
| CE-02A | Kannadi CLI feasibility | Investigated; blocked locally by Windows Application Control |
| CE-02A.1 | Pure-Python reference feasibility | Completed; no production adapter |
| CE-02A.2 | Feasibility corrections and reproducibility | Completed |
| CE-02B.1 | ASCII2Unicode runtime preparation | Completed |
| CE-02B.2A | Pinned source acquisition and integrity verification | Completed; external bundle only |
| CE-02B.2B | Runtime feasibility smoke tests | Completed; selected cases only, no accuracy claim |
| CE-02B.3 | Final audit and portable reproducibility harness | Completed, reviewed, committed and pushed |
| CE-02B | ASCII2Unicode feasibility | Technically complete; GPL deployment review remains open |
| CE-02C.1 | Fixture schema, development cases, validator and review worksheet | Approved for 16 project-authored development fixtures; no fixture verified |
| CE-02C.2 | Independent ground-truth collection, human verification and rights review | Outstanding; separate evaluation-readiness task |
| CE-02C | Development-fixture checkpoint | Approved: 16 runnable project-authored fixtures; 1 upstream regression approval-gated; 5 external KLE pointers; 0 human-verified and 0 accuracy-eligible; independent ground-truth collection outstanding |
| CE-03 | Converter interface and primary adapter | Completed through CE-03.3B |
| CE-03.1 | Read-only converter interface and KLE adapter design | Completed and approved with corrections |
| CE-03.2 | Common adapter schemas, Protocol, KLE integrity verifier/adapter, tests, and documentation | Implemented; verification complete |
| CE-03.3A | Production converter code audit, corrections and verification | Completed |
| CE-03.3B | Final verification and Git checkpoint | Completed; deterministic 68 passed / 5 skipped, integration-enabled 73 passed |
| CE-04 | ASCII2Unicode adapter | Implemented and verified (CE-04.1–CE-04.3; optional, disabled by default; GPL-3.0-or-later deployment review open) |
| CE-05 | Encoding registry and detection | Implemented and verified (conservative font registry and evidence detector; hints only, no accuracy claim) |
| CE-06 | Candidate generation | CE-06.5 passed independent static source review and the Git checkpoint is `c666e15e2264e4d79cec6e3189ea95a520de9cc8`. Historical verification passed 78 focused tests and 151 of 160 discovered tests, with 9 skips and 22 fixture records validated. |
| CE-07 | Candidate scoring and selection | Implemented with provisional, uncalibrated scoring and selection thresholds. CE-07.3E and CE-07.5B.1–B.4 passed independent static source review. CE-07.5B.5 deterministic verification passed. |
| CE-07.5C | Final combined independent static review | Approved. C.1 and C.2 documentation corrections accepted. |
| CE-07.6 | Git checkpoint | Complete at `4eba05c65894f55e04247762556a0a101034b69a` |
| CE-08 | Unified Conversion Engine | Span and ordered-span interfaces implemented and deterministically verified. Page integration still requires team approval. |
| CE-08.6 | Git checkpoint | Complete at `cdf3969ef492e999d4317c79226fbe9a6ff631df` |
| CE-09 | Robustness, testing and benchmarking | Software verified. Independent accuracy and calibration await reviewed evidence. |
| CE-09.8 | Git checkpoint | Complete at `3cc60ae58f4dadadd83ae4e1bc643ead77c2379c` |
| CE-10 | Conversion Engine handover | Reference integration implemented and verified. Git checkpoint authorization and teammate adoption pending. |
