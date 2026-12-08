"""Box math shared by classification and reading order."""

from __future__ import annotations

from dataclasses import dataclass

from app.pipeline.elements import Element


def area(box: tuple[float, float, float, float]) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def intersection_area(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    x0 = max(a[0], b[0])
    y0 = max(a[1], b[1])
    x1 = min(a[2], b[2])
    y1 = min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)


def horizontal_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    return min(a[2], b[2]) - max(a[0], b[0])


def center_inside(box: tuple[float, float, float, float], regions: list[tuple[float, float, float, float]], pad: float = 1.5) -> bool:
    cx = (box[0] + box[2]) / 2
    cy = (box[1] + box[3]) / 2
    for region in regions:
        if region[0] - pad <= cx <= region[2] + pad and region[1] - pad <= cy <= region[3] + pad:
            return True
    return False


def overlap_fraction(box: tuple[float, float, float, float], region: tuple[float, float, float, float]) -> float:
    box_area = area(box)
    if box_area <= 0:
        return 0.0
    return intersection_area(box, region) / box_area


def coverage(boxes: list[tuple[float, float, float, float]], region: tuple[float, float, float, float]) -> float:
    """Fraction of region covered by boxes, sampled on a coarse grid."""
    width = region[2] - region[0]
    height = region[3] - region[1]
    if width <= 0 or height <= 0 or not boxes:
        return 0.0
    cols = 28
    rows = 36
    hits = 0
    for row in range(rows):
        y = region[1] + (row + 0.5) * height / rows
        for col in range(cols):
            x = region[0] + (col + 0.5) * width / cols
            for box in boxes:
                if box[0] <= x <= box[2] and box[1] <= y <= box[3]:
                    hits += 1
                    break
    return hits / (cols * rows)


def union_box(boxes: list[tuple[float, float, float, float]]) -> tuple[float, float, float, float]:
    return (
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    )


@dataclass
class Placed:
    bbox: tuple[float, float, float, float]
    elements: list[Element]


def reading_order(items: list[Placed], page_width: float) -> list[Element]:
    """Read narrow columns left to right, and full-width blocks in vertical order.

    A wide heading or table splits the page. Text above it is read first, then the
    wide block, then the columns below it.
    """
    if not items:
        return []
    wide: list[Placed] = []
    narrow: list[Placed] = []
    for item in items:
        if page_width > 0 and (item.bbox[2] - item.bbox[0]) >= page_width * 0.62:
            wide.append(item)
        else:
            narrow.append(item)
    wide.sort(key=lambda item: item.bbox[1])

    boundaries = [float("-inf")]
    boundaries.extend((item.bbox[1] + item.bbox[3]) / 2 for item in wide)
    boundaries.append(float("inf"))
    bands: list[list[Placed]] = [[] for _ in range(len(boundaries) - 1)]
    for item in narrow:
        center_y = (item.bbox[1] + item.bbox[3]) / 2
        for index in range(len(boundaries) - 1):
            if boundaries[index] <= center_y < boundaries[index + 1]:
                bands[index].append(item)
                break

    ordered: list[Element] = []
    for index, band in enumerate(bands):
        ordered.extend(_read_columns(band))
        if index < len(wide):
            ordered.extend(wide[index].elements)
    return ordered


def _read_columns(items: list[Placed]) -> list[Element]:
    if not items:
        return []
    remaining = sorted(items, key=lambda item: item.bbox[0])
    columns: list[list[Placed]] = []
    for item in remaining:
        matched = False
        item_width = max(item.bbox[2] - item.bbox[0], 1.0)
        for column in columns:
            left = min(entry.bbox[0] for entry in column)
            right = max(entry.bbox[2] for entry in column)
            overlap = min(item.bbox[2], right) - max(item.bbox[0], left)
            column_width = max(right - left, 1.0)
            if overlap > 0.3 * min(item_width, column_width):
                column.append(item)
                matched = True
                break
        if not matched:
            columns.append([item])
    columns.sort(key=lambda column: min(entry.bbox[0] for entry in column))
    ordered: list[Element] = []
    for column in columns:
        column.sort(key=lambda entry: entry.bbox[1])
        for entry in column:
            ordered.extend(entry.elements)
    return ordered
