"""Excel workbooks and Word documents. Grids stay tables. Other text stays text."""

from __future__ import annotations

from datetime import date, datetime

from openpyxl import load_workbook

from app.pipeline.elements import Element


def extract_workbook(path: str, on_page=None) -> tuple[list[Element], list[dict], dict]:
    workbook = load_workbook(path, data_only=True, read_only=True)
    try:
        sheets = list(workbook.worksheets)
        total = len(sheets)
        elements: list[Element] = []
        for index, sheet in enumerate(sheets, start=1):
            elements.extend(_sheet_elements(sheet, index))
            if on_page:
                on_page(index, total)
        return elements, [], {"digital": total, "ocr": 0, "mixed": 0}
    finally:
        workbook.close()


def extract_docx(path: str, on_page=None) -> tuple[list[Element], list[dict], dict]:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(path)
    elements: list[Element] = []
    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            element = _paragraph_element(Paragraph(child, document))
            if element is not None:
                elements.append(element)
        elif child.tag == qn("w:tbl"):
            rows = _docx_rows(Table(child, document))
            if rows:
                elements.append(
                    Element(
                        type="table",
                        page=1,
                        rows=rows,
                        confidence=1.0,
                        source="digital",
                        top=float(len(elements)),
                    )
                )
    if on_page:
        on_page(1, 1)
    return elements, [], {"digital": 1, "ocr": 0, "mixed": 0}


def _sheet_elements(sheet, page: int) -> list[Element]:
    rows = _used_rows(sheet)
    if not rows:
        return []
    title = (sheet.title or "").strip()
    elements: list[Element] = []
    if title:
        elements.append(
            Element(
                type="heading",
                page=page,
                text=title,
                level=2,
                confidence=1.0,
                source="digital",
                top=0.0,
            )
        )
    if _is_grid(rows):
        elements.append(
            Element(
                type="table",
                page=page,
                rows=rows,
                confidence=1.0,
                source="digital",
                top=1.0,
            )
        )
        return elements
    for index, row in enumerate(rows, start=1):
        text = " ".join(cell for cell in row if cell.strip())
        if text:
            elements.append(
                Element(
                    type="paragraph",
                    page=page,
                    text=text,
                    confidence=1.0,
                    source="digital",
                    top=float(index),
                )
            )
    return elements


def _used_rows(sheet) -> list[list[str]]:
    rows: list[list[str]] = []
    for raw in sheet.iter_rows(values_only=True):
        rows.append([_cell_text(value) for value in raw])
    if not rows:
        return []
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    while rows and not any(cell.strip() for cell in rows[-1]):
        rows.pop()
    while rows and width > 0 and all(not row[width - 1].strip() for row in rows):
        width -= 1
        rows = [row[:width] for row in rows]
    return [row for row in rows if any(cell.strip() for cell in row)]


def _is_grid(rows: list[list[str]]) -> bool:
    if not rows or max(len(row) for row in rows) < 2:
        return False
    return any(sum(1 for cell in row if cell.strip()) >= 2 for row in rows)


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        if value.hour == value.minute == value.second == 0:
            return value.date().isoformat()
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _paragraph_element(paragraph) -> Element | None:
    text = " ".join(paragraph.text.replace("\x00", " ").split())
    if not text:
        return None
    style = ""
    if paragraph.style is not None and paragraph.style.name:
        style = paragraph.style.name
    if style == "Title" or style.startswith("Heading"):
        level = 1 if style in {"Title", "Heading 1"} else 2 if style == "Heading 2" else 3
        return Element(
            type="heading",
            page=1,
            text=text,
            level=level,
            confidence=1.0,
            source="digital",
            top=0.0,
        )
    return Element(
        type="paragraph",
        page=1,
        text=text,
        confidence=1.0,
        source="digital",
        top=0.0,
    )


def _docx_rows(table) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in table.rows:
        cells = [" ".join(cell.text.replace("\x00", " ").split()) for cell in row.cells]
        if any(cell.strip() for cell in cells):
            rows.append(cells)
    return rows
