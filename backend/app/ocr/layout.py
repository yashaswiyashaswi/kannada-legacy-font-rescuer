"""General-purpose table detection and layout analysis using image geometry and TSV boxes."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from html import escape
from statistics import median
from typing import Any, Optional, Sequence

from PIL import Image

from backend.app.ocr.tesseract_runner import OcrWord


@dataclass(slots=True)
class DetectedColumn:
    """One detected table column and its page-space bounds."""

    col_index: int
    bbox: list[int]
    header_text: str = ""


@dataclass(slots=True)
class DetectedCell:
    """One detected table cell before or after cell-level OCR."""

    row_index: int
    col_index: int
    bbox: list[int]
    words: list[OcrWord] = field(default_factory=list)
    text: str = ""
    engine_score: float = 0.0
    ocr_confidence: float = 0.0
    assignment_confidence: float = 0.0
    assignment_uncertain: bool = True
    reading_order: int = 0
    recognition_source: str = "none"
    warnings: list[str] = field(default_factory=list)
    ocr_candidates: list[dict[str, Any]] = field(default_factory=list)
    word_count: int = 0
    is_empty: bool = True
    uncertain: bool = False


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
    columns: list[DetectedColumn] = field(default_factory=list)
    header_detection: Optional[str] = None
    uncertain: bool = False
    uncertainty_reasons: list[str] = field(default_factory=list)


@dataclass(slots=True)
class DetectedTextBlock:
    """Paragraph-like OCR words outside detected tables."""

    block_index: int
    bbox: list[int]
    text: str
    words: list[OcrWord] = field(default_factory=list)


@dataclass(slots=True)
class LayoutBlock:
    """A text or table block in page reading order."""

    block_index: int
    block_type: str
    bbox: list[int]
    text: str = ""
    table_index: Optional[int] = None
    text_block_index: Optional[int] = None


@dataclass(slots=True)
class PageLayoutAnalysis:
    """Layout analysis outcome for one scanned or screenshot page."""

    layout_type: str  # "table" | "mixed" | "paragraph" | "uncertain"
    page_size: list[int]
    tables: list[DetectedTable] = field(default_factory=list)
    outside_words: list[OcrWord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    text_blocks: list[DetectedTextBlock] = field(default_factory=list)
    blocks: list[LayoutBlock] = field(default_factory=list)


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


def _hit_intervals(flags: Sequence[bool], min_length: int, max_gap: int = 3) -> list[tuple[int, int]]:
    intervals: list[tuple[int, int]] = []
    start = -1
    last_hit = -1
    for idx, hit in enumerate(flags):
        if hit:
            if start == -1:
                start = idx
            last_hit = idx
        elif start != -1 and idx - last_hit > max_gap:
            if last_hit - start + 1 >= min_length:
                intervals.append((start, last_hit + 1))
            start = -1
            last_hit = -1
    if start != -1 and last_hit - start + 1 >= min_length:
        intervals.append((start, last_hit + 1))
    return intervals


def _merge_rule_segments(
    segments: Sequence[tuple[int, int, int]],
    *,
    position_tolerance: int = 8,
    interval_gap: int = 6,
) -> list[tuple[int, int, int]]:
    """Merge thick-rule pixels while keeping spatially separate rules distinct."""
    merged: list[list[int]] = []
    for position, start, end in sorted(segments):
        match = None
        for candidate in reversed(merged):
            if position - candidate[0] > position_tolerance:
                break
            gap = max(0, max(start, candidate[1]) - min(end, candidate[2]))
            if gap <= interval_gap:
                match = candidate
                break
        if match is None:
            merged.append([position, start, end, 1])
        else:
            count = match[3]
            match[0] = round((match[0] * count + position) / (count + 1))
            match[1] = min(match[1], start)
            match[2] = max(match[2], end)
            match[3] = count + 1
    return [(position, start, end) for position, start, end, _ in merged]


def _detect_rule_segments(
    image: Image.Image,
    *,
    contrast_threshold: int = 6,
) -> tuple[list[tuple[int, int, int]], list[tuple[int, int, int]]]:
    """Return horizontal (y, x0, x1) and vertical (x, y0, y1) rule segments."""
    gray = _to_flattened_grayscale(image)
    width, height = gray.size
    if width < 40 or height < 40:
        return [], []
    pixels = gray.tobytes()
    horizontal_min = max(36, int(width * 0.16))
    vertical_min = max(30, int(height * 0.04))

    horizontal: list[tuple[int, int, int]] = []
    for y in range(2, height - 2):
        row_offset = y * width
        flags = [
            (
                min(
                    pixels[(y - 2) * width + x],
                    pixels[(y + 2) * width + x],
                )
                - pixels[row_offset + x]
                >= contrast_threshold
            )
            or abs(
                pixels[(y - 2) * width + x] - pixels[(y + 2) * width + x]
            )
            >= contrast_threshold + 2
            for x in range(2, width - 2)
        ]
        for start, end in _hit_intervals(flags, horizontal_min):
            horizontal.append((y, start + 2, end + 2))

    vertical: list[tuple[int, int, int]] = []
    for x in range(2, width - 2):
        flags = []
        for y in range(2, height - 2):
            offset = y * width + x
            left = pixels[offset - 2]
            right = pixels[offset + 2]
            flags.append(
                (min(left, right) - pixels[offset] >= contrast_threshold)
                or abs(left - right) >= contrast_threshold + 2
            )
        for start, end in _hit_intervals(flags, vertical_min):
            vertical.append((x, start + 2, end + 2))

    return (
        _merge_rule_segments(horizontal),
        _merge_rule_segments(vertical),
    )


def _bordered_grid_candidates(
    image: Image.Image, words: Sequence[OcrWord]
) -> list[tuple[list[int], list[int], list[OcrWord], list[str]]]:
    """Find connected, independently bounded table grids from rule segments."""
    _, height = image.size
    horizontal, vertical = _detect_rule_segments(image)
    segments = [("h", *segment) for segment in horizontal]
    segments.extend(("v", *segment) for segment in vertical)
    if not segments:
        return []

    parents = list(range(len(segments)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(first: int, second: int) -> None:
        root_first = find(first)
        root_second = find(second)
        if root_first != root_second:
            parents[root_second] = root_first

    tolerance = 5
    for h_idx, (h_kind, y, x0, x1) in enumerate(segments):
        if h_kind != "h":
            continue
        for v_idx, (v_kind, x, y0, y1) in enumerate(segments):
            if v_kind == "v" and x0 - tolerance <= x <= x1 + tolerance and y0 - tolerance <= y <= y1 + tolerance:
                union(h_idx, v_idx)

    components: dict[int, list[tuple[str, int, int, int]]] = {}
    for index, segment in enumerate(segments):
        components.setdefault(find(index), []).append(segment)

    candidates: list[tuple[list[int], list[int], list[OcrWord], list[str]]] = []
    for component in components.values():
        y_bounds = _cluster_positions(
            [position for kind, position, _, _ in component if kind == "h"],
            tolerance=8,
        )
        x_bounds = _cluster_positions(
            [position for kind, position, _, _ in component if kind == "v"],
            tolerance=8,
        )
        if len(y_bounds) < 3 or len(x_bounds) < 3:
            continue

        uncertainty: list[str] = []
        if y_bounds[-1] < height - 2:
            bottom_reaching_columns = {
                position
                for kind, position, start, end in component
                if kind == "v" and start < y_bounds[-1] and end >= height - 3
            }
            trailing_words = _words_in_interval(
                words, x_bounds[0], y_bounds[-1], x_bounds[-1], height
            )
            if len(bottom_reaching_columns) == len(x_bounds) and trailing_words:
                y_bounds.append(height)
                uncertainty.append(
                    "table_bottom_boundary_inferred_at_image_edge"
                )

        table_words = _words_in_interval(
            words, x_bounds[0], y_bounds[0], x_bounds[-1], y_bounds[-1]
        )
        candidates.append((x_bounds, y_bounds, table_words, uncertainty))

    candidates.sort(key=lambda item: (item[1][0], item[0][0]))
    return candidates


def _row_background_level(
    image: Image.Image, x_bounds: Sequence[int], y0: int, y1: int
) -> Optional[float]:
    gray = _to_flattened_grayscale(image)
    pixels = gray.load()
    if pixels is None:
        return None
    values: list[int] = []
    inset_y = min(3, max(0, (y1 - y0) // 5))
    for x0, x1 in zip(x_bounds, x_bounds[1:]):
        inset_x = min(3, max(0, (x1 - x0) // 5))
        for y in range(y0 + inset_y, max(y0 + inset_y, y1 - inset_y)):
            for x in range(x0 + inset_x, max(x0 + inset_x, x1 - inset_x)):
                value = pixels[x, y]
                if isinstance(value, int) and value >= 180:
                    values.append(value)
    return float(median(values)) if values else None


def _infer_header_row(
    image: Image.Image,
    x_bounds: Sequence[int],
    y_bounds: Sequence[int],
    rows: Sequence[DetectedRow],
) -> tuple[bool, Optional[str]]:
    """Infer headers from clear shading or concise labels above wrapped content."""
    if len(y_bounds) < 3:
        return False, None
    first = _row_background_level(image, x_bounds, y_bounds[0], y_bounds[1])
    remaining = [
        _row_background_level(image, x_bounds, y0, y1)
        for y0, y1 in zip(y_bounds[1:-1], y_bounds[2:])
    ]
    remaining = [value for value in remaining if value is not None]
    if first is None or not remaining:
        distinct_shading = False
    else:
        distinct_shading = abs(first - median(remaining)) >= 14
    if distinct_shading:
        return True, "distinct_row_background_shading"

    if len(rows) < 3 or not rows[0].cells:
        return False, None
    first_texts = [cell.text for cell in rows[0].cells if cell.text.strip()]
    if len(first_texts) < max(2, (len(rows[0].cells) * 3 + 4) // 5):
        return False, None
    if sum("\n" in text for text in first_texts) * 4 > len(first_texts):
        return False, None
    first_average_length = sum(len(text) for text in first_texts) / len(first_texts)
    body_rows = rows[1:]
    body_average_lengths = [
        sum(len(cell.text) for cell in row.cells if cell.text.strip())
        / max(1, sum(bool(cell.text.strip()) for cell in row.cells))
        for row in body_rows
    ]
    wrapped_row_count = sum(
        any("\n" in cell.text for cell in row.cells) for row in body_rows
    )
    if (
        body_average_lengths
        and wrapped_row_count * 2 >= len(body_rows)
        and first_average_length <= median(body_average_lengths) * 0.65
    ):
        return True, "concise_first_row_labels"
    return False, None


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

    if crossing_col > int(0.05 * len(inside_words)):
        reasons.append(
            f"{crossing_col}_words_cross_column_separators"
        )

    return reasons


def _build_table_from_grid(
    x_bounds: Sequence[int],
    y_bounds: Sequence[int],
    words: Sequence[OcrWord],
    *,
    table_index: int = 0,
    image: Optional[Image.Image] = None,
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
            cell_words = []
            for word in table_words:
                center_x = 0.5 * (word.bbox[0] + word.bbox[2])
                center_y = 0.5 * (word.bbox[1] + word.bbox[3])
                in_column = cx0 <= center_x < cx1 or (
                    c_idx == len(x_bounds) - 2 and center_x == cx1
                )
                in_row = ry0 <= center_y < ry1 or (
                    r_idx == len(y_bounds) - 2 and center_y == ry1
                )
                if in_column and in_row:
                    cell_words.append(word)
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
                    ocr_confidence=mean_conf,
                    assignment_confidence=1.0,
                    assignment_uncertain=False,
                    reading_order=r_idx * (len(x_bounds) - 1) + c_idx,
                    recognition_source="page" if cell_words else "none",
                    word_count=len(cell_words),
                    is_empty=not bool(cell_words),
                )
            )
        rows.append(
            DetectedRow(
                row_index=r_idx,
                bbox=[tx0, ry0, tx1, ry1],
                is_header=False,
                cells=cells,
            )
        )

    header_detected, header_detection = (
        _infer_header_row(image, x_bounds, y_bounds, rows)
        if image is not None
        else (False, None)
    )
    if header_detected and rows:
        rows[0].is_header = True
    columns = [
        DetectedColumn(
            col_index=col_idx,
            bbox=[x_bounds[col_idx], ty0, x_bounds[col_idx + 1], ty1],
            header_text=(
                rows[0].cells[col_idx].text if header_detected else ""
            ),
        )
        for col_idx in range(len(x_bounds) - 1)
    ]

    reasons = list(extra_uncertainty) + _assess_grid_uncertainty(
        x_bounds, y_bounds, table_words
    )
    assignment_confidence = 0.5 if reasons else 1.0
    for row in rows:
        for cell in row.cells:
            cell.assignment_confidence = assignment_confidence
            cell.assignment_uncertain = bool(reasons)
            cell.uncertain = bool(reasons)
    table = DetectedTable(
        table_index=table_index,
        bbox=[tx0, ty0, tx1, ty1],
        row_count=len(rows),
        col_count=max(0, len(x_bounds) - 1),
        rows=rows,
        detection_method=detection_method,
        columns=columns,
        header_detection=header_detection,
        uncertain=bool(reasons),
        uncertainty_reasons=reasons,
    )
    return table, outside_words


def _detect_borderless_table(
    words: Sequence[OcrWord],
    page_width: int,
    page_height: int,
    y_lines: Sequence[int],
    *,
    image: Optional[Image.Image] = None,
    table_index: int = 0,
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
        table_index=table_index,
        image=image,
        detection_method=method,
        extra_uncertainty=uncertainty,
    )


def _borderless_grid_candidates(
    words: Sequence[OcrWord],
    page_width: int,
    page_height: int,
    *,
    image: Optional[Image.Image] = None,
    first_table_index: int = 0,
) -> list[tuple[DetectedTable, list[OcrWord]]]:
    """Find aligned word-box tables in vertically separated page sections."""
    visual_lines = _group_words_into_visual_lines(words)
    if len(visual_lines) < 2:
        return []

    line_heights = [
        max(1, max(word.bbox[3] for word in line) - min(word.bbox[1] for word in line))
        for line in visual_lines
    ]
    median_height = float(median(line_heights))
    section_gap = max(24, int(round(median_height * 2.6)))
    sections: list[list[list[OcrWord]]] = []
    current: list[list[OcrWord]] = [visual_lines[0]]
    for line in visual_lines[1:]:
        gap = min(word.bbox[1] for word in line) - max(
            word.bbox[3] for word in current[-1]
        )
        if gap > section_gap:
            sections.append(current)
            current = []
        current.append(line)
    sections.append(current)

    found: list[tuple[DetectedTable, list[OcrWord]]] = []
    for section in sections:
        if len(section) < 2:
            continue
        section_heights = [
            max(word.bbox[3] for word in line) - min(word.bbox[1] for word in line)
            for line in section
        ]
        med_height = float(median(section_heights))
        run_gap = max(18, int(round(med_height * 1.5)))
        all_runs: list[tuple[int, int, int, int, list[OcrWord]]] = []
        for row_idx, line in enumerate(section):
            runs: list[list[OcrWord]] = []
            current_run: list[OcrWord] = []
            for word in sorted(line, key=lambda item: item.bbox[0]):
                if current_run and word.bbox[0] - current_run[-1].bbox[2] >= run_gap:
                    runs.append(current_run)
                    current_run = []
                current_run.append(word)
            if current_run:
                runs.append(current_run)
            for run in runs:
                all_runs.append(
                    (
                        row_idx,
                        run[0].bbox[0],
                        run[-1].bbox[2],
                        run[0].bbox[1],
                        run,
                    )
                )

        anchors: list[dict[str, Any]] = []
        anchor_tolerance = max(12, int(round(med_height * 1.25)))
        for row_idx, start_x, end_x, _, run in sorted(all_runs, key=lambda item: item[1]):
            match = min(
                anchors,
                key=lambda anchor: abs(anchor["center"] - start_x),
                default=None,
            )
            if match is None or abs(match["center"] - start_x) > anchor_tolerance:
                anchors.append(
                    {
                        "center": start_x,
                        "starts": [start_x],
                        "ends": [end_x],
                        "rows": {row_idx},
                        "runs": [(row_idx, run)],
                    }
                )
            else:
                match["starts"].append(start_x)
                match["ends"].append(end_x)
                match["rows"].add(row_idx)
                match["runs"].append((row_idx, run))
                match["center"] = int(round(sum(match["starts"]) / len(match["starts"])))

        columns = sorted(
            (anchor for anchor in anchors if len(anchor["rows"]) >= 2),
            key=lambda anchor: anchor["center"],
        )
        if len(columns) < 2:
            continue

        row_column_hits: list[set[int]] = [set() for _ in section]
        for col_idx, column in enumerate(columns):
            for row_idx, _ in column["runs"]:
                row_column_hits[row_idx].add(col_idx)
        multi_column_rows = [
            row_idx for row_idx, hits in enumerate(row_column_hits) if len(hits) >= 2
        ]
        if len(multi_column_rows) < 2:
            continue

        first_row, last_row = multi_column_rows[0], multi_column_rows[-1]
        candidate_lines = section[first_row : last_row + 1]
        candidate_words = [word for line in candidate_lines for word in line]
        candidate_hits = row_column_hits[first_row : last_row + 1]
        if len(columns) > 2 and not all(
            any(col_idx in hits for hits in candidate_hits)
            for col_idx in range(len(columns))
        ):
            continue

        padding = max(2, int(round(med_height * 0.25)))
        x_bounds = [max(0, min(columns[0]["starts"]) - padding)]
        for left, right in zip(columns, columns[1:]):
            left_edge = max(left["ends"])
            right_edge = min(right["starts"])
            if left_edge >= right_edge:
                x_bounds.append(int(round((left["center"] + right["center"]) / 2)))
            else:
                x_bounds.append(int(round((left_edge + right_edge) / 2)))
        x_bounds.append(min(page_width, max(columns[-1]["ends"]) + padding))
        x_bounds = sorted(set(x_bounds))
        if len(x_bounds) < 3:
            continue

        row_extents = [
            (
                min(word.bbox[1] for word in line),
                max(word.bbox[3] for word in line),
            )
            for line in candidate_lines
        ]
        y_bounds = [max(0, row_extents[0][0] - padding)]
        uncertainty: list[str] = []
        for previous, following in zip(row_extents, row_extents[1:]):
            gap = following[0] - previous[1]
            boundary = int(round((previous[1] + following[0]) / 2))
            if boundary <= y_bounds[-1] or boundary >= following[0]:
                uncertainty.append("borderless_row_boundary_overlap")
                boundary = max(y_bounds[-1] + 1, following[0])
            y_bounds.append(boundary)
            if gap > med_height * 1.5:
                uncertainty.append("borderless_table_row_wrapping_may_be_ambiguous")
        y_bounds.append(min(page_height, row_extents[-1][1] + padding))
        if len(y_bounds) < 3 or any(
            right <= left for left, right in zip(y_bounds, y_bounds[1:])
        ):
            continue

        table, _ = _build_table_from_grid(
            x_bounds,
            y_bounds,
            candidate_words,
            table_index=first_table_index + len(found),
            image=image,
            detection_method="aligned_word_boxes",
            extra_uncertainty=uncertainty,
        )
        found.append((table, candidate_words))

    return found


def _build_text_blocks(words: Sequence[OcrWord]) -> list[DetectedTextBlock]:
    """Group words outside tables into paragraphs using vertical spacing."""
    visual_lines = _group_words_into_visual_lines(words)
    if not visual_lines:
        return []
    heights = [
        max(word.bbox[3] for word in line) - min(word.bbox[1] for word in line)
        for line in visual_lines
    ]
    line_gap_limit = max(22, int(round(median(heights) * 1.8)))

    grouped_lines: list[list[list[OcrWord]]] = []
    current = [visual_lines[0]]
    for line in visual_lines[1:]:
        gap = min(word.bbox[1] for word in line) - max(
            word.bbox[3] for word in current[-1]
        )
        if gap > line_gap_limit:
            grouped_lines.append(current)
            current = []
        current.append(line)
    grouped_lines.append(current)

    blocks: list[DetectedTextBlock] = []
    for block_index, lines in enumerate(grouped_lines):
        block_words = [word for line in lines for word in line]
        text = "\n".join(" ".join(word.text for word in line) for line in lines)
        blocks.append(
            DetectedTextBlock(
                block_index=block_index,
                bbox=[
                    min(word.bbox[0] for word in block_words),
                    min(word.bbox[1] for word in block_words),
                    max(word.bbox[2] for word in block_words),
                    max(word.bbox[3] for word in block_words),
                ],
                text=text,
                words=block_words,
            )
        )
    return blocks


def _page_blocks(
    text_blocks: Sequence[DetectedTextBlock], tables: Sequence[DetectedTable]
) -> list[LayoutBlock]:
    items: list[tuple[int, int, LayoutBlock]] = []
    for text_block in text_blocks:
        items.append(
            (
                text_block.bbox[1],
                text_block.bbox[0],
                LayoutBlock(
                    block_index=0,
                    block_type="text",
                    bbox=text_block.bbox,
                    text=text_block.text,
                    text_block_index=text_block.block_index,
                ),
            )
        )
    for table in tables:
        items.append(
            (
                table.bbox[1],
                table.bbox[0],
                LayoutBlock(
                    block_index=0,
                    block_type="table",
                    bbox=table.bbox,
                    table_index=table.table_index,
                ),
            )
        )
    items.sort(key=lambda item: (item[0], item[1]))
    blocks = [item[2] for item in items]
    for block_index, block in enumerate(blocks):
        block.block_index = block_index
    return blocks


def layout_to_text(analysis: PageLayoutAnalysis) -> str:
    """Render reading-order blocks as plain text with tabular rows kept intact."""
    text_blocks = {block.block_index: block for block in analysis.text_blocks}
    tables = {table.table_index: table for table in analysis.tables}
    rendered: list[str] = []
    for block in analysis.blocks:
        if block.block_type == "text" and block.text_block_index in text_blocks:
            rendered.append(text_blocks[block.text_block_index].text)
        elif block.block_type == "table" and block.table_index in tables:
            table = tables[block.table_index]
            rows = [
                " | ".join(cell.text for cell in row.cells)
                for row in table.rows
            ]
            rendered.append("\n".join(rows))
    return "\n\n".join(part for part in rendered if part)


def layout_to_dict(
    analysis: PageLayoutAnalysis,
    *,
    document_id: str,
    page_number: int,
    ocr_text: str,
    engine_name: str,
    engine_version: str,
    confidence: dict[str, Any],
) -> dict[str, Any]:
    """Serialize page layout, word geometry, confidence, and reading order."""
    tables = []
    for table in analysis.tables:
        table_data = asdict(table)
        table_data["table_id"] = f"{document_id}:{page_number}:{table.table_index}"
        tables.append(table_data)
    return {
        "schema_version": 1,
        "document_id": document_id,
        "page_number": page_number,
        "page_size": list(analysis.page_size),
        "layout_type": analysis.layout_type,
        "ocr_text": ocr_text,
        "text_blocks": [asdict(block) for block in analysis.text_blocks],
        "tables": tables,
        "reading_order": [asdict(block) for block in analysis.blocks],
        "warnings": list(analysis.warnings),
        "metadata": {
            "engine_name": engine_name,
            "engine_version": engine_version,
            "confidence": confidence,
            "confidence_semantics": (
                "Tesseract OCR confidence is an uncalibrated recognition signal; "
                "cell assignment confidence is a separate geometry heuristic."
            ),
        },
    }


def _html_text(text: str) -> str:
    return escape(text, quote=True).replace("\n", "<br>\n")


def _table_to_html(table: DetectedTable) -> str:
    table_attrs = f'data-table-index="{table.table_index}"'
    if table.uncertain:
        table_attrs += ' data-uncertain="true"'
    parts = [f"<table {table_attrs}>"]
    header_rows = [row for row in table.rows if row.is_header]
    body_rows = [row for row in table.rows if not row.is_header]
    if header_rows:
        parts.append("<thead>")
        for row in header_rows:
            parts.append("<tr>")
            parts.extend(f"<th>{_html_text(cell.text)}</th>" for cell in row.cells)
            parts.append("</tr>")
        parts.append("</thead>")
    parts.append("<tbody>")
    for row in body_rows:
        parts.append("<tr>")
        parts.extend(f"<td>{_html_text(cell.text)}</td>" for cell in row.cells)
        parts.append("</tr>")
    parts.extend(["</tbody>", "</table>"])
    return "\n".join(parts)


def _layout_html_body(analysis: PageLayoutAnalysis) -> list[str]:
    text_blocks = {block.block_index: block for block in analysis.text_blocks}
    tables = {table.table_index: table for table in analysis.tables}
    body: list[str] = []
    for warning in analysis.warnings:
        body.append(f'<p class="ocr-warning">{escape(warning)}</p>')
    for block in analysis.blocks:
        if block.block_type == "text" and block.text_block_index in text_blocks:
            body.append(f"<p>{_html_text(text_blocks[block.text_block_index].text)}</p>")
        elif block.block_type == "table" and block.table_index in tables:
            table = tables[block.table_index]
            if table.uncertainty_reasons:
                reason = "; ".join(table.uncertainty_reasons)
                body.append(f'<p class="ocr-warning">{escape(reason)}</p>')
            body.append(_table_to_html(table))
    return body


def _html_document(document_id: str, page_number: int, body: Sequence[str]) -> str:
    title = escape(f"OCR {document_id} page {page_number}")
    return (
        "<!doctype html>\n"
        '<html lang="kn">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{title}</title>\n"
        "</head>\n"
        "<body>\n"
        + "\n".join(body)
        + "\n</body>\n</html>\n"
    )


def layout_to_html(
    analysis: PageLayoutAnalysis,
    *,
    document_id: str,
    page_number: int,
) -> str:
    """Render semantic, escaped HTML in the detected page reading order."""
    return _html_document(
        document_id,
        page_number,
        _layout_html_body(analysis),
    )


def layout_regions_to_html(
    regions: Sequence[tuple[int, Sequence[int], PageLayoutAnalysis]],
    *,
    document_id: str,
    page_number: int,
) -> str:
    """Render separately analyzed OCR regions with explicit coordinate origins."""
    body: list[str] = []
    for region_index, bbox, analysis in regions:
        coordinates = " ".join(str(int(value)) for value in bbox)
        body.append(
            f'<section data-region-index="{region_index}" '
            f'data-page-bbox="{escape(coordinates)}">'
        )
        body.append(f"<h2>Region {region_index + 1}</h2>")
        body.extend(_layout_html_body(analysis))
        body.append("</section>")
    return _html_document(document_id, page_number, body)


def analyze_page_layout(
    image: Image.Image,
    words: Sequence[OcrWord],
) -> PageLayoutAnalysis:
    """Analyze image geometry and TSV word boxes to detect table vs. paragraph layout."""
    width, height = image.size
    warnings: list[str] = []
    if not words:
        warnings.append("No TSV words available for layout analysis.")

    tables: list[DetectedTable] = []
    assigned_word_ids: set[int] = set()
    seen_bounds: set[tuple[int, int, int, int]] = set()

    for (
        x_bounds,
        y_bounds,
        candidate_words,
        extra_uncertainty,
    ) in _bordered_grid_candidates(image, words):
        bounds = (x_bounds[0], y_bounds[0], x_bounds[-1], y_bounds[-1])
        if bounds in seen_bounds:
            continue
        seen_bounds.add(bounds)
        table, _ = _build_table_from_grid(
            x_bounds,
            y_bounds,
            words,
            table_index=len(tables),
            image=image,
            detection_method="image_gridline_segments_and_tsv",
            extra_uncertainty=extra_uncertainty,
        )
        tables.append(table)
        assigned_word_ids.update(id(word) for word in candidate_words)

    remaining_words = [word for word in words if id(word) not in assigned_word_ids]
    borderless_tables = _borderless_grid_candidates(
        remaining_words,
        width,
        height,
        image=image,
        first_table_index=len(tables),
    )
    for table, table_words in borderless_tables:
        tables.append(table)
        assigned_word_ids.update(id(word) for word in table_words)

    tables.sort(key=lambda table: (table.bbox[1], table.bbox[0]))
    for table_index, table in enumerate(tables):
        table.table_index = table_index
        if table.uncertain:
            warnings.append(
                f"Uncertain table {table_index} boundaries: "
                + ", ".join(table.uncertainty_reasons)
            )

    outside_words = [
        word for word in words if id(word) not in assigned_word_ids
    ]
    text_blocks = _build_text_blocks(outside_words)
    blocks = _page_blocks(text_blocks, tables)
    if any(table.uncertain for table in tables):
        layout_type = "uncertain"
    elif tables and text_blocks:
        layout_type = "mixed"
    elif tables:
        layout_type = "table"
    else:
        layout_type = "paragraph"

    return PageLayoutAnalysis(
        layout_type=layout_type,
        page_size=[width, height],
        tables=tables,
        outside_words=outside_words,
        warnings=warnings,
        text_blocks=text_blocks,
        blocks=blocks,
    )
