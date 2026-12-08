"""Accuracy check on a small born-digital PDF."""

from __future__ import annotations

import json

import pymupdf

from app.pipeline.export import export_all
from app.pipeline.extract import extract_pdf
from app.pipeline.reader import HybridPDFReader


def _sample_pdf(path) -> None:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 72), "Quarterly Results", fontsize=22, fontname="hebo")
    page.insert_text((72, 104), "Revenue by product line.", fontsize=11, fontname="helv")

    rows = [["Item", "Amount"], ["Widgets", "10"], ["Gadgets", "25"]]
    x0, y0 = 72, 130
    col_w = [180, 100]
    row_h = 22
    shape = page.new_shape()
    for row_index in range(len(rows)):
        for col_index in range(len(col_w)):
            left = x0 + sum(col_w[:col_index])
            top = y0 + row_index * row_h
            shape.draw_rect(pymupdf.Rect(left, top, left + col_w[col_index], top + row_h))
    shape.finish(width=1, color=(0, 0, 0))
    shape.commit()

    for row_index, row in enumerate(rows):
        for col_index, cell in enumerate(row):
            left = x0 + sum(col_w[:col_index]) + 6
            baseline = y0 + row_index * row_h + 15
            font = "hebo" if row_index == 0 else "helv"
            page.insert_text((left, baseline), cell, fontsize=11, fontname=font)

    page.insert_text((72, y0 + row_h * len(rows) + 36), "Prepared by finance.", fontsize=11, fontname="helv")
    document.save(path)
    document.close()


def test_digital_heading_table_and_exports(tmp_path):
    pdf_path = tmp_path / "quarterly.pdf"
    _sample_pdf(pdf_path)

    elements, errors, summary = extract_pdf(str(pdf_path), workers=1)
    assert errors == []
    assert summary["digital"] == 1
    assert summary["ocr"] == 0

    headings = [element.text for element in elements if element.type == "heading"]
    assert "Quarterly Results" in headings

    tables = [element for element in elements if element.type == "table"]
    assert len(tables) == 1
    flat = [cell for row in tables[0].rows for cell in row]
    assert "Item" in flat and "Amount" in flat
    assert "Widgets" in flat and "10" in flat
    assert "Gadgets" in flat and "25" in flat

    paragraphs = [element.text for element in elements if element.type == "paragraph"]
    assert any("Revenue by product line." in text for text in paragraphs)
    assert any("Prepared by finance." in text for text in paragraphs)
    assert not any("Widgets" in text for text in paragraphs)

    kinds = [(element.type, element.text) for element in elements]
    heading_at = next(index for index, item in enumerate(kinds) if item[0] == "heading")
    table_at = next(index for index, item in enumerate(kinds) if item[0] == "table")
    closing_at = next(index for index, item in enumerate(kinds) if "Prepared by finance." in item[1])
    assert heading_at < table_at < closing_at

    export_dir = tmp_path / "out"
    export_all(export_dir, "quarterly.pdf", 1, elements, errors)
    payload = json.loads((export_dir / "result.json").read_text(encoding="utf-8"))
    assert payload["source"] == "quarterly.pdf"
    assert payload["elements"][table_at]["rows"][1] == ["Widgets", "10"]
    markdown = (export_dir / "result.md").read_text(encoding="utf-8")
    assert "# Quarterly Results" in markdown
    assert "| Widgets | 10 |" in markdown
    assert "<!-- page 1 -->" in markdown
    assert (export_dir / "result.xlsx").stat().st_size > 0

    documents = HybridPDFReader(workers=1).load_data(pdf_path)
    assert any(doc.metadata.get("type") == "table" and "Widgets" in doc.text for doc in documents)
    assert any(doc.metadata.get("type") == "heading" and doc.text == "Quarterly Results" for doc in documents)


def test_prose_is_not_split_into_columns(tmp_path):
    pdf_path = tmp_path / "guide.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 80), "LPDDR & STORAGE", fontsize=16)
    page.insert_text((72, 110), "NVIDIA + SanDisk-style Interview", fontsize=14)
    page.insert_text((72, 150), "01. LPDDR & DRAM fundamentals - 15 questions", fontsize=11)
    page.insert_text((72, 170), "02. LPDDR clocks, timing and training - 15 questions", fontsize=11)
    document.save(pdf_path)
    document.close()

    elements, errors, summary = extract_pdf(str(pdf_path), workers=1)
    assert errors == []
    assert summary["digital"] == 1
    assert not any(element.type == "table" for element in elements)
    joined = " ".join(element.text for element in elements)
    assert "SanDisk-style Interview" in joined
    assert "DRAM fundamentals - 15 questions" in joined
    assert "timing and training - 15 questions" in joined
    assert not any("questions 02." in element.text for element in elements)


def test_borderless_aligned_table_stays_a_grid(tmp_path):
    pdf_path = tmp_path / "borderless.pdf"
    document = pymupdf.open()
    page = document.new_page()
    rows = [["Item", "Amount"], ["Widgets", "10"], ["Gadgets", "25"]]
    for index, row in enumerate(rows):
        y = 120 + index * 18
        page.insert_text((72, y), row[0], fontsize=11)
        page.insert_text((280, y), row[1], fontsize=11)
    document.save(pdf_path)
    document.close()

    elements, errors, _summary = extract_pdf(str(pdf_path), workers=1)
    assert errors == []
    tables = [element for element in elements if element.type == "table"]
    assert len(tables) == 1
    flat = [cell for row in tables[0].rows for cell in row]
    assert "Widgets" in flat and "10" in flat
    assert "Gadgets" in flat and "25" in flat
