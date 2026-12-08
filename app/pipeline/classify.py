"""Decide whether a page can use its text layer or needs OCR."""

from __future__ import annotations

from dataclasses import dataclass

import pymupdf

from app.pipeline.geometry import area, coverage

MIN_ALNUM = 25
LARGE_IMAGE_FRACTION = 0.12
# An image is "uncovered" when the text layer does not sit on top of it.
IMAGE_TEXT_OVERLAP = 0.35


@dataclass
class PagePlan:
    mode: str
    ocr_regions: list[tuple[float, float, float, float]]


def _alnum_count(text: str) -> int:
    return sum(1 for char in text if char.isalnum())


def _text_boxes(page: pymupdf.Page) -> list[tuple[float, float, float, float]]:
    boxes = []
    raw = page.get_text("dict") or {}
    for block in raw.get("blocks", []):
        if block.get("type") == 0:
            boxes.append(tuple(block["bbox"]))
    return boxes


def _image_boxes(page: pymupdf.Page) -> list[tuple[float, float, float, float]]:
    boxes: list[tuple[float, float, float, float]] = []
    for image in page.get_images(full=True):
        xref = image[0]
        try:
            for rect in page.get_image_rects(xref):
                boxes.append((rect.x0, rect.y0, rect.x1, rect.y1))
        except Exception:
            continue
    raw = page.get_text("dict") or {}
    for block in raw.get("blocks", []):
        if block.get("type") == 1 and block.get("bbox"):
            boxes.append(tuple(block["bbox"]))
    return boxes


def _dedupe(boxes: list[tuple[float, float, float, float]]) -> list[tuple[float, float, float, float]]:
    kept: list[tuple[float, float, float, float]] = []
    for box in boxes:
        if area(box) <= 1:
            continue
        if any(coverage([box], existing) > 0.9 and coverage([existing], box) > 0.9 for existing in kept):
            continue
        kept.append(box)
    return kept


def classify_page(page: pymupdf.Page) -> PagePlan:
    """Digital when the text layer is real. OCR a large image the text layer misses."""
    rect = page.rect
    page_box = (rect.x0, rect.y0, rect.x1, rect.y1)
    page_area = max(area(page_box), 1.0)
    text = page.get_text("text") or ""
    alnum = _alnum_count(text)
    text_boxes = _text_boxes(page)

    uncovered: list[tuple[float, float, float, float]] = []
    for box in _dedupe(_image_boxes(page)):
        if area(box) / page_area < LARGE_IMAGE_FRACTION:
            continue
        if coverage(text_boxes, box) < IMAGE_TEXT_OVERLAP:
            uncovered.append(box)

    if alnum >= MIN_ALNUM and not uncovered:
        return PagePlan("digital", [])
    if alnum >= MIN_ALNUM and uncovered:
        return PagePlan("mixed", uncovered)
    if uncovered and coverage(uncovered, page_box) < 0.7:
        return PagePlan("ocr", uncovered)
    return PagePlan("ocr", [page_box])
