"""OCRia-nano-1 scan path. Models run on this PC through LiteParse.

Digital pages never come through here. When the weights are missing, callers
fall back to Tesseract.
"""

from __future__ import annotations

import os
from pathlib import Path

import pymupdf

from app.pipeline.elements import Element

_ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("LITEPARSE_MODEL_DIR"):
    os.environ["LITEPARSE_MODEL_DIR"] = str(_ROOT / "models")

_TABLE_KINDS = {"table", "merged_table", "grid_fallback"}
_STATUS: tuple[bool, str] | None = None


class OcriaUnavailable(RuntimeError):
    pass


def reset_ocria_status() -> None:
    global _STATUS
    _STATUS = None


def ocria_status() -> tuple[bool, str]:
    global _STATUS
    if _STATUS is not None:
        return _STATUS
    try:
        from liteparse import models
    except ImportError:
        _STATUS = (False, "LiteParse is not installed, so scanned pages use Tesseract.")
        return _STATUS
    try:
        installed = models.list()
    except Exception as exc:
        _STATUS = (False, f"OCRia-nano could not be checked ({exc}). Scanned pages use Tesseract.")
        return _STATUS
    match = next((item for item in installed if item.name == "ocria-nano" and item.complete), None)
    if match is None:
        _STATUS = (
            False,
            "OCRia-nano models are not in the models folder. Scanned pages use Tesseract.",
        )
        return _STATUS
    _STATUS = (True, f"OCRia-nano {match.version}")
    return _STATUS


def extract_ocria_pages(path: str, page_numbers: list[int]) -> dict[int, list[Element]]:
    """Parse 1-based page numbers from a PDF. Raises OcriaUnavailable when models are missing."""
    if not page_numbers:
        return {}
    ok, message = ocria_status()
    if not ok:
        raise OcriaUnavailable(message)
    from liteparse import LiteParse

    parser = LiteParse(
        **_parser_options(),
        target_pages=_page_spec(page_numbers),
    )
    result = parser.parse(path)
    failed = {error.page_num for error in (result.page_errors or [])}
    found: dict[int, list[Element]] = {}
    for page in result.pages or []:
        if page.page_num in failed:
            continue
        found[page.page_num] = blocks_to_elements(page, page.page_num)
    return found


def extract_ocria_region(
    page: pymupdf.Page,
    page_number: int,
    region: tuple[float, float, float, float],
) -> list[Element]:
    """OCR one clip. Coordinates come back in that clip's space and are shifted onto the page."""
    ok, message = ocria_status()
    if not ok:
        raise OcriaUnavailable(message)
    from liteparse import LiteParse

    clip = pymupdf.Rect(*region)
    if clip.is_empty or clip.width < 2 or clip.height < 2:
        return []
    pixmap = page.get_pixmap(clip=clip, dpi=200, alpha=False)
    single = pymupdf.open()
    try:
        raster = single.new_page(width=clip.width, height=clip.height)
        raster.insert_image(raster.rect, pixmap=pixmap)
        payload = single.tobytes()
    finally:
        single.close()
    options = _parser_options()
    options["num_workers"] = 1
    parser = LiteParse(**options)
    result = parser.parse(payload)
    if not result.pages:
        return []
    elements = blocks_to_elements(result.pages[0], page_number, origin=(clip.x0, clip.y0))
    for element in elements:
        element.top += clip.y0
    return elements


