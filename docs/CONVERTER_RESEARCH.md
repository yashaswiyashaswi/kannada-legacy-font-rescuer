# Converter Capability and Feasibility Research

This document records CE-01 source research and the subsequent CE-02A feasibility work. Source-level findings, local execution results, and remaining limitations are distinguished below. No third-party converter implementation is vendored in this repository.

## 1. Research scope and status

- CE-01 records source-level converter capability research; it does not imply a production integration.
- CE-02A Kannadi CLI feasibility remains blocked locally: the v0.2.0 archive passed integrity verification, but Windows Application Control blocked execution.
- The Open Kannada Python reference is a separate backend. Its smoke tests are regression checks, not independent accuracy measurements.

## 2. Kannadi Capability Audit

- **Repository:** https://github.com/openkannada/kannadi (`main`, inspected commit `5012ae055f0d7aa00094b17f9dcc43b0c92fa95e`, 2026-12-03).
- **Latest release:** `v0.2.0` (`kannadi-cli` binaries; note `docs/cli.md` and `README.md` mention newer `main` additions such as `DOC`/`RTF`/`normalize`/`type` queued after `v0.2.0`).

### Structure (`VERIFIED FROM SOURCE`)
- Root Cargo workspace (`Cargo.toml`, workspace version `0.2.0`, MSRV `1.75` for `kannadi`, `1.89` for `kannadi-cli`):
  - Workspace members: `crates/kannadi`, `crates/kannadi-cli`, `crates/kannadi-flow`, `crates/kannadi-search`, `crates/kannadi-typing`, `crates/kannadi-typing-wasm`, `crates/kannadi-wasm`.
  - Excluded from workspace: `crates/kannadi-py` (Maturin Python extension, `rust-version = "1.85"`) and `crates/kannadi-search/eval`.
  - Supporting assets: `corpus/nudi-2002.tsv`, `normalization/`, `tools/fontqa/`, `web/`, `docs/`.

### Supported Legacy Encodings & Font Aliases (`VERIFIED FROM SOURCE`)
- Exact `Layout` variants (`crates/kannadi/src/legacy/mod.rs`):
  1. `"nudi"` (`Layout::Nudi`; `"baraha"` accepted as an alias in `Layout::from_str` and CLI `--layout`)
  2. `"akruti"` (`Layout::Akruti`)
  3. `"shree-lipi"` (`Layout::ShreeLipi`)
  4. `"nudi-b"` (`Layout::NudiB`)
  5. `"kan-eng"` (`Layout::KanEng`)
- Font matching (`crates/kannadi/src/legacy/fonts.rs`):
  - `font_layout(name)` strips non-alphanumeric chars and lowercases, rejects names containing `"uni"` and `BRH_OTHER_SCRIPTS` (`devanagari`, `sanskrit`, `hindi`, `marathi`, `tamil`, `telugu`, `malayalam`, `bengali`, `gujarati`, `gurmukhi`), and maps:
    - `brh*` $\rightarrow$ `Nudi`
    - `nudi[0-9]{2}*` or `nudiakshar*` $\rightarrow$ `Nudi`
    - `nudibakshar*` $\rightarrow$ `NudiB`
    - `kaneng*` $\rightarrow$ `KanEng`
    - `akrutikndpadma*` $\rightarrow$ `Akruti` (note: `AkrutiKndPadmini` returns `None`)
    - `shreekan0850` (not followed by a digit) $\rightarrow$ `ShreeLipi`
  - `is_legacy_font(name)` returns `True` for all `font_layout` matches plus unmapped `shreekan<digit>*` (e.g., `Shree-Kan-0851`).
  - `draws_kannada_digits(name)` matches `^nudi[0-9]{2}k` (e.g., `Nudi 04 k`).

### Algorithm, Tables & Public APIs (`VERIFIED FROM SOURCE`)
- **Algorithm (`crates/kannadi/src/legacy/table.rs`, `decode.rs`, `crates/kannadi/src/lookup.rs`):** Embedded TSV tables (`crates/kannadi/data/{nudi,akruti,shree-lipi,nudi-b,kan-eng}.tsv`) keyed by Windows-1252 hex byte sequences (`letter`, `base`, `sign`, `ottu`, `arka`, `mod`, `aspirate`, `ignore`, `literal`), indexed into a trie (`Lookup<Entry>`) for longest-prefix matching, followed by a `Writer`/`Syllable` state machine that reorders subscripts, arkavattu (`ರ್`), split vowel signs (`joins`), and applies NFC normalization.
- **Rust signatures (`crates/kannadi/src/legacy/mod.rs`):** `to_unicode(&str, Layout, &Options) -> Conversion`, `nudi_to_unicode(&str, &Options) -> Conversion`, `from_unicode(&str, Layout) -> Encoding`, `unicode_to_nudi(&str) -> Encoding`, `best_layout(&str) -> Layout`, `font_layout(&str) -> Option<Layout>`, `is_legacy_font(&str) -> bool`, `draws_kannada_digits(&str) -> bool`, `is_unicode(&str, Layout) -> bool`, `decode_windows_1252(&[u8]) -> String`.
- **Python bindings (`crates/kannadi-py/kannadi.pyi`, `crates/kannadi-py/src/lib.rs`):**
  - `to_unicode(text: str, layout: Layout | str = "nudi", *, kannada_digits: bool = False, zero_as_anusvara: bool = True) -> Conversion`
  - `from_unicode(text: str, layout: Layout | str = "nudi") -> Encoding`
  - `best_layout(text: str) -> Layout`
  - `font_layout(name: str) -> Layout | None`
  - `is_legacy_font(name: str) -> bool`
  - `normalize(text: str, form: Form | str = "canonical") -> str`
  - `aksharas(text: str) -> list[str]`, `count_aksharas(text: str) -> int`, `transliterate(text: str, source: Scheme | str, target: Scheme | str) -> str`, `modernize(text: str) -> str`.
- **Input/output types & offsets (`crates/kannadi-py/src/lib.rs`):**
  - Accepts Python `str` (expects Windows-1252 decoded characters for legacy text; existing Unicode Kannada, dandas, ZWNJ, and ZWJ pass through untouched).
  - Returns frozen `Conversion(text: str, unknown: list[tuple[int, str]], malformed: list[tuple[int, int]], is_clean: bool)`. `unknown` indices are Python code-point offsets into the **input**; `malformed` `[start, end)` ranges are Python code-point offsets into **`Conversion.text`**.
