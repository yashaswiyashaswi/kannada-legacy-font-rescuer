# Conversion Fixture Review Worksheet

**Status:** The project owner approved the 16 project-authored fixtures for development, preservation, routing, and safety testing. The upstream Nudi regression remains separately approval-gated; the five KLE pointers remain external-only. No fixture has been approved as human-verified ground truth or for independent accuracy evaluation.

The manifest is [`data/manifests/conversion_fixtures.json`](../data/manifests/conversion_fixtures.json). Run the standard-library validator with:

```powershell
.\.venv\Scripts\python.exe scripts\validate_conversion_fixtures.py
```

## Candidate with a proposed output

| Fixture ID | Claimed encoding | Legacy input | Proposed Kannada output | Source and provenance | Verification question | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `nudi-upstream-regression-pending` | Nudi label in upstream test; original font evidence absent | `PÀ£ÀßqÀ` (CP1252 bytes `50c0a3c0df71c0`) | `ಕನ್ನಡ` | Documented in Kannadi revision `5012ae055f0d7aa00094b17f9dcc43b0c92fa95e`, `crates/kannadi-py/tests/test_kannadi.py` and `crates/kannadi/src/legacy/decode.rs`; source code is documented as MIT OR Apache-2.0; attribution retained | Does the output read correctly? Does any separate original document prove Nudi origin? Is the source license applicable to retaining this test vector, and do you approve its use as a regression case? | Pending; execution requires owner approval; not accuracy-eligible |

Linguistic correctness of the proposed Kannada and authenticity of the legacy encoding are separate review questions. A positive answer to the first does not establish the second.

For the Nudi pair, upstream test provenance establishes only that Kannadi documents this test mapping. It does not show that the bytes were extracted from an original Nudi document or rendered with a Nudi font. The current source-level MIT OR Apache-2.0 evidence and retained attribution do not constitute the project owner's approval to execute this regression.

## External-only pinned KLE references

The source text and proposed outputs below are deliberately not reproduced because individual conformance excerpt redistribution rights are unresolved. Open the exact pinned file in an authorized external bundle to review; the manifest contains the repository URL, revision, and case locator.

| Fixture ID | Claimed layout | Legacy input | Proposed output | Source and source-record claim | Verification question | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `kle-nudi-001-reference` | Nudi | Not copied; inspect `nudi.tsv`, case `nudi-001` | Not copied | `openkannada/legacy-encodings` revision `bcbf7d9c74b900498c5856691a61f32feaf23b71`; upstream status `read` | Does the raw input genuinely come from this encoding, and is the output supported by visual and linguistic review? | Pending project review; external claim only |
| `kle-akruti-001-reference` | Akruti | Not copied; inspect `akruti.tsv`, case `akruti-001` | Not copied | Same pinned revision; upstream status `read` | Same two independent questions: encoding origin and linguistic output | Pending project review; external claim only |
| `kle-shree-lipi-001-reference` | Shree-Lipi | Not copied; inspect `shree-lipi.tsv`, case `shree-lipi-001` | Not copied | Same pinned revision; upstream status `written` | Verify from authorized rendered evidence; the source status does not claim a human reader checked this case | Pending project review; external claim only |
| `kle-nudi-b-001-reference` | Nudi-B | Not copied; inspect `nudi-b.tsv`, case `nudi-b-001` | Not copied | Same pinned revision; upstream status `read` | Same two independent questions: encoding origin and linguistic output | Pending project review; external claim only |
| `kle-kan-eng-001-reference` | Kan-Eng | Not copied; inspect `kan-eng.tsv`, case `kan-eng-001` | Not copied | Same pinned revision; upstream status `read` | Same two independent questions: encoding origin and linguistic output | Pending project review; external claim only |

The upstream status labels are recorded as source claims only. They are not this project's human verification records, and the rows remain reference-only until rights and review are resolved.

## Separate decisions for the six pending records

For `nudi-upstream-regression-pending`, record each decision independently:

1. **Kannada linguistic correctness:** A qualified reader checks whether `ಕನ್ನಡ` is the correct reading of the displayed legacy input.
2. **Encoding origin:** The upstream Nudi test label is not original-document evidence. Verify against an authorized original rendered with the correct licensed font, or leave origin unverified.
3. **Redistribution rights:** Record whether the source repository's MIT OR Apache-2.0 terms apply to this test vector and retain the source attribution. Do not infer this from linguistic approval.
4. **Regression use:** Explicitly approve or decline project regression execution. Until approved, the manifest keeps the fixture non-runnable.
5. **Accuracy eligibility:** Remains false; approval of regression use or the linguistic reading alone does not make it independent ground truth.

For each of the five `kle-*-001-reference` records, separately resolve:

1. The source's claimed layout is not proof of original-document encoding origin; use authorized rendered evidence if available.
2. A Kannada reader must verify any expected text against an authoritative source, not merely accept the upstream expected output.
3. Confirm rights for the particular excerpt before copying or executing it; the manifest intentionally contains only a locator.
4. Explicitly approve any project regression use independently of rights and linguistic review. These records remain external and non-executable until source text can lawfully be included or otherwise accessed by an approved test process.
5. Keep accuracy eligibility false unless independent source, origin, linguistic, and usage-rights evidence is recorded.

## Review procedure

1. Use only a legally authorized copy of the original document, font, and pinned external bundle. Do not copy restricted excerpts into this repository.
2. Where the source is a PDF or image, render it in an authorized environment with the correct licensed legacy font available. Compare the original glyph shapes and text span with the proposed Unicode output; retain the page/span locator and font/version evidence in a separate review record.
3. Ask a qualified Kannada reader to review the linguistic reading independently of the converter. Preserve spelling, punctuation, names, dates, and whitespace as printed; record uncertainty rather than silently correcting it.
4. Record reviewer identity, date, scope, source locator, encoding-origin evidence, linguistic decision, license/redistribution decision, regression-use approval, and any adjudication as distinct fields. Only independently verified, rights-cleared original-source fixtures may be considered for accuracy evaluation.
5. Do not infer Baraha origin from a Nudi alias or shared mapping. No separate Baraha-origin fixture is currently verified.

Human approval of an expected Kannada string does not, by itself, prove that raw bytes came from the claimed legacy encoding. Both provenance questions must be recorded before an accuracy-evaluation claim is considered.
