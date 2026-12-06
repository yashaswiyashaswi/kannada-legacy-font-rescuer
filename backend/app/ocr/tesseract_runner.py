"""Low-level pytesseract wrapper with explicit executable path and confidence parsing."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

import pytesseract
from PIL import Image

from backend.app.ocr.config import TesseractOcrConfig
from backend.app.ocr.exceptions import OcrConfigurationError, OcrExecutionError


@dataclass(slots=True)
class OcrWord:
    """Word-level token and bounding box extracted from Tesseract TSV data."""

    text: str
    bbox: list[int]
    conf: Optional[float]
    block_num: int = 0
    par_num: int = 0
    line_num: int = 0
    word_num: int = 0


@dataclass(slots=True)
class RawOcrOutput:
    """Extracted text and raw engine confidence stats for one OCR pass."""

    text: str
    mean_engine_score: float
    min_word_score: float
    max_word_score: float
    word_count: int
    low_confidence_word_count: int
    words: list[OcrWord] = field(default_factory=list)


def build_tesseract_config(
    psm: int, oem: int, tessdata_dir: str | None = None
) -> str:
    """Build Tesseract CLI flags passed via pytesseract's config string."""
    parts = [f"--oem {int(oem)}", f"--psm {int(psm)}"]
    if tessdata_dir and tessdata_dir.strip():
        parts.append(f'--tessdata-dir "{tessdata_dir.strip()}"')
    return " ".join(parts)


def clean_tesseract_text(raw_text: str) -> str:
    """Normalize line endings and strip trailing page-feed artifacts only.

    Preserves Kannada Unicode code points, vowel signs, conjuncts,
    punctuation, numbers, and meaningful internal line breaks.
    """
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("\x0c", "")
    lines = [line.rstrip(" \t") for line in normalized.split("\n")]
    return "\n".join(lines).strip()


def extract_tsv_words(data: dict[str, list[Any]]) -> list[OcrWord]:
    """Parse word bounding boxes and normalized confidences from Tesseract TSV output."""
    texts = data.get("text", [])
    confs = data.get("conf", [])
    lefts = data.get("left", [])
    tops = data.get("top", [])
    widths = data.get("width", [])
    heights = data.get("height", [])
    blocks = data.get("block_num", [0] * len(texts))
    pars = data.get("par_num", [0] * len(texts))
    lines = data.get("line_num", [0] * len(texts))
    word_nums = data.get("word_num", [0] * len(texts))

    words: list[OcrWord] = []
    for idx, raw_text in enumerate(texts):
        if not isinstance(raw_text, str) or not raw_text.strip():
            continue
        if idx >= len(lefts) or idx >= len(tops) or idx >= len(widths) or idx >= len(heights):
            continue
        try:
            x0 = int(lefts[idx])
            y0 = int(tops[idx])
            w = int(widths[idx])
            h = int(heights[idx])
        except (TypeError, ValueError):
            continue
        if w <= 0 or h <= 0:
            continue

        norm_conf: Optional[float] = None
        if idx < len(confs):
            try:
                conf_val = float(confs[idx])
                if conf_val >= 0:
                    norm_conf = round(max(0.0, min(1.0, conf_val / 100.0)), 4)
            except (TypeError, ValueError):
                norm_conf = None

        words.append(
            OcrWord(
                text=raw_text.strip(),
                bbox=[x0, y0, x0 + w, y0 + h],
                conf=norm_conf,
                block_num=int(blocks[idx]) if idx < len(blocks) else 0,
                par_num=int(pars[idx]) if idx < len(pars) else 0,
                line_num=int(lines[idx]) if idx < len(lines) else 0,
                word_num=int(word_nums[idx]) if idx < len(word_nums) else 0,
            )
        )
    return words


def summarize_word_confidences(
    data: dict[str, list[Any]], low_confidence_threshold: float
) -> tuple[float, float, float, int, int]:
    """Compute normalized [0.0, 1.0] word-confidence summary from Tesseract TSV data."""
    texts = data.get("text", [])
    confs = data.get("conf", [])
    scores: list[float] = []

    for word_text, raw_conf in zip(texts, confs):
        if not isinstance(word_text, str) or not word_text.strip():
            continue
        try:
            conf_val = float(raw_conf)
        except (TypeError, ValueError):
            continue
        if conf_val < 0:
            continue
        scores.append(max(0.0, min(1.0, conf_val / 100.0)))

    if not scores:
        return 0.0, 0.0, 0.0, 0, 0

    low_count = sum(1 for score in scores if score < low_confidence_threshold)
    mean_score = sum(scores) / len(scores)
    return (
        round(mean_score, 4),
        round(min(scores), 4),
        round(max(scores), 4),
        len(scores),
        low_count,
    )