- **Unknown glyphs, malformed syllables & errors (`decode.rs`, `lib.rs`):**
  - Unmapped glyphs and misplaced known glyphs remain in `text` verbatim and are recorded in `unknown`.
  - Invalid syllable structures (stray mark, 2 vowel signs, sign on vowel, un-signed `base`, repeated modifier, vowel sign + virama) remain in `text` and are recorded in `malformed`. Only `Entry::Ignore` spacing glyphs are dropped.
  - Invalid `layout` raises `ValueError("unknown layout ...")`.
- **Encoding selection & auto-detection:** Supports **both** explicit selection (`layout` / `--layout`) and automatic detection (`best_layout(text)` minimizes `(unknown + malformed, latin_letters, viramas)`, with early-stopping and tie-breaking by `Layout::ALL` order; plus `font_layout(name)`). Note: `to_unicode` converts ASCII Latin letters in monolingual layouts (`nudi`, `akruti`, `shree-lipi`), whereas `nudi-b` and `kan-eng` preserve ASCII Latin letters as literals.

### CLI & Distribution Reality (`VERIFIED FROM SOURCE`)
- **CLI (`crates/kannadi-cli/src/main.rs`, `docs/cli.md`):**
  - `kannadi to-unicode <INPUTS...> --out <DIR> [--layout <LAYOUT>] [--kannada-digits] [--keep-zeros] [--font <NAME>] [--legacy-font <NAME[=LAYOUT]>] [--strict]`
  - Other subcommands: `to-nudi`, `normalize`, `type`, `completions`, `manpages`.
  - Exit codes: `0` success (even with `.report.tsv` problems/typos), `1` with `--strict` when problems exist, `2` bad args / I/O failure.
  - **Important constraint:** `kannadi to-unicode` requires file/directory paths and `--out <DIR>`; it does **not** have a stdin-to-stdout mode for legacy conversion (only `normalize` reads stdin).
- **Published Python package check:**
  - `crates/kannadi-py/pyproject.toml` declares distribution name `"kannadi"`, module `"kannadi"`, `requires-python = ">=3.10"`, `build-backend = "maturin"`, PyO3 `abi3-py310`, `rust-version = "1.85"`.
  - **No published PyPI package exists:** `https://pypi.org/pypi/kannadi/json` and `https://pypi.org/pypi/kannadi-py/json` both returned **HTTP 404**.
  - **No Python wheels in GitHub Releases:** `.github/workflows/release.yml` uses `cargo-dist` to publish `kannadi-cli` archives only (including prebuilt Windows `kannadi-cli-x86_64-pc-windows-msvc.zip` in `v0.2.0`). `.github/workflows/ci.yml` (`python-package`) only builds and tests `kannadi-py` on `ubuntu-latest` with Python 3.12—Windows and Python 3.13.5 are **not** tested in upstream CI.
- **License:** `MIT OR Apache-2.0` for `kannadi` and `kannadi-py` (`Cargo.toml`, `REUSE.toml`); `(MIT OR Apache-2.0) AND CC-BY-SA-4.0` for `kannadi-cli` (bundled `kannadi-typing` model); `CC-BY-4.0` for docs; `LicenseRef-Excerpts` for government excerpt test lines.
- **Tests (`VERIFIED FROM SOURCE`):** Extensive unit, golden-fixture (`nudi.tsv`, `akruti.tsv`, `shree-lipi.tsv`, `nudi-b.tsv`, `kan-eng.tsv`), corpus (`corpus/nudi-2002.tsv`), property tests (`props.rs`), differential tests (`differential.rs`), and Python binding tests (`crates/kannadi-py/tests/test_kannadi.py`).

---

## 3. ASCII2Unicode Capability Audit

- **Repository:** https://github.com/aravindavk/ascii2unicode (`master`, inspected commit `6d53b9bae48c089bb9e5776b01c55b505005841f`, 2023-08-08; no GitHub releases; no PyPI package).
- **Files inspected:** `README.md`, `COPYING`, `ChangeLog`, `knconverter`, `tests/nudi_varnamale.txt`, `tests/baraha_varnamale.txt`, `tests/unicode_output.txt`, `tests/case_zwj.txt`.

### Technical Findings (`VERIFIED FROM SOURCE`)
- **Supported encodings:** Nudi and Baraha only, using **one shared `mapping` dictionary** in `knconverter` (separate mappings are **not** used; Akruti, ShreeLipi, Nudi B-Akshara, and Kan-Eng are **UNSUPPORTED**).
- **Packaging & importability:** Single extensionless Python 3 executable script (`knconverter`) with no `pyproject.toml`/`setup.py`; not directly importable as a standard Python module without loading by path or copying.
- **Functions & signatures (`knconverter`):**
  - `find_mapping(op, txt, current_pos)` $\rightarrow$ `[n, op]` (longest substring up to 5 chars: `max_len = 4`)
  - `process_word(word)` $\rightarrow$ `str`
  - `process_line(line)` $\rightarrow$ `str` (calls `line.strip()` and `line.split(' ')`)
  - `process_vattakshara(letters, t)`, `process_arkavattu(letters, t)`, `process_broken_cases(letters, t)`
- **Input/output types & encoding (`knconverter` lines 595–620):**
  - Internal functions operate on Python `str` (already decoded), not `bytes`.
  - File input opens with `codecs.open(params.input, encoding="cp1252", errors="ignore")` and writes UTF-8 (`open(params.output, encoding='utf-8', mode='w')`).
  - Stdin pipe mode wraps `sys.stdin.detach()` with `codecs.getreader('cp1252')(..., errors='ignore')`.
- **CLI behavior quirk (`knconverter` lines 582–620):**
  - `if sys.stdin.isatty():` gates `argparse` (`<Input file>`, `-o/--output`). When invoked from a Python subprocess without a TTY (`isatty() == False`), `knconverter` **ignores CLI file arguments** and reads `cp1252` lines from `sys.stdin`, writing UTF-8 to `sys.stdout`.
