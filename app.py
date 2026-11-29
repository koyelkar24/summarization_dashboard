"""
Clipsum — FastAPI backend and static frontend host.

Run with:  python app.py
Then open: http://127.0.0.1:8000
"""
from __future__ import annotations

import mimetypes
import os
import re
import uuid
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from config import (
    AI_BACKEND,
    ALLOWED_VIDEO_EXTENSIONS,
    DEFAULT_SUMMARY_MODE,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    MAX_CONTENT_LENGTH,
    MAX_VIDEO_DURATION_SECONDS,
    OLLAMA_MODEL,
    SUMMARY_MODES,
    TRANSCRIPT_FOLDER,
    UPLOAD_FOLDER,
)
from services import chat_service, downloader, exporter, study_service
from services.jobs import JobManager
from services.pipeline import start_pipeline

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"

app = FastAPI(title="Clipsum", version="2.0.0", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

jobs = JobManager()


# =============================================================================
# Request models
# =============================================================================
class UrlJobRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    summary_mode: str = DEFAULT_SUMMARY_MODE
    backend: Optional[str] = None


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    history: list[dict] = Field(default_factory=list)
    backend: Optional[str] = None


class StudyRequest(BaseModel):
    kind: str
    backend: Optional[str] = None


# =============================================================================
# Helpers
# =============================================================================
def _validate_backend(value: str | None) -> str:
    backend = (value or AI_BACKEND or "gemini").strip().lower()
    if backend not in {"gemini", "ollama"}:
        raise HTTPException(status_code=400, detail="Choose either the Gemini or Ollama backend.")
    return backend


def _validate_summary_mode(value: str | None) -> str:
    mode = (value or DEFAULT_SUMMARY_MODE).strip().lower()
    if mode not in SUMMARY_MODES:
        raise HTTPException(status_code=400, detail="Invalid summary length.")
    return mode


def _get_completed_job(job_id: str) -> dict:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    if job["status"] != "complete" or not job.get("result"):
        raise HTTPException(status_code=409, detail="This analysis is not ready yet.")
    return job


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip().strip(".")
    return (cleaned[:80] or "clipsum_summary").replace(" ", "_")


def _video_extension(filename: str | None) -> str:
    if not filename or "." not in filename:
        return ""
    return filename.rsplit(".", 1)[-1].lower()


# =============================================================================
# Frontend
# =============================================================================
@app.get("/", include_in_schema=False)
def landing() -> FileResponse:
    return FileResponse(WEB_DIR / "landing.html")


@app.get("/app", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> FileResponse:
    return FileResponse(WEB_DIR / "favicon.svg", media_type="image/svg+xml")


# =============================================================================
# App metadata
# =============================================================================
@app.get("/api/config")
def get_config() -> dict:
    return {
        "app_name": "Clipsum",
        "default_backend": AI_BACKEND,
        "summary_modes": [
            {"key": key, "label": value["label"], "words": value["words"]}
            for key, value in SUMMARY_MODES.items()
        ],
        "default_summary_mode": DEFAULT_SUMMARY_MODE,
        "max_upload_mb": MAX_CONTENT_LENGTH // (1024 * 1024),
        "allowed_extensions": sorted(ALLOWED_VIDEO_EXTENSIONS),
        "max_video_minutes": MAX_VIDEO_DURATION_SECONDS // 60,
        "gemini_configured": bool(GEMINI_API_KEY),
        "gemini_model": GEMINI_MODEL,
        "ollama_model": OLLAMA_MODEL,
    }


@app.get("/api/health")
@app.get("/health", include_in_schema=False)
def health() -> dict:
    return {"status": "ok", "gemini_configured": bool(GEMINI_API_KEY)}


# =============================================================================
# Jobs
# =============================================================================
@app.get("/api/jobs")
def list_jobs() -> dict:
    return {"jobs": jobs.list()}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    detail = jobs.detail(job_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Analysis not found.")
    return detail


@app.post("/api/jobs/url", status_code=202)
def create_url_job(payload: UrlJobRequest) -> dict:
    url = payload.url.strip()
    try:
        downloader.extract_video_id(url)
    except downloader.DownloadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    backend = _validate_backend(payload.backend)
    summary_mode = _validate_summary_mode(payload.summary_mode)
    job_id = uuid.uuid4().hex[:12]

    jobs.create(
        job_id,
        input_kind="url",
        backend=backend,
        summary_mode=summary_mode,
        source_url=url,
    )
    start_pipeline(
        jobs,
        job_id,
        input_kind="url",
        summary_mode=summary_mode,
        backend=backend,
        youtube_url=url,
    )
    return {"job_id": job_id}


@app.post("/api/jobs/upload", status_code=202)
async def create_upload_job(
    file: UploadFile = File(...),
    summary_mode: str = Form(DEFAULT_SUMMARY_MODE),
    backend: str = Form(""),
) -> dict:
    extension = _video_extension(file.filename)
    if extension not in ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type. Use: {', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}.",
        )

    backend = _validate_backend(backend or None)
    summary_mode = _validate_summary_mode(summary_mode)
    job_id = uuid.uuid4().hex[:12]

    original_name = Path(file.filename or f"video.{extension}").name
    target = UPLOAD_FOLDER / f"{job_id}_{original_name}"
    size = 0

    try:
        with target.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_CONTENT_LENGTH:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds the {MAX_CONTENT_LENGTH // (1024 * 1024)} MB upload limit.",
                    )
                output.write(chunk)
    except HTTPException:
        target.unlink(missing_ok=True)
        raise
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"Could not save the upload: {exc}") from exc
    finally:
        await file.close()

    if size == 0:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    jobs.create(
        job_id,
        input_kind="upload",
        backend=backend,
        summary_mode=summary_mode,
        file_path=str(target),
        title=Path(original_name).stem,
    )
    start_pipeline(
        jobs,
        job_id,
        input_kind="upload",
        summary_mode=summary_mode,
        backend=backend,
        uploaded_path=str(target),
    )
    return {"job_id": job_id}


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str) -> dict:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Analysis not found.")

    if job.get("source") == "upload" and job.get("file_path"):
        path = Path(job["file_path"])
        if path.is_file() and path.parent == UPLOAD_FOLDER:
            path.unlink(missing_ok=True)

    audio_path = TRANSCRIPT_FOLDER / f"{job_id}.wav"
    audio_path.unlink(missing_ok=True)

    jobs.delete(job_id)
    return {"deleted": True}


# =============================================================================
# Media and exports
# =============================================================================
@app.get("/api/jobs/{job_id}/media")
def get_job_media(job_id: str) -> FileResponse:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Analysis not found.")

    path = Path(job.get("file_path") or "")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Video file not found.")

    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=media_type)


