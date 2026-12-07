"""Evaluate caller-extracted PDF spans locally through the existing team handoff."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import nullcontext
from dataclasses import asdict, replace
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.converters.candidate_generator import CandidateGenerationConfig
from backend.app.converters.classification_handoff import ClassifiedPage, ClassifiedSpan, handoff_page
from backend.app.converters.conversion_engine import ConversionEngine, OrderedSpanInput, SpanConversionRequest
from backend.app.converters.kle_adapter import KleAdapter
from backend.app.converters.kle_trace import KleTraceConfig
from backend.app.converters.schemas import InitializationStatus
from scripts.evaluation_inputs import digest_file, local_path, nonblank, read_object, require_keys, require_sha256

MAX_SPANS = 128
MAX_TEXT = 4096
TRACE_BATCH_SIZE = 16
_HEX = re.compile(r"(?:[0-9a-fA-F]{2})*")


def prepare(document):
    """Validate all caller evidence before starting conversion."""
    require_keys(document, ("version", "document_id", "document_sha256", "extraction_provenance", "pages"))
    if type(document["version"]) is not int or document["version"] != 1:
        raise ValueError("unsupported extracted-span version")
    require_sha256(document["document_sha256"])
    if not nonblank(document["document_id"]) or not nonblank(document["extraction_provenance"]):
        raise ValueError("document identity and extraction provenance required")
    pages = document["pages"]
    if not isinstance(pages, list) or not 1 <= len(pages) <= MAX_SPANS:
        raise ValueError("page inventory exceeds the limit or is empty")
    prepared = []
    seen_pages = set()
    total = 0
    for page in pages:
        require_keys(page, ("page_number", "page_class", "spans"))
        number = page["page_number"]
        if type(number) is not int or number < 1 or number in seen_pages:
            raise ValueError("page numbers must be unique positive integers")
        seen_pages.add(number)
        if not isinstance(page["spans"], list) or not nonblank(page["page_class"]):
            raise ValueError("page class and ordered span list required")
        total += len(page["spans"])
        if total > MAX_SPANS:
            raise ValueError("span inventory exceeds the limit")
        spans = []
        for span in page["spans"]:
            require_keys(span, ("span_id", "raw_text", "span_class"), (
                "bbox", "font_metadata", "encoding_hint", "metadata_encoding_hint", "routing_recommendation",
                "classification_metadata", "source_bytes",
            ))
            if (
                not nonblank(span["span_id"]) or not isinstance(span["raw_text"], str)
                or len(span["raw_text"]) > MAX_TEXT or not nonblank(span["span_class"])
            ):
                raise ValueError("invalid span identity, classification or text size")
            # Reject surrogate-only input before serialization. No normalization.
            span["raw_text"].encode("utf-8", errors="strict")
            bbox = span.get("bbox")
            if bbox is not None and (
                not isinstance(bbox, list) or len(bbox) != 4
                or any(type(value) not in (int, float) or abs(value) > 1e9 or not math.isfinite(value) for value in bbox)
            ):
                raise ValueError("invalid bounding box")
            source = span.get("source_bytes")
            if source is not None:
                require_keys(source, ("hex", "provenance"))
                if (
                    not isinstance(source["hex"], str) or len(source["hex"]) > MAX_TEXT * 2
                    or not _HEX.fullmatch(source["hex"]) or not nonblank(source["provenance"])
                ):
                    raise ValueError("invalid source-byte evidence")
            request = SpanConversionRequest(
                raw_text=span["raw_text"], font_metadata=span.get("font_metadata"),
                encoding_hint=span.get("encoding_hint"), metadata_encoding_hint=span.get("metadata_encoding_hint"),
            )
            spans.append(ClassifiedSpan(
                OrderedSpanInput(span["span_id"], request, tuple(bbox) if bbox is not None else None),
                span["span_class"], span.get("routing_recommendation"), span.get("classification_metadata"),
                source_bytes=bytes.fromhex(source["hex"]) if source is not None else None,
                source_bytes_provenance=source["provenance"] if source is not None else None,
            ))
        prepared.append(ClassifiedPage(
            tuple(spans), page["page_class"], document["document_id"], number,
            {"document_sha256": document["document_sha256"], "extraction_provenance": document["extraction_provenance"]},
        ))
    return prepared


def observation(span):
    selection = span.selection
    detection = selection.scoring_result.generation_result.detection if selection else span.detection
    scores = selection.scoring_result.candidate_scores if selection else ()
    return {
        "route": span.route.value, "route_reason": span.reason,
        "selection_outcome": selection.outcome.value if selection else None,
        "selected_provisional_text": span.provisional_text,
        "encoding_candidates": [asdict(item) for item in detection.candidates] if detection else [],
        "detection_reasons": detection.reason_codes if detection else (),
        "failed_attempts": [asdict(attempt) for attempt in selection.scoring_result.generation_result.failed_attempts]
        if selection else [],
        "advisory": asdict(span.advisory),
        "candidates": [
            {"layout": score.candidate.encoding.value, "heuristic_score": score.heuristic_score,
             "eligible": score.is_eligible, "review_flags": score.review_flags,
             "warnings": score.warnings, "advisory_only": score in selection.advisory_candidates,
             "authoritative": asdict(score.candidate.result)}
            for score in scores
        ],
    }


def evaluate(document, engine, adapter=None):
    prepared = prepare(document)
    pages = []
    totals = Counter()
    for original, page in zip(document["pages"], prepared, strict=True):
        results = []
        for start in range(0, len(page.spans), TRACE_BATCH_SIZE):
            batch = replace(page, spans=page.spans[start:start + TRACE_BATCH_SIZE])
            with (adapter.trace_session() if adapter is not None else nullcontext()):
                results.extend(handoff_page(engine, batch).spans)
        spans = [
            {"source": source, **observation(result)}
            for source, result in zip(original["spans"], results, strict=True)
        ]
        counts = Counter(spans=len(spans))
        for span in spans:
            counts["route_" + span["route"]] += 1
            counts["manual_review"] += span["advisory"]["manual_review_required"]
            counts["ocr_recommended"] += span["advisory"]["ocr_recommended"]
        totals.update(counts)
        pages.append({"page_number": page.page_number, "page_class": page.page_class,
                      "summary": dict(counts), "spans": spans})
    return {
        "document_id": document["document_id"], "document_sha256": document["document_sha256"],
        "extraction_provenance": document["extraction_provenance"],
        "summary": dict(totals), "pages": pages, "approval": "not_evaluated",
        "independent_accuracy": None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, required=True, help="PDF read only to verify the source hash")
    parser.add_argument("--spans", type=Path, required=True)
    parser.add_argument("--kle-root", type=Path, required=True)
    trace = parser.add_mutually_exclusive_group(required=True)
    trace.add_argument("--trace-derivative", type=Path)
    trace.add_argument("--without-trace", action="store_true", help="explicitly accept unavailable omission evidence")
    parser.add_argument("--output-dir", type=Path, required=True, help="new local private directory outside the repository")
    parser.add_argument("--authorized-local-input", action="store_true", required=True)
    args = parser.parse_args()
    try:
        document = read_object(args.spans)
        prepare(document)
        if digest_file(args.pdf) != document["document_sha256"]:
            raise ValueError("PDF digest does not match extracted-span source")
        with local_path(args.pdf).open("rb") as stream:
            if stream.read(5) != b"%PDF-":
                raise ValueError("source does not have a PDF header")
        parent = local_path(args.output_dir.parent)
        target = parent / args.output_dir.name
        if target.exists() or target.is_symlink() or target.resolve().is_relative_to(ROOT) or parent.is_relative_to(ROOT):
            raise ValueError("output directory must be new and outside the repository")
        config = KleTraceConfig(args.trace_derivative) if args.trace_derivative else None
        adapter = KleAdapter(args.kle_root, trace_config=config)
        initialization = adapter.initialize()
        if initialization.status is not InitializationStatus.READY:
            raise ValueError("KLE bundle did not initialize")
        engine = ConversionEngine((adapter,), generation_config=CandidateGenerationConfig(frozenset({adapter.converter_id})))
        report = evaluate(document, engine, adapter)
        report["backend"] = asdict(initialization)
        report["trace_required"] = config is not None
        encoded = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
        summary = [
            "# Extracted PDF span evaluation", "", f"Document SHA-256: {document['document_sha256']}",
            "", "No final approval or independent accuracy measurement was performed.", "",
            *(f"- {key}: {value}" for key, value in report["summary"].items()),
            "", "## Pages", "",
            *(f"- Page {page['page_number']}: {page['summary']}" for page in report["pages"]),
        ]
        target.mkdir(exist_ok=False)
        (target / "report.json").write_text(encoded + "\n", encoding="utf-8")
        (target / "summary.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
        print(json.dumps(report["summary"], ensure_ascii=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"private evaluation rejected: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
