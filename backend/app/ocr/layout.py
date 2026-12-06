"""General-purpose table detection and layout analysis using image geometry and TSV boxes."""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median
from typing import Optional, Sequence

from PIL import Image

from backend.app.ocr.tesseract_runner import OcrWord


@dataclass(slots=True)
class DetectedCell:
    """One detected table cell before or after cell-level OCR."""

    row_index: int
    col_index: int
    bbox: list[int]
    words: list[OcrWord] = field(default_factory=list)
    text: str = ""
    engine_score: float = 0.0
    word_count: int = 0


@dataclass(slots=True)
class DetectedRow:
    """One horizontal row of aligned table cells."""

    row_index: int
    bbox: list[int]
    is_header: bool
    cells: list[DetectedCell]


@dataclass(slots=True)
class DetectedTable:
    """Detected table structure and uncertainty diagnostics."""

    table_index: int
    bbox: list[int]
    row_count: int
    col_count: int
    rows: list[DetectedRow]
    detection_method: str
    uncertain: bool = False
    uncertainty_reasons: list[str] = field(default_factory=list)


@dataclass(slots=True)
class PageLayoutAnalysis:
    """Layout analysis outcome for one scanned or screenshot page."""

    layout_type: str  # "table" | "mixed" | "paragraph" | "uncertain"
    page_size: list[int]
    tables: list[DetectedTable] = field(default_factory=list)
    outside_words: list[OcrWord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _to_flattened_grayscale(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA") or (
        image.mode == "P" and "transparency" in image.info
    ):
        rgba = image.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(bg, rgba).convert("L")
    if image.mode != "L":
        return image.convert("L")
    return image


def _longest_run_with_gaps(flags: Sequence[bool], max_gap: int = 3) -> tuple[int, int, int]:
    """Return (longest_run_length, start_idx, end_idx) allowing tiny anti-alias gaps."""
    best_len = 0
    best_start = 0
    best_end = -1
    cur_start = -1
    last_true = -1

    for idx, is_hit in enumerate(flags):
        if is_hit:
            if cur_start == -1:
                cur_start = idx
            last_true = idx
            span = idx - cur_start + 1
            if span > best_len:
                best_len = span
                best_start = cur_start
                best_end = idx
        elif cur_start != -1 and (idx - last_true) > max_gap:
            cur_start = -1

    return best_len, best_start, best_end


def _cluster_positions(coords: Sequence[int], tolerance: int = 4) -> list[int]:
    """Merge adjacent line pixel coordinates within tolerance into centers."""
    if not coords:
        return []
    sorted_c = sorted(coords)
    clusters: list[list[int]] = [[sorted_c[0]]]
    for val in sorted_c[1:]:
        if val - clusters[-1][-1] <= tolerance:
            clusters[-1].append(val)
        else:
            clusters.append([val])
    return [int(round(sum(c) / len(c))) for c in clusters]


def detect_grid_separators(
    image: Image.Image,
    *,
    min_horizontal_coverage: float = 0.35,
    min_vertical_coverage: float = 0.28,
    contrast_threshold: int = 6,
) -> tuple[list[int], list[int]]:
    """Detect horizontal (y) and vertical (x) table rules via edge-contrast runs.

    Designed to detect faint/thin table rules and shaded row transitions while
    rejecting zebra-row background fills and intermittent text strokes.
    """
    gray = _to_flattened_grayscale(image)
    w, h = gray.size
    if w < 40 or h < 40:
        return [], []

    buf = gray.tobytes()
    min_h_run = max(60, int(w * min_horizontal_coverage))
    min_v_run = max(50, int(h * min_vertical_coverage))

    raw_y: list[int] = []
    for y in range(2, h - 2):
        row_off = y * w
        up_off = (y - 2) * w
        dn_off = (y + 2) * w
        flags = [False] * w
        for x in range(w):
            v = buf[row_off + x]
            u = buf[up_off + x]
            d = buf[dn_off + x]
            # Thin darker rule OR background fill step transition
            if (min(u, d) - v >= contrast_threshold) or (abs(u - d) >= contrast_threshold + 2):
                flags[x] = True
        run_len, _, _ = _longest_run_with_gaps(flags, max_gap=3)
        if run_len >= min_h_run:
            raw_y.append(y)

    raw_x: list[int] = []
    for x in range(2, w - 2):
        flags = [False] * h
        for y in range(h):
            off = y * w + x
            v = buf[off]
            lf = buf[off - 2]
            rt = buf[off + 2]
            if (min(lf, rt) - v >= contrast_threshold) or (abs(lf - rt) >= contrast_threshold + 2):
                flags[y] = True
        run_len, _, _ = _longest_run_with_gaps(flags, max_gap=3)
        if run_len >= min_v_run:
            raw_x.append(x)

    return _cluster_positions(raw_x, tolerance=4), _cluster_positions(raw_y, tolerance=4)


def _words_in_interval(
    words: Sequence[OcrWord], x0: int, y0: int, x1: int, y1: int
) -> list[OcrWord]:
    """Return words whose center lies inside [x0, x1] x [y0, y1]."""
    selected: list[OcrWord] = []
    for word in words:
        cx = 0.5 * (word.bbox[0] + word.bbox[2])
        cy = 0.5 * (word.bbox[1] + word.bbox[3])
        if x0 <= cx <= x1 and y0 <= cy <= y1:
            selected.append(word)
    return selected


def _filter_non_empty_bands(
    boundaries: Sequence[int],
    words: Sequence[OcrWord],
    *,
    axis: str,
    span_min: int,
    span_max: int,
) -> list[int]:
    """Prune leading/trailing empty outer strips (e.g. screenshot browser chrome)."""
    if len(boundaries) < 2:
        return list(boundaries)

    def band_has_words(b0: int, b1: int) -> bool:
        for word in words:
            if axis == "y":
                cx = 0.5 * (word.bbox[0] + word.bbox[2])
                cy = 0.5 * (word.bbox[1] + word.bbox[3])
                if span_min <= cx <= span_max and b0 <= cy <= b1:
                    return True
            else:
                cx = 0.5 * (word.bbox[0] + word.bbox[2])
                cy = 0.5 * (word.bbox[1] + word.bbox[3])
                if b0 <= cx <= b1 and span_min <= cy <= span_max:
                    return True
        return False

    start_idx = 0
    while start_idx < len(boundaries) - 2 and not band_has_words(
        boundaries[start_idx], boundaries[start_idx + 1]
    ):
        start_idx += 1

    end_idx = len(boundaries) - 1
    while end_idx > start_idx + 1 and not band_has_words(
        boundaries[end_idx - 1], boundaries[end_idx]
    ):
        end_idx -= 1

    return list(boundaries[start_idx : end_idx + 1])


def _group_words_into_visual_lines(words: Sequence[OcrWord]) -> list[list[OcrWord]]:
    """Cluster words into horizontal visual lines by vertical overlap."""
    if not words:
        return []
    sorted_words = sorted(words, key=lambda wd: (wd.bbox[1], wd.bbox[0]))
    lines: list[list[OcrWord]] = []

    for word in sorted_words:
        wy0, wy1 = word.bbox[1], word.bbox[3]
        wh = max(1, wy1 - wy0)
        placed = False
        for line in lines:
            ly0 = min(w.bbox[1] for w in line)
            ly1 = max(w.bbox[3] for w in line)
            lh = max(1, ly1 - ly0)
            overlap = min(wy1, ly1) - max(wy0, ly0)
            if overlap >= 0.45 * min(wh, lh):
                line.append(word)
                placed = True
                break
        if not placed:
            lines.append([word])

    for line in lines:
        line.sort(key=lambda wd: wd.bbox[0])
    lines.sort(key=lambda ln: min(w.bbox[1] for w in ln))
    return lines


def _project_borderless_columns(
    words: Sequence[OcrWord], page_width: int
) -> list[tuple[int, int]]:
    """Find column x-intervals via horizontal occupancy projection of word boxes."""
    if len(words) < 4 or page_width <= 0:
        return []

    heights = [max(1, w.bbox[3] - w.bbox[1]) for w in words]
    med_h = float(median(heights))
    min_gutter_px = max(16, int(round(med_h * 0.9)))

    occ = [0] * page_width
    for word in words:
        x0 = max(0, min(page_width - 1, word.bbox[0] + 1))
        x1 = max(x0 + 1, min(page_width, word.bbox[2] - 1))
        for x in range(x0, x1):
            occ[x] += 1

    col_ranges: list[tuple[int, int]] = []
    in_col = False
    col_start = 0
    zero_run = 0

    for x, count in enumerate(occ):
        if count > 0:
            if not in_col:
                in_col = True
                col_start = x
            zero_run = 0
        else:
            if in_col:
                zero_run += 1
                if zero_run >= min_gutter_px:
                    col_end = x - zero_run + 1
                    if col_end > col_start:
                        col_ranges.append((col_start, col_end))
                    in_col = False
                    zero_run = 0
    if in_col:
        col_end = page_width - zero_run
        if col_end > col_start:
            col_ranges.append((col_start, col_end))

    return col_ranges


def _has_bordered_edge(
    x_lines: Sequence[int], y_lines: Sequence[int], words: Sequence[OcrWord]
) -> tuple[bool, list[int], list[int]]:
    """Validate whether detected gridlines form a genuine multi-row, multi-col table."""
    if len(x_lines) < 3 or len(y_lines) < 3 or not words:
        return False, list(x_lines), list(y_lines)

    pruned_y = _filter_non_empty_bands(
        y_lines, words, axis="y", span_min=x_lines[0], span_max=x_lines[-1]
    )
    pruned_x = _filter_non_empty_bands(
        x_lines, words, axis="x", span_min=pruned_y[0], span_max=pruned_y[-1]
    )

    if len(pruned_x) < 3 or len(pruned_y) < 3:
        return False, pruned_x, pruned_y

    inside_words = _words_in_interval(
        words, pruned_x[0], pruned_y[0], pruned_x[-1], pruned_y[-1]
    )
    if len(inside_words) < max(2, int(0.5 * len(words))):
        return False, pruned_x, pruned_y

    return True, pruned_x, pruned_y


def _assess_grid_uncertainty(
    x_bounds: Sequence[int],
    y_bounds: Sequence[int],
    words: Sequence[OcrWord],
) -> list[str]:
    """Check for geometry/word-box mismatches that make cell assignments uncertain."""
    reasons: list[str] = []
    inside_words = _words_in_interval(
        words, x_bounds[0], y_bounds[0], x_bounds[-1], y_bounds[-1]
    )
    if not inside_words:
        reasons.append("no_words_detected_inside_table_bounds")
        return reasons

    crossing_col = 0
    for word in inside_words:
        wx0, _, wx1, _ = word.bbox
        for sep_x in x_bounds[1:-1]:
            if wx0 + 3 < sep_x < wx1 - 3:
                crossing_col += 1
                break

    if crossing_col > max(2, int(0.10 * len(inside_words))):
        reasons.append(
            f"{crossing_col}_words_cross_column_separators"
        )

    return reasons


def _build_table_from_grid(
    x_bounds: Sequence[int],
    y_bounds: Sequence[int],
    words: Sequence[OcrWord],
    *,
    detection_method: str,
    extra_uncertainty: Sequence[str] = (),
) -> tuple[DetectedTable, list[OcrWord]]:
    """Construct DetectedTable rows/cells from explicit x and y grid boundaries."""
    tx0, ty0, tx1, ty1 = x_bounds[0], y_bounds[0], x_bounds[-1], y_bounds[-1]
    table_words = _words_in_interval(words, tx0, ty0, tx1, ty1)
    outside_words = [w for w in words if w not in table_words]

    rows: list[DetectedRow] = []
    for r_idx in range(len(y_bounds) - 1):
        ry0, ry1 = y_bounds[r_idx], y_bounds[r_idx + 1]
        cells: list[DetectedCell] = []
        for c_idx in range(len(x_bounds) - 1):
            cx0, cx1 = x_bounds[c_idx], x_bounds[c_idx + 1]
            cell_words = _words_in_interval(table_words, cx0, ry0, cx1, ry1)
            cell_lines = _group_words_into_visual_lines(cell_words)
            cell_text = "\n".join(
                " ".join(w.text for w in line) for line in cell_lines
            ).strip()
            confs = [w.conf for w in cell_words if w.conf is not None]
            mean_conf = round(sum(confs) / len(confs), 4) if confs else 0.0
            cells.append(
                DetectedCell(
                    row_index=r_idx,
                    col_index=c_idx,
                    bbox=[cx0, ry0, cx1, ry1],
                    words=cell_words,
                    text=cell_text,
                    engine_score=mean_conf,
                    word_count=len(cell_words),
                )
            )
        rows.append(
            DetectedRow(
                row_index=r_idx,
                bbox=[tx0, ry0, tx1, ry1],
                is_header=(r_idx == 0),
                cells=cells,
            )
        )

    reasons = list(extra_uncertainty) + _assess_grid_uncertainty(
        x_bounds, y_bounds, table_words
    )
    table = DetectedTable(
        table_index=0,
        bbox=[tx0, ty0, tx1, ty1],
        row_count=len(rows),
        col_count=max(0, len(x_bounds) - 1),
        rows=rows,
        detection_method=detection_method,
        uncertain=bool(reasons),
        uncertainty_reasons=reasons,
    )
    return table, outside_words


def _detect_borderless_table(
    words: Sequence[OcrWord],
    page_width: int,
    page_height: int,
    y_lines: Sequence[int],
) -> Optional[tuple[DetectedTable, list[OcrWord]]]:
    """Attempt borderless table detection via column projection and row alignment."""
    col_ranges = _project_borderless_columns(words, page_width)
    if len(col_ranges) < 2:
        return None

    visual_lines = _group_words_into_visual_lines(words)
    if len(visual_lines) < 2:
        return None

    # Verify that multiple horizontal visual lines actually span >= 2 columns
    multi_col_lines = 0
    for line in visual_lines:
        cols_hit = set()
        for word in line:
            cx = 0.5 * (word.bbox[0] + word.bbox[2])
            for c_idx, (c0, c1) in enumerate(col_ranges):
                if c0 <= cx <= c1:
                    cols_hit.add(c_idx)
                    break
        if len(cols_hit) >= 2:
            multi_col_lines += 1

    if multi_col_lines < 2:
        return None

    # Build x-boundaries halfway through gutters
    x_bounds: list[int] = [max(0, col_ranges[0][0] - 4)]
    for idx in range(len(col_ranges) - 1):
        mid = int(round(0.5 * (col_ranges[idx][1] + col_ranges[idx + 1][0])))
        x_bounds.append(mid)
    x_bounds.append(min(page_width, col_ranges[-1][1] + 4))

    uncertainty: list[str] = []
    if len(y_lines) >= 3:
        y_bounds = _filter_non_empty_bands(
            y_lines, words, axis="y", span_min=x_bounds[0], span_max=x_bounds[-1]
        )
        method = "hybrid_projection_and_horizontal_lines"
    else:
        # Group visual lines into logical rows using vertical gaps
        y_bounds = [max(0, min(w.bbox[1] for w in visual_lines[0]) - 4)]
        gaps = [
            max(0, min(w.bbox[1] for w in visual_lines[i + 1]) - max(w.bbox[3] for w in visual_lines[i]))
            for i in range(len(visual_lines) - 1)
        ]
        line_heights = [
            max(w.bbox[3] for w in ln) - min(w.bbox[1] for w in ln)
            for ln in visual_lines
        ]
        med_h = float(median(line_heights)) if line_heights else 14.0
        positive_gaps = [g for g in gaps if g > 0]
        gap_threshold = max(int(med_h * 0.75), int(median(positive_gaps) * 1.1)) if positive_gaps else int(med_h * 0.75)

        split_count = 0
        for idx, gap in enumerate(gaps):
            if gap >= gap_threshold or len(gaps) <= 6:
                split_y = int(
                    round(
                        0.5
                        * (
                            max(w.bbox[3] for w in visual_lines[idx])
                            + min(w.bbox[1] for w in visual_lines[idx + 1])
                        )
                    )
                )
                y_bounds.append(split_y)
                split_count += 1
        y_bounds.append(min(page_height, max(w.bbox[3] for w in visual_lines[-1]) + 4))
        method = "word_bbox_projection"
        if split_count < 1:
            return None
        if len(positive_gaps) >= 3 and max(positive_gaps) > 1.8 * max(1.0, float(median(positive_gaps))):
            # Multi-line wrapped rows might exist without explicit horizontal lines
            uncertainty.append("borderless_table_row_wrapping_may_be_ambiguous")

    if len(y_bounds) < 3:
        return None

    return _build_table_from_grid(
        x_bounds,
        y_bounds,
        words,
        detection_method=method,
        extra_uncertainty=uncertainty,
    )


def analyze_page_layout(
    image: Image.Image,
    words: Sequence[OcrWord],
) -> PageLayoutAnalysis:
    """Analyze image geometry and TSV word boxes to detect table vs. paragraph layout."""
    w, h = image.size
    warnings: list[str] = []

    if not words:
        return PageLayoutAnalysis(
            layout_type="paragraph",
            page_size=[w, h],
            tables=[],
            outside_words=[],
            warnings=["No TSV words available for layout analysis."],
        )

    x_lines, y_lines = detect_grid_separators(image)
    is_bordered, pruned_x, pruned_y = _has_bordered_edge(x_lines, y_lines, words)

    if is_bordered:
        table, outside = _build_table_from_grid(
            pruned_x,
            pruned_y,
            words,
            detection_method="image_gridlines_and_tsv",
        )
        if table.uncertain:
            warnings.append(
                "Uncertain table cell alignment detected: "
                + ", ".join(table.uncertainty_reasons)
            )
        layout_type = (
            "uncertain"
            if table.uncertain
            else ("mixed" if len(outside) >= 3 else "table")
        )
        return PageLayoutAnalysis(
            layout_type=layout_type,
            page_size=[w, h],
            tables=[table],
            outside_words=outside,
            warnings=warnings,
        )

    borderless = _detect_borderless_table(words, w, h, y_lines)
    if borderless is not None:
        table, outside = borderless
        if table.uncertain:
            warnings.append(
                "Uncertain borderless table boundaries: "
                + ", ".join(table.uncertainty_reasons)
            )
        layout_type = (
            "uncertain"
            if table.uncertain
            else ("mixed" if len(outside) >= 3 else "table")
        )
        return PageLayoutAnalysis(
            layout_type=layout_type,
            page_size=[w, h],
            tables=[table],
            outside_words=outside,
            warnings=warnings,
        )

    return PageLayoutAnalysis(
        layout_type="paragraph",
        page_size=[w, h],
        tables=[],
        outside_words=list(words),
        warnings=[],
    )
