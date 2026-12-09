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
- Account login with PBKDF2 password hashing; public signup can be disabled
- Dark and light themes, responsive layout, keyboard shortcut `N` for a new analysis

## Stack

| Layer | Technology |
| --- | --- |
| Backend | FastAPI + Uvicorn |
| Frontend | Vanilla HTML, CSS, and JavaScript in `web/` |
| Video download | yt-dlp + Deno (YouTube JavaScript challenges) |
| Transcription | faster-whisper + FFmpeg |
| AI models | Ollama (local) or Google Gemini (cloud) |
| Exports | ReportLab |
| Deployment | Docker, with a Railway configuration included |

## Project layout

```text
app.py                  FastAPI app, API routes, auth, static frontend host
config.py               Environment-backed configuration
accounts.py             Hashed local account store
Dockerfile               Production image (Python 3.12, FFmpeg, Deno, libgomp1)
railway.json             Railway Docker build and healthcheck settings
requirements.txt         Pinned Python dependencies
web/
  index.html            Dashboard shell
  login.html            Sign-in page
  signup.html           Account creation page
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

## Local setup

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
Ollama service running while using the app. Ollama is the default backend
locally.

**Gemini (cloud):** set `GEMINI_API_KEY` in `.env`, then choose Gemini in the
sidebar. `GEMINI_MODEL` can override the model name.

Start Clipsum:

```bash
python app.py
```

Open <http://127.0.0.1:8000>. The first sign-in uses `LOGIN_USERNAME` /
`LOGIN_PASSWORD` from `.env` (default `admin` / `clipsum`).

For development with automatic reload:

```bash
uvicorn app:app --reload --port 8000
```

## Railway deployment

The included `Dockerfile` installs Python 3.12, FFmpeg/ffprobe, Deno for
yt-dlp's YouTube challenges, and the runtime library needed by faster-whisper.
`railway.json` selects the Dockerfile builder and checks `/health` after
deployment.

1. Push this repository to GitHub.
2. In Railway, create a project and deploy from the GitHub repository.
3. Add a persistent volume mounted at **`/app/data`**. Use **one replica**:
   jobs are held in memory and accounts use a JSON file.
4. Add the service variables below, then deploy.
5. Open the Railway URL, sign in, and test a short video plus a PDF/TXT export.

### Railway volume

Mount **one persistent volume at `/app/data`**. Do not mount it at `/data`.

| Path under `/app/data` | Contents |
| --- | --- |
| `users.json` | Account records and password hashes |
| `uploads/` | Uploaded videos and downloaded YouTube audio |
| `transcripts/` | Extracted WAV audio |
| `outputs/` | PDF and TXT exports |
| `huggingface/` | Whisper model cache (`HF_HOME`) |
| `youtube_cookies.txt` | Optional mounted YouTube cookies file |

The image sets `CLIPSUM_PRODUCTION=1`, `CLIPSUM_STORAGE_DIR=/app/data`, and
`HF_HOME=/app/data/huggingface`, and creates all of those directories. The app
recreates the storage directories at startup because a mounted volume overlays
the image's build-time folders.

### Required Railway variables

| Variable | Recommended value | Why |
| --- | --- | --- |
| `LOGIN_PASSWORD` | a strong, non-default password | Production startup guard |
| `SESSION_SECRET` | a long random string | Keeps sessions valid across restarts |
| `AI_BACKEND` | `gemini` | Ollama is not available on Railway |
| `GEMINI_API_KEY` | your Gemini API key | Summary, chat, and study tools |
| `WHISPER_MODEL_SIZE` | `tiny` | CPU-friendly Whisper model |
| `WHISPER_DEVICE` | `cpu` | Railway container CPU |
| `WHISPER_COMPUTE_TYPE` | `int8` | Efficient CPU inference |
| `HF_HOME` | `/app/data/huggingface` | Caches Whisper on the volume |

Also set `LOGIN_USERNAME` and, if you want a different model,
`GEMINI_MODEL=gemini-3.8-flash`.

The production image already defaults `ALLOW_SIGNUP=false`,
`SESSION_COOKIE_SECURE=true`, `AI_BACKEND=gemini`, and
`CLIPSUM_STORAGE_DIR=/app/data`. Setting them explicitly in Railway is still
recommended for clarity.

### YouTube authentication

Railway runs on datacenter IPs, which YouTube often challenges with:

```text
Sign in to confirm you're not a bot
```

Fix this with cookies from a signed-in YouTube browser session:

1. Use a dedicated Google/YouTube account for the deployment.
2. Open a private/incognito window, sign in to YouTube, and confirm the target
   video plays.
3. Export a Netscape-format `cookies.txt` for YouTube using a “Get cookies.txt”
   browser extension. The official yt-dlp guide is at
   <https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies>.
4. Convert the file to one base64 line:

   PowerShell:

   ```powershell
   [Convert]::ToBase64String([IO.File]::ReadAllBytes("cookies.txt"))
   ```

   Python:

   ```bash
   python -c "import base64,pathlib; print(base64.b64encode(pathlib.Path('cookies.txt').read_bytes()).decode())"
   ```

5. Add this Railway variable and redeploy:

   ```env
   YOUTUBE_COOKIES_BASE64=<the one-line base64 output>
   ```

Cookies are passed to both the caption lookup and the yt-dlp audio download.
Check `/health` after redeploying:

```json
{"status":"ok","gemini_configured":true,"youtube_cookies_configured":true}
```

Cookie notes:

- `YOUTUBE_COOKIES_CONTENT` accepts raw `cookies.txt` contents, but base64 is
  safer for Railway's variable editor.
- `YOUTUBE_COOKIES_FILE` can point to a mounted file such as
  `/app/data/youtube_cookies.txt`.
- Cookies expire or can be rotated by YouTube. Re-export a fresh file from a
  private session if downloads start failing again.
- If fresh cookies still fail, Railway's IP may be blocked. Set
  `YOUTUBE_PROXY` to an HTTP/SOCKS proxy URL, for example
  `http://user:password@proxy-host:port`.
