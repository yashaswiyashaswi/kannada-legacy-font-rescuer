# Project Vision — Kannada Legacy-Font Rescuer

## 1. Problem Statement

A vast body of historical, legal, educational, and government Kannada PDF documents was authored using legacy 8-bit/ASCII-mapped font encodings rather than standard Unicode. Common encodings include **Nudi**, **Baraha**, **ShreeLipi**, and **Akruti**.

Although these documents appear readable when rendered with embedded glyphs inside a PDF viewer, their underlying text streams suffer from severe interoperability failures:

- Extracted text often surfaces as unrelated Latin characters (e.g., ASCII strings mapped to legacy glyph slots).
- Some documents exhibit partial or broken Unicode mappings, yielding out-of-order vowel signs, malformed conjuncts, or corrupted codepoints.
- Other PDFs are purely scanned raster images with no text layer at all, or hybrid pages mixing clean Unicode, legacy fonts, and scanned blocks.

Because of these issues, citizens, researchers, and public institutions cannot reliably search, copy, translate, index, run assistive screen readers on, or apply modern AI/RAG workflows to these records.

---

## 2. Project Vision

**Kannada Legacy-Font Rescuer** aims to provide an open-source, modular, transparent document recovery pipeline that turns problematic Kannada PDFs into trustworthy, searchable, accessible Unicode documents.

Rather than relying blindly on a single heuristic or opaque OCR pass, the system combines:

1. **Structural PDF Inspection** to examine raw text spans, font metadata, bounding boxes, and embedded images.
2. **Page-Level & Span-Aware Classification** to route clean Unicode, legacy-encoded, corrupted Unicode, scanned, mixed, and uncertain pages to the appropriate recovery strategy.
3. **Multi-Candidate Legacy Font Conversion** (using proposed open-source tools such as **Kannadi** and **ASCII2Unicode**) so exact digital text is recovered cleanly wherever possible without OCR noise.
4. **Kannada Linguistic/Structural Validation** to score candidate outputs and catch invalid codepoint sequences.
5. **OCR Fallback & Vision-Language Verification** for scanned pages, mixed layouts, or failed/low-confidence conversions—comparing recovered text against rendered page images.
6. **Confidence Scoring & Provenance Tracking** so uncertain regions are surfaced transparently for review rather than silently hallucinated.
7. **Searchable PDF Reconstruction** and a **Page-Aware Kannada RAG Assistant** so rescued documents become immediately usable for search, accessibility, and grounded question answering.

---

## 3. Target Beneficiaries

- **Public & Government Archives:** Making legacy circulars, gazettes, land records, and notices searchable and accessible.
- **Assistive Technology Users:** Enabling screen readers and braille displays to read Kannada documents accurately.
- **Researchers, Educators & Students:** Unlocking historical Kannada literature, reports, and academic archives for indexing and citation.
- **Developers & Civic Tech Teams:** Providing reusable, modular open-source recovery components and reproducible evaluation benchmarks.

---

## 4. Core Guiding Principles

- **Fidelity First:** Never silently alter names, dates, numerical amounts, or identifiers.
- **Hybrid Precision:** Prefer deterministic legacy-to-Unicode conversion over OCR when reliable, and verify uncertain outputs against visual evidence.
- **Transparency & Provenance:** Track how each page or span was recovered (direct Unicode, legacy converter + encoding, OCR, or manual review).
- **Open-Source Alignment:** Prefer free and open-source tools with clear, compatible licenses.
- **Modular Collaboration:** Maintain crisp data contracts between components so team members can build, benchmark, and iterate independently.

---

## 5. Intended Outcomes

1. A reproducible recovery pipeline converting legacy, corrupted, and scanned Kannada PDFs into searchable Unicode PDFs and structured page-level text.
2. Measurable conversion and OCR benchmarks grounded in curated, verified test datasets.
3. An interactive web interface for uploading PDFs, inspecting recovery confidence, comparing original vs. rescued pages, and flagging low-confidence segments.
4. A page-aware Kannada RAG assistant capable of answering questions with accurate page citations over recovered documents.
