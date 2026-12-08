# PDF extractor

Local tool for pulling headings, paragraphs, and tables out of a PDF, Excel workbook (.xlsx), or Word document (.docx). It runs on this PC and does not call a cloud service.

Selectable text is read from the PDF. That path keeps ruled tables as grids and is the accurate, fast one. Pages that are scans, or large images with no text on top of them, are read with OCRia-nano (LlamaIndex's local CPU model, through LiteParse). Tesseract runs only when those models are missing or a page fails. Each result can be downloaded as Excel, Markdown, and JSON.

## Offline setup (Python 3.11.9, Windows 64-bit)

Copy this whole folder to the offline PC. It already contains the app and the packages it needs:

- `wheels` — Windows wheels built for CPython 3.11. `scripts\run.bat` installs only from this folder.
- `models\ocria-nano` — OCRia-nano-1 weights and ONNX Runtime. Inference stays on this PC.
- `offline\python-3.11.9-amd64.exe` — the Python 3.11.9 installer, if that PC does not have it yet.

On the offline PC:

1. Run `offline\python-3.11.9-amd64.exe` if `py -3.11 -V` does not print `Python 3.11.9`. In the installer, leave **pip** and **py launcher** enabled. A 3.11.x install is enough; the wheels are not tied to a later patch.
2. Tesseract 5 is optional. Install it only as a fallback for when OCRia cannot read a page. The usual location is `C:\Program Files\Tesseract-OCR\tesseract.exe` with `tessdata\eng.traineddata`. Tesseract 3 is too old. If the exe is somewhere else, set `TESSERACT_CMD`. For another language on that fallback, add its traineddata file and set `OCR_LANG` (for example `eng+tam`).
3. From this folder, run `scripts\run.bat` the first time, then `scripts\start.bat` after that.

`scripts\run.bat` creates a Python 3.11 virtual environment, installs from `wheels` with no network, and starts the app. Later runs can use `scripts\start.bat`. It serves `http://localhost:8080` and points LiteParse at `models`. Other computers on the intranet can use `http://<this-pc>:8080`. Nothing is sent off the machine. `scripts\stop.bat` stops the app.

To rebuild the wheel folder on a connected PC that already has Python 3.11.9, run `scripts\download-wheels.bat`. To refresh the OCRia weights, run `scripts\download-ocria.bat`. The weights use the OCRia-nano-1 license in `models\ocria-nano\LICENSE`, which is separate from LiteParse's Apache-2.0 license.

Upload limit defaults to 200 MB. Override it with `MAX_UPLOAD_MB`.

## What the files contain

- Excel: a `Content` sheet in reading order, plus one sheet per table named `P{page}_T{n}`.
- Markdown: headings, paragraphs, GitHub tables, and a `<!-- page N -->` marker.
- JSON: `type`, `page`, `level`, `text`, `rows` for tables, `confidence`, and `source` (`digital`, `ocria`, or `ocr`).

Confidence is 1.0 for text taken from the PDF. OCRia confidence is the model's score on the words in that block. Tesseract confidence is used only on the fallback path. The preview shows the score so a weak scan is not treated as exact. `source` is `digital`, `ocria`, or `ocr` (Tesseract).

## Tests

```bat
.venv\Scripts\python -m pytest
```

The digital test builds a one-page PDF with a heading and a ruled table. The OCRia test runs when `models\ocria-nano` is installed. The Tesseract test runs only when `tesseract` is available.
