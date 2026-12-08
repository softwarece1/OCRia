"""Run page classification and extraction, in parallel for long files."""

from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

import pymupdf
import pdfplumber

from app.pipeline.classify import classify_page
from app.pipeline.digital import extract_digital
from app.pipeline.elements import Element
from app.pipeline.geometry import Placed, reading_order
from app.pipeline.ocr import TesseractMissing, extract_ocr_page
from app.pipeline.ocria import OcriaUnavailable, extract_ocria_pages, extract_ocria_region, ocria_status

Progress = Callable[[int, int], None]

_STATE: dict = {}


def extract_document(path: str, workers: int | None = None, on_page: Progress | None = None):
    """Extract a PDF, Excel workbook, or Word document."""
    suffix = Path(path).suffix.lower()
    if suffix == ".pdf":
        return extract_pdf(path, workers=workers, on_page=on_page)
    if suffix in {".xlsx", ".xlsm"}:
        from app.pipeline.office import extract_workbook

        return extract_workbook(path, on_page=on_page)
    if suffix == ".docx":
        from app.pipeline.office import extract_docx

        return extract_docx(path, on_page=on_page)
    raise ValueError("Upload a PDF, an Excel workbook (.xlsx), or a Word document (.docx).")


def extract_pdf(
    path: str,
    workers: int | None = None,
    on_page: Progress | None = None,
) -> tuple[list[Element], list[dict], dict]:
    """Return elements, per-page errors, and a count of digital / ocr / mixed pages."""
    with pymupdf.open(path) as document:
        if document.needs_pass:
            raise ValueError("This PDF is encrypted. Remove the password and upload it again.")
        page_count = document.page_count
        plans = [classify_page(document[index]) for index in range(page_count)]
    if page_count == 0:
        return [], [], {"digital": 0, "ocr": 0, "mixed": 0}

    if workers is None:
        workers = max(1, (os.cpu_count() or 2) - 1)
    workers = max(1, min(workers, page_count))

    ordered: list[list[dict] | None] = [None] * page_count
    modes = [plan.mode for plan in plans]
    errors: list[dict] = []

    def store(index: int, payload: list[dict], error: str | None) -> None:
        ordered[index] = payload
        page_number = index + 1
        errors[:] = [item for item in errors if item["page"] != page_number]
        if error:
            errors.append({"page": page_number, "error": error})

    done = 0

    def tick() -> None:
        nonlocal done
        done += 1
        if on_page:
            on_page(done, page_count)

    digital_indexes = [index for index, plan in enumerate(plans) if plan.mode != "ocr"]
    if workers == 1 or not digital_indexes:
        document = pymupdf.open(path)
        plumber = pdfplumber.open(path)
        try:
            for index in digital_indexes:
                payload, error = _digital_open(document, plumber, index)
                store(index, payload, error)
                if plans[index].mode == "digital":
                    tick()
        finally:
            plumber.close()
            document.close()
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(path,)) as pool:
            futures = [pool.submit(_digital_index, index) for index in digital_indexes]
            for future in as_completed(futures):
                index, payload, error = future.result()
                store(index, payload, error)
                if plans[index].mode == "digital":
                    tick()

    ocr_indexes = [index for index, plan in enumerate(plans) if plan.mode == "ocr"]
    ocria_ready = ocria_status()[0]
    ocria_pages: dict[int, list[Element]] = {}
    ocria_error: str | None = None
    if ocr_indexes and ocria_ready:
        try:
            ocria_pages = extract_ocria_pages(path, [index + 1 for index in ocr_indexes])
        except Exception as exc:
            ocria_error = f"{type(exc).__name__}: {exc}"
            ocria_pages = {}

    document = pymupdf.open(path)
    try:
        for index in ocr_indexes:
            page_number = index + 1
            if page_number in ocria_pages and ocria_pages[page_number]:
                store(index, [element.to_dict() for element in ocria_pages[page_number]], None)
                tick()
                continue
            note = None
            if ocria_error:
                note = ocria_error
            payload, error = _tesseract_page(document[index], page_number, plans[index].ocr_regions, note)
            store(index, payload, error)
            tick()

        for index, plan in enumerate(plans):
            if plan.mode != "mixed":
                continue
            digital = [Element.from_dict(item) for item in (ordered[index] or [])]
            ocr_elements, error = _mixed_ocr(document[index], index + 1, plan.ocr_regions, ocria_ready)
            if error and not digital and not ocr_elements:
                store(index, [], error)
                continue
            merged = _merge_mixed(digital, ocr_elements, plan.ocr_regions, document[index])
            error_text = error if error and not ocr_elements else None
            store(index, [element.to_dict() for element in merged], error_text)
            tick()
    finally:
        document.close()

    elements: list[Element] = []
    for payload in ordered:
        for item in payload or []:
            elements.append(Element.from_dict(item))
    summary = {
        "digital": sum(1 for mode in modes if mode == "digital"),
        "ocr": sum(1 for mode in modes if mode == "ocr"),
        "mixed": sum(1 for mode in modes if mode == "mixed"),
    }
    return elements, errors, summary


