"""Tesseract fallback for scanned pages and uncovered image regions."""

from __future__ import annotations

import os
from statistics import median

import pymupdf
import numpy as np

from app.pipeline.elements import Element

try:
    import cv2
except ImportError:  # pragma: no cover - installed with requirements
    cv2 = None

try:
    import pytesseract
    from pytesseract import Output
except ImportError:  # pragma: no cover
    pytesseract = None
    Output = None


class TesseractMissing(RuntimeError):
    pass


_STATUS: tuple[bool, str] | None = None


def configure_tesseract() -> None:
    if pytesseract is None:
        return
    command = os.environ.get("TESSERACT_CMD")
    if command:
        pytesseract.pytesseract.tesseract_cmd = command
        return
    default = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    if os.path.isfile(default):
        pytesseract.pytesseract.tesseract_cmd = default


def tesseract_status() -> tuple[bool, str]:
    global _STATUS
    if _STATUS is not None:
        return _STATUS
    configure_tesseract()
    if pytesseract is None:
        _STATUS = (False, "pytesseract is not installed.")
        return _STATUS
    try:
        version = str(pytesseract.get_tesseract_version())
    except (SystemExit, Exception):
        _STATUS = (
            False,
            "Tesseract 5 is not available, so scanned pages cannot be read yet. "
            "Digital PDFs still extract. Install Tesseract 5 and set TESSERACT_CMD, or place "
            r"tesseract.exe at C:\Program Files\Tesseract-OCR\tesseract.exe with eng.traineddata.",
        )
        return _STATUS
    _STATUS = (True, f"Tesseract {version}")
    return _STATUS


def reset_tesseract_status() -> None:
    global _STATUS
    _STATUS = None


def render_clip(page: pymupdf.Page, clip: tuple[float, float, float, float] | None, dpi: int = 300):
    if cv2 is None:
        raise RuntimeError("opencv-python-headless is not installed.")
    scale = dpi / 72.0
    matrix = pymupdf.Matrix(scale, scale)
    rect = pymupdf.Rect(*clip) if clip else None
    pixmap = page.get_pixmap(matrix=matrix, clip=rect, alpha=False)
    image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, pixmap.n)
    if pixmap.n == 4:
        image = cv2.cvtColor(image, cv2.COLOR_RGBA2BGR)
    elif pixmap.n == 1:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    else:
        image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
    return image, scale


def extract_ocr_page(page: pymupdf.Page, page_number: int, regions: list[tuple[float, float, float, float]]) -> list[Element]:
    elements: list[Element] = []
    full = regions and len(regions) == 1 and _same_box(regions[0], page.rect)
    if full or not regions:
        image, scale = render_clip(page, None)
        elements.extend(extract_ocr_image(image, page_number, page.rect.y0, scale, page.rect.x0))
        return elements
    for region in regions:
        image, scale = render_clip(page, region)
        elements.extend(extract_ocr_image(image, page_number, region[1], scale, region[0]))
    return elements


def extract_ocr_image(
    image: np.ndarray,
    page_number: int,
    top_offset: float,
    scale: float,
    origin_x: float = 0.0,
) -> list[Element]:
    """OCR one rendered page or clip. `scale` is pixels per PDF point."""
    ok, message = tesseract_status()
    if not ok:
        raise TesseractMissing(message)
    gray = _prepare(image)
    words = _recognize_words(gray)
    tables, used = _bordered_tables(gray, words, page_number, top_offset, scale, origin_x)
    for word in words:
        if id(word) in used:
            word["used"] = True
    borderless, used_lines = _borderless_tables(words, page_number, top_offset, scale, origin_x)
    tables.extend(borderless)
    lines = _lines_from_words(words, skip_used=True, extra_used=used_lines)
    text_elements = _elements_from_lines(lines, page_number, top_offset, scale, origin_x)
    elements = text_elements + tables
    elements.sort(key=lambda element: element.top)
    return elements


