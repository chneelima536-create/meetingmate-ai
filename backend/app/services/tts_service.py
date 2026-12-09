"""Text-to-Audio (TTS) synthesis service powered by Edge neural voices and ffmpeg chunk merging."""

import asyncio
import logging
from pathlib import Path
import shutil
import subprocess

import edge_tts

from app.core.languages import SUPPORTED_LANGUAGES
from app.services import media_service

logger = logging.getLogger("meetmind.tts")

# Verified neural voices per supported language (Female & Male pairs from Edge TTS)
VOICE_CATALOG: dict[str, dict[str, list[dict[str, str]]]] = {
    "en": {
        "female": [
            {"voice_id": "en-CA-ClaraNeural", "label": "Clara (English)"},
            {"voice_id": "en-AU-NatashaNeural", "label": "Natasha (English)"},
        ],
        "male": [
            {"voice_id": "en-CA-LiamNeural", "label": "Liam (English)"},
            {"voice_id": "en-AU-WilliamMultilingualNeural", "label": "William (English)"},
        ],
    },
    "te": {
        "female": [{"voice_id": "te-IN-ShrutiNeural", "label": "Shruti (Telugu)"}],
        "male": [{"voice_id": "te-IN-MohanNeural", "label": "Mohan (Telugu)"}],
    },
    "hi": {
        "female": [{"voice_id": "hi-IN-SwaraNeural", "label": "Swara (Hindi)"}],
        "male": [{"voice_id": "hi-IN-MadhurNeural", "label": "Madhur (Hindi)"}],
    },
    "ta": {
        "female": [{"voice_id": "ta-IN-PallaviNeural", "label": "Pallavi (Tamil)"}],
        "male": [{"voice_id": "ta-IN-ValluvarNeural", "label": "Valluvar (Tamil)"}],
    },
    "kn": {
        "female": [{"voice_id": "kn-IN-SapnaNeural", "label": "Sapna (Kannada)"}],
        "male": [{"voice_id": "kn-IN-GaganNeural", "label": "Gagan (Kannada)"}],
    },
    "ml": {
        "female": [{"voice_id": "ml-IN-SobhanaNeural", "label": "Sobhana (Malayalam)"}],
        "male": [{"voice_id": "ml-IN-MidhunNeural", "label": "Midhun (Malayalam)"}],
    },
    "bn": {
        "female": [{"voice_id": "bn-IN-TanishaaNeural", "label": "Tanishaa (Bengali)"}],
        "male": [{"voice_id": "bn-IN-BashkarNeural", "label": "Bashkar (Bengali)"}],
    },
    "mr": {
        "female": [{"voice_id": "mr-IN-AarohiNeural", "label": "Aarohi (Marathi)"}],
        "male": [{"voice_id": "mr-IN-ManoharNeural", "label": "Manohar (Marathi)"}],
    },
    "ur": {
        "female": [{"voice_id": "ur-PK-UzmaNeural", "label": "Uzma (Urdu)"}],
        "male": [{"voice_id": "ur-PK-AsadNeural", "label": "Asad (Urdu)"}],
    },
    "es": {
        "female": [{"voice_id": "es-ES-XimenaNeural", "label": "Ximena (Spanish)"}],
        "male": [{"voice_id": "es-AR-TomasNeural", "label": "Tomas (Spanish)"}],
    },
    "fr": {
        "female": [{"voice_id": "fr-CA-SylvieNeural", "label": "Sylvie (French)"}],
        "male": [{"voice_id": "fr-CA-ThierryNeural", "label": "Thierry (French)"}],
    },
    "de": {
        "female": [{"voice_id": "de-DE-TanjaNeural", "label": "Tanja (German)"}],
        "male": [{"voice_id": "de-DE-ChristophNeural", "label": "Christoph (German)"}],
    },
    "ja": {
        "female": [{"voice_id": "ja-JP-NanamiNeural", "label": "Nanami (Japanese)"}],
        "male": [{"voice_id": "ja-JP-KeitaNeural", "label": "Keita (Japanese)"}],
    },
    "zh": {
        "female": [{"voice_id": "zh-HK-HiuMaanNeural", "label": "HiuMaan (Chinese)"}],
        "male": [{"voice_id": "zh-CN-YunjianNeural", "label": "Yunjian (Chinese)"}],
    },
    "ar": {
        "female": [{"voice_id": "ar-BH-LailaNeural", "label": "Laila (Arabic)"}],
        "male": [{"voice_id": "ar-BH-AliNeural", "label": "Ali (Arabic)"}],
    },
}


def get_voice_catalog() -> list[dict]:
    """Return available TTS voices grouped across all 15 supported languages."""
    catalog: list[dict] = []
    for lang in SUPPORTED_LANGUAGES:
        code = str(lang["code"])
        entry = VOICE_CATALOG.get(code, VOICE_CATALOG["en"])
        voices = [
            {
                "voice_id": v["voice_id"],
                "label": v["label"],
                "gender": "female",
            }
            for v in entry["female"]
        ] + [
            {
                "voice_id": v["voice_id"],
                "label": v["label"],
                "gender": "male",
            }
            for v in entry["male"]
        ]
        catalog.append(
            {
                "code": code,
                "name": str(lang["name"]),
                "native_name": str(lang["native_name"]),
                "voices": voices,
            }
        )
    return catalog


