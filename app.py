"""
Clipsum — FastAPI backend and static frontend host.

Run locally with:  python app.py
Then open:          http://127.0.0.1:8000

In production the Dockerfile starts Uvicorn on 0.0.0.0 and honours $PORT.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import mimetypes
import os
import re
import time
import uuid
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import accounts
from config import (
    AI_BACKEND,
    ALLOWED_VIDEO_EXTENSIONS,
    ALLOW_SIGNUP,
    DEFAULT_SUMMARY_MODE,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    IS_PRODUCTION,
    LOGIN_PASSWORD,
    LOGIN_USERNAME,
    MAX_CONTENT_LENGTH,
    MAX_VIDEO_DURATION_SECONDS,
    OLLAMA_MODEL,
    SESSION_COOKIE_SECURE,
    SESSION_SECRET,
    SESSION_TTL_HOURS,
    SUMMARY_MODES,
    TRANSCRIPT_FOLDER,
    UPLOAD_FOLDER,
    YOUTUBE_COOKIES_CONFIGURED,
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
# Login and sessions
# =============================================================================
SESSION_COOKIE = "clipsum_session"
SESSION_TTL_SECONDS = max(1, SESSION_TTL_HOURS) * 3600

# Paths that work without a session: the login page itself, its endpoints, the
# stylesheet/scripts and the health probe.
PUBLIC_PATHS = {
    "/login",
    "/signup",
    "/api/login",
    "/api/signup",
    "/api/logout",
    "/api/session",
    "/api/health",
    "/api/public-config",
    "/health",
    "/favicon.ico",
}

# Simple in-memory throttle so the password cannot be guessed quickly.
MAX_LOGIN_ATTEMPTS = 8
LOGIN_WINDOW_SECONDS = 300
_failed_logins: dict[str, list[float]] = {}

# The .env account is created on the very first run so the app is never locked.
try:
    accounts.seed_default_account(LOGIN_USERNAME, LOGIN_PASSWORD)
except OSError as exc:  # read-only folder — the store will be created on signup
    print(f"Could not prepare the local account store: {exc}")

if IS_PRODUCTION and not YOUTUBE_COOKIES_CONFIGURED:
    print(
        "YouTube cookies are not configured. Railway datacenter IPs may be "
        "blocked by YouTube; set YOUTUBE_COOKIES_BASE64 and redeploy."
    )


def _sign(value: str) -> str:
    return hmac.new(SESSION_SECRET.encode(), value.encode(), hashlib.sha256).hexdigest()


def _issue_session(username: str) -> str:
    payload = base64.urlsafe_b64encode(
        f"{username}|{int(time.time())}".encode()
    ).decode().rstrip("=")
    return f"{payload}.{_sign(payload)}"


def _session_user(request: Request) -> Optional[str]:
    token = request.cookies.get(SESSION_COOKIE, "")
    payload, _, signature = token.partition(".")
    if not payload or not signature or not hmac.compare_digest(_sign(payload), signature):
        return None
    try:
        decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode()
        username, issued = decoded.rsplit("|", 1)
        issued_at = int(issued)
    except (ValueError, UnicodeDecodeError):
        return None
    if time.time() - issued_at > SESSION_TTL_SECONDS:
        return None
    return username


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path

    # Signup can be disabled on public deployments. Keep the page and API
    # reachable in PUBLIC_PATHS, then turn them away here when disabled.
    if path in {"/signup", "/api/signup"} and not ALLOW_SIGNUP:
        if path.startswith("/api/"):
            return JSONResponse(
                {"detail": "Account creation is disabled. Ask the administrator for access."},
                status_code=403,
            )
        return RedirectResponse("/login", status_code=303)

    if path in PUBLIC_PATHS or path.startswith("/static/"):
        return await call_next(request)

    user = _session_user(request)
    if user is None:
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Please sign in to continue."}, status_code=401)
        return RedirectResponse("/login", status_code=303)

    request.state.user = user
    return await call_next(request)


# =============================================================================
# Request models
# =============================================================================
class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class SignupRequest(BaseModel):
    # Validated in accounts.validate_signup so every problem comes back as a
    # friendly 400 message instead of a raw schema error.
    username: str = Field()
    password: str = Field()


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


class StudyExportRequest(BaseModel):
    kind: str
    text: str = Field(default="", max_length=200_000)


STUDY_KIND_LABELS = {
    "exam-notes": "Exam notes",
    "viva-questions": "Viva questions",
    "mcq": "MCQ practice",
    "flashcards": "Flashcards",
}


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
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> FileResponse:
    return FileResponse(WEB_DIR / "favicon.svg", media_type="image/svg+xml")


@app.get("/login", include_in_schema=False)
def login_page(request: Request):
    if _session_user(request) is not None:
        return RedirectResponse("/", status_code=303)
    return FileResponse(WEB_DIR / "login.html")


@app.get("/signup", include_in_schema=False)
def signup_page(request: Request):
    if _session_user(request) is not None:
        return RedirectResponse("/", status_code=303)
    return FileResponse(WEB_DIR / "signup.html")


@app.post("/api/signup", status_code=201)
def signup(payload: SignupRequest) -> JSONResponse:
    if not ALLOW_SIGNUP:
        raise HTTPException(
            status_code=403,
            detail="Account creation is disabled. Ask the administrator for access.",
        )
    try:
        user = accounts.create_user(payload.username, payload.password)
    except accounts.AccountError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not save the account: {exc}",
        ) from exc
    return JSONResponse({"user": user, "created": True}, status_code=201)


@app.post("/api/login")
def login(payload: LoginRequest, request: Request) -> JSONResponse:
    client = request.client.host if request.client else "local"
    now = time.time()
    attempts = [stamp for stamp in _failed_logins.get(client, []) if now - stamp < LOGIN_WINDOW_SECONDS]
    if len(attempts) >= MAX_LOGIN_ATTEMPTS:
        raise HTTPException(
            status_code=429,
            detail="Too many sign-in attempts. Wait a few minutes and try again.",
        )

    account = accounts.authenticate(payload.username, payload.password)
    if account is None:
        attempts.append(now)
        _failed_logins[client] = attempts
        raise HTTPException(status_code=401, detail="Incorrect username or password.")

    _failed_logins.pop(client, None)
    response = JSONResponse({"user": account})
    response.set_cookie(
        SESSION_COOKIE,
        _issue_session(account),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=SESSION_COOKIE_SECURE,
        samesite="lax",
        path="/",
    )
    return response


@app.post("/api/logout")
def logout() -> JSONResponse:
    response = JSONResponse({"ok": True})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.get("/api/session")
def session_info(request: Request) -> dict:
    user = _session_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Not signed in.")
    return {"user": user}


# =============================================================================
# App metadata
# =============================================================================
@app.get("/api/public-config")
def public_config() -> dict:
    """Small unauthenticated payload used by the login page."""
    return {"app_name": "Clipsum", "signup_enabled": ALLOW_SIGNUP}


@app.get("/api/config")
def get_config(request: Request) -> dict:
    return {
        "app_name": "Clipsum",
        "user": getattr(request.state, "user", LOGIN_USERNAME),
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
        "youtube_cookies_configured": YOUTUBE_COOKIES_CONFIGURED,
        "signup_enabled": ALLOW_SIGNUP,
    }


@app.get("/api/health")
@app.get("/health", include_in_schema=False)
def health() -> dict:
    return {
        "status": "ok",
        "gemini_configured": bool(GEMINI_API_KEY),
        "youtube_cookies_configured": YOUTUBE_COOKIES_CONFIGURED,
    }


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


@app.post("/api/jobs/{job_id}/study/export/pdf")
def export_study_pdf(job_id: str, payload: StudyExportRequest) -> FileResponse:
    """Typeset the study material the browser is showing as a PDF."""
    job = _get_completed_job(job_id)
    label = STUDY_KIND_LABELS.get(payload.kind.strip().lower())
    if label is None:
        raise HTTPException(status_code=400, detail="Unknown study tool.")
    content = payload.text.strip()
    if not content:
        raise HTTPException(status_code=400, detail="There is nothing to export yet.")

    title = job["result"]["title"]
    try:
        path = exporter.export_pdf(
            job_id,
            title,
            content,
            subtitle=f"Clipsum · {label}",
            suffix=f"study_{payload.kind.strip().lower()}",
        )
    except Exception as exc:  # noqa: BLE001 - report PDF failures in the UI
        raise HTTPException(status_code=500, detail=f"Could not build the PDF: {exc}") from exc

    filename = f"{_safe_filename(title)}_{_safe_filename(label)}.pdf"
    return FileResponse(path, media_type="application/pdf", filename=filename)


# =============================================================================
# Entrypoint
# =============================================================================
if __name__ == "__main__":
    import uvicorn

    # Railway (and most PaaS providers) inject PORT and require a public
    # interface. Keep the safer loopback default for ordinary local use.
    host = os.getenv("CLIPSUM_HOST") or ("0.0.0.0" if os.getenv("PORT") else "127.0.0.1")
    port = int(os.getenv("PORT") or os.getenv("CLIPSUM_PORT", "8000"))
    uvicorn.run(app, host=host, port=port, log_level="info")
