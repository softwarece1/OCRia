"""Extract headings, paragraphs, and tables from a PDF text layer."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import median

from app.pipeline.elements import Element
from app.pipeline.geometry import Placed, center_inside, horizontal_overlap, overlap_fraction, reading_order, union_box

LINE_SETTINGS = {
    "vertical_strategy": "lines",
    "horizontal_strategy": "lines",
    "snap_tolerance": 3,
    "join_tolerance": 3,
    "edge_min_length": 12,
    "min_words_vertical": 1,
    "min_words_horizontal": 1,
    "intersection_tolerance": 5,
}

TEXT_SETTINGS = {
    "vertical_strategy": "text",
    "horizontal_strategy": "text",
    "snap_tolerance": 4,
    "join_tolerance": 3,
    "intersection_tolerance": 5,
    "min_words_vertical": 2,
    "min_words_horizontal": 1,
}

BOLD_FLAG = 16


@dataclass
class FoundTable:
    bbox: tuple[float, float, float, float]
    rows: list[list[str]]
    score: float


@dataclass
class TextLine:
    text: str
    size: float
    bold: bool
    bbox: tuple[float, float, float, float]


def extract_digital(fitz_page, plumber_page, page_number: int) -> list[Element]:
    tables = find_tables(plumber_page)
    table_boxes = [table.bbox for table in tables]
    lines = _lines_outside_tables(fitz_page, table_boxes)
    body_size = _body_size(lines)
    segments = _split_around_tables(lines, tables)
    placed: list[Placed] = []
    for segment in segments:
        elements = _merge_segment(segment, body_size, page_number)
        if not elements:
            continue
        placed.append(Placed(union_box([line.bbox for line in segment]), elements))
    for table in tables:
        placed.append(
            Placed(
                table.bbox,
                [
                    Element(
                        type="table",
                        page=page_number,
                        rows=table.rows,
                        confidence=1.0,
                        source="digital",
                        top=table.bbox[1],
                        bbox=table.bbox,
                    )
                ],
            )
        )
    return reading_order(placed, float(fitz_page.rect.width))


def find_tables(plumber_page) -> list[FoundTable]:
    page_box = tuple(plumber_page.bbox)
    ruled = _collect_tables(plumber_page, LINE_SETTINGS, page_box, check_word_cuts=True)
    if ruled:
        return ruled
    return _collect_tables(plumber_page, TEXT_SETTINGS, page_box, check_word_cuts=True)


def _collect_tables(plumber_page, settings: dict, page_box: tuple, check_word_cuts: bool) -> list[FoundTable]:
    try:
        found = plumber_page.find_tables(table_settings=settings)
    except Exception:
        return []
    words = plumber_page.extract_words() if check_word_cuts else []
    scored: list[FoundTable] = []
    for table in found:
        if check_word_cuts and _slices_words(table, words):
            continue
        rows = _clean_rows(table.extract())
        bbox = tuple(table.bbox)
        score = _score_table(rows, bbox, page_box)
        if score <= 0:
            continue
        scored.append(FoundTable(bbox=bbox, rows=rows, score=score))
    scored.sort(key=lambda item: item.score, reverse=True)
    kept: list[FoundTable] = []
    for candidate in scored:
        if any(overlap_fraction(candidate.bbox, existing.bbox) > 0.5 for existing in kept):
            continue
        kept.append(candidate)
    kept.sort(key=lambda item: (item.bbox[1], item.bbox[0]))
    return kept


def _slices_words(table, words: list[dict]) -> bool:
    """A text-strategy grid is false when a column edge runs through a word."""
    cells = [cell for cell in (table.cells or []) if cell]
    if not cells or not words:
        return False
    xs = [edge for cell in cells for edge in (cell[0], cell[2])]
    left, right = min(xs), max(xs)
    edges = sorted({round(x, 1) for x in xs if left + 2 < x < right - 2})
    if not edges:
        return False
    box = table.bbox
    for word in words:
        if word["x1"] < box[0] or word["x0"] > box[2] or word["bottom"] < box[1] or word["top"] > box[3]:
            continue
        if any(word["x0"] + 1.0 < edge < word["x1"] - 1.0 for edge in edges):
            return True
    return False


def _clean_rows(raw) -> list[list[str]]:
    rows: list[list[str]] = []
    for raw_row in raw or []:
        cells = []
        for cell in raw_row:
            if cell is None:
                cells.append("")
            else:
                cells.append(" ".join(str(cell).replace("\x00", " ").split()))
        if any(cell.strip() for cell in cells):
            rows.append(cells)
    if not rows:
        return []
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    while width > 1 and all(not row[width - 1].strip() for row in rows):
        width -= 1
        rows = [row[:width] for row in rows]
    return rows


def _score_table(rows: list[list[str]], bbox: tuple, page_box: tuple) -> float:
    if len(rows) < 2:
        return 0.0
    columns = max(len(row) for row in rows)
    if columns < 2:
        return 0.0
    flat = [cell for row in rows for cell in row]
    nonempty = [cell for cell in flat if cell.strip()]
    if len(nonempty) < 3:
        return 0.0
    average = sum(len(cell) for cell in nonempty) / len(nonempty)
    if average > 80:
        return 0.0
    page_area = max((page_box[2] - page_box[0]) * (page_box[3] - page_box[1]), 1.0)
    cover = ((bbox[2] - bbox[0]) * (bbox[3] - bbox[1])) / page_area
    if cover > 0.9 and columns > 6:
        return 0.0
    fill = len(nonempty) / len(flat)
    ragged = sum(1 for row in rows if len(row) != columns)
    return fill * len(nonempty) - ragged * 2


def _lines_outside_tables(fitz_page, table_boxes: list[tuple]) -> list[TextLine]:
    raw = fitz_page.get_text("dict", sort=True) or {}
    lines: list[TextLine] = []
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            parsed = _parse_line(line)
            if parsed is None:
                continue
            if _inside_table(parsed.bbox, table_boxes):
                continue
            lines.append(parsed)
    lines.sort(key=lambda item: (item.bbox[1], item.bbox[0]))
    return lines


def _parse_line(line: dict) -> TextLine | None:
    parts: list[str] = []
    sizes: list[float] = []
    bold_flags: list[bool] = []
    for span in line.get("spans", []):
        text = (span.get("text") or "").replace("\x00", "")
        if not text:
            continue
        parts.append(text)
        weight = max(len(text.strip()), 1)
        size = float(span.get("size") or 0)
        if size <= 0:
            continue
        sizes.extend([size] * weight)
        bold_flags.extend([bool(int(span.get("flags") or 0) & BOLD_FLAG)] * weight)
    text = " ".join("".join(parts).split())
    if not text or not sizes:
        return None
    bbox = tuple(line["bbox"])
    return TextLine(
        text=text,
        size=median(sizes),
        bold=sum(bold_flags) >= max(len(bold_flags), 1) / 2,
        bbox=bbox,
    )


def _inside_table(bbox: tuple, table_boxes: list[tuple]) -> bool:
    if center_inside(bbox, table_boxes, pad=1.0):
        return True
    return any(overlap_fraction(bbox, box) >= 0.6 for box in table_boxes)


def _body_size(lines: list[TextLine]) -> float:
    sizes: list[float] = []
    for line in lines:
        sizes.extend([line.size] * max(len(line.text), 1))
    if not sizes:
        return 12.0
    return float(median(sizes))


def _split_around_tables(lines: list[TextLine], tables: list[FoundTable]) -> list[list[TextLine]]:
    if not lines:
        return []
    segments: list[list[TextLine]] = []
    current: list[TextLine] = []
    for line in lines:
        if current and _table_between(current[-1], line, tables):
            segments.append(current)
            current = []
        current.append(line)
    if current:
        segments.append(current)
    return segments


def _table_between(before: TextLine, after: TextLine, tables: list[FoundTable]) -> bool:
    top = before.bbox[3]
    bottom = after.bbox[1]
    if bottom < top:
        return False
    for table in tables:
        if table.bbox[1] >= top - 2 and table.bbox[3] <= bottom + 2:
            if horizontal_overlap(table.bbox, before.bbox) > 0 and horizontal_overlap(table.bbox, after.bbox) > 0:
                return True
    return False


def _merge_segment(lines: list[TextLine], body_size: float, page_number: int) -> list[Element]:
    elements: list[Element] = []
    buffer: list[TextLine] = []

    def flush() -> None:
        if not buffer:
            return
        box = union_box([item.bbox for item in buffer])
        elements.append(
            Element(
                type="paragraph",
                page=page_number,
                text=_join_lines(buffer),
                confidence=1.0,
                source="digital",
                top=box[1],
                bbox=box,
            )
        )
        buffer.clear()

    for line in lines:
        if _is_heading(line, body_size):
            flush()
            elements.append(
                Element(
                    type="heading",
                    page=page_number,
                    text=line.text,
                    level=_heading_level(line.size, body_size),
                    confidence=1.0,
                    source="digital",
                    top=line.bbox[1],
                    bbox=line.bbox,
                )
            )
            continue
        if not buffer:
            buffer.append(line)
            continue
        gap = line.bbox[1] - buffer[-1].bbox[3]
        same_size = abs(line.size - buffer[-1].size) <= 1.6
        # Only wrap lines that sit on the next baseline. A larger gap is a new paragraph.
        if same_size and 0 <= gap <= max(buffer[-1].size * 0.35, 2.5):
            buffer.append(line)
        else:
            flush()
            buffer.append(line)
    flush()
    return [element for element in elements if element.text.strip()]


def _is_heading(line: TextLine, body_size: float) -> bool:
    text = line.text.strip()
    if not text or text.isdigit() or len(text) > 140:
        return False
    if text.endswith(".") and len(text) > 50:
        return False
    if line.size >= body_size * 1.18:
        return True
    if line.bold and line.size >= body_size * 0.98 and len(text) <= 90 and not text.endswith("."):
        return True
    return False


def _heading_level(size: float, body_size: float) -> int:
    if size >= body_size * 1.55:
        return 1
    if size >= body_size * 1.28:
        return 2
    return 3


def _join_lines(lines: list[TextLine]) -> str:
    joined = ""
    for line in lines:
        text = line.text.strip()
        if not text:
            continue
        if not joined:
            joined = text
            continue
        if joined.endswith("-") and text[0].islower():
            joined = joined[:-1] + text
        else:
            joined = f"{joined} {text}"
    return joined
