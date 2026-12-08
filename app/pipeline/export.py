"""Write JSON, Markdown, and Excel from extracted elements."""

from __future__ import annotations

import json
import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.pipeline.elements import Element, table_to_markdown

_ILLEGAL_EXCEL = re.compile(r"[\000-\010\013\014\016-\037]")
_HEADER_FILL = PatternFill("solid", fgColor="1F4E3D")
_HEADER_FONT = Font(bold=True, color="FFFFFF", name="Calibri")
_BODY_FONT = Font(name="Calibri", size=11)
_THIN = Border(
    left=Side(style="thin", color="D9D1C3"),
    right=Side(style="thin", color="D9D1C3"),
    top=Side(style="thin", color="D9D1C3"),
    bottom=Side(style="thin", color="D9D1C3"),
)


def export_all(
    directory: Path,
    source_name: str,
    page_count: int,
    elements: list[Element],
    page_errors: list[dict],
) -> dict[str, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    paths = {
        "json": directory / "result.json",
        "md": directory / "result.md",
        "xlsx": directory / "result.xlsx",
    }
    write_json(paths["json"], source_name, page_count, elements, page_errors)
    write_markdown(paths["md"], source_name, elements)
    write_xlsx(paths["xlsx"], source_name, elements)
    return paths


def write_json(path: Path, source_name: str, page_count: int, elements: list[Element], page_errors: list[dict]) -> None:
    payload = {
        "source": source_name,
        "pages": page_count,
        "elements": [element.to_public() for element in elements],
        "page_errors": page_errors,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def write_markdown(path: Path, source_name: str, elements: list[Element]) -> None:
    lines = [f"Source: {source_name}", ""]
    current_page = None
    for element in elements:
        if element.page != current_page:
            current_page = element.page
            lines.append(f"<!-- page {current_page} -->")
            lines.append("")
        if element.type == "heading":
            level = min(max(element.level or 1, 1), 6)
            lines.append(f"{'#' * level} {element.text}")
            lines.append("")
        elif element.type == "table":
            lines.append(table_to_markdown(element.rows or []))
            lines.append("")
        else:
            lines.append(element.text)
            lines.append("")
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def write_xlsx(path: Path, source_name: str, elements: list[Element]) -> None:
    """One sheet per page, lines from top to bottom, in the same columns as the page."""
    workbook = Workbook()
    workbook.properties.title = source_name
    grouped: dict[int, list[Element]] = {}
    for element in elements:
        grouped.setdefault(element.page, []).append(element)
    if not grouped:
        workbook.active.title = "Page 1"
        workbook.save(path)
        return
    first = True
    for page in sorted(grouped):
        sheet = workbook.active if first else workbook.create_sheet()
        first = False
        sheet.title = f"Page {page}"[:31]
        _write_page_layout(sheet, grouped[page])
    workbook.save(path)


def _write_page_layout(sheet, items: list[Element]) -> None:
    prepared: list[tuple[int, list[str]]] = []
    width = 1
    for element in items:
        if element.type == "table":
            for offset, row in enumerate(element.rows or []):
                prepared.append(((element.line or 1) + offset, list(row)))
                width = max(width, len(row))
            continue
        parts = list(element.cells) if element.cells else [element.text]
        prepared.append((element.line or len(prepared) + 1, parts))
        width = max(width, len(parts))
    sheet.append(["Line"] + [""] * width)
    _style_header(sheet)
    for number, parts in prepared:
        values = [number] + [_excel_text(part) for part in parts]
        values.extend([""] * (width + 1 - len(values)))
        sheet.append(values)
    for row in sheet.iter_rows(min_row=2, max_row=sheet.max_row, max_col=sheet.max_column):
        for cell in row:
            cell.font = _BODY_FONT
            cell.alignment = Alignment(vertical="top", wrap_text=False)
    sheet.freeze_panes = "B2"
    sheet.column_dimensions["A"].width = 8
    sheet.auto_filter.ref = None
    _fit_columns(sheet)
    sheet.column_dimensions["A"].width = 8


def _table_sheet_name(page: int, number: int) -> str:
    name = f"P{page}_T{number}"
    return name[:31]


def _write_table_sheet(workbook: Workbook, title: str, rows: list[list[str]]) -> None:
    sheet = workbook.create_sheet(title)
    if not rows:
        sheet["A1"] = ""
        return
    for row in rows:
        sheet.append([_excel_text(cell) for cell in row])
    _style_header(sheet)
    for row in sheet.iter_rows(min_row=2, max_row=sheet.max_row, max_col=sheet.max_column):
        for cell in row:
            cell.font = _BODY_FONT
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            cell.border = _THIN
    _fit_columns(sheet)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions


def _style_header(sheet) -> None:
    for cell in sheet[1]:
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = _THIN


def _fit_columns(sheet, widths: list[int] | None = None) -> None:
    for index, column in enumerate(sheet.columns, start=1):
        if widths and index <= len(widths):
            sheet.column_dimensions[get_column_letter(index)].width = widths[index - 1]
            continue
        length = 0
        for cell in column:
            length = max(length, len(str(cell.value or "")))
        sheet.column_dimensions[get_column_letter(index)].width = min(max(length + 2, 10), 48)


def _excel_text(value: str) -> str:
    return _ILLEGAL_EXCEL.sub("", value or "")[:32767]
