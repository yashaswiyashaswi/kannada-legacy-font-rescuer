# Development Roadmap — Kannada Legacy-Font Rescuer

> **Note:** All technologies referenced across future phases are proposed architectural choices unless explicitly marked complete.

---

## Milestone 1 — Foundation

- **Phase 0: Project Initialization** *(Current Phase)*
  - Initialize shared directory structure, package markers, `.gitignore` exclusions, `.env.example`, `AGENTS.md`, and core architecture/planning documentation on `develop`.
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
  - Integrate Kannadi (primary) and ASCII2Unicode (baseline) in Python.
  - Support candidate generation across Nudi, Baraha, ShreeLipi (and evaluate additional encodings such as Akruti).
  - Evaluate, rank, and select best candidates; flag uncertain or failed spans/pages for OCR or manual review.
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
