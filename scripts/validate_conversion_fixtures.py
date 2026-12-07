#!/usr/bin/env python3
"""Validate the project-owned Conversion Engine fixture manifest."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any


ENCODING_IDS = {"nudi", "baraha", "akruti", "shree-lipi", "nudi-b", "kan-eng"}
BYTE_CODECS = {"cp1252"}
CATEGORIES = {
    "independently_verified_legacy",
    "upstream_reference_regression",
    "upstream_source_regression",
    "user_supplied_regression",
    "project_authored_synthetic_edge",
    "clean_unicode_preservation",
    "english_preservation",
    "mixed_content_preservation",
    "malformed_or_unsupported",
}
EXPECTED_STATUSES = {"specified", "pending_review", "not_specified", "not_included"}
HUMAN_STATUSES = {"pending", "not_required", "verified"}
VERIFICATION_STATUSES = {"pending", "source_claim_only", "not_required", "human_verified"}
SOURCE_TYPES = {"project_authored", "user_supplied", "upstream_reference", "upstream_source", "independent_source"}
EXECUTION_STATUSES = {"runnable", "requires_owner_approval", "reference_only"}
REGISTRY_STATUSES = {"pinned_reference_layout", "alias_only_origin_unverified"}
ROUTES = {
    "external_reference_only",
    "preserve_verbatim",
    "candidate_pending_review",
    "preserve_known_spans_and_review_legacy",
    "reject_invalid_bytes",
    "preserve_verbatim_and_flag_validation",
    "manual_review_for_unmapped_input",
    "manual_review_without_conversion",
}
FAILURE_BEHAVIORS = {"not_applicable", "manual_review", "reject_input"}
OUTPUT_PROVENANCE_TYPES = {
    "not_included",
    "user_supplied_expected_pair",
    "upstream_source_documented",
    "contract_identity",
    "not_specified",
    "independent_human_verified",
}
TOP_LEVEL_KEYS = {"schema_version", "byte_codec", "encoding_registry", "fixtures"}
FIXTURE_KEYS = {
    "id",
    "category",
    "execution_status",
    "canonical_encoding",
    "original_font_name",
    "input",
    "expected_unicode_text",
    "expected_behavior",
    "source",
    "encoding_provenance",
    "expected_output_provenance",
    "verification_status",
    "human_verification",
    "accuracy_evaluation_eligible",
    "notes",
}
INPUT_KEYS = {"raw_legacy_text", "raw_bytes_hex", "raw_unicode_text", "raw_english_text", "spans"}
SOURCE_KEYS = {
    "type",
    "url",
    "pinned_revision",
    "locator",
    "claimed_status",
    "license_or_redistribution_status",
}
SPAN_KEYS = {"kind", "raw_text", "raw_bytes_hex", "encoding_id", "original_font_name", "skip_conversion"}
REVIEW_RECORD_KEYS = {
    "reviewer",
    "date",
    "scope",
    "source_locator",
    "encoding_origin_evidence",
    "linguistic_review",
    "uncertainty",
    "rights_status",
    "adjudication",
}
HEX_RE = re.compile(r"(?:[0-9a-fA-F]{2})*")
ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
REVISION_RE = re.compile(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})")


def _is_text(value: Any) -> bool:
    return isinstance(value, str)


def _is_choice(value: Any, choices: set[str]) -> bool:
    return isinstance(value, str) and value in choices


def _validate_bytes(
    text: Any,
    byte_hex: Any,
    codec: Any,
    expected_route: Any,
    label: str,
    errors: list[str],
) -> None:
    if byte_hex is not None:
        if not isinstance(byte_hex, str) or not HEX_RE.fullmatch(byte_hex):
            errors.append(f"{label}: raw_bytes_hex must be an even-length hexadecimal string")
            return
        if not _is_choice(codec, BYTE_CODECS):
            errors.append(f"{label}: byte codec is unsupported")
            return
        raw_bytes = bytes.fromhex(byte_hex)
        try:
            raw_bytes.decode(codec, errors="strict")
        except UnicodeDecodeError:
            if expected_route != "reject_invalid_bytes":
                errors.append(f"{label}: bytes are not strictly decodable as {codec}")
            return
        if expected_route == "reject_invalid_bytes":
            errors.append(f"{label}: reject_invalid_bytes requires an invalid byte sequence")
        if text is not None:
            if not isinstance(text, str):
                errors.append(f"{label}: raw text paired with bytes must be a string")
                return
            try:
                encoded = text.encode(codec, errors="strict").hex()
            except UnicodeEncodeError:
                errors.append(f"{label}: raw legacy text is not strictly encodable as {codec}")
                return
            if encoded.lower() != byte_hex.lower():
                errors.append(f"{label}: {codec.upper()} bytes do not match raw legacy text")
    elif text is not None:
        errors.append(f"{label}: raw legacy text requires its original byte representation")


def validate_manifest(document: Any, *, allow_offline_sources: bool = False) -> list[str]:
    errors: list[str] = []
    if not isinstance(document, dict):
        return ["manifest must be a JSON object"]
    if set(document) != TOP_LEVEL_KEYS:
        errors.append(f"manifest keys must be {sorted(TOP_LEVEL_KEYS)}")
    if type(document.get("schema_version")) is not int or document["schema_version"] != 1:
        errors.append("schema_version must equal 1")
    byte_codec = document.get("byte_codec")
    if not _is_choice(byte_codec, BYTE_CODECS):
        errors.append("byte_codec must be a supported codec: cp1252")

    registry = document.get("encoding_registry")
    registry_ids: set[str] = set()
    if not isinstance(registry, list):
        errors.append("encoding_registry must be a list")
    else:
        for index, entry in enumerate(registry):
            label = f"encoding_registry[{index}]"
            if not isinstance(entry, dict):
                errors.append(f"{label} must be an object")
                continue
            encoding_id = entry.get("id")
            if not _is_choice(encoding_id, ENCODING_IDS):
                errors.append(f"{label}.id is unsupported")
            elif encoding_id in registry_ids:
                errors.append(f"{label}.id is duplicated")
            else:
                registry_ids.add(encoding_id)
            if not _is_choice(entry.get("status"), REGISTRY_STATUSES) or not isinstance(entry.get("evidence"), str):
                errors.append(f"{label} must record status and evidence")
            if not isinstance(entry.get("aliases"), list) or not all(
                _is_choice(alias, ENCODING_IDS) for alias in entry.get("aliases", [])
            ):
                errors.append(f"{label}.aliases must contain only known encoding identifiers")
            elif len(set(entry["aliases"])) != len(entry["aliases"]):
                errors.append(f"{label}.aliases cannot contain duplicates")
    if registry_ids != ENCODING_IDS:
        errors.append("encoding_registry must list every supported identifier exactly once")

    fixtures = document.get("fixtures")
    if not isinstance(fixtures, list):
        return errors + ["fixtures must be a list"]
    seen_ids: set[str] = set()
    for index, fixture in enumerate(fixtures):
        label = f"fixtures[{index}]"
        if not isinstance(fixture, dict):
            errors.append(f"{label} must be an object")
            continue
        if set(fixture) != FIXTURE_KEYS:
            errors.append(f"{label} keys must be {sorted(FIXTURE_KEYS)}")

        fixture_id = fixture.get("id")
        if not isinstance(fixture_id, str) or not ID_RE.fullmatch(fixture_id):
            errors.append(f"{label}.id must be a unique kebab-case identifier")
        elif fixture_id in seen_ids:
            errors.append(f"{label}.id is duplicated: {fixture_id}")
        else:
            seen_ids.add(fixture_id)

        category = fixture.get("category")
        if not _is_choice(category, CATEGORIES):
            errors.append(f"{label}.category is unsupported")
        if not _is_choice(fixture.get("execution_status"), EXECUTION_STATUSES):
            errors.append(f"{label}.execution_status is unsupported")
        encoding = fixture.get("canonical_encoding")
        if encoding is not None and not _is_choice(encoding, ENCODING_IDS):
            errors.append(f"{label}.canonical_encoding is unsupported")
        if fixture.get("original_font_name") is not None and not _is_text(fixture["original_font_name"]):
            errors.append(f"{label}.original_font_name must be a string or null")

        input_data = fixture.get("input")
        if not isinstance(input_data, dict) or set(input_data) != INPUT_KEYS:
            errors.append(f"{label}.input must contain exactly {sorted(INPUT_KEYS)}")
            input_data = {}
        else:
            for key in ("raw_legacy_text", "raw_unicode_text", "raw_english_text"):
                if input_data[key] is not None and not _is_text(input_data[key]):
                    errors.append(f"{label}.input.{key} must be a string or null")
            behavior_data = fixture.get("expected_behavior")
            expected_route = behavior_data.get("route") if isinstance(behavior_data, dict) else None
            _validate_bytes(
                input_data["raw_legacy_text"],
                input_data["raw_bytes_hex"],
                byte_codec,
                expected_route,
                f"{label}.input",
                errors,
            )
            top_level_modes = []
            if input_data["raw_legacy_text"] is not None or input_data["raw_bytes_hex"] is not None:
                top_level_modes.append("legacy")
            if input_data["raw_unicode_text"] is not None:
                top_level_modes.append("unicode")
            if input_data["raw_english_text"] is not None:
                top_level_modes.append("english")
            if len(top_level_modes) > 1:
                errors.append(f"{label}.input: use ordered spans for mixed content")
            spans = input_data["spans"]
            if not isinstance(spans, list):
                errors.append(f"{label}.input.spans must be a list")
                spans = []
            for span_index, span in enumerate(spans):
                span_label = f"{label}.input.spans[{span_index}]"
                if not isinstance(span, dict) or set(span) != SPAN_KEYS:
                    errors.append(f"{span_label} must contain exactly {sorted(SPAN_KEYS)}")
                    continue
                if not _is_choice(span.get("kind"), {"legacy", "unicode", "english"}):
                    errors.append(f"{span_label}.kind is unsupported")
                if not _is_text(span.get("raw_text")):
                    errors.append(f"{span_label}.raw_text must be a string")
                if span.get("kind") == "legacy":
                    if not _is_choice(span.get("encoding_id"), ENCODING_IDS):
                        errors.append(f"{span_label}.encoding_id is unsupported")
                    _validate_bytes(
                        span.get("raw_text"),
                        span.get("raw_bytes_hex"),
                        byte_codec,
                        expected_route,
                        span_label,
                        errors,
                    )
                elif span.get("raw_bytes_hex") is not None or span.get("encoding_id") is not None:
                    errors.append(f"{span_label}: non-legacy spans cannot declare legacy bytes or encoding")
                if span.get("original_font_name") is not None and not _is_text(span["original_font_name"]):
                    errors.append(f"{span_label}.original_font_name must be a string or null")
                if not isinstance(span.get("skip_conversion"), bool):
                    errors.append(f"{span_label}.skip_conversion must be boolean")
            has_input = any(
                input_data[key] is not None
                for key in ("raw_legacy_text", "raw_bytes_hex", "raw_unicode_text", "raw_english_text")
            ) or bool(spans)
            if fixture.get("execution_status") in {"runnable", "requires_owner_approval"} and not has_input:
                errors.append(f"{label}: executable fixtures require an input representation")
            if fixture.get("execution_status") == "reference_only" and has_input:
                errors.append(f"{label}: reference-only fixtures must not copy source input")
            if spans and top_level_modes:
                errors.append(f"{label}.input: do not combine top-level text and ordered spans")

        expected = fixture.get("expected_unicode_text")
        if not isinstance(expected, dict) or set(expected) != {"status", "value"}:
            errors.append(f"{label}.expected_unicode_text must contain status and value")
            expected = {}
        status = expected.get("status")
        value = expected.get("value")
        if not _is_choice(status, EXPECTED_STATUSES):
            errors.append(f"{label}.expected_unicode_text.status is unsupported")
        elif status in {"specified", "pending_review"} and not _is_text(value):
            errors.append(f"{label}: {status} expected output must be a string, including empty strings")
        elif status in {"not_specified", "not_included"} and value is not None:
            errors.append(f"{label}: {status} expected output must have a null value")

        behavior = fixture.get("expected_behavior")
        if not isinstance(behavior, dict) or set(behavior) != {"route", "conversion_failure", "diagnostics"}:
            errors.append(f"{label}.expected_behavior must contain route, conversion_failure, diagnostics")
        else:
            if not _is_choice(behavior.get("route"), ROUTES):
                errors.append(f"{label}.expected_behavior.route is unsupported")
            if not _is_choice(behavior.get("conversion_failure"), FAILURE_BEHAVIORS):
                errors.append(f"{label}.expected_behavior.conversion_failure is unsupported")
            if not isinstance(behavior.get("diagnostics"), list) or not all(
                isinstance(item, str) for item in behavior.get("diagnostics", [])
            ):
                errors.append(f"{label}.expected_behavior.diagnostics must be a list of strings")
            if behavior.get("route") == "reject_invalid_bytes" and behavior.get("conversion_failure") != "reject_input":
                errors.append(f"{label}: rejecting invalid bytes must specify reject_input")
            if behavior.get("conversion_failure") == "reject_input" and behavior.get("route") != "reject_invalid_bytes":
                errors.append(f"{label}: reject_input failure behavior requires reject_invalid_bytes routing")
            if behavior.get("route") == "reject_invalid_bytes" and (
                not isinstance(input_data, dict) or input_data.get("raw_bytes_hex") is None
            ):
                errors.append(f"{label}: rejecting invalid bytes requires a raw byte representation")
            if behavior.get("route") == "external_reference_only" and (
                fixture.get("execution_status") != "reference_only" or status != "not_included"
            ):
                errors.append(f"{label}: external-reference routing requires a reference-only fixture")
            if _is_choice(behavior.get("route"), {"preserve_verbatim", "preserve_verbatim_and_flag_validation"}) and (
                status == "specified" and isinstance(input_data, dict)
            ):
                exact_inputs = [
                    input_data[key]
                    for key in ("raw_legacy_text", "raw_unicode_text", "raw_english_text")
                    if input_data.get(key) is not None
                ]
                if not input_data.get("spans") and len(exact_inputs) == 1 and value != exact_inputs[0]:
                    errors.append(f"{label}: verbatim-preservation output must exactly match its input")

        source = fixture.get("source")
        offline = (
            allow_offline_sources and isinstance(source, dict)
            and set(source) == SOURCE_KEYS | {"artifact_sha256"}
            and source.get("type") == "independent_source"
        )
        if not isinstance(source, dict) or (set(source) != SOURCE_KEYS and not offline):
            errors.append(f"{label}.source must contain exactly {sorted(SOURCE_KEYS)}")
            source = {}
        source_type = source.get("type")
        if not _is_choice(source_type, SOURCE_TYPES):
            errors.append(f"{label}.source.type is unsupported")
        if not _is_text(source.get("locator")) or not source.get("locator"):
            errors.append(f"{label}.source.locator is required")
        if not _is_text(source.get("license_or_redistribution_status")):
            errors.append(f"{label}.source.license_or_redistribution_status is required")
        for key in ("url", "pinned_revision", "claimed_status"):
            if source.get(key) is not None and not _is_text(source[key]):
                errors.append(f"{label}.source.{key} must be a string or null")
        if offline:
            digest = source["artifact_sha256"]
            if (
                source.get("url") is not None or source.get("pinned_revision") is not None
                or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
            ):
                errors.append(f"{label}: offline source requires artifact SHA-256 and null URL and revision")
        elif _is_choice(source_type, {"upstream_reference", "upstream_source", "independent_source"}):
            source_url = source.get("url")
            revision = source.get("pinned_revision")
            if not _is_text(source_url) or not source_url or not _is_text(revision) or not revision:
                errors.append(f"{label}: source-derived fixtures require a source URL and pinned revision")
            elif not REVISION_RE.fullmatch(revision):
                errors.append(f"{label}: source revision must be a full Git object ID")
            elif source_type in {"upstream_reference", "upstream_source"} and revision not in source_url:
                errors.append(f"{label}: upstream source URL must identify its pinned revision")
        if source_type == "upstream_reference" and (
            category != "upstream_reference_regression" or fixture.get("execution_status") != "reference_only"
        ):
            errors.append(f"{label}: upstream sources must remain reference-only regression records")
        if source_type == "upstream_source":
            if category != "upstream_source_regression":
                errors.append(f"{label}: upstream source data require the upstream_source_regression category")
            if fixture.get("execution_status") not in {"requires_owner_approval", "runnable"}:
                errors.append(f"{label}: upstream source regression status is unsupported")
            if (
                fixture.get("execution_status") == "requires_owner_approval"
                and source.get("claimed_status") != "source_documented"
            ):
                errors.append(f"{label}: approval-pending upstream regression must retain source_documented status")
            if (
                fixture.get("execution_status") == "runnable"
                and source.get("claimed_status") != "owner_approved_for_regression"
            ):
                errors.append(f"{label}: runnable upstream regression requires recorded owner approval")
        if source_type == "project_authored" and (source.get("url") or source.get("pinned_revision")):
            errors.append(f"{label}: project-authored fixtures cannot claim an external source")

        for key in ("encoding_provenance", "expected_output_provenance"):
            provenance = fixture.get(key)
            if not isinstance(provenance, dict) or set(provenance) != {"type", "details"}:
                errors.append(f"{label}.{key} must contain type and details")
            elif not _is_text(provenance.get("type")) or not _is_text(provenance.get("details")):
                errors.append(f"{label}.{key} values must be strings")

        verification = fixture.get("verification_status")
        if not _is_choice(verification, VERIFICATION_STATUSES):
            errors.append(f"{label}.verification_status is unsupported")
        human = fixture.get("human_verification")
        if not isinstance(human, dict) or set(human) != {"status", "record"}:
            errors.append(f"{label}.human_verification must contain status and record")
            human = {}
        human_status = human.get("status")
        if not _is_choice(human_status, HUMAN_STATUSES):
            errors.append(f"{label}.human_verification.status is unsupported")
        if human_status == "verified":
            record = human.get("record")
            if (
                not isinstance(record, dict)
                or set(record) != REVIEW_RECORD_KEYS
                or any(
                    not _is_text(record.get(key)) or not record.get(key).strip()
                    for key in REVIEW_RECORD_KEYS - {"adjudication"}
                )
                or (record.get("adjudication") is not None and not _is_text(record.get("adjudication")))
            ):
                errors.append(f"{label}: verified fixtures require a complete human review record")
            elif not re.fullmatch(r"\d{4}-\d{2}-\d{2}", record["date"]):
                errors.append(f"{label}: human review date must use YYYY-MM-DD")
            else:
                try:
                    date.fromisoformat(record["date"])
                except ValueError:
                    errors.append(f"{label}: human review date must use YYYY-MM-DD")
            if verification != "human_verified":
                errors.append(f"{label}: verified human review must agree with verification_status")
        elif human.get("record") is not None:
            errors.append(f"{label}: unverified fixtures cannot include a human verification record")

        output_provenance = fixture.get("expected_output_provenance")
        output_provenance_type = (
            output_provenance.get("type") if isinstance(output_provenance, dict) else None
        )
        if not isinstance(fixture.get("accuracy_evaluation_eligible"), bool):
            errors.append(f"{label}.accuracy_evaluation_eligible must be boolean")
        elif fixture["accuracy_evaluation_eligible"] and (
            category != "independently_verified_legacy"
            or human_status != "verified"
            or expected.get("status") != "specified"
            or source.get("license_or_redistribution_status") != "cleared"
            or source_type != "independent_source"
            or output_provenance_type != "independent_human_verified"
            or not isinstance(human.get("record"), dict)
            or human.get("record", {}).get("rights_status") != "cleared"
        ):
            errors.append(f"{label}: accuracy eligibility requires independently verified, rights-cleared ground truth")
        if category == "independently_verified_legacy" and (
            human_status != "verified"
            or verification != "human_verified"
            or source_type != "independent_source"
            or expected.get("status") != "specified"
        ):
            errors.append(f"{label}: independently verified category requires an actual human review record")
        if status == "pending_review" and (verification != "pending" or fixture.get("accuracy_evaluation_eligible")):
            errors.append(f"{label}: pending expected output cannot be verified or accuracy-eligible")
        if category == "upstream_reference_regression" and (
            expected.get("status") != "not_included" or fixture.get("accuracy_evaluation_eligible") is not False
        ):
            errors.append(f"{label}: upstream references must omit expected text and be ineligible for accuracy evaluation")
        if category == "upstream_source_regression" and (
            source_type != "upstream_source"
            or output_provenance_type != "upstream_source_documented"
            or expected.get("status") != "specified"
            or fixture.get("accuracy_evaluation_eligible") is not False
        ):
            errors.append(f"{label}: upstream source regressions require documented output and remain accuracy-ineligible")

        if not _is_text(fixture.get("notes")):
            errors.append(f"{label}.notes must be a string")
        if isinstance(output_provenance, dict) and not _is_choice(
            output_provenance.get("type"), OUTPUT_PROVENANCE_TYPES
        ):
            errors.append(f"{label}.expected_output_provenance.type is unsupported")
    return errors


def summarize(document: dict[str, Any]) -> list[str]:
    fixtures = document["fixtures"]
    categories = Counter(fixture["category"] for fixture in fixtures)
    executions = Counter(fixture["execution_status"] for fixture in fixtures)
    encodings = Counter()
    for fixture in fixtures:
        if fixture.get("canonical_encoding"):
            encodings[fixture["canonical_encoding"]] += 1
        for span in fixture.get("input", {}).get("spans", []):
            if span.get("encoding_id"):
                encodings[span["encoding_id"]] += 1
    category_text = ", ".join(f"{key}={categories[key]}" for key in sorted(categories)) or "none"
    encoding_text = ", ".join(f"{key}={encodings[key]}" for key in sorted(encodings)) or "none"
    eligible = sum(fixture["accuracy_evaluation_eligible"] for fixture in fixtures)
    pending = sum(fixture["human_verification"]["status"] == "pending" for fixture in fixtures)
    return [
        f"Validated {len(fixtures)} fixtures (schema v{document['schema_version']}).",
        f"Categories: {category_text}",
        "Execution status: " + ", ".join(f"{key}={executions[key]}" for key in sorted(executions)),
        f"Encoding-associated records/spans: {encoding_text}",
        f"Human review pending: {pending}; accuracy-evaluation eligible: {eligible}.",
    ]


def main() -> int:
    default_manifest = Path(__file__).resolve().parents[1] / "data" / "manifests" / "conversion_fixtures.json"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=default_manifest, help="Fixture manifest JSON path")
    args = parser.parse_args()
    try:
        document = json.loads(args.manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"ERROR: cannot read fixture manifest: {exc}", file=sys.stderr)
        return 2
    errors = validate_manifest(document)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    for line in summarize(document):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
