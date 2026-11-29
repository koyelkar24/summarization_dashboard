# Clipsum — AI Video Summarizer

**Clipsum** (clip + summary) turns long videos into clear, structured briefs.
Paste a YouTube URL or upload a video, and Clipsum produces a summary, key
moments, chapters, a searchable transcript, video Q&A, and study material.

The frontend is a custom HTML/CSS/JavaScript dashboard served by a FastAPI
backend.

## Features

- YouTube URLs and local uploads (MP4, MOV, WebM, MKV, AVI; up to 500 MB)
- Short, medium, and long summary modes
- Key moments and smart chapters with click-to-seek playback
- Searchable transcript with timestamp navigation
- "Ask the video" chat grounded in the transcript
- Study tools: exam notes, viva questions, MCQ practice, and flashcards
- PDF and TXT exports
- Dark and light themes, responsive layout, keyboard shortcut `N` for a new analysis

## Stack

| Layer | Technology |
| --- | --- |
| Backend | FastAPI + Uvicorn |
| Frontend | Vanilla HTML, CSS, and JavaScript in `web/` |
| Video download | yt-dlp |
| Transcription | faster-whisper + FFmpeg |
| AI models | Ollama (local) or Google Gemini (cloud) |
| Exports | ReportLab |

## Project layout

```text
app.py                  FastAPI app, API routes, static frontend host
config.py               Environment-backed configuration
web/
  landing.html          Marketing landing page (served at /)
  index.html            Dashboard shell (served at /app)
  styles.css            Design system and responsive layout
  app.js                Client-side app logic
  favicon.svg
services/
  pipeline.py           Background analysis pipeline
  jobs.py               Thread-safe in-memory job store
  downloader.py         YouTube metadata, captions, audio download
  audio_extractor.py    FFmpeg audio extraction
  transcriber.py        faster-whisper transcription
  summarizer.py         Summary, highlights, chapters
  chat_service.py       Video Q&A
  study_service.py      Exam notes, viva, MCQs, flashcards
  llm_client.py         Ollama / Gemini routing
  exporter.py           PDF and TXT export
```

## Setup

Install FFmpeg (including `ffprobe`), then install the Python dependencies:

```bash
# Debian / Ubuntu
sudo apt install ffmpeg

# macOS
brew install ffmpeg

# Windows (PowerShell)
winget install --id Gyan.FFmpeg -e
# Or download a build from https://ffmpeg.org and add its bin folder to PATH.
# If FFmpeg is not on PATH, set FFMPEG_LOCATION in .env to that folder.

python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and configure at least one model backend.

**Ollama (local):** install Ollama, run `ollama pull llama3.1`, and keep the
Ollama service running while using the app. Ollama is the default backend.

**Gemini (cloud):** set `GEMINI_API_KEY` in `.env`, then choose Gemini in the
sidebar. `GEMINI_MODEL` can override the model name.

Start Clipsum:

```bash
python app.py
```

Open <http://127.0.0.1:8000> for the landing page; the workspace itself is at
<http://127.0.0.1:8000/app>.

For development with automatic reload:

```bash
uvicorn app:app --reload --port 8000
```

## How it works

1. For YouTube links, Clipsum tries to load captions directly. If captions are
   unavailable, it downloads the audio track, extracts a 16 kHz mono WAV with
   FFmpeg, and transcribes it locally with faster-whisper. Uploads always use
   the audio transcription path.
2. The selected model generates the summary, key moments, and chapters.
3. The brief opens in the dashboard. Chat and study tools use the transcript as
   their source of truth.

Video processing runs in a background thread, and the frontend polls job
progress. The app limits videos to 25,000 seconds and uploads to 500 MB.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `AI_BACKEND` | `ollama` | Initial backend: `ollama` or `gemini` |
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama server URL |
| `OLLAMA_MODEL` | `llama3.1` | Local model name |
| `GEMINI_API_KEY` | empty | Gemini API key; required for Gemini |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Gemini model name |
| `WHISPER_MODEL_SIZE` | `tiny` | faster-whisper model size |
| `WHISPER_DEVICE` | `cpu` | Whisper device, such as `cpu` or `cuda` |
| `WHISPER_COMPUTE_TYPE` | `int8` | Whisper compute type |
| `FFMPEG_LOCATION` | empty | Optional folder containing `ffmpeg` and `ffprobe` |
| `YOUTUBE_COOKIES_FILE` | empty | Optional path to a YouTube cookies file |

YouTube cookie contents can also be supplied as `YOUTUBE_COOKIES_CONTENT`.
Keep API keys and cookie data out of source control.

## API overview

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Health check |
| `GET` | `/api/config` | UI configuration and model metadata |
| `GET` | `/api/jobs` | List analysis jobs |
| `POST` | `/api/jobs/url` | Start a YouTube analysis |
| `POST` | `/api/jobs/upload` | Start an upload analysis |
| `GET` | `/api/jobs/{id}` | Job status and result |
| `DELETE` | `/api/jobs/{id}` | Delete a job |
| `GET` | `/api/jobs/{id}/media` | Stream an uploaded video |
| `GET` | `/api/jobs/{id}/export/{pdf,txt}` | Download a summary export |
| `POST` | `/api/jobs/{id}/chat` | Ask a question about the video |
| `POST` | `/api/jobs/{id}/study` | Generate study material |

## Notes

- Job history is kept in memory and is cleared when the server restarts.
- Uploaded videos, extracted audio, and exports are written to local folders.
- The app is designed for local, single-user use. There is no authentication.
- Keep API keys and cookie data out of source control.