def resolve_voice(language: str, gender: str = "female", voice_name: str | None = None) -> tuple[str, str]:
    """Resolve an exact Edge TTS voice ID and normalized gender for the requested language."""
    lang_entry = VOICE_CATALOG.get(language, VOICE_CATALOG["en"])
    norm_gender = "male" if gender == "male" else "female"

    if voice_name:
        cleaned = voice_name.strip()
        for g in ("female", "male"):
            for opt in lang_entry[g]:
                if opt["voice_id"] == cleaned:
                    return opt["voice_id"], g

    candidates = lang_entry[norm_gender] or lang_entry["female"]
    return candidates[0]["voice_id"], norm_gender


def format_speed_rate(speed: float) -> str:
    """Convert numeric playback speed (0.5..2.0) to Edge TTS percentage rate string."""
    clamped = max(0.5, min(2.0, float(speed or 1.0)))
    pct = int(round((clamped - 1.0) * 100))
    return f"+{pct}%" if pct >= 0 else f"{pct}%"


def chunk_text_for_tts(text: str, max_chars: int = 1800) -> list[str]:
    """Split long input text cleanly on paragraph, sentence, or word boundaries."""
    cleaned = (text or "").strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]

    chunks: list[str] = []
    remaining = cleaned

    while len(remaining) > max_chars:
        window = remaining[:max_chars]
        split_at = -1
        for sep in ("\n\n", "\n", ". ", "। ", "? ", "! ", ", ", " "):
            pos = window.rfind(sep)
            if pos >= max(1, max_chars // 4):
                split_at = pos + len(sep)
                break
        if split_at <= 0:
            split_at = max_chars
        part = remaining[:split_at].strip()
        if part:
            chunks.append(part)
        remaining = remaining[split_at:].strip()

    if remaining:
        chunks.append(remaining)
    return chunks


def merge_mp3_chunks(chunk_paths: list[Path], output_path: Path) -> Path:
    """Merge synthesized MP3 chunks into a single continuous MP3 using bundled ffmpeg."""
    if not chunk_paths:
        raise RuntimeError("No synthesized audio chunks to combine.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if len(chunk_paths) == 1:
        shutil.copyfile(chunk_paths[0], output_path)
        return output_path

    list_file = output_path.parent / f"{output_path.stem}_concat.txt"
    lines = []
    for path in chunk_paths:
        escaped = path.resolve().as_posix().replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    list_file.write_text("\n".join(lines), encoding="utf-8")

    ffmpeg_exe = media_service.get_ffmpeg_exe()
    try:
        copy_cmd = [
            ffmpeg_exe,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-c",
            "copy",
            str(output_path),
        ]
        proc = subprocess.run(copy_cmd, capture_output=True, text=True, timeout=300, check=False)
        if proc.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
            encode_cmd = [
                ffmpeg_exe,
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_file),
                "-c:a",
                "libmp3lame",
                "-q:a",
                "2",
                str(output_path),
            ]
            proc2 = subprocess.run(encode_cmd, capture_output=True, text=True, timeout=300, check=False)
            if proc2.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
                tail = (proc.stderr or proc2.stderr or "")[-400:]
                raise RuntimeError(f"Failed to combine TTS audio chunks: {tail}")
    finally:
        list_file.unlink(missing_ok=True)

    return output_path


async def synthesize_chunk(text: str, voice_id: str, rate_str: str, dest: Path) -> None:
    """Synthesize a single text chunk to MP3 with transient network retry protection."""
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            comm = edge_tts.Communicate(text=text, voice=voice_id, rate=rate_str)
            await comm.save(str(dest))
            if dest.is_file() and dest.stat().st_size > 0:
                return
            raise RuntimeError("TTS engine produced an empty audio file.")
        except Exception as exc:
            last_err = exc
            logger.warning("Edge TTS chunk synthesis attempt %d/3 failed: %s", attempt + 1, exc)
            if attempt < 2:
                await asyncio.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"Text-to-speech synthesis failed: {last_err}")


async def synthesize_speech_to_file(
    text: str,
    language: str,
    gender: str,
    voice_name: str | None,
    speed: float,
    output_path: Path,
    chunks_dir: Path,
) -> dict:
    """Chunk long text, synthesize each part in order, merge into MP3, and probe duration."""
    voice_id, resolved_gender = resolve_voice(language=language, gender=gender, voice_name=voice_name)
    rate_str = format_speed_rate(speed)
    text_chunks = chunk_text_for_tts(text, max_chars=1800)
    if not text_chunks:
        raise ValueError("Input text cannot be empty.")

    chunks_dir.mkdir(parents=True, exist_ok=True)
    chunk_files: list[Path] = []
    try:
        for idx, chunk_text in enumerate(text_chunks):
            chunk_mp3 = chunks_dir / f"tts_part_{idx:04d}.mp3"
            await synthesize_chunk(chunk_text, voice_id=voice_id, rate_str=rate_str, dest=chunk_mp3)
            chunk_files.append(chunk_mp3)

        merge_mp3_chunks(chunk_files, output_path)
    finally:
        if chunks_dir.exists():
            shutil.rmtree(chunks_dir, ignore_errors=True)

    file_size = output_path.stat().st_size if output_path.is_file() else 0
    duration = media_service.probe_duration_seconds(output_path) if file_size > 0 else None
    return {
        "voice_name": voice_id,
        "voice_gender": resolved_gender,
        "chunk_count": len(text_chunks),
        "file_size_bytes": file_size,
        "duration_seconds": duration,
    }
