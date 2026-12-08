"""Excel and Word keep grids as tables and other text as text."""

from __future__ import annotations

from openpyxl import Workbook

from app.pipeline.extract import extract_document


def test_workbook_grid_and_plain_column(tmp_path):
    path = tmp_path / "notes.xlsx"
    workbook = Workbook()
    grid = workbook.active
    grid.title = "Scores"
    grid.append(["Name", "Score"])
    grid.append(["Ada", 10])
    grid.append(["Grace", 9])
    notes = workbook.create_sheet("Notes")
    notes.append(["Bring the timing log."])
    notes.append(["Ask about bank conflicts."])
    workbook.save(path)
    workbook.close()

    elements, errors, summary = extract_document(str(path))
    assert errors == []
    assert summary["digital"] == 2
    tables = [element for element in elements if element.type == "table"]
    assert len(tables) == 1
    assert tables[0].rows[0] == ["Name", "Score"]
    assert tables[0].rows[1] == ["Ada", "10"]
    paragraphs = [element.text for element in elements if element.type == "paragraph"]
    assert "Bring the timing log." in paragraphs
    assert "Ask about bank conflicts." in paragraphs
    assert any(element.type == "heading" and element.text == "Scores" for element in elements)


def test_docx_heading_paragraph_and_table(tmp_path):
    from docx import Document

    path = tmp_path / "guide.docx"
    document = Document()
    document.add_heading("LPDDR study", level=1)
    document.add_paragraph("Cover one topic per day.")
    table = document.add_table(rows=2, cols=2)
    table.rows[0].cells[0].text = "Topic"
    table.rows[0].cells[1].text = "Count"
    table.rows[1].cells[0].text = "DRAM"
    table.rows[1].cells[1].text = "15"
    document.save(path)

    elements, errors, summary = extract_document(str(path))
    assert errors == []
    assert summary == {"digital": 1, "ocr": 0, "mixed": 0}
    assert elements[0].type == "heading"
    assert elements[0].text == "LPDDR study"
    assert elements[1].type == "paragraph"
    assert elements[1].text == "Cover one topic per day."
    assert elements[2].type == "table"
    assert elements[2].rows == [["Topic", "Count"], ["DRAM", "15"]]
