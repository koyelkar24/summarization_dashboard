# Clipsum production image: FastAPI + FFmpeg + faster-whisper (CPU).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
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

# The app writes accounts and generated media beneath this folder. On Railway,
# mount the persistent volume here and set CLIPSUM_STORAGE_DIR=/app/data
# (the app's default on Railway).
RUN mkdir -p /app/data

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]