- **External dependencies & Python 3.13 / Windows:**
  - Uses Python stdlib only (`sys`, `codecs`, `argparse`, `re`).
  - `README.md` states Linux-only support. Selected piped-stdin cases were exercised on Windows 11 with Python 3.13.5; this does not establish general Windows support.
- **Mixed English, numbers, punctuation & whitespace:**
  - Standalone ASCII digits pass through unchanged (except `0` inside `0iÀÄ`, `0iÀiÁ`, `0iÀÄÄ`, `0iÉÆ`).
  - **English words are corrupted:** ASCII letters (`C`, `D`, `P`, `a`, `l`, `n`, `r`, `t`, etc.) exist in `mapping` and are converted to Kannada.
  - `process_line` calls `.strip()` and splits strictly on `' '`, losing leading/trailing whitespace and failing to segment across tabs/newlines cleanly.
- **Error handling:**
  - No unknown glyph or malformed syllable reporting; unmapped single characters pass through silently.
  - `errors="ignore"` silently drops bytes invalid in `cp1252`.
  - Potential `IndexError` in `process_arkavattu` / `process_vattakshara` if `ð` or vattakshara appears at the start of a word (`len(letters) == 0`) or `process_arkavattu` runs on a dependent vowel at `len(letters) == 1`.
- **License (`COPYING`):** **GPL-3.0-or-later**. Do **not** copy `knconverter` code into our repository or import it in-process. Process isolation does not itself resolve GPL obligations; obtain a separate legal and deployment review before distributing or operating it as a baseline.
- **Fixtures:** `tests/nudi_varnamale.txt`, `tests/baraha_varnamale.txt`, `tests/unicode_output.txt`, `tests/kannada_prabha.txt`, `tests/case_zwj.txt`.

---

## 4. Encoding Specification and Dataset Audit

- **Primary spec/dataset repository:** https://github.com/openkannada/legacy-encodings (`main`, commit `bcbf7d9c74b900498c5856691a61f32feaf23b71`, 2026-12-02).
  - **Specifications & tables (`spec/kle.md`, `tables/`):** Draft 0.1.0 specification covering 5 layouts (`nudi` with `"baraha"` alias, `akruti`, `shree-lipi`, `nudi-b`, `kan-eng`), TSV + JSON glyph tables (`tables/json/*.json`, synced from `kannadi` commit `24ccf0afd8b0284729f7eaf24d975a92435e86c9`), `schema/layout.schema.json`, `tables/fonts.json` (47 font-name rules/examples), and `reference/kle.py` (stdlib-only Python $\ge 3.12$ reference reader with `load_tables()`, `detect()`, `read()`).
  - **Conformance & benchmark sets (`conformance/`, `benchmark/`):**
    - Conformance: 782 lines across 5 layouts (`conformance/cases/*.tsv`), 70 `edge-cases.tsv`, and JSON-lines runner (`conformance/run.py`).
    - Benchmark: 5,098 lines from 275 Karnataka government PDFs (`benchmark/lines/*.tsv`: 2,210 Nudi/Baraha, 953 Akruti, 421 Shree-Lipi, 1,000 Nudi B-Akshara, 514 Kan-Eng) with SHA-256 and source metadata in `benchmark/documents.tsv`.
  - **Independence caveat (`VERIFIED FROM SOURCE`):** **Not independent of Kannadi.** `tables/` come directly from `kannadi`; `verified` (human Kannada-reader checked) lines are currently **0** (`benchmark/README.md`, `conformance/README.md`); `pending`/`unchecked` Nudi conformance lines use `kannadi` output; `shree-lipi` conformance lines were encoded using `kannadi`'s table; and `benchmark/lines/` (`4,030` confirmed, `445` likely, `623` unresolved) chooses expected text from converter candidates supported by 2 OCR models where `kannadi` is the only candidate for `nudi-b`. Therefore, upstream explicitly flags Kannadi's benchmark results as an **upper bound**.
  - **Suitability:** Highly valuable for font-alias testing (`tables/fonts.json`), edge-case/regression checks, and differential comparison across converters, but **cannot** alone establish independent calibrated accuracy without human-verified ground truth.
  - **Licensing (`REUSE.toml`, `NOTICE.md`):** `CC-BY-4.0` (spec/docs), `MIT OR Apache-2.0` (tables, schema, tools, `reference/kle.py`, conformance runner, adapters), `LicenseRef-Excerpts` (short government document excerpts—not covered by MIT/Apache).
- **Supplementary reference:** https://github.com/sanchaya/kannada-font-converter (`main`, commit `c482e680ac325f5e81b46d5eb941945f157a982a`, 2026-11-24).
  - Client-side JS/Node app supporting 15 encodings (Nudi/Baraha + 14 pivot-based encodings including ShreeLipi KAN-850 & 850, Akruti Mono & Bi, Prakashak, Surabhi, ISM Nandi, WinKey KanEng, etc.), licensed **GPL-3.0-or-later** (`LICENSE`, `package.json`). Reference only; do not copy GPL code.

---

## 5. Converter Comparison Matrix