class TesseractRunner:
    """Executes Tesseract OCR via pytesseract using an explicit executable path."""

    def __init__(self, config: TesseractOcrConfig) -> None:
        self.config = config
        self._tesseract_cmd = config.resolve_tesseract_cmd()
        self._verified_version: str | None = None
        self._available_languages: set[str] | None = None

    @property
    def tesseract_cmd(self) -> str:
        return self._tesseract_cmd

    def _bind_executable(self) -> None:
        exe_path = Path(self._tesseract_cmd)
        if not exe_path.is_file():
            raise OcrConfigurationError(
                f"Tesseract executable not found at explicit path: '{self._tesseract_cmd}'"
            )
        pytesseract.pytesseract.tesseract_cmd = str(exe_path)

    def _tessdata_config_arg(self) -> str:
        if self.config.tessdata_dir and self.config.tessdata_dir.strip():
            return f'--tessdata-dir "{self.config.tessdata_dir.strip()}"'
        return ""

    def verify_installation(self, languages: Sequence[str]) -> str:
        """Verify executable availability, language models, and return version."""
        self._bind_executable()

        if self._verified_version is None:
            try:
                version = pytesseract.get_tesseract_version()
                self._verified_version = str(version)
            except (pytesseract.TesseractNotFoundError, OSError, RuntimeError) as exc:
                raise OcrConfigurationError(
                    f"Failed to invoke Tesseract at '{self._tesseract_cmd}': {exc}"
                ) from exc

        if self._available_languages is None:
            try:
                langs = pytesseract.get_languages(config=self._tessdata_config_arg())
                self._available_languages = set(langs)
            except (pytesseract.TesseractError, OSError, RuntimeError) as exc:
                raise OcrConfigurationError(
                    f"Failed to query Tesseract languages: {exc}"
                ) from exc

        missing = [
            lang for lang in languages if lang not in self._available_languages
        ]
        if missing:
            raise OcrConfigurationError(
                f"Missing Tesseract traineddata for language(s): {missing}. "
                f"Available: {sorted(self._available_languages)}"
            )

        return self._verified_version

    def recognize_image(
        self, image: Image.Image, *, languages: Sequence[str], psm: int
    ) -> RawOcrOutput:
        """Run Tesseract text and confidence extraction on a single Pillow image."""
        self._bind_executable()
        lang_arg = "+".join(languages)
        cli_config = build_tesseract_config(
            psm=psm,
            oem=self.config.oem,
            tessdata_dir=self.config.tessdata_dir,
        )

        try:
            raw_text = pytesseract.image_to_string(
                image,
                lang=lang_arg,
                config=cli_config,
                timeout=self.config.timeout_seconds,
            )
            data = pytesseract.image_to_data(
                image,
                lang=lang_arg,
                config=cli_config,
                output_type=pytesseract.Output.DICT,
                timeout=self.config.timeout_seconds,
            )
        except pytesseract.TesseractNotFoundError as exc:
            raise OcrConfigurationError(
                f"Tesseract executable not found at '{self._tesseract_cmd}': {exc}"
            ) from exc
        except (pytesseract.TesseractError, RuntimeError, OSError) as exc:
            raise OcrExecutionError(f"Tesseract OCR failed: {exc}") from exc

        cleaned = clean_tesseract_text(raw_text)
        mean_score, min_score, max_score, word_count, low_count = (
            summarize_word_confidences(
                data, low_confidence_threshold=self.config.low_confidence_threshold
            )
        )
        return RawOcrOutput(
            text=cleaned,
            mean_engine_score=mean_score,
            min_word_score=min_score,
            max_word_score=max_score,
            word_count=word_count,
            low_confidence_word_count=low_count,
            words=extract_tsv_words(data),
        )

    def recognize_tsv(
        self, image: Image.Image, *, languages: Sequence[str], psm: int
    ) -> list[OcrWord]:
        """Run Tesseract TSV extraction only and return word bounding boxes."""
        self._bind_executable()
        lang_arg = "+".join(languages)
        cli_config = build_tesseract_config(
            psm=psm,
            oem=self.config.oem,
            tessdata_dir=self.config.tessdata_dir,
        )
        try:
            data = pytesseract.image_to_data(
                image,
                lang=lang_arg,
                config=cli_config,
                output_type=pytesseract.Output.DICT,
                timeout=self.config.timeout_seconds,
            )
        except pytesseract.TesseractNotFoundError as exc:
            raise OcrConfigurationError(
                f"Tesseract executable not found at '{self._tesseract_cmd}': {exc}"
            ) from exc
        except (pytesseract.TesseractError, RuntimeError, OSError) as exc:
            raise OcrExecutionError(f"Tesseract OCR failed: {exc}") from exc
        return extract_tsv_words(data)
