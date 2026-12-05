#!/usr/bin/env python3
"""Verify and smoke-test the pinned external ASCII2Unicode converter."""

import argparse
import base64
import hashlib
import importlib.util
import json
import os
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath


UPSTREAM_REPOSITORY = "https://github.com/aravindavk/ascii2unicode"
PINNED_REVISION = "6d53b9bae48c089bb9e5776b01c55b505005841f"
RAW_PREFIX = (
    "https://raw.githubusercontent.com/aravindavk/ascii2unicode/"
    f"{PINNED_REVISION}/"
)
PINNED_FILES = {
    "knconverter": {
        "size_bytes": 17534,
        "git_blob_sha1": "76fbca7310ebfe935245fb0c93cfabc335f2aa09",
        "sha256": "94bb8421e0e3179ff2a51e11880dca4baace8f28aecb06914b6dc0d661834a7d",
    },
    "COPYING": {
        "size_bytes": 783,
        "git_blob_sha1": "dac6c108346c618faa145dbc1b09fb422fddc4f8",
        "sha256": "0dbaf6215e42f9f8ecd230b6f6897bf445cae20e6aeb29ef8fa038317ea0c472",
    },
    "README.md": {
        "size_bytes": 921,
        "git_blob_sha1": "38f843fce3dbcd4d330b61f87d9db5e95b08d58e",
        "sha256": "e8e519a2e4b3d590ecef5b5fcdfba404485bee722a524f2c22e2a9f9ff4aead6",
    },
}
KLE_REVISION = "bcbf7d9c74b900498c5856691a61f32feaf23b71"
KLE_MANIFEST_SHA256 = "40ac42d1c28dd0ef5da950c4e995e2abfd6d725abe43ad9c2696280b0a170b43"
KLE_PATHS = frozenset(
    {
        "reference/kle.py",
        "reference/adapter.py",
        "tables/layouts.json",
        "tables/fonts.json",
        "tables/json/nudi.json",
        "tables/json/akruti.json",
        "tables/json/shree-lipi.json",
        "tables/json/nudi-b.json",
        "tables/json/kan-eng.json",
        "LICENSE-MIT",
        "LICENSE-APACHE",
        "LICENSES/MIT.txt",
        "LICENSES/Apache-2.0.txt",
        "LICENSES/LicenseRef-Excerpts.txt",
        "NOTICE.md",
        "REUSE.toml",
        "conformance/cases/SOURCE.json",
        "conformance/cases/shree-lipi.tsv",
        "conformance/cases/kan-eng.tsv",
        "conformance/edge-cases.tsv",
        "conformance/cases/nudi.tsv",
        "conformance/cases/akruti.tsv",
        "conformance/cases/nudi-b.tsv",
    }
)
PROCESS_TIMEOUT_SECONDS = 5.0
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


class FeasibilityError(Exception):
    """Raised for invalid configuration or unverified external inputs."""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def git_blob_sha1(data):
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


def is_within(path, parent):
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def configured_path(cli_value, environment_name, description):
    value = cli_value or os.environ.get(environment_name)
    if not value:
        raise FeasibilityError(
            f"provide {description} with its command-line option or "
            f"the {environment_name} environment variable"
        )
    try:
        path = Path(value).expanduser().resolve(strict=True)
    except OSError as error:
        raise FeasibilityError(f"cannot resolve {description}: {error}") from error
    if not path.is_dir():
        raise FeasibilityError(f"{description} is not a directory: {path}")
    if is_within(path, REPOSITORY_ROOT):
        raise FeasibilityError(f"{description} must remain outside the repository")
    return path


def validate_results_path(value):
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise FeasibilityError("--results must be an absolute path")
    if path.exists() or path.is_symlink():
        raise FeasibilityError(f"refusing to overwrite existing results: {path}")
    try:
        parent = path.parent.resolve(strict=True)
    except OSError as error:
        raise FeasibilityError(f"results directory must already exist: {error}") from error
    if not parent.is_dir():
        raise FeasibilityError(f"results parent is not a directory: {parent}")
    resolved = parent / path.name
    if is_within(resolved, REPOSITORY_ROOT):
        raise FeasibilityError("raw results must be written outside the repository")
    return resolved