| Dimension | Kannadi (`openkannada/kannadi`) | ASCII2Unicode (`aravindavk/ascii2unicode`) | Status |
| :--- | :--- | :--- | :--- |
| **Supported encodings** | `nudi` (`baraha` alias), `akruti` (`AkrutiKndPadma`), `shree-lipi` (`Shree-Kan-0850`), `nudi-b`, `kan-eng` | Nudi and Baraha only (shared single table) | **VERIFIED FROM SOURCE** |
| **Font aliases** | 47+ tested font-name rules (`font_layout`, `is_legacy_font`, `draws_kannada_digits`) | None (no font-name metadata/aliases) | **VERIFIED FROM SOURCE** |
| **Integration interfaces** | Rust crate, `kannadi-cli` binary, `kannadi-py` PyO3 bindings (unreleased on PyPI) | Single Python 3 CLI script (`knconverter`, non-packaged) | **VERIFIED FROM SOURCE** |
| **Explicit encoding selection** | Yes (`layout` arg / `--layout` flag) | No (single shared Nudi/Baraha mapping) | **VERIFIED FROM SOURCE** |
| **Automatic encoding detection** | Yes (`best_layout(text)` + `font_layout(name)`) | No | **VERIFIED FROM SOURCE** |
| **Input representations** | Python `str` (Windows-1252 decoded) or files/folders (`TXT`, `HTML`, `DOCX`, `DOC`, `RTF`, `PDF`) | `cp1252` files or `cp1252` stdin stream (internal functions take `str`) | **VERIFIED FROM SOURCE** |
| **Output representations** | `Conversion(text, unknown, malformed, is_clean)` / UTF-8 files + `.report.tsv` | UTF-8 `str` / file / stdout only | **VERIFIED FROM SOURCE** |
| **Unknown glyph reporting** | Yes (`unknown: [(input_idx, glyph)]`, `malformed: [(start, end)]`) | No (silent passthrough; `errors="ignore"` on decode; `IndexError` risk) | **VERIFIED FROM SOURCE** |
| **Mixed-text handling** | Preserves existing Unicode Kannada; `nudi-b`/`kan-eng` keep Latin; monolingual layouts convert ASCII Latin | Preserves standalone digits; corrupts mixed ASCII English letters | **VERIFIED FROM SOURCE** |
| **Windows compatibility** | Prebuilt `kannadi-cli-x86_64-pc-windows-msvc.zip` in `v0.2.0`; Python bindings untested on Windows in CI | README claims Linux-only; selected piped-stdin cases ran on Windows 11, but general support is unestablished | Kannadi executable blocked by policy / selected ASCII2Unicode smoke only |
| **Python compatibility** | `kannadi-py` targets `>=3.10` (`abi3`), CI tested on Linux Python 3.12 only; **not on PyPI** (HTTP 404) | Python 3 script (written ~2012); selected cases passed on Python 3.13.5, broader compatibility unestablished | **VERIFIED FROM SOURCE** / limited runtime smoke |
| **Licensing** | `MIT OR Apache-2.0` (`kannadi`, `kannadi-py`); `kannadi-cli` includes `CC-BY-SA-4.0` typing model | `GPL-3.0-or-later` | **VERIFIED FROM SOURCE** |
| **Available tests** | Rust unit, golden, corpus, property, differential, and `pytest` binding tests | 5 sample `.txt` fixtures in `tests/` (no automated test runner) | **VERIFIED FROM SOURCE** |

---

## 6. Recommended Python Integration Approach

Given Windows 11, `.venv` (Python `3.13.5`, `pip 25.1.1`), **no Rust/Cargo**, and Windows Application Control:

- **Evaluation of options:**
  - **Option A (Native `kannadi-py` wheel):** Cleanest API, exact indices, fast in-process execution, **but currently unavailable** (`kannadi` is not on PyPI and `v0.2.0` releases no Python wheels).
  - **Option C (Build `kannadi-py` from Rust source):** **Not viable** right now because Rust (`>=1.85`) and Cargo are missing and forbidden to install in this environment.
  - **Option B (Subprocess with prebuilt `kannadi-cli` Windows binary `kannadi-cli-x86_64-pc-windows-msvc.zip`):** Official Windows x86_64 executable exists in `v0.2.0` and needs no Rust toolchain. Caveat: `kannadi to-unicode` only reads/writes files (`--out <DIR>`), not stdin, and Windows Application Control must be checked locally against `kannadi.exe`.
- **Original proposal, not integrated:** Option B was to use the `kannadi-cli` `v0.2.0` Windows binary behind a Python `KannadiCliAdapter`, with an isolated temporary workspace, `--layout <LAYOUT>`, `--strict` awareness, and parsed `.txt` / `.report.tsv` output. The executable was blocked by Windows Application Control, so feasibility remains incomplete.
- **Fallback feasibility outcome:** The pinned pure-Python Open Kannada reference was run successfully under Python 3.13.5. It remains a separate backend. At that feasibility checkpoint no production adapter existed; CE-03.2 later implemented the pinned KLE adapter. This does not complete Kannadi CLI integration.
- **Potential baseline integration:** If separately approved, an external subprocess boundary can limit technical coupling to `ascii2unicode`; it does not by itself resolve GPL obligations. Alternatively, compare permissively licensed backends for regression behavior while recognizing that Kannadi and the Open Kannada reference share related mapping data and are not independent accuracy baselines.
- **Long-term migration:** Keep all callers behind an abstract `ConverterAdapter` interface in `backend/app/converters/` so switching from `KannadiCliAdapter` to `KannadiPyAdapter` (when upstream publishes Windows `abi3` wheels) requires zero changes to the Orchestrator.

---

## 7. License Considerations

- **`kannadi` & `kannadi-py`:** `MIT OR Apache-2.0` — permissive and fully compatible with our project.
- **`kannadi-cli` binary:** `(MIT OR Apache-2.0) AND CC-BY-SA-4.0` because it bundles the `kannadi-typing` model; if `kannadi-cli` is redistributed, preserve `NOTICE.md`, `LICENSE-MIT`, `LICENSE-APACHE`, and `CC-BY-SA-4.0` notices (or invoke as a user/deploy-installed external tool).
- **`openkannada/legacy-encodings`:** `MIT OR Apache-2.0` for tables/code/reference reader, `CC-BY-4.0` for docs, and **`LicenseRef-Excerpts`** for government excerpt lines. Their separate redistribution rights are not established here; attribution alone does not grant permission, so do not copy them into this repository without a rights review.
- **`ascii2unicode` & `sanchaya/kannada-font-converter`:** **`GPL-3.0-or-later`** — strong copyleft. **Do not copy source or mapping dicts into our repository**, and do not import `knconverter` directly into our backend package.

---

## 8. Verified Sample and Test Opportunities

From `crates/kannadi-py/tests/test_kannadi.py` and `crates/kannadi/src/legacy/decode.rs` (`VERIFIED FROM SOURCE`):

