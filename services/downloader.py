"""
Handles pulling YouTube metadata, transcripts (via API), and raw audio (via yt-dlp + Cookies).
"""
import base64
import binascii
import re
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests
import yt_dlp
from yt_dlp.cookies import YoutubeDLCookieJar
from youtube_transcript_api import YouTubeTranscriptApi

from config import (
    FFMPEG_LOCATION,
    UPLOAD_FOLDER,
    YOUTUBE_COOKIES_BASE64,
    YOUTUBE_COOKIES_CONFIGURED,
    YOUTUBE_COOKIES_CONTENT,
    YOUTUBE_COOKIES_FILE,
    YOUTUBE_PLAYER_CLIENTS,
    YOUTUBE_PROXY,
)

class DownloadError(Exception): pass
class TranscriptUnavailableError(DownloadError): pass

def extract_video_id(url: str) -> str:
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if parsed.scheme not in {"http", "https"} or host not in {
        "youtube.com", "m.youtube.com", "youtube-nocookie.com", "youtu.be"
    }:
        raise DownloadError("Enter a valid YouTube video URL.")

    if host == "youtu.be":
        candidate = parsed.path.strip("/").split("/")[0]
    else:
        candidate = parse_qs(parsed.query).get("v", [""])[0]
        if not candidate:
            match = re.match(r"^/(?:shorts|embed|live)/([\w-]{11})(?:/|$)", parsed.path)
            candidate = match.group(1) if match else ""
    if re.fullmatch(r"[0-9A-Za-z_-]{11}", candidate):
        return candidate
    raise DownloadError("Could not extract YouTube video ID.")

