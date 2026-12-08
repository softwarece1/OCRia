"""Local web app for offline PDF, Excel, and Word extraction."""

from __future__ import annotations

import os
import threading
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.pipeline.export import export_all
from app.pipeline.extract import extract_document
from app.pipeline.ocr import tesseract_status
from app.pipeline.ocria import ocria_status

JOBS = Path(__file__).resolve().parents[1] / "data" / "jobs"
STATIC = Path(__file__).resolve().parent / "static"
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_MB", "200")) * 1024 * 1024

app = FastAPI(title="Document extractor", docs_url=None, redoc_url=None)
_ALLOWED = {".pdf": b"%PDF", ".xlsx": b"PK", ".xlsm": b"PK", ".docx": b"PK"}
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health():
    ocria_ok, ocria_message = ocria_status()
    tesseract_ok, tesseract_message = tesseract_status()
    if ocria_ok and tesseract_ok:
        message = f"{ocria_message}. Tesseract is available as a fallback."
    elif ocria_ok:
        message = f"{ocria_message}. Tesseract is not available."
    elif tesseract_ok:
        message = ocria_message
    else:
        message = f"{ocria_message} {tesseract_message}"
    return {"ocria": ocria_ok, "tesseract": tesseract_ok, "message": message}


@app.post("/api/jobs")
async def create_job(file: UploadFile = File(...)):
    filename = Path(file.filename or "upload.pdf").name
    suffix = Path(filename).suffix.lower()
    if suffix not in _ALLOWED:
        raise HTTPException(
            status_code=400,
            detail="Upload a PDF, an Excel workbook (.xlsx), or a Word document (.docx).",
        )
    payload = await file.read()
    if not payload:
        raise HTTPException(status_code=400, detail="The file is empty.")
    if len(payload) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The file is larger than the upload limit.")
    if not payload.startswith(_ALLOWED[suffix]):
        raise HTTPException(status_code=400, detail="That file does not match its extension.")

    job_id = uuid.uuid4().hex
    directory = JOBS / job_id
    directory.mkdir(parents=True, exist_ok=True)
    source_path = directory / f"source{suffix}"
    source_path.write_bytes(payload)
    job = {
        "id": job_id,
        "filename": filename,
        "status": "queued",
        "pages_total": 0,
        "pages_done": 0,
        "modes": {"digital": 0, "ocr": 0, "mixed": 0},
        "elements": [],
        "page_errors": [],
        "error": None,
        "dir": str(directory),
        "source": str(source_path),
    }
    with _lock:
        _jobs[job_id] = job
    threading.Thread(target=_run_job, args=(job_id,), daemon=True).start()
    return {"id": job_id, "status": "queued"}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = _get_job(job_id)
    with _lock:
        return _public_job(job)


@app.get("/api/jobs/{job_id}/download")
def download(job_id: str, format: str = "json"):
    if format not in {"json", "md", "xlsx"}:
        raise HTTPException(status_code=400, detail="Format must be json, md, or xlsx.")
    job = _get_job(job_id)
    if job["status"] != "done":
        raise HTTPException(status_code=409, detail="Extraction is not finished.")
    path = Path(job["dir"]) / f"result.{format}"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Export file is missing.")
    media = {
        "json": "application/json",
        "md": "text/markdown; charset=utf-8",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
    download_name = f"{Path(job['filename']).stem}.{format}"
    return FileResponse(path, media_type=media[format], filename=download_name)


def _get_job(job_id: str) -> dict:
    if not job_id.isalnum():
        raise HTTPException(status_code=404, detail="Job not found.")
    with _lock:
        job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


def _public_job(job: dict) -> dict:
    return {
        "id": job["id"],
        "filename": job["filename"],
        "status": job["status"],
        "pages_total": job["pages_total"],
        "pages_done": job["pages_done"],
        "modes": job["modes"],
        "elements": job["elements"],
        "page_errors": job["page_errors"],
        "error": job["error"],
    }


def _run_job(job_id: str) -> None:
    with _lock:
        job = _jobs[job_id]
        job["status"] = "running"
        source_path = job["source"]
        filename = job["filename"]
    try:
        def on_page(done: int, page_total: int) -> None:
            with _lock:
                job["pages_done"] = done
                job["pages_total"] = page_total

        elements, errors, summary = extract_document(source_path, on_page=on_page)
        total = job["pages_total"] or summary["digital"] + summary["ocr"] + summary["mixed"]
        directory = Path(job["dir"])
        export_all(directory, filename, total, elements, errors)
        public = [element.to_public() for element in elements]
        with _lock:
            job["elements"] = public
            job["page_errors"] = errors
            job["modes"] = summary
            job["pages_done"] = total
            job["status"] = "done"
    except Exception as exc:
        with _lock:
            job["status"] = "error"
            job["error"] = str(exc)