- **Nudi source-documented example:** The pinned upstream test records an output with empty unknown/malformed diagnostics at Kannadi revision `5012ae055f0d7aa00094b17f9dcc43b0c92fa95e`. This historical source case documents a Nudi mapping, not the original-document origin of the bytes or independent accuracy.
- **Nudi government-derived fixture:** A source test includes a government-document excerpt; its text is omitted because redistribution rights have not been established. Consult the cited upstream fixture for provenance only.
- **Akruti sample:** `"dâ}â"` $\rightarrow$ `"ಕನ"`
- **Mixed Unicode + legacy Nudi:** `"PÀ£ÀßqÀ ನಾಡು PÀ"` $\rightarrow$ `"ಕನ್ನಡ ನಾಡು ಕ"`
- **Mixed English + Nudi-B (`bytes` decoded Windows-1252):** `[0x42, 0x4A, 0x50, 0x20, 0xB1, 0xD2]` (`"BJP ±Ò"`) $\rightarrow$ `"BJP ಣಿ"`
- **Unknown glyph & malformed syllable edge cases:** `"PÀ£ÀßqÀ õ ¥Àæ õ"` (`unknown` at `õ`), `"Ã"` (`malformed`), `"PÀAA"` $\rightarrow$ `"ಕಂಂ"` (`malformed`), `"PÀ 2002"` $\rightarrow$ `"ಕ 2002"` vs `"ಪ್ರಾರ0ಭ"` (`zero_as_anusvara`).

Minimal smoke tests once an adapter is wired: clean Nudi/Akruti/Shree-Lipi/Nudi-B/Kan-Eng lines, `kannada_digits=True` vs `False`, `zero_as_anusvara` behavior, unknown/malformed propagation, mixed English retention/warning, and timeout/error handling.

---

## 9. Risks and Unresolved Questions

1. **Windows Application Control on `kannadi.exe`:** The authorized v0.2.0 executable was blocked before execution. Kannadi integration remains incomplete; do not retry or bypass policy. The separate Python reference adapter was implemented in CE-03.2, audited in CE-03.3A, and verified/checkpointed in CE-03.3B.
2. **`kannadi-cli` file-I/O & `is_unicode` line-level behavior:** `kannadi to-unicode` reads/writes files (no stdin) and skips lines where `is_unicode()` returns true—behavior on small/mixed spans must be verified at runtime.
3. **`ascii2unicode` GPL-3.0 boundary & `knconverter` bugs:** Must verify whether the team wants `knconverter` invoked only as an external optional baseline binary (configured outside the repo) given its `isatty()` behavior, English-text corruption, `IndexError` edge cases, and GPL-3.0 license.
4. **Unverified encodings (`Shree-Kan-0851+`, `AkrutiKndPadmini`, `C-DAC KN-Nandi`):** Kannadi explicitly has no mapping tables for these yet; spans in these fonts must be flagged for OCR/manual review.
5. **Ground-truth independence:** Confirm whether Phase 1 will create human-verified ground truth independent of Kannadi's own outputs.

---

## 10. Proposed Next Implementation Task

**Historical initial proposal; current task sequence is recorded in Sections 13–14 and `docs/ROADMAP.md`.**

1. The official v0.2.0 CLI archive passed integrity checks, but Windows Application Control blocked its unsigned executable before any command or conversion could run.
2. The pinned Open Kannada Python reference passed local feasibility tests. It is not the Kannadi CLI; at the time of this historical proposal, no production adapter, `EncodingRegistry`, or candidate scorer had been implemented.
3. ASCII2Unicode selected runtime feasibility is recorded in Section 15. Independent human-verified ground truth and fixture rights review remain outstanding.

The CLI and Python reference outcomes are recorded below. Actual Kannadi integration remains outstanding for an authorized compatible environment.

---

## 11. CE-02A Feasibility Execution Result

- The official `kannadi-cli-x86_64-pc-windows-msvc.zip` v0.2.0 archive passed SHA-256 verification:
  - GitHub API digest: `sha256:9b790ac3748f4617ff75b38eda6d4c655e350e1692758b52ff5b1985fa6490ab`
  - Official sidecar matched the API digest and calculated archive hash.
- The extracted archive contained `kannadi.exe`, MIT and Apache-2.0 license files, README, changelog, man pages, and completion scripts.
- `Get-AuthenticodeSignature` returned `NotSigned`.
- Windows Application Control blocked process start before `--version`, `--help`, or `to-unicode --help` could execute.
- No conversion smoke tests or Python subprocess tests were completed.
- The archive did not include `NOTICE.md` or the bundled CC-BY-SA-4.0 typing-model notice/licence text visible in source metadata.
- Kannadi CLI integration remains unverified.
- No retry or security-policy bypass was attempted.

## 12. CE-02A.1 Pinned Pure-Python Fallback Inspection

### Revision and compatibility

- Repository: `openkannada/legacy-encodings`
- Pinned revision: `bcbf7d9c74b900498c5856691a61f32feaf23b71`
- Commit verified through the GitHub commit API.
- The repository README requires **Python 3.12 or later** for the reference reader.
- The source uses standard-library modules only: `json`, `re`, `unicodedata`, `dataclasses`, `pathlib`, and `sys`.
- No native executable call or native extension is present in `reference/kle.py` or `reference/adapter.py`.
- Python 3.13.5 meets the stated requirement and the reference smoke test ran successfully in the existing virtual environment.

### Exact reference API

At the pinned revision, `reference/kle.py` defines:

- `load_tables(directory=ROOT / "tables" / "json") -> dict[str, Table]`
- `read(codes, table, zero_as_anusvara=True, kannada_digits=False) -> Result`
- `detect(codes, tables) -> str`
- `font_key(name) -> str`
- `font_info(name, fonts) -> tuple[str | None, bool, bool]`
- `code_char(code) -> str`
- `char_class(c) -> str`
- `is_letter_char(c) -> bool`
- `is_white_space(c) -> bool`
- `is_passing(c) -> bool`

`Result` is a dataclass with `text: str`, `unknown: list`, and `malformed: list`; `clean` is a property.

The previously reported names `load_tables()`, `detect()`, and `read()` exist and match this pinned source. The implementation does not provide a direct string-conversion API; `read()` consumes a list of integer glyph codes, normally translated from a Windows-1252 file using `list(text_bytes)` or an equivalent CP1252 decode/code extraction.

`reference/adapter.py` supplies a JSON-lines protocol:

- `layout_ids()`
- `parse_codes(text) -> list[int]`
- `respond(req, tables, fonts, ids) -> dict`
- `main()`

`read` requests require hexadecimal Windows-1252 codes. `detect` and `font` operations are available in the adapter.

### Tables and minimum files

Minimum local smoke-test content:

