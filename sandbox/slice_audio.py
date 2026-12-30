"""Bounded audio clip slicer powered by ffmpeg.

Slices verbatim timestamped proof clips from untrusted call recordings with
strict duration limits, finite numeric validation, protocol restriction, and
no shell interpolation.
"""
from __future__ import annotations

import math
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

MAX_CLIP_SECONDS = 12.0
MIN_CLIP_SECONDS = 0.25


@dataclass(frozen=True)
class SliceResult:
    output_path: Path
    start_sec: float
    end_sec: float
    duration_sec: float
    bytes_written: int


def validate_slice_window(start_sec: float, end_sec: float, max_duration: float = MAX_CLIP_SECONDS) -> tuple[float, float]:
    """Validate and normalize a clip window; raise ValueError on invalid bounds."""
    if not (math.isfinite(start_sec) and math.isfinite(end_sec)):
        raise ValueError("Clip timestamps must be finite numbers.")
    if float(start_sec) < 0.0:
        raise ValueError("Clip start timestamp cannot be negative.")
    start = round(float(start_sec), 3)
    end = round(float(end_sec), 3)
    if end <= start:
        raise ValueError("Clip end timestamp must be greater than start timestamp.")
    duration = end - start
    if duration < MIN_CLIP_SECONDS:
        end = round(start + MIN_CLIP_SECONDS, 3)
        duration = end - start
    if duration > max_duration:
        raise ValueError(f"Clip duration {duration:.2f}s exceeds maximum {max_duration:.2f}s.")
    return start, end


def probe_duration_seconds(audio_path: Path) -> float:
    """Measure audio duration via ffprobe when available, else return 0.0."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 0.0
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=15,
        check=False,
    )
    if proc.returncode != 0:
        return 0.0
    try:
        val = float(proc.stdout.strip())
        return round(val, 3) if math.isfinite(val) and val >= 0 else 0.0
    except ValueError:
        return 0.0


def slice_audio_clip(
    source_path: Path,
    output_path: Path,
    start_sec: float,
    end_sec: float,
    max_duration: float = MAX_CLIP_SECONDS,
) -> SliceResult:
    """Extract a mono 16kHz PCM WAV proof clip between start_sec and end_sec."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is not available on PATH.")

    start, end = validate_slice_window(start_sec, end_sec, max_duration=max_duration)
    duration = round(end - start, 3)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-protocol_whitelist",
        "file",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{duration:.3f}",
        "-i",
        str(source_path),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=30, check=False)
    if proc.returncode != 0:
        output_path.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg failed ({proc.returncode}): {proc.stderr.strip()[:240]}")

    size = output_path.stat().st_size if output_path.exists() else 0
    if size <= 44:
        output_path.unlink(missing_ok=True)
        raise RuntimeError("ffmpeg produced an empty audio clip.")

    actual_dur = probe_duration_seconds(output_path) or duration
    return SliceResult(
        output_path=output_path,
        start_sec=start,
        end_sec=round(start + actual_dur, 3),
        duration_sec=actual_dur,
        bytes_written=size,
    )