def fetch_youtube_metadata(url: str) -> dict:
    oembed_url = f"https://www.youtube.com/oembed?url={url}&format=json"
    try:
        resp = requests.get(oembed_url, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            return {"title": data.get("title", "Untitled"), "channel": data.get("author_name", "Unknown"), "thumbnail": data.get("thumbnail_url", "")}
    except Exception: pass
    return {"title": "YouTube Video", "channel": "YouTube", "thumbnail": ""}

def fetch_youtube_transcript(url: str, progress_cb=None) -> dict:
    """
    Attempts to fetch CC directly to save time and RAM.

    IMPORTANT: youtube-transcript-api v1.0+ changed its API from static
    methods to instance methods (YouTubeTranscriptApi().list(...) instead
    of YouTubeTranscriptApi.list_transcripts(...)), and fetch() now returns
    FetchedTranscript (iterable of FetchedTranscriptSnippet objects with
    .text/.start/.duration attributes) instead of a list of dicts. This is
    written against v1.x — check `pip show youtube-transcript-api` if this
    ever breaks again after an upgrade.
    """
    if progress_cb: progress_cb(20, "Looking for Closed Captions...")
    job_id = uuid.uuid4().hex[:10]
    video_id = extract_video_id(url)
    metadata = fetch_youtube_metadata(url)

    try:
        with _youtube_cookie_file() as cookie_path:
            ytt_api = YouTubeTranscriptApi(http_client=_youtube_session(cookie_path))
            transcript_list = ytt_api.list(video_id)

            # Prefer an actual English track over grabbing whatever's first and
            # maybe needing translation (translation stacks quality loss on
            # top of speech-recognition errors for auto-generated captions).
            try:
                transcript = transcript_list.find_transcript(['en', 'en-US', 'en-GB'])
            except Exception:
                transcript = next(iter(transcript_list))
                if transcript.is_translatable:
                    try:
                        transcript = transcript.translate('en')
                    except Exception:
                        pass  # proceed with the original-language transcript

            fetched = transcript.fetch()  # FetchedTranscript: iterable of FetchedTranscriptSnippet
            is_generated = transcript.is_generated
            lang = transcript.language_code
    except DownloadError:
        # Cookie configuration errors are actionable; don't hide them behind
        # the generic "captions unavailable" fallback.
        raise
    except Exception as e:
        # Preserve the REAL reason (rate limit, IP block, genuinely no
        # captions, etc.) instead of a generic message that hides it —
        # this is what the run_pipeline fallback logic reads and displays.
        raise TranscriptUnavailableError(
            f"Could not fetch captions via the transcript API "
            f"({type(e).__name__}: {e}). Falling back to audio download."
        ) from e

    segments, full_text = [], []
    for snippet in fetched:
        text = snippet.text.replace("\n", " ").strip()
        if not text: continue
        start = round(snippet.start, 2)
        end = round(start + snippet.duration, 2)
        segments.append({"start": start, "end": end, "text": text})
        full_text.append(text)

    if not segments: raise TranscriptUnavailableError("Transcript was empty after parsing.")
    if progress_cb: progress_cb(100, "Captions ready!")

    return {
        "job_id": job_id, "file_path": None, "title": metadata["title"],
        "duration_seconds": segments[-1]["end"] if segments else 0,
        "thumbnail": metadata["thumbnail"], "channel": metadata["channel"],
        "upload_date": "Unknown", "source": "youtube", "source_url": url,
        "transcript_text": " ".join(full_text), "segments": segments,
        "caption_language": lang, "caption_auto_generated": is_generated,
    }

def _looks_like_netscape_cookies(text: str) -> bool:
    """Netscape cookie lines have seven tab-separated fields."""
    for line in text.splitlines():
        if line.startswith("#") and not line.startswith("#HttpOnly_"):
            continue
        if line.strip() and line.count("\t") >= 6:
            return True
    return False


def _cookie_text() -> str | None:
    """Decode cookie content from either a raw or base64 environment value."""
    if YOUTUBE_COOKIES_BASE64:
        compact = "".join(YOUTUBE_COOKIES_BASE64.split())
        try:
            raw = base64.b64decode(compact, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise DownloadError(
                "YOUTUBE_COOKIES_BASE64 is not valid base64. "
                "Encode cookies.txt as a single base64 string and try again."
            ) from exc
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DownloadError(
                "YOUTUBE_COOKIES_BASE64 did not decode to UTF-8 cookie text."
            ) from exc
    elif YOUTUBE_COOKIES_CONTENT:
        text = YOUTUBE_COOKIES_CONTENT
    else:
        return None

    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    # Railway's raw editor sometimes stores literal "\n" sequences.
    if "\n" not in text and "\\n" in text:
        text = text.replace("\\n", "\n")
    if not text:
        return None
    if not _looks_like_netscape_cookies(text):
        raise DownloadError(
            "YouTube cookie data is not in Netscape cookies.txt format. "
            "Export cookies from a signed-in YouTube browser session with a "
            "'Get cookies.txt' extension, then set the contents again."
        )
    return text + "\n"


def _cookiefile_path() -> tuple[str | None, bool]:
    """Return (cookie path, is_temporary) for yt-dlp and transcript requests."""
    text = _cookie_text()
    if text:
        handle = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", suffix="_clipsum_yt_cookies.txt", delete=False
        )
        with handle:
            handle.write(text)
        return handle.name, True

    if YOUTUBE_COOKIES_FILE:
        path = Path(YOUTUBE_COOKIES_FILE).expanduser()
        if path.is_file():
            return str(path), False
        raise DownloadError(f"YouTube cookies file not found: {path}")

    return None, False


@contextmanager
def _youtube_cookie_file():
    path, temporary = _cookiefile_path()
    try:
        yield path
    finally:
        if temporary and path:
            Path(path).unlink(missing_ok=True)


def _youtube_session(cookie_path: str | None) -> requests.Session:
    """Build a requests session so caption requests use the same cookies/proxy."""
    session = requests.Session()
    if cookie_path:
        try:
            jar = YoutubeDLCookieJar(cookie_path)
            jar.load()
            for cookie in jar:
                session.cookies.set_cookie(cookie)
        except Exception as exc:
            raise DownloadError(f"Could not read YouTube cookies: {exc}") from exc
    if YOUTUBE_PROXY:
        session.proxies.update({"http": YOUTUBE_PROXY, "https": YOUTUBE_PROXY})
    return session


def _youtube_error_message(exc: Exception) -> str:
    """Turn YouTube's generic bot-check error into deployment instructions."""
    raw = str(exc).strip() or exc.__class__.__name__
    lowered = raw.lower()
    blocked = any(
        marker in lowered
        for marker in (
            "sign in to confirm",
            "not a bot",
            "login required",
            "use --cookies",
        )
    )
    if not blocked:
        return raw

    if YOUTUBE_COOKIES_CONFIGURED:
        return (
            "YouTube rejected this server even with cookies configured. "
            "The cookies may be expired, or this Railway IP may be blocked. "
            "Re-export fresh cookies from a signed-in private browser session, "
            "update YOUTUBE_COOKIES_BASE64 or YOUTUBE_COOKIES_FILE, and "
            "redeploy. If it still fails, set YOUTUBE_PROXY to a "
            "residential/HTTP proxy."
        )
    return (
        "YouTube is blocking this server's IP with a bot check. "
        "Add fresh YouTube cookies to Railway as YOUTUBE_COOKIES_BASE64, "
        "then redeploy. If the Railway IP is still blocked, set YOUTUBE_PROXY. "
        "See README: YouTube authentication."
    )

def download_youtube_video(url: str, progress_cb=None) -> dict:
    """Download the audio track, using cookies and proxy settings when configured."""
    job_id = uuid.uuid4().hex[:10]
    out_template = str(UPLOAD_FOLDER / f"{job_id}.%(ext)s")

    def _hook(d):
        if not progress_cb: return
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 1
            pct = int(d.get("downloaded_bytes", 0) / total * 100)
            progress_cb(pct, "Downloading audio track...")
        elif d["status"] == "finished":
            progress_cb(100, "Download complete")

    with _youtube_cookie_file() as cookie_path:
        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": out_template,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "progress_hooks": [_hook],
            "retries": 3,
            "fragment_retries": 3,
            "socket_timeout": 30,
            "sleep_interval_requests": 1,
        }

        if FFMPEG_LOCATION:
            ydl_opts["ffmpeg_location"] = FFMPEG_LOCATION
        if cookie_path:
            ydl_opts["cookiefile"] = cookie_path
        if YOUTUBE_PROXY:
            ydl_opts["proxy"] = YOUTUBE_PROXY
        if YOUTUBE_PLAYER_CLIENTS:
            ydl_opts["extractor_args"] = {
                "youtube": {"player_client": YOUTUBE_PLAYER_CLIENTS}
            }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                final_path = Path(ydl.prepare_filename(info))
        except Exception as e:
            raise DownloadError(
                f"YouTube download failed: {_youtube_error_message(e)}"
            ) from e

    if not final_path.is_file():
        candidates = sorted(UPLOAD_FOLDER.glob(f"{job_id}.*"))
        if candidates:
            final_path = candidates[0]

    return {
        "job_id": job_id, "file_path": str(final_path), "title": info.get("title", "Untitled video"),
        "duration_seconds": info.get("duration", 0), "thumbnail": info.get("thumbnail"),
        "channel": info.get("uploader", "Unknown"), "upload_date": info.get("upload_date"),
        "source": "youtube", "source_url": url,
    }

def register_uploaded_file(saved_path: Path) -> dict:
    return {"job_id": uuid.uuid4().hex[:10], "file_path": str(saved_path), "title": saved_path.stem, "duration_seconds": None, "thumbnail": None, "channel": "Local upload", "upload_date": None, "source": "upload", "source_url": None}
