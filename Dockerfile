# Clipsum production image: FastAPI + FFmpeg + faster-whisper (CPU).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    CLIPSUM_PRODUCTION=1 \
    CLIPSUM_STORAGE_DIR=/app/data \
    HF_HOME=/app/data/huggingface \
    PORT=8000

WORKDIR /app

# FFmpeg/ffprobe handle audio extraction; libgomp1 is required by ctranslate2,
# which powers faster-whisper. Deno lets yt-dlp solve YouTube's JavaScript
# challenges (the yt-dlp[default] extra supplies the matching EJS scripts).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libgomp1 curl unzip ca-certificates \
    && DENO_INSTALL=/usr/local sh -c 'curl -fsSL https://deno.land/install.sh | sh -s -- v2.3.0' \
    && deno --version \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY . .

# All persistent state lives under /app/data:
#   users.json, uploads/, transcripts/, outputs/, huggingface/
# Mount the Railway volume at /app/data. The volume overlays these build-time
# directories, and the app recreates the storage folders on startup.
RUN mkdir -p \
    /app/data/uploads \
    /app/data/transcripts \
    /app/data/outputs \
    /app/data/huggingface

EXPOSE 8000

# logging.json keeps normal startup/access lines on stdout (Railway "info")
# while warnings and errors still go to stderr (Railway "error").
CMD ["sh", "-c", "exec python -m uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000} --log-config /app/logging.json"]
