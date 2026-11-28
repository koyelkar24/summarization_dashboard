"""
Transcribes audio to timestamped text using faster-whisper (runs fully
locally/offline — no API key needed).
"""
from __future__ import annotations

import threading

from config import WHISPER_COMPUTE_TYPE, WHISPER_DEVICE, WHISPER_MODEL_SIZE

_model = None
_model_lock = threading.Lock()


def _get_model():
    """Loads the Whisper model once and keeps it warm for the server process."""
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                from faster_whisper import WhisperModel

                _model = WhisperModel(
                    WHISPER_MODEL_SIZE,
                    device=WHISPER_DEVICE,
                    compute_type=WHISPER_COMPUTE_TYPE,
                )
    return _model


def transcribe_audio(audio_path: str, progress_cb=None) -> dict:
    """
    Returns:
        {
            "text": "full transcript ...",
            "segments": [{"start": 0.0, "end": 4.2, "text": "..."}],
            "language": "en"
        }

    ``progress_cb`` receives the number of audio seconds processed so far.
    """
    try:
        model = _get_model()
        segments_iter, info = model.transcribe(audio_path, beam_size=5, vad_filter=True)

        segments = []
        full_text_parts = []
        for seg in segments_iter:
            segments.append(
                {
                    "start": round(seg.start, 2),
                    "end": round(seg.end, 2),
                    "text": seg.text.strip(),
                }
            )
            full_text_parts.append(seg.text.strip())
            if progress_cb:
                progress_cb(seg.end)

        return {
            "text": " ".join(full_text_parts),
            "segments": segments,
            "language": info.language,
        }
    except Exception as e:
        raise Exception(f"Whisper transcription failed: {str(e)}") from e
