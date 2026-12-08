"""OCR fallback, skipped when the Tesseract binary is not installed."""

from __future__ import annotations

import numpy as np
import pytest

from app.pipeline.ocr import extract_ocr_image, tesseract_status


def _table_image() -> np.ndarray:
    import cv2

    image = np.full((420, 640, 3), 255, dtype=np.uint8)
    cv2.putText(image, "Invoice Summary", (40, 48), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 2, cv2.LINE_AA)
    origin_x, origin_y = 40, 80
    col_w = [220, 120]
    row_h = 48
    rows = [["Item", "Qty"], ["Bolt", "4"], ["Nut", "12"]]
    for row_index in range(len(rows) + 1):
        y = origin_y + row_index * row_h
        cv2.line(image, (origin_x, y), (origin_x + sum(col_w), y), (0, 0, 0), 2)
    for col_index in range(len(col_w) + 1):
        x = origin_x + sum(col_w[:col_index])
        cv2.line(image, (x, origin_y), (x, origin_y + row_h * len(rows)), (0, 0, 0), 2)
    for row_index, row in enumerate(rows):
        for col_index, cell in enumerate(row):
            x = origin_x + sum(col_w[:col_index]) + 12
            y = origin_y + row_index * row_h + 32
            cv2.putText(image, cell, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2, cv2.LINE_AA)
    cv2.putText(image, "Warehouse copy", (40, 280), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 1, cv2.LINE_AA)
    return image


@pytest.mark.skipif(not tesseract_status()[0], reason="Tesseract is not installed")
def test_bordered_table_ocr():
    elements = extract_ocr_image(_table_image(), page_number=1, top_offset=0.0, scale=300 / 72)
    tables = [element for element in elements if element.type == "table"]
    assert tables, "expected a bordered table"
    flat = " ".join(cell for row in tables[0].rows for cell in row)
    assert "Bolt" in flat
    assert "4" in flat
    assert "Nut" in flat
    assert any(element.type == "heading" and "Invoice" in element.text for element in elements)
    assert all(element.source == "ocr" for element in elements)
    assert tables[0].confidence > 0
