"""Media extraction, duration probing, silence detection, and audio chunking via ffmpeg."""

import array
import logging
import math
import re
import subprocess
import wave
from pathlib import Path

import imageio_ffmpeg

logger = logging.getLogger("meetmind.media")

DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def get_ffmpeg_exe() -> str:
    """Return path to bundled ffmpeg executable."""
    return imageio_ffmpeg.get_ffmpeg_exe()


def probe_duration_seconds(file_path: Path) -> float | None:
    """Probe media duration in seconds using wave header or ffmpeg output."""
    if file_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(file_path), "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate()
                if rate > 0:
                    return round(frames / rate, 2)
        except Exception:
            pass

    ffmpeg_exe = get_ffmpeg_exe()
    try:
        proc = subprocess.run(
            [ffmpeg_exe, "-hide_banner", "-i", str(file_path)],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        match = DURATION_RE.search(proc.stderr or "")
        if match:
            hours = int(match.group(1))
            minutes = int(match.group(2))
            seconds = float(match.group(3))
            return round(hours * 3600 + minutes * 60 + seconds, 2)
    except Exception as exc:
        logger.warning("Failed to probe duration for %s: %s", file_path, exc)
    return None


def extract_audio_to_wav(input_path: Path, output_wav_path: Path) -> Path:
    """Extract 16kHz mono 16-bit PCM WAV audio from any supported audio/video file."""
    output_wav_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_exe = get_ffmpeg_exe()

    cmd = [
        ffmpeg_exe,
        "-y",
        "-i",
        str(input_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(output_wav_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600, check=False)
    if proc.returncode != 0 or not output_wav_path.is_file() or output_wav_path.stat().st_size <= 44:
        err_tail = (proc.stderr or "")[-400:]
        raise RuntimeError(f"Audio extraction failed. Ensure the media contains an audio track. {err_tail}")
    return output_wav_path


def compute_wav_slice_rms(wav_path: Path, start_sec: float, duration_sec: float) -> float:
    """Compute RMS amplitude for a time slice of a 16-bit mono PCM WAV file."""
    try:
        with wave.open(str(wav_path), "rb") as wf:
            rate = wf.getframerate()
            sample_width = wf.getsampwidth()
            channels = wf.getnchannels()
            if sample_width != 2 or rate <= 0:
                return 1000.0

            start_frame = max(0, int(start_sec * rate))
            num_frames = max(1, int(duration_sec * rate))
            wf.setpos(min(start_frame, wf.getnframes()))
            raw = wf.readframes(num_frames)
            if not raw:
                return 0.0

            samples = array.array("h")
            samples.frombytes(raw)
            if channels > 1:
                samples = samples[::channels]
            if len(samples) == 0:
                return 0.0

            mean_sq = sum(s * s for s in samples) / len(samples)
            return math.sqrt(mean_sq)
    except Exception:
        return 1000.0


def split_wav_into_mp3_chunks(
    wav_path: Path,
    chunks_dir: Path,
    chunk_seconds: int = 300,
    overlap_seconds: int = 2,
    silence_rms_threshold: float = 25.0,
) -> list[dict]:
    """
    Split a 16kHz mono WAV file into bounded MP3 chunks for reliable STT upload.
    Flags silent chunks so Whisper does not hallucinate words on pure silence.
    """
    chunks_dir.mkdir(parents=True, exist_ok=True)
    total_duration = probe_duration_seconds(wav_path)
    if total_duration is None or total_duration <= 0:
        raise RuntimeError("Unable to determine extracted audio duration.")

    ffmpeg_exe = get_ffmpeg_exe()
    step = max(1, chunk_seconds - overlap_seconds) if total_duration > chunk_seconds else chunk_seconds

    chunks: list[dict] = []
    start = 0.0
    index = 0

    while start < total_duration:
        remaining = total_duration - start
        if remaining < 0.4 and index > 0:
            break

        dur = min(float(chunk_seconds), remaining)
        rms = compute_wav_slice_rms(wav_path, start, dur)
        is_silent = rms < silence_rms_threshold

        chunk_path = chunks_dir / f"chunk_{index:04d}.mp3"
        if not is_silent:
            cmd = [
                ffmpeg_exe,
                "-y",
                "-ss",
                f"{start:.3f}",
                "-t",
                f"{dur:.3f}",
                "-i",
                str(wav_path),
                "-ac",
                "1",
                "-ar",
                "16000",
                "-b:a",
                "64k",
                str(chunk_path),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
            if proc.returncode != 0 or not chunk_path.is_file():
                raise RuntimeError(f"Failed to encode audio chunk {index}: {(proc.stderr or '')[-300:]}")

        chunks.append(
            {
                "index": index,
                "path": chunk_path,
                "start_offset": round(start, 3),
                "end_offset": round(start + dur, 3),
                "is_silent": is_silent,
                "rms": round(rms, 2),
            }
        )

        if start + dur >= total_duration:
            break
        start += step
        index += 1

    return chunks