- `YOUTUBE_PLAYER_CLIENTS` is an advanced optional override. Leave it empty so
  yt-dlp chooses the current working clients.
- Never commit `cookies.txt` or put cookie contents in the Docker image.

### Railway notes

- The Dockerfile is the authoritative build definition. `packages.txt` is not
  used by the Docker build; FFmpeg is installed in the image.
- The image creates `/app/data/{uploads,transcripts,outputs,huggingface}`.
  Accounts live at `/app/data/users.json`.
- `railway.json` supplies the healthcheck/restart policy where Railway still
  reads config-as-code. If your new service does not pick it up, set the
  healthcheck path to `/health` in the Railway service settings.
- The volume keeps `users.json`, uploads, transcripts, exports, and the Whisper
  cache across redeploys. Without a volume they are lost when the service
  restarts.
- Job history itself is in memory. A restart clears the job list, but exported
  files on the volume remain.
- The first audio transcription downloads the Whisper model into
  `/app/data/huggingface`. Subsequent runs reuse the cached model.
- The image uses `logging.json`: normal Uvicorn startup and access lines go to
  stdout (Railway `info`), while warnings and errors stay on stderr (Railway
  `error`). This keeps normal startup messages from looking like failures.
- A 500 MB upload plus extracted WAV audio can exceed small Railway volume
  limits. Use short test videos first, or size the volume for your workload.
- YouTube may block datacenter IPs. Set `YOUTUBE_COOKIES_BASE64` as described
  in **YouTube authentication**, and use `YOUTUBE_PROXY` if the Railway IP
  remains blocked.
- Do not scale to multiple replicas without replacing the in-memory job store
  and JSON account store with shared services.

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
| `CLIPSUM_PRODUCTION` | unset locally, `1` in the Docker image | Enables production safety defaults |
| `AI_BACKEND` | `ollama` locally, `gemini` in production | Initial backend: `ollama` or `gemini` |
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama server URL |
| `OLLAMA_MODEL` | `llama3.1` | Local model name |
| `GEMINI_API_KEY` | empty | Gemini API key; required for Gemini |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Gemini model name |
| `WHISPER_MODEL_SIZE` | `tiny` | faster-whisper model size |
| `WHISPER_DEVICE` | `cpu` | Whisper device, such as `cpu` or `cuda` |
| `WHISPER_COMPUTE_TYPE` | `int8` | Whisper compute type |
| `HF_HOME` | unset locally, `/app/data/huggingface` in production | Whisper/Hugging Face cache |
| `FFMPEG_LOCATION` | empty | Optional folder containing `ffmpeg` and `ffprobe` |
| `CLIPSUM_STORAGE_DIR` | project folder locally, `/app/data` in production | Upload/transcript/export storage root |
| `LOGIN_USERNAME` | `admin` | First account username |
| `LOGIN_PASSWORD` | `clipsum` locally; required in production | First account password |
| `SESSION_SECRET` | random per start | Session-cookie signing secret |
| `SESSION_TTL_HOURS` | `12` | Session lifetime |
| `ALLOW_SIGNUP` | `true` locally, `false` in production | Public account creation |
| `SESSION_COOKIE_SECURE` | `false` locally, `true` in production | TLS-only session cookie |
| `YOUTUBE_COOKIES_BASE64` | empty | One-line base64-encoded `cookies.txt`; recommended on Railway |
| `YOUTUBE_COOKIES_CONTENT` | empty | Raw `cookies.txt` contents; multiline alternative |
| `YOUTUBE_COOKIES_FILE` | empty | Path to a mounted Netscape cookies file |
| `YOUTUBE_PROXY` | empty | Optional HTTP/SOCKS proxy for YouTube requests |
| `YOUTUBE_PLAYER_CLIENTS` | empty | Optional yt-dlp player-client override |

Cookies are used for both caption requests and audio downloads. Keep API keys
and cookie data out of source control.

## API overview

Authentication is required for most routes; `/login`, `/signup` (when enabled),
`/health`, and `/api/public-config` are public.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Health check |
| `GET` | `/api/public-config` | Public signup availability |
| `POST` | `/api/login` | Sign in |
| `POST` | `/api/signup` | Create an account (when enabled) |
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
- Accounts are stored as password hashes in `data/users.json`. On Railway this
  lives at `/app/data/users.json` when the volume is mounted there.
- Uploaded videos, extracted audio, and exports are written to the configured
  storage root rather than the container's ephemeral filesystem.
- Clipsum is designed for small, trusted deployments. It is not a multi-tenant
  SaaS; keep signups disabled and use strong credentials on public URLs.
- Keep API keys and cookie data out of source control.
