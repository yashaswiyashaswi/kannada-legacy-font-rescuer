"""Reusable CLI benchmark script to evaluate Tesseract OCR configurations and CER.

Usage examples:
    .\\.venv\\Scripts\\python.exe scripts\\evaluate_ocr.py --image page.png --reference ref.txt
    .\\.venv\\Scripts\\python.exe scripts\\evaluate_ocr.py --manifest benchmark_manifest.json --output-json results.json
"""

from __future__ import annotations

import argparse
import json
import sys
from io import TextIOWrapper
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.app.ocr import DEFAULT_TESSERACT_CMD  # noqa: E402
from backend.app.ocr.evaluation import (  # noqa: E402
    EvaluationSample,
    OcrConfigurationSpec,
    compare_configurations,
    load_evaluation_manifest,
)


def _configure_utf8_stdout() -> None:
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate Tesseract OCR against verified or explicitly draft references."
    )
    parser.add_argument(
        "--manifest",
        type=str,
        default=None,
        help="Path to JSON manifest listing samples with explicit draft/verified status.",
    )
    parser.add_argument(
        "--image",
        type=str,
        default=None,
        help="Single evaluation image path (requires --reference).",
    )
    parser.add_argument(
        "--reference",
        type=str,
        default=None,
        help="Path to UTF-8 reference text file for --image (draft by default).",
    )
    parser.add_argument(
        "--reference-status",
        choices=["draft", "verified"],
        default="draft",
        help="Status for --reference; verified references require reviewer and date.",
    )
    parser.add_argument(
        "--verified-by",
        type=str,
        default="",
        help="Reviewer name required when --reference-status=verified.",
    )
    parser.add_argument(
        "--verified-at",
        type=str,
        default="",
        help="Verification date required when --reference-status=verified.",
    )
    parser.add_argument(
        "--psm",
        type=int,
        nargs="+",
        default=[3, 6, 11],
        help="Tesseract PSM modes to compare (default: 3 6 11).",
    )
    parser.add_argument(
        "--langs",
        type=str,
        nargs="+",
        default=["kan+eng", "kan", "eng"],
        help="Language configs to compare (default: kan+eng kan eng).",
    )
    parser.add_argument(
        "--variants",
        type=str,
        nargs="+",
        choices=["original", "preprocessed"],
        default=["original", "preprocessed"],
        help="Image variants to compare (default: original preprocessed).",
    )
    parser.add_argument(
        "--tesseract-cmd",
        type=str,
        default=DEFAULT_TESSERACT_CMD,
        help="Explicit path to tesseract.exe.",
    )
    parser.add_argument(
        "--output-json",
        type=str,
        default=None,
        help="Optional UTF-8 JSON path to save full benchmark outputs and CER metrics.",
    )
    return parser.parse_args()


def _build_configs(
    psms: list[int], langs: list[str], variants: list[str]
) -> list[OcrConfigurationSpec]:
    configs: list[OcrConfigurationSpec] = []
    for psm in psms:
        for lang_expr in langs:
            lang_tuple = tuple(part.strip() for part in lang_expr.split("+") if part.strip())
            for variant in variants:
                preprocess = variant == "preprocessed"
                configs.append(
                    OcrConfigurationSpec(
                        name=f"psm={psm}|lang={lang_expr}|{variant}",
                        psm=psm,
                        languages=lang_tuple,
                        preprocess=preprocess,
                    )
                )
    return configs


def main() -> int:
    _configure_utf8_stdout()
    args = _parse_args()

    if args.manifest:
        samples = load_evaluation_manifest(args.manifest)
    elif args.image and args.reference:
        ref_text = Path(args.reference).read_text(encoding="utf-8")
        samples = [
            EvaluationSample(
                sample_id=Path(args.image).stem,
                image_path=args.image,
                reference_text=ref_text,
                reference_provenance="cli_reference_file",
                reference_status=args.reference_status,
                verified_by=args.verified_by,
                verified_at=args.verified_at,
            )
        ]
    else:
        raise SystemExit(
            "Provide either --manifest <manifest.json> or both --image and --reference."
        )

    configs = _build_configs(args.psm, args.langs, args.variants)
    report = compare_configurations(
        samples, configs, tesseract_cmd=args.tesseract_cmd
    )

    print(
        f"Evaluated {len(configs)} configurations across {report.sample_count} sample(s) "
        f"(Tesseract {report.engine_version})"
    )
    print(
        "Note: draft-reference comparisons are provisional only. Verified CER requires "
        "explicit verification metadata. Mean engine score is not character accuracy.\n"
    )
    header = (
        f"{'Configuration':<34} | {'Verified CER':>12} | {'Draft CER':>9} | "
        f"{'Exact':>5} | {'RawScore':>8} | {'Time(s)':>7}"
    )
    print(header)
    print("-" * len(header))

    sorted_summaries = sorted(
        report.summaries,
        key=lambda s: (s.micro_cer if s.micro_cer is not None else float("inf")),
    )
    for s in sorted_summaries:
        cer_str = f"{s.micro_cer:.4f}" if s.micro_cer is not None else "N/A"
        provisional_str = (
            f"{s.micro_provisional_cer:.4f}"
            if s.micro_provisional_cer is not None
            else "N/A"
        )
        exact_str = (
            f"{s.exact_match_rate:.2f}"
            if s.exact_match_rate is not None
            else "N/A"
        )
        print(
            f"{s.config_name:<34} | {cer_str:>12} | {provisional_str:>9} | "
            f"{exact_str:>5} | {s.mean_engine_score:>8.4f} | {s.total_duration_seconds:>7.2f}"
        )

    if args.output_json:
        out_path = Path(args.output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\nSaved full evaluation report (UTF-8 JSON) to: {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
