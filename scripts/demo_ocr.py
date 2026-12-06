"""Local demonstration script for the Tesseract Kannada + English OCR module.

Usage examples:
    .\\.venv\\Scripts\\python.exe scripts\\demo_ocr.py
    .\\.venv\\Scripts\\python.exe scripts\\demo_ocr.py --image path\\to\\scanned_page.png --page-number 1 --compare-preprocessing
    .\\.venv\\Scripts\\python.exe scripts\\demo_ocr.py --image path\\to\\scanned_page.png --output kannada_output.txt
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
import tempfile
from pathlib import Path

# Allow direct invocation via `python scripts\demo_ocr.py` from repository root.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.app.ocr import (  # noqa: E402
    DEFAULT_TESSERACT_CMD,
    OcrRequest,
    TesseractOcrConfig,
    TesseractOcrEngine,
)


def _configure_utf8_stdout() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")


def _generate_sample_image(output_path: Path) -> Path:
    """Create a temporary shaped Kannada + English PNG on Windows for demo use."""
    sample_lines = [
        "ಕನ್ನಡ ಭಾಷೆ ಮತ್ತು English OCR 2026.",
        "ಶ್ರೀ ಕರ್ನಾಟಕ ರಾಜ್ಯ, ಬೆಂಗಳೂರು!",
    ]
    draw_blocks = []
    for idx, line in enumerate(sample_lines):
        b64 = base64.b64encode(line.encode("utf-8")).decode("ascii")
        y = 40 + idx * 75
        draw_blocks.append(
            f"$txt = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64}')); "
            f"$g.DrawString($txt, $font, $brush, 40, {y});"
        )

    ps_script = (
        "Add-Type -AssemblyName System.Drawing; "
        "$bmp = New-Object System.Drawing.Bitmap 1050, 240; "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        "$g.Clear([System.Drawing.Color]::White); "
        "$g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit; "
        "$font = New-Object System.Drawing.Font('Nirmala UI', 28); "
        "$brush = [System.Drawing.Brushes]::Black; "
        + " ".join(draw_blocks)
        + f"$bmp.Save('{str(output_path)}', [System.Drawing.Imaging.ImageFormat]::Png); "
        "$font.Dispose(); $g.Dispose(); $bmp.Dispose();"
    )
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0 or not output_path.is_file():
        raise RuntimeError(
            f"Unable to generate demo image: {completed.stderr or completed.stdout}"
        )
    return output_path


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Demonstrate Kannada + English Tesseract OCR on a page image."
    )
    parser.add_argument(
        "--image",
        type=str,
        default=None,
        help="Path to a scanned page PNG/JPG/TIFF. Generates a sample image if omitted.",
    )
    parser.add_argument("--document-id", type=str, default="demo-doc")
    parser.add_argument("--page-number", type=int, default=1)
    parser.add_argument(
        "--tesseract-cmd",
        type=str,
        default=DEFAULT_TESSERACT_CMD,
        help="Explicit path to tesseract.exe.",
    )
    parser.add_argument(
        "--region",
        type=float,
        nargs=4,
        action="append",
        metavar=("X0", "Y0", "X1", "Y1"),
        help="Optional pixel bounding box [x0 y0 x1 y1] (repeatable).",
    )
    parser.add_argument(
        "--preprocess",
        action="store_true",
        help="Explicitly enable Pillow preprocessing before OCR (off by default).",
    )
    parser.add_argument(
        "--no-preprocess",
        action="store_true",
        help="Disable Pillow preprocessing (already the default).",
    )
    parser.add_argument(
        "--compare-preprocessing",
        action="store_true",
        help="Run diagnostic OCR on both original and preprocessed images.",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Optional UTF-8 file path to save only the extracted Unicode OCR text.",
    )
    parser.add_argument(
        "--preserve-layout",
        action="store_true",
        help="Opt in to geometry-based layout and table reconstruction.",
    )
    parser.add_argument(
        "--output-json",
        type=str,
        default=None,
        help="Optional UTF-8 path for structured layout JSON.",
    )
    parser.add_argument(
        "--output-html",
        type=str,
        default=None,
        help="Optional UTF-8 path for semantic layout HTML.",
    )
    return parser.parse_args()


def main() -> int:
    _configure_utf8_stdout()
    args = _parse_args()

    temp_dir_ctx = None
    try:
        if args.image:
            image_path = Path(args.image)
        else:
            temp_dir_ctx = tempfile.TemporaryDirectory(prefix="kan_ocr_demo_")
            image_path = _generate_sample_image(Path(temp_dir_ctx.name) / "sample.png")
            print(f"Generated temporary Kannada+English sample image: {image_path}")

        use_preprocess = bool(args.preprocess and not args.no_preprocess)
        preserve_layout = bool(
            args.preserve_layout or args.output_json or args.output_html
        )
        config = TesseractOcrConfig(tesseract_cmd=args.tesseract_cmd)
        config.preprocessing.enabled = use_preprocess
        config.preserve_layout = preserve_layout
        engine = TesseractOcrEngine(config=config)

        request = OcrRequest(
            document_id=args.document_id,
            page_number=args.page_number,
            page_image_path=str(image_path),
            regions=args.region,
            languages=["kan", "eng"],
            preserve_layout=preserve_layout,
        )
        result = engine.process(
            request,
            preprocess=use_preprocess,
            compare_preprocessing=args.compare_preprocessing,
        )

        if args.output and not result.ocr_failed:
            output_path = Path(args.output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(result.ocr_text, encoding="utf-8")
            print(f"Saved extracted Unicode text (UTF-8) to: {output_path}")
        if args.output_json and not result.ocr_failed:
            if result.structured_output is None:
                raise RuntimeError("Layout JSON was requested but no structured output was produced.")
            json_path = Path(args.output_json)
            json_path.parent.mkdir(parents=True, exist_ok=True)
            json_path.write_text(
                json.dumps(result.structured_output, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            print(f"Saved structured OCR JSON (UTF-8) to: {json_path}")
        if args.output_html and not result.ocr_failed:
            if result.html_output is None:
                raise RuntimeError("Layout HTML was requested but no HTML output was produced.")
            html_path = Path(args.output_html)
            html_path.parent.mkdir(parents=True, exist_ok=True)
            html_path.write_text(result.html_output, encoding="utf-8")
            print(f"Saved semantic OCR HTML (UTF-8) to: {html_path}")

        print("\n=== OCR Result Summary ===")
        print(f"Document ID      : {result.document_id}")
        print(f"Page Number      : {result.page_number}")
        print(f"Engine           : {result.engine_name} {result.engine_version}")
        print(
            f"Raw Engine Score : {result.mean_engine_score:.4f} "
            "(NOT calibrated character accuracy)"
        )
        print(f"OCR Failed       : {result.ocr_failed}")
        if result.error:
            print(f"Error            : {result.error}")
        if result.warnings:
            print(f"Warnings         : {result.warnings}")
        print("\n=== Extracted Unicode Text ===")
        print(result.ocr_text)
        print("\n=== Structured Metadata ===")
        print(json.dumps(result.metadata, ensure_ascii=False, indent=2))
        return 1 if result.ocr_failed else 0
    finally:
        if temp_dir_ctx is not None:
            temp_dir_ctx.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