- `reference/kle.py`
- `reference/adapter.py`, if protocol testing is desired
- `tables/layouts.json`
- `tables/fonts.json`
- `tables/json/nudi.json`
- `tables/json/akruti.json`
- `tables/json/shree-lipi.json`
- `tables/json/nudi-b.json`
- `tables/json/kan-eng.json`
- `NOTICE.md`, `LICENSE-MIT`, `LICENSE-APACHE`, and `REUSE.toml` for license preservation

Source-only smoke tests of the four layouts only require `kle.py`, `layouts.json` if aliases are tested, `fonts.json` if font hints are tested, and the relevant layout JSON tables. No benchmark dataset or government document corpus is required.

### Canonical layouts and aliases

The pinned repository defines five canonical layouts:

- `nudi`, alias `baraha`
- `akruti`
- `shree-lipi`
- `nudi-b`
- `kan-eng`

Other Shree-Lipi font variants such as Shree-Kan-0851 have no table and must remain unsupported rather than guessed.

### Reading, detection, diagnostics, and preservation

- `read()` performs longest-entry matching, then a syllable state machine that reorders, joins signs, rejects invalid structures, and NFC-normalizes syllables.
- `detect()` scores layouts by unknown count plus malformed count, then Latin-letter count, then virama count, with canonical layout order breaking ties.
- `font_info()` normalizes font names and uses `tables/fonts.json` rules to infer layout, legacy status, and Kannada-digit status.
- Unknown glyph codes are reported as input-code positions in `unknown`.
- Malformed output ranges are reported as `[start, end)` code-point offsets in `malformed`.
- Whitespace, punctuation, Western ASCII, Kannada Unicode ranges, dandas, ZWNJ, and ZWJ are treated as passing where applicable.
- Nudi-B and Kan-Eng are bilingual layouts that preserve Latin text and digits at their documented ASCII codes.
- Monolingual layouts convert their documented glyph codes rather than preserving arbitrary Latin text as an encoding guarantee.
- `read()` does not accept a Python `str` as its input API: it accepts integer codes. For the known mixed fixture, the test harness assembled one ordered list using strict CP1252 encoding for CP1252-representable characters and direct code points for unencodable Kannada. The existing Unicode code points passed through unchanged. This fixture-specific preprocessing is not a production span processor; a future adapter must model ordered spans explicitly and must not CP1252-encode Unicode Kannada.

### Source fixture status

The following should be distinguished:

- **Pinned implementation fixtures:** `conformance/cases/*.tsv`, `conformance/edge-cases.tsv`, and `tables/fonts.json`.
- **Kannadi-derived expected data:** conformance source metadata records Kannadi commit `e350d5d15587057d9931ae8317e87739d37c2a38` as the source of the cases.
- **Independence limitation:** no conformance line is marked human-verified. Shree-Lipi lines are written for the tables; Nudi, Akruti, Nudi-B, and Kan-Eng lines include public-document excerpts or written data and require Kannada-reader review.
- Source-documented edge fixture `edge-006` was not included in the CE-02A.1 smoke run. Its Nudi codes are `BF 75 F0 F0 20 E3 56 D5 DC`; its expected text, malformed ranges `[[1,5],[6,8]]`, and unknown position `[3]` are Kannadi-sourced expectations, not human-verified ground truth.

### Licensing

- Source code and glyph tables: MIT OR Apache-2.0.
- Specification and prose: CC-BY-4.0.
- Government-derived conformance and benchmark excerpts are not covered by the repository licenses. Attribution does not establish redistribution permission; do not copy them into this repository unless rights are verified.
- Redistribution of the reference implementation or tables requires preservation of the repository notice and applicable MIT/Apache license files.
- No third-party Kannadi, ASCII2Unicode, or sanchaya source may be copied into this repository.

## 13. CE-02A.1 Pure-Python Reference Smoke-Test Results

### Download integrity and review

- The pinned source bundle and detailed results were kept in an external local tools directory, outside the Git repository.
- Every downloaded upstream file uses the pinned commit URL and retains the repository-relative path.
- `download-manifest.json` records each source URL, byte size, locally calculated SHA-256, GitHub tree blob SHA-1, and local Git-blob SHA-1.
- All 23 downloaded files matched their pinned Git blob identifiers.
- The complete `reference/kle.py` and `reference/adapter.py` were reviewed before execution. They use standard-library imports only and contain no network, subprocess, native-extension, or destructive filesystem calls. `kle.py` reads JSON tables when `load_tables()` is called.
- No packages were installed and the upstream source/tables were not modified.

### Runtime and table loading

- Interpreter: project `.venv`, Python `3.13.5`.
- `kle.load_tables()` loaded all five tables successfully:
  - `nudi` (153 entries)
  - `akruti` (184)
  - `shree-lipi` (174)
  - `nudi-b` (183)
  - `kan-eng` (178)
- `tables/fonts.json` loaded successfully.
- `baraha` is an alias for `nudi` in `tables/layouts.json`; the upstream `reference/adapter.py` resolved the alias and returned `ಕನ್ನಡ` for the Nudi smoke input. `kle.read()` itself accepts a `Table`, not a layout-name string.

### Conversion and diagnostic checks

The retained run contains **11 exact output comparisons**: 8 conversion outputs and 3 preservation cases. The 2 diagnostic checks are reported separately because the expected edge-case outputs are intentionally not clean:

| Test | Layout / source | Outcome |
|---|---|---|
| 1 | Nudi `PÀ£ÀßqÀ` (strict CP1252) | `ಕನ್ನಡ`; clean |
| 2 | Akruti `dâ}â` (strict CP1252) | `ಕನ`; clean |
| 3 | Nudi B `BJP ±Ò` (strict CP1252) | `BJP ಣಿ`; clean |
| 4 | Mixed legacy bytes and existing Unicode code points | `ಕನ್ನಡ ನಾಡು ಕ`; exact, clean. For this known fixture, the harness used strict CP1252 encoding for CP1252-representable characters and direct code points for unencodable Kannada before calling `read()`; this was fixture-specific preprocessing, not implemented span handling. |
| 5 | `conformance/cases/shree-lipi.tsv`, `shree-lipi-001` (`written`) | Exact fixture output; clean |
| 6 | `conformance/cases/kan-eng.tsv`, `kan-eng-001` (`read`) | Exact fixture output; clean (government-derived text omitted) |
| 7 | `conformance/edge-cases.tsv`, `edge-004` | Exact text and diagnostics; unknown position `[4]`, malformed ranges `[[0,2],[3,9],[9,10]]`; not clean |
| 8 | `conformance/edge-cases.tsv`, `edge-032` | Exact text and diagnostics; no unknowns, malformed ranges `[[0,2],[7,12]]`; not clean |
| 9a | Empty input | Empty output; clean |
| 9b | Space, tab, CR, LF | Preserved exactly; clean |
| 9c | Existing Unicode `ಕನ್ನಡ` as code points | Preserved exactly; clean |

