"""Evaluate admitted, independently reviewed legacy spans using a local evidence register."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.benchmark_conversion_engine import (
    DEFAULT_MANIFEST, MAX_EDIT_CELLS, MAX_RECORDS, MAX_RUN_EDIT_CELLS, MAX_TEXT, _rate, edit_distance,
)
from scripts.evaluation_inputs import digest_file, local_path, nonblank, read_object, require_keys, require_sha256
from scripts.validate_conversion_fixtures import validate_manifest

PARTITIONS = ("development", "calibration", "held_out")
MIN_LAYOUT = 5
MIN_RELIABILITY = 20
REFERENCE_FIELDS = (
    "fixture_id", "document_family", "partition", "artifact", "artifact_sha256", "source_locator",
    "source_revision", "legacy_sha256", "reference_sha256", "source_authorization", "review_authorization",
)


def _utf8_digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verify_register(manifest, register, directory):
    """Strengthen manifest admission with local artifact and aligned-span evidence."""
    if validate_manifest(manifest, allow_offline_sources=True):
        raise ValueError("manifest did not pass the existing fixture validator")
    require_keys(register, ("version", "records"))
    if type(register["version"]) is not int or register["version"] != 1 or not isinstance(register["records"], list):
        raise ValueError("unsupported companion register version or record collection")
    fixtures = manifest["fixtures"]
    if len(fixtures) > MAX_RECORDS or len(register["records"]) > MAX_RECORDS:
        raise ValueError("inventory exceeds the record limit")
    admitted = {
        item["id"]: item for item in fixtures
        if item["execution_status"] == "runnable" and item["accuracy_evaluation_eligible"]
    }
    base = local_path(directory)
    result = {}
    artifacts = {}
    source_groups = {}
    seen_spans = set()
    family_partitions = {}
    for row in register["records"]:
        require_keys(row, REFERENCE_FIELDS)
        if not all(nonblank(row[key]) for key in REFERENCE_FIELDS if key != "source_revision"):
            raise ValueError("companion evidence values must be nonblank strings")
        fid = row["fixture_id"]
        if fid not in admitted or fid in result:
            raise ValueError("companion record is duplicate or lacks independent manifest admission")
        item = admitted[fid]
        inp = item["input"]
        legacy = inp["raw_bytes_hex"]
        reference = item["expected_unicode_text"]["value"]
        if (
            inp["spans"] or not legacy or inp["raw_unicode_text"] is not None or inp["raw_english_text"] is not None
            or len(legacy) > 2 * MAX_TEXT or not isinstance(reference, str) or len(reference) > MAX_TEXT
        ):
            raise ValueError("independent evaluation requires one bounded, aligned legacy span")
        source = item["source"]
        review = item["human_verification"]["record"]
        if (
            row["source_locator"] != source["locator"] or row["source_locator"] != review["source_locator"]
            or row["source_revision"] != source["pinned_revision"]
            or require_sha256(row["legacy_sha256"]) != hashlib.sha256(bytes.fromhex(legacy)).hexdigest()
            or require_sha256(row["reference_sha256"]) != _utf8_digest(reference)
        ):
            raise ValueError("registered span or reference does not match reviewed manifest provenance")
        path = Path(row["artifact"])
        if path.is_absolute() or path.drive or ".." in path.parts:
            raise ValueError("artifact path must be relative to the private evidence directory")
        path = local_path(base / path)
        if not path.is_relative_to(base):
            raise ValueError("artifact escaped the private evidence directory")
        if path not in artifacts:
            artifacts[path] = digest_file(path)
        digest = require_sha256(row["artifact_sha256"])
        if digest != artifacts[path]:
            raise ValueError("source artifact digest mismatch")
        if "artifact_sha256" in source and source["artifact_sha256"] != digest:
            raise ValueError("offline artifact does not match the reviewed manifest identity")
        partition, family = row["partition"], row["document_family"]
        if partition not in PARTITIONS or family_partitions.setdefault(family, partition) != partition:
            raise ValueError("document-family partition leakage or unknown partition")
        keys = [("artifact", digest)]
        if source["url"] is not None:
            keys.append(("source", source["url"], source["pinned_revision"]))
        for key in keys:
            if source_groups.setdefault(key, family) != family:
                raise ValueError("one source artifact or revision cannot be split across families")
        span = (digest, row["source_locator"])
        if span in seen_spans:
            raise ValueError("duplicate source span would inflate the denominator")
        seen_spans.add(span)
        result[fid] = (item, row)
    if result.keys() != admitted.keys():
        raise ValueError("every independently eligible fixture requires a companion record")
    return result


def observations(admitted, predictions):
    require_keys(predictions, ("source_revision", "configuration", "backends", "records"))
    supplied = predictions["records"]
    if (
        not nonblank(predictions["source_revision"]) or not isinstance(predictions["configuration"], dict)
        or not isinstance(predictions["backends"], list) or not isinstance(supplied, list)
        or len(supplied) > MAX_RECORDS
    ):
        raise ValueError("invalid prediction metadata or record limit")
    by_id = {}
    for prediction in supplied:
        require_keys(
            prediction, ("fixture_id", "selected_text"),
            ("candidate_count", "manual_review", "preservation_correct", "accepted", "acceptance_evidence", "acceptance_kind",
             "heuristic_score", "probability"),
        )
        fid = prediction["fixture_id"]
        if not isinstance(fid, str) or fid not in admitted or fid in by_id:
            raise ValueError("unknown, duplicate or ineligible prediction")
        text = prediction["selected_text"]
        if text is not None and (not isinstance(text, str) or len(text) > MAX_TEXT):
            raise ValueError("selected text must be bounded text or null")
        for flag in ("manual_review", "preservation_correct", "accepted"):
            if flag in prediction and type(prediction[flag]) is not bool:
                raise ValueError("optional outcome flags require actual booleans")
        if "candidate_count" in prediction:
            count = prediction["candidate_count"]
            if type(count) is not int or not 0 <= count <= 256 or (text is not None and count == 0):
                raise ValueError("invalid candidate count")
        if "accepted" in prediction:
            if (
                text is None or not nonblank(prediction.get("acceptance_evidence"))
                or prediction.get("acceptance_kind") not in ("manual", "automatic")
            ):
                raise ValueError("acceptance requires selected output, decision mode and actual evidence")
        elif "acceptance_evidence" in prediction or "acceptance_kind" in prediction:
            raise ValueError("acceptance evidence requires an observed decision")
        for key in ("heuristic_score", "probability"):
            if key in prediction and (
                text is None or type(prediction[key]) not in (float, int)
                or not 0 <= prediction[key] <= 1
            ):
                raise ValueError("scores require a selected output and a value in [0, 1]")
        by_id[fid] = prediction
    return [
        {"fixture_id": fid, "reference": item["expected_unicode_text"]["value"],
         "layout": item["canonical_encoding"], "family": evidence["document_family"],
         "partition": evidence["partition"], "prediction": by_id.get(fid)}
        for fid, (item, evidence) in sorted(admitted.items())
    ]


def _distance_rate(selected, tokens, budget):
    edits = units = excluded = 0
    for prediction, reference in selected:
        left, right = (prediction.split(), reference.split()) if tokens else (prediction, reference)
        cells = len(left) * len(right)
        if not right or cells > min(MAX_EDIT_CELLS, budget[0]):
            excluded += 1
            continue
        edits += edit_distance(left, right)
        units += len(right)
        budget[0] -= cells
    return _rate(edits, units) | {"excluded_selected": excluded}


def summarize(rows, budget=None):
    if budget is None:
        budget = ([MAX_RUN_EDIT_CELLS], [MAX_RUN_EDIT_CELLS])
    observed = [r["prediction"] for r in rows if r["prediction"] is not None]
    selected = [(r["prediction"]["selected_text"], r["reference"]) for r in rows
                if r["prediction"] is not None and r["prediction"]["selected_text"] is not None]
    raw = sum(a == b for a, b in selected)
    nfc = sum(unicodedata.normalize("NFC", a) == unicodedata.normalize("NFC", b) for a, b in selected)
    accepted = [r for r in rows if r["prediction"] is not None and r["prediction"].get("accepted") is True]
    automatic = [r for r in accepted if r["prediction"].get("acceptance_kind") == "automatic"]
    def observed_flag(key):
        values = [bool(p[key]) for p in observed if key in p]
        return _rate(sum(values), len(values))
    return {
        "raw_exact_selected": _rate(raw, len(selected)),
        "nfc_exact_selected": _rate(nfc, len(selected)),
        "cer": _distance_rate(selected, False, budget[0]),
        "wer": _distance_rate(selected, True, budget[1]),
        "correct_recovery_coverage": _rate(raw, len(rows)),
        "selection_coverage": _rate(len(selected), len(rows)),
        "missing_prediction": _rate(len(rows) - len(observed), len(rows)),
        "abstention_observed": _rate(len(observed) - len(selected), len(observed)),
        "candidate_coverage_observed": observed_flag("candidate_count"),
        "manual_review_observed": observed_flag("manual_review"),
        "preservation_observed": observed_flag("preservation_correct"),
        "wrong_selection_observed": _rate(len(selected) - raw, len(observed)),
        "wrong_acceptance_conditional": _rate(
            sum(r["prediction"]["selected_text"] != r["reference"] for r in accepted), len(accepted)
        ),
        "wrong_automatic_acceptance_conditional": _rate(
            sum(r["prediction"]["selected_text"] != r["reference"] for r in automatic), len(automatic)
        ),
        "acceptance_decision_coverage": _rate(sum("accepted" in p for p in observed), len(rows)),
    }


def _risk(rows, thresholds):
    scored = [r for r in rows if r["prediction"] is not None and "heuristic_score" in r["prediction"]]
    return [
        {"threshold": threshold, "scored": len(scored),
         "coverage": _rate(len(kept), len(rows)),
         "wrong_selection_conditional": _rate(
             sum(r["reference"] != r["prediction"]["selected_text"] for r in kept), len(kept)
         )}
        for threshold in thresholds
        for kept in ([r for r in scored if r["prediction"]["heuristic_score"] >= threshold],)
    ]


def calibration(rows, configuration):
    """Summarize a fixed threshold grid and externally fitted held-out probabilities."""
    thresholds = configuration.get("threshold_grid", [0.5, 0.72, 0.85, 0.95])
    if (
        not isinstance(thresholds, list) or not 1 <= len(thresholds) <= 16
        or any(type(value) not in (float, int) or not 0 <= value <= 1 for value in thresholds)
        or thresholds != sorted(set(thresholds))
    ):
        raise ValueError("use a bounded, strictly increasing threshold grid in [0,1]")
    groups = {partition: [r for r in rows if r["partition"] == partition] for partition in PARTITIONS}
    families = {partition: {r["family"] for r in group} for partition, group in groups.items()}
    if sum(map(len, families.values())) != len(set.union(*families.values())):
        raise ValueError("document-family leakage across evaluation partitions")
    model = configuration.get("probability_model")
    if model is not None:
        require_keys(model, ("id", "fit_families"))
        fit = model["fit_families"]
        if (
            not nonblank(model["id"]) or not isinstance(fit, list) or not fit
            or any(not nonblank(name) for name in fit)
            or len(fit) != len(set(fit)) or not set(fit) <= families["calibration"]
        ):
            raise ValueError("probability model must declare only calibration training families")
    probabilities = []
    for row in rows:
        p = row["prediction"]
        if p is not None and "probability" in p:
            if model is None or row["partition"] != "held_out":
                raise ValueError("probabilities require documented calibration fit and held-out rows")
            probabilities.append((p["probability"], p["selected_text"] == row["reference"]))
    bins = []
    if len(probabilities) >= MIN_RELIABILITY:
        for index in range(10):
            members = [(p, correct) for p, correct in probabilities if min(int(p * 10), 9) == index]
            if members:
                bins.append({"bin": index, "count": len(members),
                             "mean_probability": sum(p for p, _ in members) / len(members),
                             "observed_correct": _rate(sum(y for _, y in members), len(members))})
    return {
        "status": "observed_held_out_reliability" if bins else "insufficient_data",
        "partition_counts": {key: len(value) for key, value in groups.items()},
        "family_counts": {key: len(value) for key, value in families.items()},
        "heuristic_threshold_risk": {key: _risk(value, thresholds) for key, value in groups.items()},
        "held_out_layout_threshold_risk": {
            layout or "unknown": {"eligible": count, "risk": _risk(
                [r for r in groups["held_out"] if r["layout"] == layout], thresholds,
            ) if count >= MIN_LAYOUT else None}
            for layout, count in Counter(r["layout"] for r in groups["held_out"]).items()
        },
        "held_out_probability_count": len(probabilities), "minimum_probability_count": MIN_RELIABILITY,
        "reliability_bins": bins,
        "brier": math.fsum((p - correct) ** 2 for p, correct in probabilities) / len(probabilities) if bins else None,
        "ece": math.fsum(b["count"] * abs(b["mean_probability"] - b["observed_correct"]["value"]) for b in bins)
        / len(probabilities) if bins else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--register", type=Path)
    parser.add_argument("--predictions", type=Path)
    args = parser.parse_args()
    try:
        manifest = read_object(args.manifest)
        admitted = verify_register(
            manifest, read_object(args.register) if args.register else {"version": 1, "records": []},
            args.register.parent if args.register else Path.cwd(),
        )
        predictions = read_object(args.predictions) if args.predictions else {
            "source_revision": "no-predictions", "configuration": {}, "backends": [], "records": [],
        }
        rows = observations(admitted, predictions)
        budget = ([MAX_RUN_EDIT_CELLS], [MAX_RUN_EDIT_CELLS])
        metrics = summarize(rows, budget)
        layouts = Counter(row["layout"] for row in rows)
        print(json.dumps({
            "eligibility": "independent", "eligible_count": len(rows), "metrics": metrics,
            "minimum_layout_count": MIN_LAYOUT,
            "by_layout": {layout or "unknown": {
                "eligible_count": count,
                "metrics": summarize([r for r in rows if r["layout"] == layout], budget) if count >= MIN_LAYOUT else None,
            } for layout, count in sorted(layouts.items(), key=lambda item: item[0] or "")},
            "calibration": calibration(rows, predictions["configuration"]),
            "prediction_provenance": {key: predictions[key] for key in ("source_revision", "configuration", "backends")},
        }, ensure_ascii=True, allow_nan=False, sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"independent evaluation rejected: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