def _same_box(box: tuple, rect: pymupdf.Rect, tol: float = 2.0) -> bool:
    return (
        abs(box[0] - rect.x0) <= tol
        and abs(box[1] - rect.y0) <= tol
        and abs(box[2] - rect.x1) <= tol
        and abs(box[3] - rect.y1) <= tol
    )


def _prepare(image: np.ndarray) -> np.ndarray:
    if cv2 is None:
        raise RuntimeError("opencv-python-headless is not installed.")
    cv2.ocl.setUseOpenCL(False)
    if image.ndim == 2:
        gray = image
    else:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return _deskew(gray)


def _deskew(gray: np.ndarray) -> np.ndarray:
    binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    coords = np.column_stack(np.where(binary > 0))
    if coords.shape[0] < 200:
        return gray
    angle = cv2.minAreaRect(coords)[-1]
    if angle < -45:
        angle = -(90 + angle)
    else:
        angle = -angle
    if abs(angle) < 0.4 or abs(angle) > 8:
        return gray
    height, width = gray.shape[:2]
    matrix = cv2.getRotationMatrix2D((width // 2, height // 2), angle, 1.0)
    return cv2.warpAffine(gray, matrix, (width, height), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def _ocr_lang() -> str:
    return os.environ.get("OCR_LANG", "eng")


def _recognize_words(gray: np.ndarray) -> list[dict]:
    data = pytesseract.image_to_data(
        gray,
        lang=_ocr_lang(),
        output_type=Output.DICT,
        config="--oem 1 --psm 3",
    )
    words = []
    count = len(data["text"])
    for index in range(count):
        text = (data["text"][index] or "").strip()
        try:
            conf = float(data["conf"][index])
        except (TypeError, ValueError):
            conf = -1
        if not text or conf < 0:
            continue
        words.append(
            {
                "text": text,
                "conf": conf,
                "x": int(data["left"][index]),
                "y": int(data["top"][index]),
                "w": int(data["width"][index]),
                "h": int(data["height"][index]),
                "block": int(data["block_num"][index]),
                "par": int(data["par_num"][index]),
                "line": int(data["line_num"][index]),
                "used": False,
            }
        )
    return words


def _bordered_tables(gray, words, page_number: int, top_offset: float, scale: float, origin_x: float):
    binary = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 15)
    height, width = binary.shape[:2]
    horizontal_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(width // 30, 24), 1))
    vertical_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(height // 30, 24)))
    horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN, horizontal_kernel)
    vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN, vertical_kernel)
    h_centers, h_boxes = _line_components(horizontal, "h")
    v_centers, v_boxes = _line_components(vertical, "v")
    tables = []
    used: set[int] = set()
    if len(h_centers) < 3 or len(v_centers) < 3:
        return tables, used

    y_groups = _cluster(sorted(h_centers), gap=max(28, height * 0.04))
    for group in y_groups:
        ys = _unique_positions(group, tol=6)
        if len(ys) < 3:
            continue
        y0, y1 = ys[0], ys[-1]
        xs = []
        for center, box in zip(v_centers, v_boxes):
            if box[3] < y0 - 8 or box[1] > y1 + 8:
                continue
            if min(box[3], y1) - max(box[1], y0) < (y1 - y0) * 0.4:
                continue
            xs.append(center)
        xs = _unique_positions(xs, tol=6)
        if len(xs) < 3:
            continue
        rows, confidences = _fill_grid(gray, words, xs, ys)
        if not rows:
            continue
        mean_conf = sum(confidences) / len(confidences) if confidences else 0.0
        outer = (xs[0], ys[0], xs[-1], ys[-1])
        tables.append(
            Element(
                type="table",
                page=page_number,
                rows=rows,
                confidence=max(0.0, min(mean_conf / 100.0, 1.0)),
                source="ocr",
                top=top_offset + (ys[0] / scale),
                bbox=_pdf_box(outer[0], outer[1], outer[2] - outer[0], outer[3] - outer[1], origin_x, top_offset, scale),
            )
        )
        for word in words:
            cx = word["x"] + word["w"] / 2
            cy = word["y"] + word["h"] / 2
            if outer[0] <= cx <= outer[2] and outer[1] <= cy <= outer[3]:
                used.add(id(word))
    return tables, used


def _line_components(mask: np.ndarray, orientation: str):
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, 8)
    centers = []
    boxes = []
    for index in range(1, count):
        x, y, w, h, _area = stats[index]
        if orientation == "h" and w >= 40 and h <= 14:
            centers.append(y + h / 2.0)
            boxes.append((x, y, x + w, y + h))
        elif orientation == "v" and h >= 28 and w <= 14:
            centers.append(x + w / 2.0)
            boxes.append((x, y, x + w, y + h))
    return centers, boxes


def _cluster(values: list[float], gap: float) -> list[list[float]]:
    if not values:
        return []
    groups = [[values[0]]]
    for value in values[1:]:
        if value - groups[-1][-1] <= gap:
            groups[-1].append(value)
        else:
            groups.append([value])
    return groups


def _unique_positions(values: list[float], tol: float) -> list[float]:
    ordered = sorted(values)
    if not ordered:
        return []
    unique = [ordered[0]]
    for value in ordered[1:]:
        if value - unique[-1] <= tol:
            unique[-1] = (unique[-1] + value) / 2
        else:
            unique.append(value)
    return unique


def _fill_grid(gray, words, xs: list[float], ys: list[float]):
    """Assign the page OCR words to cells. Low-confidence cells are read again."""
    rows: list[list[str]] = []
    confidences: list[float] = []
    for y_index in range(len(ys) - 1):
        row: list[str] = []
        for x_index in range(len(xs) - 1):
            cell = (xs[x_index], ys[y_index], xs[x_index + 1], ys[y_index + 1])
            if cell[2] - cell[0] < 12 or cell[3] - cell[1] < 10:
                row.append("")
                continue
            inside = []
            for word in words:
                cx = word["x"] + word["w"] / 2
                cy = word["y"] + word["h"] / 2
                if cell[0] + 2 <= cx <= cell[2] - 2 and cell[1] + 2 <= cy <= cell[3] - 2:
                    inside.append(word)
            if not inside:
                row.append("")
                continue
            average = sum(word["conf"] for word in inside) / len(inside)
            if average >= 45:
                inside.sort(key=lambda word: (word["y"], word["x"]))
                row.append(" ".join(word["text"] for word in inside))
                confidences.append(average)
            else:
                text, conf = _ocr_cell(gray, cell)
                row.append(text or " ".join(word["text"] for word in sorted(inside, key=lambda word: (word["y"], word["x"]))))
                confidences.append(conf or average)
        rows.append(row)
    rows = _drop_empty_edges(rows)
    if len(rows) < 2 or not rows or max(len(row) for row in rows) < 2:
        return [], []
    nonempty = sum(1 for row in rows for cell in row if cell.strip())
    if nonempty < 3:
        return [], []
    return rows, confidences


def _ocr_cell(gray: np.ndarray, cell: tuple) -> tuple[str, float]:
    height, width = gray.shape[:2]
    x0 = max(0, int(cell[0]) + 2)
    y0 = max(0, int(cell[1]) + 2)
    x1 = min(width, int(cell[2]) - 2)
    y1 = min(height, int(cell[3]) - 2)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return "", 0.0
    crop = gray[y0:y1, x0:x1]
    crop = cv2.copyMakeBorder(crop, 8, 8, 8, 8, cv2.BORDER_CONSTANT, value=255)
    data = pytesseract.image_to_data(
        crop,
        lang=_ocr_lang(),
        output_type=Output.DICT,
        config="--oem 1 --psm 6",
    )
    parts = []
    confidences = []
    for index, raw in enumerate(data["text"]):
        text = (raw or "").strip()
        try:
            conf = float(data["conf"][index])
        except (TypeError, ValueError):
            conf = -1
        if not text or conf < 0:
            continue
        parts.append((int(data["top"][index]), int(data["left"][index]), text))
        confidences.append(conf)
    parts.sort()
    if not parts:
        return "", 0.0
    return " ".join(part[2] for part in parts), sum(confidences) / len(confidences)


def _drop_empty_edges(rows: list[list[str]]) -> list[list[str]]:
    if not rows:
        return []
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    while rows and not any(cell.strip() for cell in rows[0]):
        rows = rows[1:]
    while rows and not any(cell.strip() for cell in rows[-1]):
        rows = rows[:-1]
    while rows and width > 1 and all(not row[0].strip() for row in rows):
        rows = [row[1:] for row in rows]
        width -= 1
    while rows and width > 1 and all(not row[-1].strip() for row in rows):
        rows = [row[:-1] for row in rows]
        width -= 1
    return [row for row in rows if any(cell.strip() for cell in row)]


def _borderless_tables(words, page_number: int, top_offset: float, scale: float, origin_x: float):
    lines = _lines_from_words(words, skip_used=True, extra_used=set())
    tabular = []
    for line in lines:
        gaps = _gaps(line["words"])
        if 2 <= len(line["words"]) <= 8 and gaps and max(gaps) >= 28:
            tabular.append(line)
        else:
            tabular.append(None)
    runs: list[list[dict]] = []
    current: list[dict] = []
    for line in tabular:
        if line is None:
            if len(current) >= 3:
                runs.append(current)
            current = []
            continue
        if current:
            gap = line["y"] - (current[-1]["y"] + current[-1]["h"])
            if gap > max(current[-1]["h"] * 1.8, 18):
                if len(current) >= 3:
                    runs.append(current)
                current = [line]
                continue
        current.append(line)
    if len(current) >= 3:
        runs.append(current)

    tables = []
    used_ids: set[int] = set()
    for run in runs:
        counts = [len(line["words"]) for line in run]
        common = max(set(counts), key=counts.count)
        if common < 2 or counts.count(common) < max(3, int(len(counts) * 0.6)):
            continue
        columns = _column_edges(run)
        if len(columns) < 2:
            continue
        rows = []
        confidences = []
        ids = []
        for line in run:
            row = [""] * len(columns)
            for word in line["words"]:
                anchor = word["x"] + word["w"] / 2
                index = min(range(len(columns)), key=lambda item: abs(columns[item] - anchor))
                row[index] = (row[index] + " " + word["text"]).strip()
                confidences.append(word["conf"])
                ids.append(id(word))
            rows.append(row)
        nonempty = sum(1 for row in rows for cell in row if cell.strip())
        if nonempty < len(rows) * len(columns) * 0.45:
            continue
        mean_conf = sum(confidences) / len(confidences) if confidences else 0
        x0 = min(line["x"] for line in run)
        y0 = min(line["y"] for line in run)
        x1 = max(line["x"] + line["w"] for line in run)
        y1 = max(line["y"] + line["h"] for line in run)
        tables.append(
            Element(
                type="table",
                page=page_number,
                rows=rows,
                confidence=max(0.0, min((mean_conf / 100.0) * 0.75, 1.0)),
                source="ocr",
                top=top_offset + (y0 / scale),
                bbox=_pdf_box(x0, y0, x1 - x0, y1 - y0, origin_x, top_offset, scale),
            )
        )
        used_ids.update(ids)
    return tables, used_ids


def _gaps(words: list[dict]) -> list[float]:
    ordered = sorted(words, key=lambda word: word["x"])
    gaps = []
    for left, right in zip(ordered, ordered[1:]):
        gaps.append(right["x"] - (left["x"] + left["w"]))
    return gaps


def _column_edges(lines: list[dict]) -> list[float]:
    anchors = [word["x"] for line in lines for word in line["words"]]
    if not anchors:
        return []
    widths = [word["w"] for line in lines for word in line["words"]]
    tolerance = max(median(widths) * 0.8, 16)
    return _unique_positions(anchors, tol=tolerance)


def _lines_from_words(words: list[dict], skip_used: bool, extra_used: set[int]) -> list[dict]:
    groups: dict[tuple, list] = {}
    for word in words:
        if word.get("used") or id(word) in extra_used:
            continue
        if skip_used and word.get("used"):
            continue
        key = (word["block"], word["par"], word["line"])
        groups.setdefault(key, []).append(word)
    lines = []
    for group in groups.values():
        group.sort(key=lambda word: word["x"])
        lines.append(
            {
                "words": group,
                "text": " ".join(word["text"] for word in group),
                "conf": sum(word["conf"] for word in group) / len(group),
                "x": min(word["x"] for word in group),
                "y": min(word["y"] for word in group),
                "h": max(word["h"] for word in group),
                "w": max(word["x"] + word["w"] for word in group) - min(word["x"] for word in group),
            }
        )
    lines.sort(key=lambda line: (line["y"], line["x"]))
    return lines


def _pdf_box(x: float, y: float, w: float, h: float, origin_x: float, origin_y: float, scale: float):
    return (
        origin_x + x / scale,
        origin_y + y / scale,
        origin_x + (x + w) / scale,
        origin_y + (y + h) / scale,
    )


def _elements_from_lines(lines: list[dict], page_number: int, top_offset: float, scale: float, origin_x: float) -> list[Element]:
    if not lines:
        return []
    heights = [line["h"] for line in lines]
    body = float(median(heights)) if heights else 12.0
    elements: list[Element] = []
    buffer: list[dict] = []

    def flush() -> None:
        if not buffer:
            return
        text = _join_ocr_lines(buffer)
        if text:
            conf = sum(line["conf"] for line in buffer) / len(buffer)
            x0 = min(line["x"] for line in buffer)
            y0 = min(line["y"] for line in buffer)
            x1 = max(line["x"] + line["w"] for line in buffer)
            y1 = max(line["y"] + line["h"] for line in buffer)
            elements.append(
                Element(
                    type="paragraph",
                    page=page_number,
                    text=text,
                    confidence=max(0.0, min(conf / 100.0, 1.0)),
                    source="ocr",
                    top=top_offset + (y0 / scale),
                    bbox=_pdf_box(x0, y0, x1 - x0, y1 - y0, origin_x, top_offset, scale),
                )
            )
        buffer.clear()

    for line in lines:
        text = line["text"].strip()
        is_heading = (
            bool(text)
            and not text.isdigit()
            and len(text) <= 120
            and line["h"] >= body * 1.25
            and not text.endswith(".")
        )
        if is_heading:
            flush()
            level = 1 if line["h"] >= body * 1.7 else 2 if line["h"] >= body * 1.4 else 3
            elements.append(
                Element(
                    type="heading",
                    page=page_number,
                    text=text,
                    level=level,
                    confidence=max(0.0, min(line["conf"] / 100.0, 1.0)),
                    source="ocr",
                    top=top_offset + (line["y"] / scale),
                    bbox=_pdf_box(line["x"], line["y"], line["w"], line["h"], origin_x, top_offset, scale),
                )
            )
            continue
        if not buffer:
            buffer.append(line)
            continue
        gap = line["y"] - (buffer[-1]["y"] + buffer[-1]["h"])
        if gap <= max(buffer[-1]["h"] * 0.85, 10) and abs(line["h"] - buffer[-1]["h"]) <= max(body * 0.35, 6):
            buffer.append(line)
        else:
            flush()
            buffer.append(line)
    flush()
    return elements


def _join_ocr_lines(lines: list[dict]) -> str:
    joined = ""
    for line in lines:
        text = line["text"].strip()
        if not text:
            continue
        if not joined:
            joined = text
            continue
        if joined.endswith("-") and text[0].islower():
            joined = joined[:-1] + text
        else:
            joined = f"{joined} {text}"
    return joined
