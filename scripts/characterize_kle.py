"""Real KLE development characterization for the reviewed synthetic control register."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import nullcontext
from dataclasses import asdict, replace
import hashlib
import json
import math
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.converters import CandidateGenerationConfig, ConversionEngine, SpanConversionRequest
from backend.app.converters.kle_adapter import KleAdapter
from backend.app.converters.kle_integrity import verify_bundle
from backend.app.converters.kle_trace import KleTraceConfig, KleTraceSidecar, _matches_authoritative
from backend.app.converters.omission_trace import OmissionTrace, OmissionTraceState
from backend.app.converters.schemas import ConverterRequest, InitializationStatus
from scripts.evaluate_extracted_pdf import TRACE_BATCH_SIZE
from scripts.evaluation_inputs import local_path


_REGISTER_SHA256 = "ac82a665e817b08ad97564dd89fa50ecdaed0e826afc7a04e51e35d0ec8d5a73"
_OBSERVATIONS_SHA256 = "5a8f80ee8405e8aea418ee09e471a665c251419915ab0f8f516c74a9a3a687cd"


def _read_reviewed(path, expected):
    with local_path(path).open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536 or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("only the reviewed development control files are authorized")
    return raw


def _timings_ns(samples):
    values = sorted(samples)
    return {"n": len(values), "median_ms": median(values) / 1e6,
            "p95_ms": values[math.ceil(.95 * len(values)) - 1] / 1e6}


def _timed(func, samples, *args):
    start = perf_counter_ns()
    value = func(*args)
    samples.append(perf_counter_ns() - start)
    return value


def _engine_observation(result):
    generation = result.scoring_result.generation_result
    return {
        "outcome": result.outcome.value, "candidate_count": len(generation.candidates),
        "encoding_hypotheses": [item.encoding.value for item in generation.detection.candidates],
        "advisory_recovery_count": len(result.advisory_candidates),
        "selected": result.selected_text, "preserved": result.preserved_text,
        "review": result.advisory.manual_review_required, "ocr": result.advisory.ocr_recommended,
        "reasons": result.advisory.reasons,
    }


def characterize(root, register, derivative):
    data = json.loads(_read_reviewed(register, _REGISTER_SHA256))
    observations = [json.loads(line) for line in _read_reviewed(
        register.with_name("observations.jsonl"), _OBSERVATIONS_SHA256,
    ).splitlines()]
    prior = {row["id"]: row for row in observations if row["kind"] == "case"}
    cases = data["prior"] + data["fresh"]
    if len(cases) != 38:
        raise ValueError("reviewed control count mismatch")
    integrity, diagnostic_init, baseline_init, traced_init = [], [], [], []
    bundle = _timed(verify_bundle, integrity, root)
    config = KleTraceConfig(derivative)
    _timed(KleTraceSidecar, diagnostic_init, config, bundle)
    baseline = KleAdapter(root)
    traced = KleAdapter(root, trace_config=config)
    if (
        _timed(baseline.initialize, baseline_init).status is not InitializationStatus.READY
        or _timed(traced.initialize, traced_init).status is not InitializationStatus.READY
    ):
        raise ValueError("verified backend initialization failed")
    adapters = {"plain": baseline, "one_shot": traced, "session": traced}
    times = {name: [] for name in adapters}
    results = {}
    for mode, adapter in adapters.items():
        rows = {}
        for offset in range(0, len(cases), TRACE_BATCH_SIZE):
            with (adapter.trace_session() if mode == "session" else nullcontext()):
                for ident, layout, hex_input, *_ in cases[offset:offset + TRACE_BATCH_SIZE]:
                    opts = {"zero_as_anusvara": ident != "K20", "kannada_digits": False}
                    req = ConverterRequest(bytes.fromhex(hex_input).decode("cp1252"), layout, opts)
                    rows[ident] = _timed(adapter.convert, times[mode], req)
        results[mode] = rows

    for ident, layout, raw, _, status in data["invalid"]:
        request = ConverterRequest(raw.encode("ascii").decode("unicode_escape"), layout)
        with traced.trace_session():
            outcome = traced.convert(request)
        if outcome.status.value != status or outcome.omission_trace.state is not OmissionTraceState.UNAVAILABLE:
            raise ValueError("reviewed boundary mismatch: " + ident)

    records = []
    engine_times = {"plain_hinted": [], "traced_hinted": [], "traced_unhinted": []}
    plain_engine = ConversionEngine((baseline,), generation_config=CandidateGenerationConfig(frozenset({baseline.converter_id})))
    trace_engine = ConversionEngine((traced,), generation_config=CandidateGenerationConfig(frozenset({traced.converter_id})))
    for offset in range(0, len(cases), TRACE_BATCH_SIZE):
        with traced.trace_session():
            for ident, layout, hex_input, starts, *_ in cases[offset:offset + TRACE_BATCH_SIZE]:
                first = results["plain"][ident]
                one = results["one_shot"][ident]
                session = results["session"][ident]
                expected = prior[ident]["output"]
                if (
                    replace(session, omission_trace=OmissionTrace()) != first or one != session
                    or session.recovered_text != expected or [event.start for event in session.omission_trace.events] != starts
                    or session.omission_trace.state not in (OmissionTraceState.AVAILABLE_EMPTY, OmissionTraceState.AVAILABLE_EVENTS)
                ):
                    raise ValueError("authoritative or diagnostic parity regression: " + ident)
                raw = first.original_text
                opts = {baseline.converter_id: dict(first.effective_options)}
                hinted = SpanConversionRequest(raw, encoding_hint=layout, converter_options=opts)
                unhinted = SpanConversionRequest(raw, converter_options=opts)
                old = _timed(plain_engine.convert_span, engine_times["plain_hinted"], hinted)
                new = _timed(trace_engine.convert_span, engine_times["traced_hinted"], hinted)
                unhinted_result = _timed(trace_engine.convert_span, engine_times["traced_unhinted"], unhinted)
                records.append({
                    "id": ident, "layout": layout, "input_hex": hex_input,
                    "authoritative": asdict(session), "prior_raw_exact": session.recovered_text == expected,
                    "prior_nfc_equal": unicodedata.normalize("NFC", session.recovered_text) == unicodedata.normalize("NFC", expected),
                    "raw_preserved": session.recovered_text == raw,
                    "plain_hinted": _engine_observation(old), "traced_hinted": _engine_observation(new),
                    "traced_unhinted": _engine_observation(unhinted_result),
                })
    # Measure parity and event checks separately on a bounded diagnostic subset.
    measured = {_matches_authoritative.__code__: [], KleTraceSidecar._validate_events.__code__: []}
    entered = {}
    def profile(frame, event, arg):
        if frame.f_code in measured:
            if event == "call":
                entered[frame] = perf_counter_ns()
            elif event == "return":
                measured[frame.f_code].append(perf_counter_ns() - entered.pop(frame))
    try:
        sys.setprofile(profile)
        with traced.trace_session():
            for ident, layout, data_hex, _, *_ in cases[:8]:
                traced.convert(ConverterRequest(bytes.fromhex(data_hex).decode("cp1252"), layout))
    finally:
        sys.setprofile(None)
    review = Counter()
    for row in records:
        old, new = row["plain_hinted"]["review"], row["traced_hinted"]["review"]
        review["already_required" if old and new else "newly_required" if new else "no_longer_required" if old else "unaffected"] += 1
    return {
        "mode": "reviewed_synthetic_development", "independent_accuracy": None,
        "paired_controls": len(records), "boundary_controls": len(data["invalid"]),
        "ignored_events": sum(len(r["authoritative"]["omission_trace"]["events"]) for r in records),
        "review_load": dict(review), "backend": asdict(traced.initialization_result),
        "timing": {key: _timings_ns(samples) for key, samples in (times | engine_times | {
            "integrity": integrity, "diagnostic_initialization": diagnostic_init,
            "plain_initialization": baseline_init, "traced_initialization": traced_init,
            "parity_check": measured[_matches_authoritative.__code__],
            "event_validation": measured[KleTraceSidecar._validate_events.__code__],
        }).items()},
        "records": records,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kle-root", type=Path, required=True)
    parser.add_argument("--register", type=Path, required=True)
    parser.add_argument("--trace-derivative", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(characterize(args.kle_root, args.register, args.trace_derivative), ensure_ascii=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"characterization failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
