#!/usr/bin/env python3
"""Reproduce the pinned Open Kannada reference-reader feasibility checks."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from uuid import uuid4


UPSTREAM_REPOSITORY = "https://github.com/openkannada/legacy-encodings"
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from backend.app.converters.kle_integrity import (
    CANONICAL_LAYOUTS,
    PINNED_REVISION,
    IntegrityVerificationError,
    VerifiedBundle,
    sha256,
    verify_bundle as verify_pinned_bundle,
)

EXPECTED_FONTS = {
    "Nudi 01 e": ("nudi", True, False),
    "BRH Kannada": ("nudi", True, False),
    "AkrutiKndPadma": ("akruti", True, False),
    "Shree-Kan-0850": ("shree-lipi", True, False),
    "NudiB-Akshar": ("nudi-b", True, False),
    "Kan-EngPraja": ("kan-eng", True, False),
    "Noto Sans Kannada": (None, False, False),
    "Shree-Kan-0851": (None, True, False),
    "Arial": (None, False, False),
}
EXPECTED_LAYOUTS = list(CANONICAL_LAYOUTS)
CONVERSION_FIXTURES = (
    (
        "Test 1",
        "nudi",
        "PÀ£ÀßqÀ",
        [80, 192, 163, 192, 223, 113, 192],
        "ಕನ್ನಡ",
        "CE-02A.1 fixture; same output is source-documented in Kannadi Rust tests",
    ),
    (
        "Test 2",
        "akruti",
        "dâ}â",
        [100, 226, 125, 226],
        "ಕನ",
        "CE-02A.1 fixture; same output is source-documented in Kannadi Rust tests",
    ),
    (
        "Test 3",
        "nudi-b",
        "BJP ±Ò",
        [66, 74, 80, 32, 177, 210],
        "BJP ಣಿ",
        "CE-02A.1 fixture; same output is source-documented in Kannadi Rust tests",
    ),
)
MIXED_FIXTURE = (
    "PÀ£ÀßqÀ ನಾಡು PÀ",
    [80, 192, 163, 192, 223, 113, 192, 32, 3240, 3262, 3233, 3265, 32, 80, 192],
    "ಕನ್ನಡ ನಾಡು ಕ",
)


class AuditError(Exception):
    """Raised when the external feasibility bundle cannot be trusted or loaded."""


def verify_bundle(root: Path) -> VerifiedBundle:
    try:
        return verify_pinned_bundle(root)
    except IntegrityVerificationError as exc:
        raise AuditError(f"{exc.code}: {exc}") from exc


def load_comparison_results(path: Path | None) -> tuple[dict[str, object] | None, str | None]:
    if path is None:
        return None, None
    path = path.expanduser().resolve()
    if not path.is_file():
        raise AuditError(f"comparison results file does not exist: {path}")
    repository_root = Path(__file__).resolve().parents[1]
    try:
        path.relative_to(repository_root)
    except ValueError:
        pass
    else:
        raise AuditError("comparison results must remain outside the repository")
    data = path.read_bytes()
    actual_hash = sha256(data)
    try:
        previous = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AuditError(f"invalid comparison results JSON: {exc}") from exc
    if not isinstance(previous, dict):
        raise AuditError("comparison results must contain a JSON object")
    return previous, actual_hash


def load_upstream_module(name: str, source: bytes, filename: str) -> ModuleType:
    module_name = f"_verified_{name}_{uuid4().hex}"
    module = ModuleType(module_name)
    module.__file__ = filename
    previous_path = list(sys.path)
    sys.modules[module_name] = module
    try:
        exec(compile(source, filename, "exec"), module.__dict__)
    except Exception:
        raise
    finally:
        sys.path[:] = previous_path
        sys.modules.pop(module_name, None)
    return module


def parse_codes(hex_codes: str) -> list[int]:
    try:
        codes = [int(token, 16) for token in hex_codes.split()]
    except ValueError as exc:
        raise AuditError(f"invalid hexadecimal code sequence: {hex_codes!r}") from exc
    if any(code < 0 or code > 0xFF for code in codes):
        raise AuditError("conformance fixture contains a code outside 00..FF")
    return codes


def case_row(source: bytes, fixture_id: str) -> dict[str, object]:
    for line in source.decode("utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t", 4)
        if len(fields) >= 5 and fields[0] == fixture_id:
            return {
                "id": fields[0],
                "status": fields[1],
                "codes_hex": fields[2],
                "expected": fields[3],
                "source": fields[4],
            }
    raise AuditError(f"fixture {fixture_id!r} not found in verified bundle data")


def edge_row(source: bytes, fixture_id: str) -> dict[str, object]:
    for line in source.decode("utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t", 6)
        if len(fields) == 7 and fields[0] == fixture_id:
            try:
                expected = json.loads(fields[5])
            except json.JSONDecodeError as exc:
                raise AuditError(f"invalid expected JSON for fixture {fixture_id}") from exc
            return {
                "id": fields[0],
                "operation": fields[1],
                "layout": fields[2],
                "codes_hex": fields[4],
                "expected": expected,
                "source": "Kannadi-derived upstream conformance expectation",
            }
    raise AuditError(f"fixture {fixture_id!r} not found in verified bundle data")


def codepoints(text: str) -> list[str]:
    return [f"U+{ord(char):04X}" for char in text]


def run_checks(
    root: Path,
    integrity_records: list[dict[str, object]],
    integrity: dict[str, object],
    comparison_path: Path | None,
    bundle: VerifiedBundle,
) -> dict[str, object]:
    previous, comparison_results_hash = load_comparison_results(comparison_path)
    previous_by_name = (
        {
            item["name"]: item
            for item in previous.get("tests", [])
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        }
        if previous is not None
        else {}
    )

    # Execute only source bytes captured and verified by the shared integrity helper.
    kle = load_upstream_module(
        "kle",
        bundle.files["reference/kle.py"],
        str(root / "reference" / "kle.py"),
    )
    previous_kle = sys.modules.get("kle")
    had_previous_kle = "kle" in sys.modules
    sys.modules["kle"] = kle
    try:
        adapter = load_upstream_module(
            "kle_adapter",
            bundle.files["reference/adapter.py"],
            str(root / "reference" / "adapter.py"),
        )
    finally:
        if had_previous_kle:
            sys.modules["kle"] = previous_kle
        else:
            sys.modules.pop("kle", None)

    tables = {
        layout_id: kle.Table(
            json.loads(bundle.files[f"tables/json/{layout_id}.json"].decode("utf-8"))
        )
        for layout_id in EXPECTED_LAYOUTS
    }
    layouts = json.loads(bundle.files["tables/layouts.json"].decode("utf-8"))
    fonts = json.loads(bundle.files["tables/fonts.json"].decode("utf-8"))
    layout_ids = {}
    for layout in layouts["layouts"]:
        layout_ids[layout["id"]] = layout["id"]
        layout_ids.update({alias: layout["id"] for alias in layout.get("aliases", [])})

    checks: list[dict[str, object]] = []

    def check(name: str, passed: bool, expected: object, actual: object) -> None:
        checks.append(
            {
                "name": name,
                "passed": bool(passed),
                "expected": expected,
                "actual": actual,
            }
        )

    ids = [layout["id"] for layout in layouts["layouts"]]
    check("all canonical layout tables load", ids == EXPECTED_LAYOUTS and list(tables) == EXPECTED_LAYOUTS, EXPECTED_LAYOUTS, ids)
    check(
        "table entry counts",
        all(len(tables[layout].entries) > 0 for layout in EXPECTED_LAYOUTS),
        "non-empty table for each canonical layout",
        {layout: len(tables[layout].entries) for layout in EXPECTED_LAYOUTS},
    )
    check(
        "font metadata loads",
        bool(fonts.get("layout_rules")),
        "non-empty layout_rules metadata",
        len(fonts.get("layout_rules", [])),
    )

    aliases = {
        alias: layout["id"]
        for layout in layouts["layouts"]
        for alias in layout.get("aliases", [])
    }
    check("Baraha alias metadata", aliases.get("baraha") == "nudi", "baraha -> nudi", aliases.get("baraha"))

    test_results: list[dict[str, object]] = []

    def run_read(
        name: str,
        source: str,
        input_value: str,
        codes: list[int],
        layout: str,
        expected: str,
        expected_unknown: list[int] | None = None,
        expected_malformed: list[list[int]] | None = None,
        expected_clean: bool = True,
    ) -> dict[str, object]:
        result = kle.read(codes, tables[layout])
        actual_unknown = list(result.unknown)
        actual_malformed = [list(item) for item in result.malformed]
        exact_match = result.text == expected
        diagnostics_match = (
            (expected_unknown is None or actual_unknown == expected_unknown)
            and (expected_malformed is None or actual_malformed == expected_malformed)
            and result.clean is expected_clean
        )
        item = {
            "name": name,
            "source": source,
            "input": input_value,
            "codes": codes,
            "layout": layout,
            "expected": expected,
            "actual": result.text,
            "expected_codepoints": codepoints(expected),
            "actual_codepoints": codepoints(result.text),
            "unknown": actual_unknown,
            "malformed": actual_malformed,
            "clean": result.clean,
            "exact_match": exact_match,
            "diagnostics_match": diagnostics_match,
            "passed": exact_match and diagnostics_match,
        }
        if expected_unknown is not None:
            item["expected_unknown"] = expected_unknown
        if expected_malformed is not None:
            item["expected_malformed"] = expected_malformed
        test_results.append(item)
        return item

    for name, layout, raw_text, expected_codes, expected, source in CONVERSION_FIXTURES:
        raw_bytes = raw_text.encode("cp1252", errors="strict")
        codes = list(raw_bytes)
        check(f"{name} strict CP1252 fixture codes", codes == expected_codes, expected_codes, codes)
        run_read(name, source, raw_text, codes, layout, expected)

    mixed_text, expected_mixed_codes, mixed_expected = MIXED_FIXTURE
    mixed_codes: list[int] = []
    for char in mixed_text:
        try:
            encoded = char.encode("cp1252", errors="strict")
        except UnicodeEncodeError:
            mixed_codes.append(ord(char))
        else:
            mixed_codes.extend(encoded)
    check(
        "mixed fixture code assembly",
        mixed_codes == expected_mixed_codes,
        expected_mixed_codes,
        mixed_codes,
    )
    run_read(
        "Test 4",
        "User-provided mixed example; test harness composes strict CP1252-representable codes and unencodable Unicode code points before read()",
        mixed_text,
        mixed_codes,
        "nudi",
        mixed_expected,
    )

    for name, layout, fixture_id in (
        ("Test 5", "shree-lipi", "shree-lipi-001"),
        ("Test 6", "kan-eng", "kan-eng-001"),
    ):
        fixture = case_row(bundle.files[f"conformance/cases/{layout}.tsv"], fixture_id)
        codes = parse_codes(str(fixture["codes_hex"]))
        run_read(
            name,
            f"Upstream fixture {fixture_id} (status={fixture['status']}); {fixture['source']}",
            "hex codes: " + str(fixture["codes_hex"]),
            codes,
            layout,
            str(fixture["expected"]),
        )

    edges = bundle.files["conformance/edge-cases.tsv"]
    for name, fixture_id in (
        ("Test 7 unknown glyph", "edge-004"),
        ("Test 8 malformed sequence", "edge-032"),
    ):
        fixture = edge_row(edges, fixture_id)
        expected = fixture["expected"]
        if not isinstance(expected, dict):
            raise AuditError(f"expected result for {fixture_id} must be an object")
        run_read(
            name,
            f"{fixture['source']}; fixture {fixture_id}",
            "hex codes: " + str(fixture["codes_hex"]),
            parse_codes(str(fixture["codes_hex"])),
            str(fixture["layout"]),
            str(expected["text"]),
            expected_unknown=list(expected["unknown"]),
            expected_malformed=[list(item) for item in expected["malformed"]],
            expected_clean=not expected["unknown"] and not expected["malformed"],
        )

    run_read("Test 9 empty", "independently authored pass-through case", "", [], "nudi", "")
    whitespace = " \t\r\n"
    run_read(
        "Test 9 whitespace",
        "independently authored pass-through case",
        whitespace,
        [ord(char) for char in whitespace],
        "nudi",
        whitespace,
    )
    unicode_text = "ಕನ್ನಡ"
    run_read(
        "Test 9 existing Unicode",
        "independently authored pass-through case",
        unicode_text,
        [ord(char) for char in unicode_text],
        "nudi",
        unicode_text,
    )

    # These are representative regression cases, not a population-level accuracy estimate.
    detection_results: list[dict[str, object]] = []
    detection_ids = {layout: (f"{layout}.tsv", f"{layout}-001") for layout in EXPECTED_LAYOUTS}
    for expected_layout, (filename, fixture_id) in detection_ids.items():
        fixture = case_row(bundle.files[f"conformance/cases/{filename}"], fixture_id)
        codes = parse_codes(str(fixture["codes_hex"]))
        actual_layout = kle.detect(codes, tables)
        detection_results.append(
            {
                "fixture_id": fixture_id,
                "fixture_status": fixture["status"],
                "documented_layout": expected_layout,
                "detected_layout": actual_layout,
                "match": actual_layout == expected_layout,
                "codes": codes,
            }
        )

    font_results: list[dict[str, object]] = []
    for name, expected in EXPECTED_FONTS.items():
        actual = tuple(kle.font_info(name, fonts))
        font_results.append({"font": name, "result": list(actual), "match": actual == expected})

    _, _, alias_input, _, alias_expected, _ = CONVERSION_FIXTURES[0]
    alias_codes = list(alias_input.encode("cp1252", errors="strict"))
    alias_response = adapter.respond(
        {"op": "read", "layout": "baraha", "codes": " ".join(f"{code:02X}" for code in alias_codes)},
        tables,
        fonts,
        layout_ids,
    )
    check(
        "Baraha adapter conversion",
        alias_response.get("text") == alias_expected
        and alias_response.get("unknown") == []
        and alias_response.get("malformed") == [],
        {"text": alias_expected, "unknown": [], "malformed": []},
        alias_response,
    )

    test_comparisons: list[dict[str, object]] = []
    compare_fields = (
        "input",
        "codes",
        "layout",
        "expected",
        "actual",
        "expected_codepoints",
        "actual_codepoints",
        "unknown",
        "malformed",
        "clean",
        "exact_match",
    )
    detection_comparisons: list[dict[str, object]] = []
    font_comparisons: list[dict[str, object]] = []
    comparison_checks_passed: bool | None = None
    if previous is not None:
        for current in test_results:
            old = previous_by_name.get(current["name"])
            mismatches = (
                ["missing prior result"]
                if old is None
                else [field for field in compare_fields if old.get(field) != current.get(field)]
            )
            if current.get("expected_unknown") is not None and old is not None:
                for field in ("expected_unknown", "expected_malformed", "diagnostics_match"):
                    if old.get(field) != current.get(field):
                        mismatches.append(field)
            test_comparisons.append(
                {"name": current["name"], "match": not mismatches, "mismatches": mismatches}
            )

        old_detections = previous.get("detection", [])
        previous_detection = {
            item["fixture_id"]: item
            for item in old_detections
            if isinstance(item, dict) and isinstance(item.get("fixture_id"), str)
        } if isinstance(old_detections, list) else {}
        for current in detection_results:
            old = previous_detection.get(current["fixture_id"])
            match = (
                old is not None
                and old.get("documented_layout") == current["documented_layout"]
                and old.get("detected_layout") == current["detected_layout"]
                and old.get("codes") == current["codes"]
            )
            detection_comparisons.append({"fixture_id": current["fixture_id"], "match": match})

        old_fonts = previous.get("font_info", [])
        previous_fonts = {
            item["font"]: item["result"]
            for item in old_fonts
            if isinstance(item, dict) and isinstance(item.get("font"), str)
        } if isinstance(old_fonts, list) else {}
        font_comparisons = [
            {"font": item["font"], "match": previous_fonts.get(item["font"]) == item["result"]}
            for item in font_results
        ]
        check(
            "runtime version matches comparison result",
            str(previous.get("runtime", "")).startswith(platform.python_version()),
            previous.get("runtime"),
            platform.python_version(),
        )
        current_table_counts = {layout: len(table.entries) for layout, table in tables.items()}
        check(
            "table sizes match comparison result",
            previous.get("table_entry_counts") == current_table_counts,
            previous.get("table_entry_counts"),
            current_table_counts,
        )
        check(
            "Baraha alias metadata matches comparison result",
            previous.get("baraha_alias_resolves_to") == aliases.get("baraha"),
            previous.get("baraha_alias_resolves_to"),
            aliases.get("baraha"),
        )
        check(
            "Baraha adapter result matches comparison result",
            previous.get("adapter_baraha_read_result") == alias_response,
            previous.get("adapter_baraha_read_result"),
            alias_response,
        )
        comparison_checks_passed = (
            all(item["match"] for item in test_comparisons)
            and all(item["match"] for item in detection_comparisons)
            and all(item["match"] for item in font_comparisons)
            and all(item["passed"] for item in checks[-4:])
        )

    all_tests_passed = all(item["passed"] for item in test_results)
    diagnostics = [item for item in test_results if item.get("expected_unknown") is not None]
    all_diagnostics_passed = all(item["diagnostics_match"] for item in diagnostics)
    all_detection_passed = all(item["match"] for item in detection_results)
    all_fonts_passed = all(item["match"] for item in font_results)
    return {
        "converter": "Open Kannada Legacy Encodings Python reference reader",
        "upstream_repository": UPSTREAM_REPOSITORY,
        "pinned_revision": PINNED_REVISION,
        "execution_timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "python_version": platform.python_version(),
        "source_integrity": integrity,
        "verified_files": integrity_records,
        "canonical_layouts": ids,
        "table_entry_counts": {layout: len(table.entries) for layout, table in tables.items()},
        "baraha_alias": {
            "layout_metadata": aliases.get("baraha"),
            "adapter_layout": layout_ids.get("baraha"),
            "conversion": alias_response,
        },
        "tests": test_results,
        "detection": detection_results,
        "font_info": font_results,
        "previous_result_comparison": {
            "requested": previous is not None,
            "comparison_file_sha256": comparison_results_hash,
            "test_results": test_comparisons,
            "detection": detection_comparisons,
            "font_info": font_comparisons,
            "all_previous_results_match": comparison_checks_passed,
        },
        "summary": {
            "result_assertions": len(test_results),
            "exact_output_matches": sum(item["exact_match"] for item in test_results),
            "conversion_cases": 8,
            "conversion_exact_matches": sum(item["exact_match"] for item in test_results[:8]),
            "preservation_cases": 3,
            "diagnostic_cases": len(diagnostics),
            "diagnostic_cases_passed": sum(item["diagnostics_match"] for item in diagnostics),
            "detection_spot_checks": len(detection_results),
            "detection_matches": sum(item["match"] for item in detection_results),
            "font_info_checks": len(font_results),
            "font_info_matches": sum(item["match"] for item in font_results),
            "assertion_checks_passed": sum(item["passed"] for item in checks),
            "assertion_checks_total": len(checks),
            "all_tests_passed": all_tests_passed,
            "all_diagnostics_passed": all_diagnostics_passed,
            "all_detection_checks_passed": all_detection_passed,
            "all_font_checks_passed": all_fonts_passed,
            "previous_results_match": comparison_checks_passed,
        },
        "checks": checks,
        "success": (
            all_tests_passed
            and all_diagnostics_passed
            and all_detection_passed
            and all_fonts_passed
            and comparison_checks_passed is not False
            and all(item["passed"] for item in checks)
        ),
    }


def write_result(result: dict[str, object], output: Path | None) -> None:
    serialized = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if output is None:
        sys.stdout.write(serialized)
        return
    repository_root = Path(__file__).resolve().parents[1]
    resolved_output = output.resolve()
    try:
        resolved_output.relative_to(repository_root)
    except ValueError:
        pass
    else:
        raise AuditError("raw results may contain externally sourced text; --output must be outside the repository")
    if not resolved_output.parent.is_dir():
        raise AuditError(f"output directory does not exist: {resolved_output.parent}")
    resolved_output.write_text(serialized, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--kle-root",
        default=os.environ.get("KLE_ROOT"),
        help="external pinned repository snapshot (defaults to KLE_ROOT)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="write the full machine-readable result outside the repository",
    )
    parser.add_argument(
        "--compare-results",
        type=Path,
        help="optionally compare against prior JSON results stored outside the repository",
    )
    args = parser.parse_args()
    if not args.kle_root:
        parser.error("provide --kle-root or set KLE_ROOT")

    root = Path(args.kle_root).expanduser()
    try:
        bundle = verify_bundle(root)
        result = run_checks(
            bundle.root,
            bundle.manifest_records(),
            bundle.integrity,
            args.compare_results,
            bundle,
        )
        write_result(result, args.output)
    except AuditError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: filesystem operation failed: {exc}", file=sys.stderr)
        return 2
    return 0 if result["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
