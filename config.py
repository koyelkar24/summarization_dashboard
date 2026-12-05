"""
Central configuration for Clipsum, the AI video summarizer.
Reads environment variables (see .env.example) with sane local defaults.
"""
import os
import secrets
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent

# Railway injects several RAILWAY_* variables. Use them to pick production-safe
# defaults while keeping local development unchanged.
ON_RAILWAY = any(
    os.getenv(name)
    for name in (
        "RAILWAY_ENVIRONMENT",
        "RAILWAY_ENVIRONMENT_ID",
        "RAILWAY_PROJECT_ID",
        "RAILWAY_SERVICE_ID",
        "RAILWAY_DEPLOYMENT_ID",
    )
)

# --- Folders -----------------------------------------------------------
# On Railway, point this at the mounted volume (recommended: /app/data) so
# uploads, transcripts, and exports survive redeploys. Locally it defaults to
# the project folder, preserving the existing behaviour.
_DEFAULT_STORAGE = "/app/data" if ON_RAILWAY else str(BASE_DIR)
STORAGE_ROOT = Path(
    os.getenv("CLIPSUM_STORAGE_DIR", "").strip() or _DEFAULT_STORAGE
).expanduser()

UPLOAD_FOLDER = STORAGE_ROOT / "uploads"
OUTPUT_FOLDER = STORAGE_ROOT / "outputs"
TRANSCRIPT_FOLDER = STORAGE_ROOT / "transcripts"

for folder in (UPLOAD_FOLDER, OUTPUT_FOLDER, TRANSCRIPT_FOLDER):
    folder.mkdir(parents=True, exist_ok=True)

# --- AI backend switch ---------------------------------------------------
# "ollama" -> free/local, needs `ollama serve` running
# "gemini" -> needs GEMINI_API_KEY
# Railway has no local Ollama, so Gemini is the sensible production default.
_DEFAULT_AI_BACKEND = "gemini" if ON_RAILWAY else "ollama"
AI_BACKEND = (
    os.getenv("AI_BACKEND", "").strip().lower() or _DEFAULT_AI_BACKEND
)

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1")


# --- Gemini cloud backend --------------------------------------------------
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

# --- ffmpeg / ffprobe location -------------------------------------------
# Leave blank if ffmpeg/ffprobe are already on your system PATH. Otherwise
# point this at the folder containing ffmpeg(.exe)/ffprobe(.exe) — common on
# Windows if you downloaded a zip build instead of using an installer.
FFMPEG_LOCATION = os.getenv("FFMPEG_LOCATION", "").strip()

# --- Whisper transcription ------------------------------------------------
WHISPER_MODEL_SIZE = os.getenv("WHISPER_MODEL_SIZE", "tiny")  # tiny/base/small/medium
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "cpu")
WHISPER_COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "int8")

# --- Upload limits ---------------------------------------------------------
MAX_CONTENT_LENGTH = 500 * 1024 * 1024  # 500 MiB
ALLOWED_VIDEO_EXTENSIONS = {"mp4", "mov", "webm", "mkv", "avi"}

# --- Summary modes ----------------------------------------------------------
SUMMARY_MODES = {
    "short": {"label": "Short (80 words)", "words": 80},
    "medium": {"label": "Medium (200 words)", "words": 200},
    "long": {"label": "Long (400 words)", "words": 400},
}

# --- Login --------------------------------------------------------------
# The .env account is seeded on a fresh install. Local defaults stay friendly;
# Railway requires an explicit, non-default password so a public deploy cannot
# accidentally go live with admin/clipsum.
LOGIN_USERNAME = os.getenv("LOGIN_USERNAME", "admin").strip() or "admin"
_configured_login_password = os.getenv("LOGIN_PASSWORD", "").strip()
if ON_RAILWAY:
    if not _configured_login_password:
        raise RuntimeError(
            "Set LOGIN_PASSWORD in the Railway service variables before deploying."
        )
    if _configured_login_password == "clipsum":
        raise RuntimeError(
            "LOGIN_PASSWORD is still the local default. Set a strong password "
            "in the Railway service variables before deploying."
        )
LOGIN_PASSWORD = _configured_login_password or "clipsum"

# Signs the session cookie. Set SESSION_SECRET in .env to keep sessions alive
# across restarts; otherwise a random one is generated at startup.
SESSION_SECRET = os.getenv("SESSION_SECRET", "").strip() or secrets.token_hex(32)
SESSION_TTL_HOURS = int(os.getenv("SESSION_TTL_HOURS", "12"))

# Public signup is convenient locally but dangerous on a public deployment.
# It is on by default locally and off by default on Railway.
_FALSE_VALUES = {"0", "false", "no", "off"}
_ALLOW_SIGNUP_DEFAULT = "false" if ON_RAILWAY else "true"
ALLOW_SIGNUP = (
    os.getenv("ALLOW_SIGNUP", "").strip() or _ALLOW_SIGNUP_DEFAULT
).lower() not in _FALSE_VALUES

# Railway terminates TLS, so the session cookie must be Secure there.
_SECURE_COOKIE_DEFAULT = "true" if ON_RAILWAY else "false"
SESSION_COOKIE_SECURE = (
    os.getenv("SESSION_COOKIE_SECURE", "").strip() or _SECURE_COOKIE_DEFAULT
).lower() not in _FALSE_VALUES

DEFAULT_SUMMARY_MODE = "medium"
MAX_VIDEO_DURATION_SECONDS = 25_000
YOUTUBE_COOKIES_CONTENT = os.getenv("YOUTUBE_COOKIES_CONTENT")
YOUTUBE_COOKIES_FILE = os.getenv("YOUTUBE_COOKIES_FILE")
