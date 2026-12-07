import json
import math
import subprocess
from pathlib import Path

from app.core.config import settings


class MediaValidationError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class MediaToolUnavailable(Exception):
    pass


def detect_audio_mime(header: bytes) -> str:
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WAVE":
        return "audio/wav"
    if header.startswith(b"ID3") or (
        len(header) >= 2 and header[0] == 0xFF and header[1] & 0xE0 == 0xE0
    ):
        return "audio/mpeg"
    if len(header) >= 12 and header[4:8] == b"ftyp":
        return "audio/mp4"
    raise MediaValidationError("UNSUPPORTED_MEDIA", "Upload must contain an MP3, WAV, or M4A audio file")


def probe_audio(path: Path) -> int:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration:stream=codec_type",
        "-of",
        "json",
        str(path),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=20, check=False)
    except FileNotFoundError as exc:
        raise MediaToolUnavailable("ffprobe is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaValidationError("MEDIA_PROBE_TIMEOUT", "Media verification took too long") from exc

    if result.returncode != 0:
        raise MediaValidationError("INVALID_MEDIA", "The uploaded file could not be decoded as audio")
    try:
        metadata = json.loads(result.stdout)
        duration_seconds = float(metadata["format"]["duration"])
        stream_types = {stream.get("codec_type") for stream in metadata.get("streams", [])}
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise MediaValidationError("INVALID_MEDIA", "The uploaded file has invalid media metadata") from exc
    if "audio" not in stream_types or "video" in stream_types or not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise MediaValidationError("INVALID_MEDIA", "The uploaded file has no valid audio stream")
    duration_ms = math.ceil(duration_seconds * 1000)
    if duration_ms > settings.max_audio_minutes * 60 * 1000:
        raise MediaValidationError("AUDIO_TOO_LONG", f"Audio exceeds the {settings.max_audio_minutes}-minute limit")
    return duration_ms