Test 5 is authored for Kannadi and marked `written`; Test 6 is marked `read` and derives from a Karnataka Government PDF excerpt. The unknown/malformed expected diagnostics in tests 7–8 are Kannadi-derived conformance expectations. These are regression checks, not independent human-verified accuracy results. The reference's `clean` flag only reports whether it found unknown glyphs or malformed sequences; it does not guarantee linguistically correct Kannada.

### Detection and font metadata

`kle.detect()` matched all five representative fixture layouts:

| Fixture | Documented / detected layout | Fixture status |
|---|---|---|
| `nudi-001` | nudi / nudi | read |
| `akruti-001` | akruti / akruti | read |
| `shree-lipi-001` | shree-lipi / shree-lipi | written |
| `nudi-b-001` | nudi-b / nudi-b | read |
| `kan-eng-001` | kan-eng / kan-eng | read |

Observed `font_info(name, fonts)` results `(layout, legacy, kannada_digits)`:

| Font name | Result |
|---|---|
| `Nudi 01 e` | (`nudi`, `True`, `False`) |
| `BRH Kannada` | (`nudi`, `True`, `False`) |
| `AkrutiKndPadma` | (`akruti`, `True`, `False`) |
| `Shree-Kan-0850` | (`shree-lipi`, `True`, `False`) |
| `NudiB-Akshar` | (`nudi-b`, `True`, `False`) |
| `Kan-EngPraja` | (`kan-eng`, `True`, `False`) |
| `Noto Sans Kannada` | (`None`, `False`, `False`) |
| `Shree-Kan-0851` | (`None`, `True`, `False`) |
| `Arial` | (`None`, `False`, `False`) |

Font identification and layout detection are heuristic hints, not proof of encoding correctness. Shree-Kan-0851 is recognized as legacy but has no conversion table.

The complete input-code, output-codepoint, diagnostic, detection, and font-info records are retained outside the repository in the local external tools directory. The original CE-02A.1 `smoke-results.json` includes Python version but no execution timestamp or explicit upstream revision; the pinned revision is established by the separate manifest URLs. This is an Open Kannada Python reference result, not a Kannadi CLI test.

## 14. CE-02A.2 Evidence Audit and Reproducibility

- Audit of the retained external manifest found exactly 23 records; every file exists and its actual byte size, SHA-256, and Git blob SHA-1 match the recorded values. Each source URL pins `bcbf7d9c74b900498c5856691a61f32feaf23b71`. The reviewed manifest SHA-256 is `40ac42d1c28dd0ef5da950c4e995e2abfd6d725abe43ad9c2696280b0a170b43`.
- The prior detailed-result file SHA-256 was `ced82a6b7060d2713226906056070351ff1190db9b8038217b14e97c10f956ad`. It is historical evidence only and is not required as an input or used to define fresh-run fixtures.
- The prior result JSON contains 11 exact output matches (8 conversions and 3 preservation checks), 2 matching diagnostic assertions, 5/5 representative layout detections, 9/9 font-info results, and Baraha alias resolution. The result fields were compared against a fresh run; all matched. These counts do not measure general conversion accuracy or general layout-identification accuracy.
- The previous result JSON has no execution date and does not itself identify the pinned revision. The reproducible harness records both in each new run.
- `scripts/verify_kle_feasibility.py` checks the pinned manifest and all 23 files before importing the external reference, loads external conformance fixtures from the configured directory, uses project-retained CP1252 and mixed-input fixtures, emits detailed JSON, and returns nonzero on assertion or configuration failure. Historical result comparison is optional via `--compare-results`. The script does not download files or vendor upstream code.
- The mixed-input check is explicitly fixture-specific preprocessing: strict CP1252 encoding was applied to CP1252-representable characters and unencodable Kannada was passed as direct code points before calling `read()`. It does not demonstrate a production span-processing implementation.
- Kannadi and the Open Kannada reference use related mapping data. Their agreement and Kannadi-derived expected outputs are not independent accuracy evidence; independent evaluation requires human-verified Unicode ground truth.
- Raw fixture results and the 23-file manifest remain outside the repository. The repository-safe aggregate is `benchmarks/feasibility/kle_summary.json`; evaluation criteria are in `docs/EVALUATION_PROTOCOL.md`.

## 15. CE-02B.3 ASCII2Unicode Runtime Audit and Reproducibility

