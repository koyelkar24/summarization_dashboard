"""Thread-safe, in-memory job store for the Clipsum web app."""
from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobManager:
    """Keeps analysis jobs in memory for the lifetime of the server process."""

    def __init__(self) -> None:
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    def create(
        self,
        job_id: str,
        *,
        input_kind: str,
        backend: str,
        summary_mode: str,
        source_url: str | None = None,
        file_path: str | None = None,
        title: str | None = None,
    ) -> dict[str, Any]:
        job = {
            "id": job_id,
            "status": "queued",
            "step": "queued",
            "progress": 0,
            "message": "Queued",
            "created_at": utc_now(),
            "input_kind": input_kind,
            "backend": backend,
            "summary_mode": summary_mode,
            "source_url": source_url,
            "file_path": file_path,
            "title": title or ("YouTube video" if input_kind == "url" else "Uploaded video"),
            "channel": None,
            "thumbnail": None,
            "duration_seconds": None,
            "source": "youtube" if input_kind == "url" else "upload",
            "error": None,
            "result": None,
        }
        with self._lock:
            self._jobs[job_id] = job
        return self.public(job)

    def update(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            job.update(fields)
            return dict(job)

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None

    def detail(self, job_id: str) -> dict[str, Any] | None:
        job = self.get(job_id)
        if job is None:
            return None
        data = self.public(job)
        if job["status"] == "complete" and job.get("result"):
            data["result"] = job["result"]
        return data

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            jobs = sorted(
                self._jobs.values(),
                key=lambda item: item["created_at"],
                reverse=True,
            )
        return [self.public(job) for job in jobs]

    def delete(self, job_id: str) -> bool:
        with self._lock:
            return self._jobs.pop(job_id, None) is not None

    @staticmethod
    def public(job: dict[str, Any]) -> dict[str, Any]:
        keys = (
            "id",
            "status",
            "step",
            "progress",
            "message",
            "created_at",
            "input_kind",
            "backend",
            "summary_mode",
            "title",
            "channel",
            "thumbnail",
            "duration_seconds",
            "source",
            "source_url",
            "error",
        )
        data = {key: job.get(key) for key in keys}
        result = job.get("result") or {}
        data["highlight_count"] = len(result.get("highlights") or [])
        data["chapter_count"] = len(result.get("chapters") or [])
        return data