def _init_worker(path: str) -> None:
    _STATE["doc"] = pymupdf.open(path)
    _STATE["plumber"] = pdfplumber.open(path)


def _digital_index(index: int) -> tuple[int, list[dict], str | None]:
    try:
        return index, *_digital_open(_STATE["doc"], _STATE["plumber"], index)
    except Exception as exc:
        return index, [], f"{type(exc).__name__}: {exc}"


def _digital_open(document, plumber, index: int) -> tuple[list[dict], str | None]:
    try:
        elements = extract_digital(document[index], plumber.pages[index], index + 1)
        return [element.to_dict() for element in elements], None
    except Exception as exc:
        return [], f"{type(exc).__name__}: {exc}"


def _tesseract_page(page, page_number: int, regions, prior_error: str | None) -> tuple[list[dict], str | None]:
    try:
        elements = extract_ocr_page(page, page_number, regions)
        return [element.to_dict() for element in elements], None
    except TesseractMissing as exc:
        notice = prior_error or str(exc)
        return [
            Element(
                type="paragraph",
                page=page_number,
                text=notice,
                confidence=0.0,
                source="ocr",
                top=0.0,
            ).to_dict()
        ], notice
    except Exception as exc:
        return [], f"{type(exc).__name__}: {exc}"


def _mixed_ocr(page, page_number: int, regions, ocria_ready: bool) -> tuple[list[Element], str | None]:
    if ocria_ready:
        collected: list[Element] = []
        try:
            for region in regions:
                collected.extend(extract_ocria_region(page, page_number, region))
            if collected:
                return collected, None
        except OcriaUnavailable as exc:
            return _tesseract_regions(page, page_number, regions, str(exc))
        except Exception as exc:
            return _tesseract_regions(page, page_number, regions, f"{type(exc).__name__}: {exc}")
    return _tesseract_regions(page, page_number, regions, None)


def _tesseract_regions(page, page_number: int, regions, prior_error: str | None) -> tuple[list[Element], str | None]:
    try:
        return extract_ocr_page(page, page_number, regions), None
    except TesseractMissing as exc:
        return [], prior_error or str(exc)
    except Exception as exc:
        return [], f"{type(exc).__name__}: {exc}"


def _merge_mixed(digital: list[Element], ocr_elements: list[Element], regions, page) -> list[Element]:
    ocr_elements = [element for element in ocr_elements if element.type == "table" or element.confidence >= 0.4]
    kept = []
    for element in digital:
        if element.bbox and _center_in_regions(element.bbox, regions):
            continue
        kept.append(element)
    placed = []
    for element in kept + ocr_elements:
        box = element.bbox or (0.0, element.top, 20.0, element.top + 12.0)
        placed.append(Placed(box, [element]))
    return reading_order(placed, float(page.rect.width))


def _center_in_regions(box: tuple[float, float, float, float], regions: list[tuple[float, float, float, float]]) -> bool:
    cx = (box[0] + box[2]) / 2
    cy = (box[1] + box[3]) / 2
    return any(region[0] <= cx <= region[2] and region[1] <= cy <= region[3] for region in regions)
