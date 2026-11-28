"""Runs the Clipsum analysis pipeline in a background thread."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from config import MAX_VIDEO_DURATION_SECONDS, TRANSCRIPT_FOLDER
from services import audio_extractor, downloader, summarizer, transcriber
from services.jobs import JobManager


class PipelineError(Exception):
    pass


def _check_duration(duration: float | None) -> None:
    if duration and duration > MAX_VIDEO_DURATION_SECONDS:
        limit_min = MAX_VIDEO_DURATION_SECONDS // 60
        actual_min = int(duration // 60)
        raise PipelineError(
            f"Video is {actual_min} minutes long, over the {limit_min}-minute limit."
        )


def _transcribe(audio_path: str, duration: float | None, report: Callable) -> dict:
    def on_progress(seconds: float) -> None:
        if duration:
            pct = 55 + min(11, (seconds / max(duration, 1)) * 11)
        else:
            pct = 60
        report("transcribe", pct, f"Transcribing audio · {int(seconds)}s processed")

    return transcriber.transcribe_audio(audio_path, progress_cb=on_progress)


def run_pipeline(
    job_id: str,
    *,
    input_kind: str,
    summary_mode: str,
    backend: str,
    manager: JobManager,
    youtube_url: str | None = None,
    uploaded_path: str | None = None,
) -> None:
    def report(step: str, progress: float, message: str) -> None:
        manager.update(
            job_id,
            status="running",
            step=step,
            progress=max(0, min(99, int(progress))),
            message=message,
        )

    try:
        report("source", 3, "Preparing your video…")

        if input_kind == "url":
            if not youtube_url:
                raise PipelineError("A YouTube URL is required.")

            report("captions", 6, "Looking for YouTube captions…")

            def caption_progress(pct: float, msg: str) -> None:
                report("captions", 6 + (pct * 0.16), msg)

            try:
                video_meta = downloader.fetch_youtube_transcript(
                    youtube_url, progress_cb=caption_progress
                )
                transcript = {
                    "text": video_meta["transcript_text"],
                    "segments": video_meta["segments"],
                }
            except downloader.TranscriptUnavailableError:
                report(
                    "download",
                    22,
                    "Captions unavailable — downloading the audio track…",
                )

                def download_progress(pct: float, msg: str) -> None:
                    report("download", 22 + (pct * 0.24), msg)

                video_meta = downloader.download_youtube_video(
                    youtube_url, progress_cb=download_progress
                )
                duration = video_meta.get("duration_seconds")
                if not duration:
                    duration = audio_extractor.get_duration_seconds(video_meta["file_path"])
                    video_meta["duration_seconds"] = duration
                _check_duration(duration)

                report("extract", 48, "Extracting a clean audio track…")
                audio_path = audio_extractor.extract_audio(
                    video_meta["file_path"], job_id, TRANSCRIPT_FOLDER
                )
                report("transcribe", 55, "Transcribing audio with Whisper…")
                transcript = _transcribe(audio_path, duration, report)
        else:
            if not uploaded_path:
                raise PipelineError("An uploaded video file is required.")

            video_meta = downloader.register_uploaded_file(Path(uploaded_path))
            current = manager.get(job_id) or {}
            video_meta["title"] = current.get("title") or Path(uploaded_path).stem

            duration = audio_extractor.get_duration_seconds(video_meta["file_path"])
            video_meta["duration_seconds"] = duration
            _check_duration(duration)

            report("extract", 12, "Extracting a clean audio track…")
            audio_path = audio_extractor.extract_audio(
                video_meta["file_path"], job_id, TRANSCRIPT_FOLDER
            )
            report("transcribe", 25, "Transcribing audio with Whisper…")
            transcript = _transcribe(audio_path, duration, report)

        video_meta["job_id"] = job_id
        _check_duration(video_meta.get("duration_seconds"))
        manager.update(
            job_id,
            title=video_meta.get("title") or "Untitled video",
            channel=video_meta.get("channel"),
            thumbnail=video_meta.get("thumbnail"),
            duration_seconds=video_meta.get("duration_seconds"),
        )

        report("highlights", 72, "Finding the key moments…")
        highlights = summarizer.generate_key_highlights(
            transcript["segments"], backend=backend
        )

        report("chapters", 82, "Mapping the chapters…")
        chapters = summarizer.generate_smart_chapters(
            transcript["segments"], backend=backend
        )

        report("summary", 90, "Writing your brief…")
        summary_text = summarizer.generate_summary(
            transcript["text"], video_meta["title"], summary_mode, backend=backend
        )

        result = {
            **video_meta,
            "transcript": transcript["text"],
            "segments": transcript["segments"],
            "summary": summary_text,
            "highlights": highlights,
            "chapters": chapters,
            "summary_mode": summary_mode,
        }

        manager.update(
            job_id,
            status="complete",
            step="complete",
            progress=100,
            message="Your brief is ready",
            result=result,
            title=video_meta.get("title") or "Untitled video",
            channel=video_meta.get("channel"),
            thumbnail=video_meta.get("thumbnail"),
            duration_seconds=video_meta.get("duration_seconds"),
            error=None,
        )
    except Exception as exc:  # noqa: BLE001 - surface every failure to the UI
        message = str(exc).strip() or exc.__class__.__name__
        manager.update(
            job_id,
            status="error",
            step="error",
            progress=100,
            message="Analysis failed",
            error=message,
        )


def start_pipeline(manager: JobManager, job_id: str, **kwargs) -> threading.Thread:
    thread = threading.Thread(
        target=run_pipeline,
        kwargs={"job_id": job_id, "manager": manager, **kwargs},
        daemon=True,
        name=f"clipsum-{job_id}",
    )
    thread.start()
    return thread