def verify_ascii2unicode(root):
    verified = {}
    for relative, expected in PINNED_FILES.items():
        candidate = root / relative
        if candidate.is_symlink() or not candidate.is_file():
            raise FeasibilityError(f"required regular file is missing: {relative}")
        path = candidate.resolve(strict=True)
        if path.parent != root:
            raise FeasibilityError(f"external source path escapes bundle root: {relative}")
        data = path.read_bytes()
        actual = {
            "size_bytes": len(data),
            "git_blob_sha1": git_blob_sha1(data),
            "sha256": sha256(data),
        }
        if actual != expected:
            raise FeasibilityError(
                f"pinned integrity mismatch for {relative}: "
                f"expected {expected}, got {actual}"
            )
        verified[relative] = {
            **actual,
            "source_url": RAW_PREFIX + relative,
            "status": "verified",
        }
    return verified


def verify_kle(root):
    manifest_path = root / "download-manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise FeasibilityError("KLE comparison requires the reviewed download-manifest.json")
    manifest_bytes = manifest_path.read_bytes()
    actual_manifest_hash = sha256(manifest_bytes)
    if actual_manifest_hash != KLE_MANIFEST_SHA256:
        raise FeasibilityError(
            "KLE manifest SHA-256 mismatch "
            f"(expected {KLE_MANIFEST_SHA256}, got {actual_manifest_hash})"
        )
    try:
        records = json.loads(manifest_bytes.decode("utf-8", errors="strict"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FeasibilityError(f"invalid KLE integrity manifest: {error}") from error
    if not isinstance(records, list) or len(records) != len(KLE_PATHS):
        raise FeasibilityError(f"KLE manifest must contain {len(KLE_PATHS)} records")

    seen = set()
    prefix = (
        "https://raw.githubusercontent.com/openkannada/legacy-encodings/"
        f"{KLE_REVISION}/"
    )
    for entry in records:
        relative = entry.get("path")
        if not isinstance(relative, str) or relative in seen:
            raise FeasibilityError(f"invalid or duplicate KLE manifest path: {relative!r}")
        seen.add(relative)
        parsed = PurePosixPath(relative)
        if parsed.is_absolute() or "\\" in relative or ".." in parsed.parts:
            raise FeasibilityError(f"unsafe KLE manifest path: {relative!r}")
        if entry.get("source_url") != prefix + relative:
            raise FeasibilityError(f"KLE source URL is not pinned: {relative}")
        candidate = root.joinpath(*parsed.parts)
        if candidate.is_symlink() or not candidate.is_file():
            raise FeasibilityError(f"required KLE file is missing or not regular: {relative}")
        path = candidate.resolve(strict=True)
        if not is_within(path, root) or path == root:
            raise FeasibilityError(f"KLE path escapes bundle root: {relative}")
        data = path.read_bytes()
        actual_blob = git_blob_sha1(data)
        if (
            len(data) != entry.get("size_bytes")
            or sha256(data) != entry.get("sha256")
            or actual_blob != entry.get("github_blob_sha")
            or actual_blob != entry.get("calculated_git_blob_sha")
            or entry.get("blob_match") is not True
        ):
            raise FeasibilityError(f"KLE file integrity mismatch: {relative}")
    if seen != KLE_PATHS:
        raise FeasibilityError("KLE manifest paths differ from the independently pinned set")
    return {"revision": KLE_REVISION, "manifest_sha256": actual_manifest_hash, "files_verified": len(seen)}


def stream_record(data):
    if data is None:
        return None
    record = {
        "hex": data.hex(),
        "base64": base64.b64encode(data).decode("ascii"),
        "byte_length": len(data),
    }
    try:
        record["utf8_text"] = data.decode("utf-8", errors="strict")
        record["utf8_decode_error"] = None
    except UnicodeDecodeError as error:
        record["utf8_text"] = None
        record["utf8_decode_error"] = {
            "type": type(error).__name__,
            "start": error.start,
            "end": error.end,
            "reason": error.reason,
        }
    return record


def invoke(command, recorded_command, input_bytes=b"", timeout=PROCESS_TIMEOUT_SECONDS, cwd=None):
    started = time.perf_counter_ns()
    try:
        completed = subprocess.run(
            command,
            input=input_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            shell=False,
            cwd=str(cwd) if cwd else None,
        )
        return {
            "command": recorded_command,
            "shell": False,
            "timeout_seconds": timeout,
            "returncode": completed.returncode,
            "timed_out": False,
            "duration_seconds": (time.perf_counter_ns() - started) / 1_000_000_000,
            "stdout": stream_record(completed.stdout),
            "stderr": stream_record(completed.stderr),
            "exception": None,
        }
    except subprocess.TimeoutExpired as error:
        return {
            "command": recorded_command,
            "shell": False,
            "timeout_seconds": timeout,
            "returncode": None,
            "timed_out": True,
            "duration_seconds": (time.perf_counter_ns() - started) / 1_000_000_000,
            "stdout": stream_record(error.stdout or b""),
            "stderr": stream_record(error.stderr or b""),
            "exception": {"type": type(error).__name__, "message": str(error)},
            "subprocess_run_terminates_and_waits_for_child": True,
        }
    except OSError as error:
        return {
            "command": recorded_command,
            "shell": False,
            "timeout_seconds": timeout,
            "returncode": None,
            "timed_out": False,
            "duration_seconds": (time.perf_counter_ns() - started) / 1_000_000_000,
            "stdout": None,
            "stderr": None,
            "exception": {"type": type(error).__name__, "message": str(error)},
        }


def converter_command(root):
    return [sys.executable, "-X", "utf8", str(root / "knconverter")]


def expected_platform_output(text):
    return text.replace("\n", os.linesep)


def run_converter_case(root, case):
    try:
        input_bytes = (
            case["input_bytes"]
            if "input_bytes" in case
            else case["input_text"].encode("cp1252", errors="strict")
        )
    except UnicodeEncodeError as error:
        raise FeasibilityError(f"fixture {case['id']} cannot be encoded as CP1252: {error}") from error
    expected_stdout = expected_platform_output(case["expected_stdout"])
    expected_bytes = expected_stdout.encode("utf-8", errors="strict")
    result = invoke(
        converter_command(root),
        ["<current-python>", "-X", "utf8", "<ASCII2UNICODE_ROOT>/knconverter"],
        input_bytes=input_bytes,
        cwd=root,
    )
    actual = result["stdout"]
    matches_recorded_output = (
        result["returncode"] == 0
        and not result["timed_out"]
        and actual is not None
        and actual["hex"] == expected_bytes.hex()
        and actual["utf8_text"] == expected_stdout
        and actual["utf8_decode_error"] is None
        and result["stderr"] is not None
        and result["stderr"]["byte_length"] == 0
    )
    exploratory = case["classification"] == "exploratory"
    result.update(
        {
            "id": case["id"],
            "classification": case["classification"],
            "fixture_provenance": case["provenance"],
            "input_text": case.get("input_text"),
            "input_bytes_hex": input_bytes.hex(),
            "expected_semantic_text": case["expected_semantic_text"],
            "expected_platform_line_ending": repr(os.linesep) if case["expected_stdout"].endswith("\n") else None,
            "expected_stdout_text": expected_stdout,
            "expected_stdout_hex": expected_bytes.hex(),
            "exact_stdout_match": actual is not None and actual["hex"] == expected_bytes.hex(),
            "assertion_passed": None if exploratory else matches_recorded_output,
            "characterization_matches_recorded_behavior": (
                matches_recorded_output if exploratory else None
            ),
        }
    )
    return result


def run_converter_pattern(root, case):
    input_bytes = case["input_text"].encode("cp1252", errors="strict")
    result = invoke(
        converter_command(root),
        ["<current-python>", "-X", "utf8", "<ASCII2UNICODE_ROOT>/knconverter"],
        input_bytes=input_bytes,
        cwd=root,
    )
    stderr_text = (result.get("stderr") or {}).get("utf8_text") or ""
    matches_recorded_behavior = (
        result["returncode"] == case["expected_returncode"]
        and not result["timed_out"]
        and result["stdout"] is not None
        and result["stdout"]["byte_length"] == 0
        and case["stderr_contains"] in stderr_text
    )
    exploratory = case["classification"] == "exploratory"
    result.update(
        {
            "id": case["id"],
            "classification": case["classification"],
            "fixture_provenance": case["provenance"],
            "input_text": case["input_text"],
            "input_bytes_hex": input_bytes.hex(),
            "expected_returncode": case["expected_returncode"],
            "expected_stderr_contains": case["stderr_contains"],
            "assertion_passed": None if exploratory else matches_recorded_behavior,
            "characterization_matches_recorded_behavior": (
                matches_recorded_behavior if exploratory else None
            ),
        }
    )
    return result


def strict_wrapper_input(test_id, kind, value):
    started = time.perf_counter_ns()
    try:
        if kind == "text":
            value.encode("cp1252", errors="strict")
        else:
            value.decode("cp1252", errors="strict")
        error = None
    except (UnicodeEncodeError, UnicodeDecodeError) as exception:
        error = {
            "type": type(exception).__name__,
            "start": exception.start,
            "end": exception.end,
            "reason": exception.reason,
        }
    return {
        "id": test_id,
        "classification": "wrapper",
        "child_invoked": False,
        "input_text": value if kind == "text" else None,
        "input_bytes_hex": value.hex() if kind == "bytes" else None,
        "wrapper_error": error,
        "duration_seconds": (time.perf_counter_ns() - started) / 1_000_000_000,
        "assertion_passed": error is not None,
        "stdout": None,
        "stderr": None,
        "returncode": None,
    }


def helper_process(
    test_id,
    command,
    recorded_command,
    timeout=PROCESS_TIMEOUT_SECONDS,
    cwd=None,
):
    result = invoke(command, recorded_command, timeout=timeout, cwd=cwd)
    result.update({"id": test_id, "classification": "wrapper"})
    return result


def load_kle(root):
    sys.dont_write_bytecode = True
    name = "verified_kle_reference"
    spec = importlib.util.spec_from_file_location(name, root / "reference" / "kle.py")
    if spec is None or spec.loader is None:
        raise FeasibilityError("unable to import the verified KLE reference reader")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module, module.load_tables(directory=root / "tables" / "json")


def remove_one_terminal_line_ending(text):
    if text.endswith("\r\n"):
        return text[:-2], "\r\n"
    if text.endswith("\n"):
        return text[:-1], "\n"
    return text, None


def compare_with_kle(case, ascii_result, kle, tables):
    input_bytes = case["input_text"].encode("cp1252", errors="strict")
    started = time.perf_counter_ns()
    kle_result = kle.read(list(input_bytes), tables["nudi"])
    kle_seconds = (time.perf_counter_ns() - started) / 1_000_000_000
    stdout_text = ascii_result["stdout"]["utf8_text"]
    semantic_text, removed_line_ending = remove_one_terminal_line_ending(stdout_text)
    return {
        "id": case["id"],
        "layout": "nudi",
        "fixture_provenance": case["provenance"],
        "input_bytes_hex": input_bytes.hex(),
        "expected_unicode_text": case["expected_semantic_text"],
        "ascii2unicode_returncode": ascii_result["returncode"],
        "ascii2unicode_duration_seconds": ascii_result["duration_seconds"],
        "ascii2unicode_stdout_hex": ascii_result["stdout"]["hex"],
        "ascii2unicode_stdout_text": stdout_text,
        "ascii2unicode_stderr_hex": ascii_result["stderr"]["hex"],
        "semantic_text_after_explicit_line_ending_removal": semantic_text,
        "removed_terminal_line_ending": repr(removed_line_ending),
        "kle_text": kle_result.text,
        "kle_text_utf8_hex": kle_result.text.encode("utf-8").hex(),
        "kle_duration_seconds": kle_seconds,
        "kle_unknown": kle_result.unknown,
        "kle_malformed": [list(span) for span in kle_result.malformed],
        "ascii2unicode_matches_expected": semantic_text == case["expected_semantic_text"],
        "kle_matches_expected": kle_result.text == case["expected_semantic_text"],
        "converters_agree": semantic_text == kle_result.text,
        "agreement_is_independent_accuracy_evidence": False,
    }


def converter_cases():
    known_provenance = (
        "Expected pair documented in upstream Kannadi tests at revision "
        "5012ae055f0d7aa00094b17f9dcc43b0c92fa95e "
        "(crates/kannadi-py/tests/test_kannadi.py; crates/kannadi/src/legacy/decode.rs); "
        "reused as a CE-02B feasibility input. The source labels it Nudi but does not establish "
        "original-document encoding provenance or independent human-verified ground truth."
    )
    regression_provenance = (
        "Synthetic input and expected output derived from pinned ASCII2Unicode mapping entries; "
        "regression only, not independent ground truth."
    )
    return [
        {
            "id": "known_nudi_word",
            "classification": "supported",
            "input_text": "PÀ£ÀßqÀ",
            "expected_stdout": "ಕನ್ನಡ\n",
            "expected_semantic_text": "ಕನ್ನಡ",
            "provenance": known_provenance,
        },
        {
            "id": "empty_input",
            "classification": "supported",
            "input_text": "",
            "expected_stdout": "",
            "expected_semantic_text": "",
            "provenance": "Independently authored boundary case; empty byte stream.",
        },
        {
            "id": "numbers_and_punctuation",
            "classification": "supported",
            "input_text": "0123456789,.-!?",
            "expected_stdout": "0123456789,.-!?\n",
            "expected_semantic_text": "0123456789,.-!?",
            "provenance": "Independently authored ASCII digit and punctuation boundary case.",
        },
        {
            "id": "mapping_token_ka",
            "classification": "regression",
            "input_text": "PÀ",
            "expected_stdout": "ಕ\n",
            "expected_semantic_text": "ಕ",
            "provenance": regression_provenance,
        },
        {
            "id": "mapping_token_kaa",
            "classification": "regression",
            "input_text": "PÁ",
            "expected_stdout": "ಕಾ\n",
            "expected_semantic_text": "ಕಾ",
            "provenance": regression_provenance,
        },
        {
            "id": "mapping_token_na",
            "classification": "regression",
            "input_text": "£À",
            "expected_stdout": "ನ\n",
            "expected_semantic_text": "ನ",
            "provenance": regression_provenance,
        },
    ]


def exploratory_cases():
    return [
        {
            "id": "leading_trailing_spaces",
            "input_text": " PÀ ",
            "expected_stdout": "ಕ\n",
            "expected_semantic_text": "ಕ",
            "provenance": "Independently authored whitespace characterization; source strips line edges.",
        },
        {
            "id": "repeated_internal_spaces",
            "input_text": "PÀ  £À",
            "expected_stdout": "ಕ  ನ\n",
            "expected_semantic_text": "ಕ  ನ",
            "provenance": "Independently authored whitespace characterization.",
        },
        {
            "id": "tab_between_legacy_tokens",
            "input_text": "PÀ\t£À",
            "expected_stdout": "ಕ\tನ\n",
            "expected_semantic_text": "ಕ\tನ",
            "provenance": "Independently authored tab characterization; source splits on literal spaces only.",
        },
        {
            "id": "line_breaks",
            "input_text": "PÀ\n£À\n",
            "expected_stdout": "ಕ\nನ\n",
            "expected_semantic_text": "ಕ\nನ",
            "provenance": "Independently authored line-boundary characterization.",
        },
        {
            "id": "english_cat",
            "input_text": "CAT",
            "expected_stdout": "ಅಂಖಿ\n",
            "expected_semantic_text": "ಅಂಖಿ",
            "provenance": "Independently authored English token; observed mapping behavior is not English support.",
        },
        {
            "id": "mixed_english_and_legacy",
            "input_text": "CAT PÀ£ÀßqÀ",
            "expected_stdout": "ಅಂಖಿ ಕನ್ನಡ\n",
            "expected_semantic_text": "ಅಂಖಿ ಕನ್ನಡ",
            "provenance": "Independently authored mixed string; not a production span-processing test.",
        },
        {
            "id": "unknown_character_passthrough",
            "input_text": "@",
            "expected_stdout": "@\n",
            "expected_semantic_text": "@",
            "provenance": "Independently authored unmapped ASCII character; source-derived passthrough characterization.",
        },
        {
            "id": "leading_vattakshara",
            "input_text": "Ì",
            "expected_stdout": "್ಕ\n",
            "expected_semantic_text": "್ಕ",
            "provenance": "Source-derived leading-vattakshara limitation; output is not repaired.",
        },
    ]


def run_exploratory(root):
    results = [
        run_converter_case(root, {**case, "classification": "exploratory"})
        for case in exploratory_cases()
    ]
    malformed = {
        "id": "leading_arkavattu",
        "classification": "exploratory",
        "input_text": "ð",
        "provenance": "Source-reviewed problematic leading arkavattu sequence; CP1252-encodable.",
        "expected_returncode": 1,
        "stderr_contains": "IndexError",
    }
    results.append(run_converter_pattern(root, malformed))
    invalid_bytes = {
        "id": "undefined_cp1252_byte_direct_upstream",
        "classification": "exploratory",
        "input_bytes": b"\x81P\xc0",
        "expected_stdout": "ಕ\n",
        "expected_semantic_text": "ಕ",
        "provenance": "Invalid raw byte 0x81 followed by valid CP1252 PÀ; intentionally bypasses wrapper validation.",
    }
    results.append(run_converter_case(root, invalid_bytes))
    results[-1]["wrapper_validation_bypassed_intentionally"] = True
    results[-1]["silent_invalid_byte_loss_observed"] = (
        results[-1]["characterization_matches_recorded_behavior"]
    )
    return results


def run_wrapper_tests(root):
    results = [
        strict_wrapper_input(
            "existing_unicode_rejected_before_launch",
            "text",
            "ಕನ್ನಡ",
        ),
        strict_wrapper_input(
            "invalid_cp1252_rejected_before_launch",
            "bytes",
            b"\x81",
        ),
    ]

    missing = helper_process(
        "missing_script_path",
        [sys.executable, "-X", "utf8", str(root / "missing-knconverter-script")],
        ["<current-python>", "-X", "utf8", "<ASCII2UNICODE_ROOT>/missing-knconverter-script"],
        cwd=root,
    )
    missing["assertion_passed"] = (
        missing["returncode"] not in (0, None)
        and not missing["timed_out"]
        and bool((missing.get("stderr") or {}).get("byte_length"))
    )
    results.append(missing)

    nonzero = helper_process(
        "controlled_nonzero_exit",
        [
            sys.executable,
            "-X",
            "utf8",
            "-c",
            "import sys; sys.stderr.write('controlled\\n'); raise SystemExit(23)",
        ],
        ["<current-python>", "-X", "utf8", "-c", "<controlled-exit-23>"],
    )
    expected_stderr = f"controlled{os.linesep}".encode("utf-8")
    nonzero["expected_returncode"] = 23
    nonzero["expected_stderr_hex"] = expected_stderr.hex()
    nonzero["assertion_passed"] = (
        nonzero["returncode"] == 23
        and nonzero["stderr"]["hex"] == expected_stderr.hex()
    )
    results.append(nonzero)

    timeout = helper_process(
        "controlled_timeout",
        [sys.executable, "-X", "utf8", "-c", "import time; time.sleep(30)"],
        ["<current-python>", "-X", "utf8", "-c", "<controlled-sleep-30>"],
        timeout=0.25,
    )
    timeout["assertion_passed"] = (
        timeout["timed_out"]
        and timeout["subprocess_run_terminates_and_waits_for_child"]
        and timeout["duration_seconds"] < 3.0
    )
    results.append(timeout)

    invalid_utf8 = helper_process(
        "controlled_invalid_utf8_output",
        [
            sys.executable,
            "-X",
            "utf8",
            "-c",
            r"import sys; sys.stdout.buffer.write(b'\xff')",
        ],
        ["<current-python>", "-X", "utf8", "-c", "<emit-invalid-utf8>"],
    )
    invalid_utf8["strict_utf8_rejection"] = (
        invalid_utf8["stdout"] is not None
        and invalid_utf8["stdout"]["utf8_decode_error"] is not None
    )
    invalid_utf8["assertion_passed"] = (
        invalid_utf8["returncode"] == 0 and invalid_utf8["strict_utf8_rejection"]
    )
    results.append(invalid_utf8)
    return results


def run_kle_comparisons(root, ascii_cases, ascii_results, kle_root):
    integrity = verify_kle(kle_root)
    kle, tables = load_kle(kle_root)
    by_id = {result["id"]: result for result in ascii_results}
    selected_ids = (
        "known_nudi_word",
        "mapping_token_ka",
        "mapping_token_kaa",
        "mapping_token_na",
    )
    cases = {case["id"]: case for case in ascii_cases}
    comparisons = []
    for test_id in selected_ids:
        case = cases[test_id]
        compare_case = {
            **case,
            "expected_semantic_text": case["expected_semantic_text"],
        }
        comparisons.append(compare_with_kle(compare_case, by_id[test_id], kle, tables))
    return integrity, comparisons


def write_results(path, document):
    try:
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(document, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except OSError as error:
        raise FeasibilityError(f"cannot create external results file: {error}") from error


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--converter-root",
        type=Path,
        help="external directory containing the three pinned ASCII2Unicode files (or set ASCII2UNICODE_ROOT)",
    )
    parser.add_argument(
        "--results",
        required=True,
        type=Path,
        help="new absolute JSON path outside the repository; existing files are never overwritten",
    )
    parser.add_argument(
        "--compare-kle",
        action="store_true",
        help="also compare shared Nudi cases with the pinned KLE reference",
    )
    parser.add_argument(
        "--kle-root",
        type=Path,
        help="verified external KLE directory (or set KLE_ROOT); only used with --compare-kle",
    )
    args = parser.parse_args(argv)

    try:
        results_path = validate_results_path(args.results)
        converter_root = configured_path(
            args.converter_root,
            "ASCII2UNICODE_ROOT",
            "ASCII2Unicode bundle directory",
        )
        if args.kle_root is not None and not args.compare_kle:
            raise FeasibilityError("--kle-root requires --compare-kle")
        kle_root = None
        if args.compare_kle:
            kle_root = configured_path(args.kle_root, "KLE_ROOT", "KLE bundle directory")
        source_integrity = verify_ascii2unicode(converter_root)
    except FeasibilityError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    cases = converter_cases()
    supported_cases = [case for case in cases if case["classification"] == "supported"]
    regression_cases = [case for case in cases if case["classification"] == "regression"]
    supported = [run_converter_case(converter_root, case) for case in supported_cases]
    regression = [run_converter_case(converter_root, case) for case in regression_cases]
    exploratory = run_exploratory(converter_root)
    wrapper = run_wrapper_tests(converter_root)
    required_tests = supported + regression + wrapper
    required_passed = all(test.get("assertion_passed") is True for test in required_tests)

    kle_integrity = None
    comparisons = []
    if args.compare_kle:
        try:
            kle_integrity, comparisons = run_kle_comparisons(
                converter_root,
                cases,
                supported + regression,
                kle_root,
            )
        except (FeasibilityError, OSError, ValueError) as error:
            print(f"error: KLE comparison failed verification or execution: {error}", file=sys.stderr)
            return 2

    summary = {
        "supported": {
            "passed": sum(test.get("assertion_passed") is True for test in supported),
            "total": len(supported),
        },
        "regression": {
            "passed": sum(test.get("assertion_passed") is True for test in regression),
            "total": len(regression),
        },
        "exploratory": {
            "matched_recorded_behavior": sum(
                test.get("characterization_matches_recorded_behavior") is True
                for test in exploratory
            ),
            "total": len(exploratory),
            "gating": False,
        },
        "wrapper": {
            "passed": sum(test.get("assertion_passed") is True for test in wrapper),
            "total": len(wrapper),
        },
    }
    summary["kle_comparison"] = {
        "enabled": args.compare_kle,
        "agreements": sum(item["converters_agree"] for item in comparisons),
        "total": len(comparisons),
    }
    summary["all_required_assertions_passed"] = required_passed
    document = {
        "schema_version": 1,
        "converter": {
            "identity": "ASCII2Unicode knconverter",
            "upstream_repository": UPSTREAM_REPOSITORY,
            "pinned_revision": PINNED_REVISION,
            "license": "GPL-3.0-or-later",
        },
        "source_integrity": {
            "status": "verified",
            "files": source_integrity,
            "external_manifest_used_as_trust_anchor": False,
        },
        "runtime": {
            "python_version": platform.python_version(),
            "operating_system": platform.system(),
            "operating_system_release": platform.release(),
            "execution_timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            "python_interpreter": Path(sys.executable).name,
            "platform_stdout_line_ending": repr(os.linesep),
            "subprocess": {
                "interpreter": "current running Python",
                "arguments": ["-X", "utf8", "<ASCII2UNICODE_ROOT>/knconverter"],
                "shell": False,
                "timeout_seconds": PROCESS_TIMEOUT_SECONDS,
                "input_encoding": "strict CP1252, except explicitly labeled raw-byte characterization",
                "output_encoding": "strict UTF-8",
            },
        },
        "fixtures": {
            "upstream_source_documented_expected_pair": 1,
            "independently_authored_boundaries": 2,
            "converter_mapping_regressions": 3,
            "baraha_origin_fixtures": 0,
            "human_verified_ground_truth": 0,
        },
        "tests": summary,
        "limitations": [
            "Smoke and regression counts are not conversion-accuracy measurements.",
            "Converter-derived mapping cases are regression checks, not independent ground truth.",
            "No separately verified Baraha-origin fixture is available; Baraha-specific coverage is not claimed.",
            "The README documents Linux-only support; successful selected Windows tests do not establish general Windows support.",
            "English CAT is converted to unintended Kannada; mixed English/legacy text is not preserved.",
            "Leading and trailing whitespace is stripped; unknown characters may pass through without diagnostics.",
            "Leading arkavattu can raise IndexError; malformed output can be returned without validation.",
            "The upstream CP1252 decoder can silently discard undefined bytes; wrapper validation is required.",
            "Windows stdout uses CRLF while KLE returns text without a line ending.",
            "KLE agreement is not independent accuracy evidence.",
        ],
        "all_required_assertions_passed": required_passed,
        "exploratory_characterizations_are_non_gating": True,
        "tests_detail": {
            "supported": supported,
            "regression": regression,
            "exploratory": exploratory,
            "wrapper": wrapper,
        },
        "kle_comparison": {
            "enabled": args.compare_kle,
            "integrity": kle_integrity,
            "results": comparisons,
        },
    }
    try:
        write_results(results_path, document)
    except FeasibilityError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"Raw results written outside the repository: {results_path}")
    return 0 if required_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