def blocks_to_elements(page, page_number: int, origin: tuple[float, float] = (0.0, 0.0)) -> list[Element]:
    items = list(page.text_items or [])
    elements: list[Element] = []
    for block in page.blocks or []:
        kind = block.kind or ""
        if kind in {"rule", "figure"}:
            continue
        bbox = _shift(_box(block.bbox), origin)
        confidence = _confidence(block, items)
        top = bbox[1] if bbox else 0.0
        if kind in _TABLE_KINDS:
            rows = _table_rows(block)
            if not rows:
                text = _loose_text(block)
                if text:
                    elements.append(_paragraph(page_number, text, confidence, top, bbox))
                continue
            elements.append(
                Element(
                    type="table",
                    page=page_number,
                    rows=rows,
                    confidence=confidence,
                    source="ocria",
                    top=top,
                    bbox=bbox,
                )
            )
            continue
        text = _loose_text(block)
        if not text:
            continue
        if kind == "heading":
            level = int(block.level or 1)
            elements.append(
                Element(
                    type="heading",
                    page=page_number,
                    text=text,
                    level=min(6, max(1, level)),
                    confidence=confidence,
                    source="ocria",
                    top=top,
                    bbox=bbox,
                )
            )
            continue
        elements.append(_paragraph(page_number, text, confidence, top, bbox))
    if elements:
        return elements
    for item in items:
        text = (item.text or "").strip()
        if not text:
            continue
        bbox = _shift((float(item.x), float(item.y), float(item.x + item.width), float(item.y + item.height)), origin)
        elements.append(
            _paragraph(
                page_number,
                text,
                float(item.confidence or 0.9),
                bbox[1],
                bbox,
            )
        )
    return elements


def _parser_options() -> dict:
    workers = max(1, (os.cpu_count() or 2) - 1)
    return {
        "ocr_backend": "ocria-nano",
        "extract_blocks": True,
        "quiet": True,
        "continue_on_page_error": True,
        "num_workers": workers,
        "max_pages": 10000,
    }


def _page_spec(page_numbers: list[int]) -> str:
    numbers = sorted(set(page_numbers))
    ranges: list[str] = []
    start = previous = numbers[0]
    for number in numbers[1:]:
        if number == previous + 1:
            previous = number
            continue
        ranges.append(f"{start}-{previous}" if start != previous else str(start))
        start = previous = number
    ranges.append(f"{start}-{previous}" if start != previous else str(start))
    return ",".join(ranges)


def _loose_text(block) -> str:
    if block.kind == "list_item":
        marker = (block.marker or "•").strip()
        body = (block.text or "").strip()
        return f"{marker} {body}".strip() if body else marker
    if block.lines:
        return "\n".join(line for line in block.lines if line).strip()
    return " ".join((block.text or "").split())


def _table_rows(block) -> list[list[str]]:
    grid: list[list[str]] = []
    if block.header:
        grid.append([_cell_text(cell) for cell in block.header])
    for row in block.rows or []:
        grid.append([_cell_text(cell) for cell in row])
    return [row for row in grid if any(cell.strip() for cell in row)]


def _cell_text(cell) -> str:
    return " ".join((cell.text or "").split())


def _paragraph(page_number: int, text: str, confidence: float, top: float, bbox) -> Element:
    return Element(
        type="paragraph",
        page=page_number,
        text=text,
        confidence=confidence,
        source="ocria",
        top=top,
        bbox=bbox,
    )


def _box(rect) -> tuple[float, float, float, float] | None:
    if rect is None:
        return None
    x = float(rect.x)
    y = float(rect.y)
    return (x, y, x + float(rect.width), y + float(rect.height))


def _shift(
    box: tuple[float, float, float, float] | None,
    origin: tuple[float, float],
) -> tuple[float, float, float, float] | None:
    if box is None:
        return None
    return (box[0] + origin[0], box[1] + origin[1], box[2] + origin[0], box[3] + origin[1])


def _confidence(block, items) -> float:
    scores: list[float] = []
    for index in block.text_item_indices or []:
        if 0 <= index < len(items) and items[index].confidence is not None:
            scores.append(float(items[index].confidence))
    box = _box(block.bbox)
    if not scores and box is not None:
        for item in items:
            if item.confidence is None:
                continue
            cx = float(item.x) + float(item.width) / 2
            cy = float(item.y) + float(item.height) / 2
            if box[0] <= cx <= box[2] and box[1] <= cy <= box[3]:
                scores.append(float(item.confidence))
    if not scores:
        return 0.9
    return sum(scores) / len(scores)
