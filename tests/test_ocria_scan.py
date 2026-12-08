"""Scanned page goes through OCRia when the local models are installed."""

from __future__ import annotations

import pymupdf
import pytest

from app.pipeline.extract import extract_pdf
from app.pipeline.ocria import ocria_status


def _scanned_invoice(path) -> None:
    source = pymupdf.open()
    page = source.new_page(width=612, height=792)
    page.insert_text((72, 72), "Invoice Summary", fontsize=22, fontname="hebo")
    rows = [["Item", "Qty"], ["Bolt", "4"], ["Nut", "12"]]
    x0, y0 = 72, 110
    col_w = [180, 100]
    row_h = 28
    shape = page.new_shape()
    for row_index in range(len(rows) + 1):
        y = y0 + row_index * row_h
        shape.draw_line(pymupdf.Point(x0, y), pymupdf.Point(x0 + sum(col_w), y))
    for col_index in range(len(col_w) + 1):
        x = x0 + sum(col_w[:col_index])
        shape.draw_line(pymupdf.Point(x, y0), pymupdf.Point(x, y0 + row_h * len(rows)))
    shape.finish(width=1.2, color=(0, 0, 0))
    shape.commit()
    for row_index, row in enumerate(rows):
        for col_index, cell in enumerate(row):
            left = x0 + sum(col_w[:col_index]) + 8
            baseline = y0 + row_index * row_h + 20
            page.insert_text((left, baseline), cell, fontsize=12, fontname="helv")
    page.insert_text((72, y0 + row_h * len(rows) + 40), "Warehouse copy", fontsize=12, fontname="helv")
    pixmap = page.get_pixmap(dpi=200, alpha=False)
    scan = pymupdf.open()
    scanned = scan.new_page(width=612, height=792)
    scanned.insert_image(scanned.rect, pixmap=pixmap)
    scan.save(path)
    scan.close()
    source.close()


@pytest.mark.skipif(not ocria_status()[0], reason="OCRia-nano models are not installed")
def test_scanned_page_uses_ocria(tmp_path):
    pdf_path = tmp_path / "scan.pdf"
    _scanned_invoice(pdf_path)
    elements, errors, summary = extract_pdf(str(pdf_path), workers=1)
    assert errors == []
    assert summary == {"digital": 0, "ocr": 1, "mixed": 0}
    assert elements
    assert all(element.source == "ocria" for element in elements)
    text = " ".join(element.text for element in elements if element.type != "table")
    flat = text + " " + " ".join(cell for element in elements if element.rows for row in element.rows for cell in row)
    assert "Invoice" in flat
    assert "Bolt" in flat
    assert "Nut" in flat
    assert "Warehouse" in flat