@app.get("/api/jobs/{job_id}/export/{fmt}")
def export_job(job_id: str, fmt: str) -> FileResponse:
    job = _get_completed_job(job_id)
    result = job["result"]
    fmt = fmt.lower()

    if fmt == "pdf":
        path = exporter.export_pdf(job_id, result["title"], result["summary"])
        media_type = "application/pdf"
    elif fmt == "txt":
        path = exporter.export_txt(job_id, result["title"], result["summary"])
        media_type = "text/plain"
    else:
        raise HTTPException(status_code=400, detail="Export format must be pdf or txt.")

    filename = f"{_safe_filename(result['title'])}_summary.{fmt}"
    return FileResponse(path, media_type=media_type, filename=filename)


# =============================================================================
# Chat and study tools
# =============================================================================
@app.post("/api/jobs/{job_id}/chat")
def chat_with_video(job_id: str, payload: ChatRequest) -> dict:
    job = _get_completed_job(job_id)
    result = job["result"]
    backend = _validate_backend(payload.backend)

    history = [
        {"role": str(turn.get("role", "user")), "content": str(turn.get("content", ""))}
        for turn in payload.history[-12:]
        if isinstance(turn, dict)
    ]

    try:
        answer = chat_service.answer_question(
            result["transcript"],
            result["title"],
            payload.question.strip(),
            history,
            backend=backend,
        )
    except Exception as exc:  # noqa: BLE001 - model/network errors belong in the UI
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"answer": answer}


@app.post("/api/jobs/{job_id}/study")
def generate_study_material(job_id: str, payload: StudyRequest) -> dict:
    job = _get_completed_job(job_id)
    result = job["result"]
    backend = _validate_backend(payload.backend)
    kind = payload.kind.strip().lower()

    generators = {
        "exam-notes": study_service.generate_exam_notes,
        "viva-questions": study_service.generate_viva_questions,
        "mcq": study_service.generate_mcqs,
        "flashcards": study_service.generate_flashcards,
    }
    generator = generators.get(kind)
    if generator is None:
        raise HTTPException(status_code=400, detail="Unknown study tool.")

    try:
        data = generator(result["transcript"], result["title"], backend=backend)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"kind": kind, "data": data}


# =============================================================================
# Entrypoint
# =============================================================================
if __name__ == "__main__":
    import uvicorn

    host = os.getenv("CLIPSUM_HOST", "127.0.0.1")
    port = int(os.getenv("CLIPSUM_PORT", "8000"))
    uvicorn.run(app, host=host, port=port, log_level="info")