- **Pinned source:** `aravindavk/ascii2unicode` revision `6d53b9bae48c089bb9e5776b01c55b505005841f`. The external three-file bundle (`knconverter`, `COPYING`, `README.md`) matched the independently pinned sizes, Git blob IDs, and SHA-256 values in `scripts/verify_ascii2unicode_feasibility.py`; the editable external download manifest is not used as a trust anchor.
- **Runtime:** Selected piped-input execution succeeded on Windows 11 with Python 3.13.5 using the current interpreter, `-X utf8`, strict CP1252 fixture encoding, captured byte streams, and strict UTF-8 output decoding. This is bounded local feasibility evidence only; upstream documentation still says Linux-only.
- **Fresh reproducibility counts:** 3/3 supported smoke assertions, 3/3 converter-derived regression assertions, 10/10 exploratory characterizations matched their recorded behavior, and 6/6 wrapper reliability assertions passed. Exploratory characterizations are non-gating and do not imply support. The optional KLE comparison completed 4/4 shared Nudi cases with agreement. The separately generated run with comparison disabled also passed. Counts are not accuracy percentages.
- **Fixture provenance correction:** The `PÀ£ÀßqÀ` → `ಕನ್ನಡ` pair was documented in upstream Kannadi tests before it was reused in feasibility work. Its pinned source locations are `crates/kannadi-py/tests/test_kannadi.py` and `crates/kannadi/src/legacy/decode.rs` at revision `5012ae055f0d7aa00094b17f9dcc43b0c92fa95e`. Earlier feasibility metadata incorrectly called it user-provided; the harness and aggregate provenance labels have been corrected. Historical raw runtime evidence has not been rewritten. The source labels it Nudi but does not establish original-document encoding provenance or independent human verification. Kannadi source code is documented as MIT OR Apache-2.0; attribution is retained, and project-owner approval is still required before regression execution. Empty and ASCII punctuation boundaries were independently authored; three token expectations were derived from pinned ASCII2Unicode mappings and are regression-only. Exploratory cases characterize unsupported or unsafe behavior. No independently human-verified ground truth or separate Baraha-origin fixture was used.
- **Observed limitations:** `CAT` becomes unintended Kannada; mixed English and legacy text is not preserved; leading/trailing whitespace is stripped; unknown characters may pass through without diagnostics; leading arkavattu can raise `IndexError`; malformed Kannada may be returned without validation; and undefined CP1252 bytes may be silently discarded. The wrapper must reject invalid CP1252 bytes before launch. Windows output uses CRLF while KLE returns text without line terminators; retain exact bytes and remove only a recorded terminal newline for semantic comparisons.
- **Reliability contract:** A future wrapper must use a bounded timeout, strict input/output encoding validation, captured stdout/stderr bytes, return code and duration reporting, and explicit error surfacing. `subprocess.run` with `shell=False` is suitable for the tested piped mode; do not invoke the source through a text pipeline or use its TTY-only file-argument path.
- **KLE differential:** The four agreements are correlated differential/regression evidence, not independent accuracy evidence. ASCII2Unicode and KLE were compared only on shared Nudi cases. Baraha-specific coverage remains unverified.
- **Licensing and status:** ASCII2Unicode is GPL-3.0-or-later. Its files remain external; subprocess execution does not settle license obligations. The optional, disabled-by-default canonical-Nudi adapter was implemented and verified in CE-04.2; keep it experimental until legal/deployment review. No page-level conversion engine has been implemented. The separate KLE reference adapter was implemented in CE-03.2, audited in CE-03.3A, and verified/checkpointed in CE-03.3B. Kannadi CLI integration remains outstanding because Windows Application Control blocked its executable.
- **Evidence:** Detailed raw output remains in the external ASCII2Unicode bundle. The aggregate-only report is [benchmarks/feasibility/ascii2unicode_summary.json](../benchmarks/feasibility/ascii2unicode_summary.json); reproduction commands and KLE-manifest acquisition limitations are in [docs/EVALUATION_PROTOCOL.md](EVALUATION_PROTOCOL.md).

## 16. CE-10 Handover and Scope of Converter Evidence

The provisional CE-10 bridge preserves raw text, adapter identity, warnings and diagnostics through the existing selection records. Synthetic handoff examples do not reverify external converters. The native Kannadi Windows Application Control block, KLE normalization and unreported omission possibilities, and ASCII2Unicode GPL-3.0-or-later review remain open. Baraha alias recognition and shared Nudi mapping behavior remain separate from verified Baraha-origin conversion. [Handover and limitations](CONVERSION_ENGINE.md#29-ce-10-provisional-classification-handoff)

## Final deployment technical readiness and origin intake

| Component | Verified local evidence and boundary |
| --- | --- |
| Project-owned code | The tracked tree contains project implementation and documentation, with no standalone root LICENSE/COPYING found in the tracked inventory. Obtain owner confirmation of the applicable outbound license before distribution. |
| KLE reader and tables | Pinned 23-file bundle. Verified NOTICE records MIT OR Apache-2.0 for code and tables. Preserve attribution and corresponding license terms when authorized. |
| KLE prose and excerpts | Verified NOTICE identifies CC-BY-4.0 prose and separately restricted conformance examples. Keep restricted excerpts outside version control and future unauthorized runs. |
| Omission derivative | Reviewed local MIT-selected derivative from the pinned reader with its NOTICE and license. Only its approved SHA-256 is accepted. Private artifact stays outside Git and no production packaging or redistribution clearance has been granted. |
| ASCII2Unicode | Verified three-file bundle, COPYING and script header indicate GPL version 3 or later. Experimental canonical Nudi only, disabled by default. Subprocess separation does not settle distribution obligations. Obtain compliance and project authorization before packaging or distribution. |
| Native Kannadi and model | No approved executable or runtime on the inspected host. The historical v0.2.0 archive digest and unsigned executable restriction are documented above. Source metadata identifies MIT OR Apache-2.0 code and a CC-BY-SA-4.0 typing model. The archive lacked the model notice identified in source. Obtain a verified artifact, notices, compatible approved host and environment-owner approval before any run. |

Verified KLE remains the safe supported fallback for available compatible inputs. Use explicit caller initialization and allowlisting. Keep tracing optional and scoped, use trusted local paths, and surface failures as review evidence without leaking private source. Do not alter security policy to recover an unavailable external executable.

### Authentic Baraha intake

Font name, authoring software, original artifact origin, actual character layout, compatible backend and verified support are independent claims. Baraha/BRH font hints remain ambiguous Nudi compatibility hypotheses. A declared Baraha authoring claim leaves legacy candidates uncertain unless a separate future verification workflow establishes evidence. Existing Unicode can still be preserved. Conflicts and unsupported layouts continue through the detector's existing uncertainty or unsupported paths.

Use `scripts/baraha_intake.py $privatePacket` to check completeness. The JSON object requires `artifact` and `reference` paths relative to that packet; `artifact_sha256` and `reference_sha256`; `document_family`, `span_locator`, `authoring_evidence`, `font_evidence`, `layout_evidence`, `reviewed_layout`, `reviewer`, `source_permission` and `review_permission`. Keep the original and independently transcribed Unicode in controlled storage. Human reviewers must verify the origin and exact legacy codes, compare the actual rendered span with the independently reviewed Unicode, and record rights and any changes in authoring/export history. A complete packet still requires human adjudication and separate independent manifest admission. No authentic Baraha sample or accuracy result is available at this checkpoint.
