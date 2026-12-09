"""Background transcription & translation orchestration pipeline."""

import json
import logging
import math
import shutil
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.languages import SUPPORTED_LANGUAGE_CODES, normalize_language_code
from app.database.connection import SessionLocal
from app.models.recording import ProcessingJob, Recording, Transcript, TranscriptSegment
from app.services import groq_service, media_service

logger = logging.getLogger("meetmind.transcription")


def _estimate_confidence(avg_logprob: float | None) -> float | None:
    """Convert Whisper avg_logprob into a bounded 0..1 confidence score."""
    if avg_logprob is None:
        return None
    try:
        score = math.exp(float(avg_logprob))
        return round(max(0.0, min(1.0, score)), 3)
    except (OverflowError, ValueError):
        return None


def _is_low_confidence(seg: dict, text: str) -> bool:
    """Flag segments with low log-probability, high no-speech probability, or unclear markers."""
    avg_logprob = seg.get("avg_logprob")
    no_speech_prob = seg.get("no_speech_prob")
    if avg_logprob is not None and float(avg_logprob) < -0.75:
        return True
    if no_speech_prob is not None and float(no_speech_prob) > 0.6:
        return True
    if not text or len(text.strip()) == 0:
        return True
    return False


def _normalize_overlap_text(text: str) -> str:
    return " ".join((text or "").lower().strip().split())


def run_transcription_pipeline(
    recording_id: int,
    transcript_id: int,
    job_id: int,
    db: Session | None = None,
) -> None:
    """
    Execute audio extraction, chunking, ordered Groq STT transcription,
    confidence flagging, and optional translation.
    """
    owns_session = db is None
    session = SessionLocal() if db is None else db
    settings = get_settings()
    work_dir: Path | None = None
    chunks_dir: Path | None = None
    succeeded = False

    try:
        recording = session.query(Recording).filter(Recording.id == recording_id).first()
        transcript = session.query(Transcript).filter(Transcript.id == transcript_id).first()
        job = session.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()

        if recording is None or transcript is None or job is None:
            return

        job.status = "processing"
        job.attempts += 1
        job.progress_percent = 5
        job.status_message = "Extracting 16kHz mono audio track..."
        transcript.status = "processing"
        transcript.progress_percent = 5
        transcript.status_message = job.status_message
        transcript.error_message = None
        recording.status = "processing"
        session.commit()

        if not recording.file_path or not Path(recording.file_path).is_file():
            raise RuntimeError("Recording media file could not be located on disk.")

        media_path = Path(recording.file_path)
        work_dir = Path(settings.UPLOAD_DIR) / "processing" / f"rec_{recording.id}"
        wav_path = work_dir / "extracted_16k.wav"
        chunks_dir = work_dir / "chunks"

        # 1. Extract 16kHz mono WAV if not already extracted
        if not wav_path.is_file():
            media_service.extract_audio_to_wav(media_path, wav_path)
        recording.audio_path = str(wav_path)

        duration = media_service.probe_duration_seconds(wav_path)
        if duration is not None:
            recording.duration_seconds = duration

        job.progress_percent = 15
        job.status_message = "Splitting audio into bounded chunks..."
        transcript.progress_percent = 15
        transcript.status_message = job.status_message
        session.commit()

        # 2. Split into bounded chunks
        chunks = media_service.split_wav_into_mp3_chunks(
            wav_path=wav_path,
            chunks_dir=chunks_dir,
            chunk_seconds=settings.TRANSCRIPTION_CHUNK_SECONDS,
            overlap_seconds=2,
        )
        total_chunks = max(1, len(chunks))
        transcript.total_chunks = total_chunks
        transcript.completed_chunks = 0
        job.status_message = f"Starting transcription across {total_chunks} audio chunk(s)..."
        transcript.status_message = job.status_message
        session.commit()

        # Clear any previous segments if regenerating
        session.query(TranscriptSegment).filter(
            TranscriptSegment.transcript_id == transcript.id
        ).delete()
        session.commit()

        # 3. Transcribe chunks in exact order preserving continuity, timestamps & mixed languages
        lang_arg = None if transcript.source_language == "auto" else transcript.source_language
        trailing_prompt = ""
        all_segments: list[dict] = []
        last_end_time = -1.0
        current_speaker_num = 1
        detected_langs_ordered: list[str] = []

        for idx, chunk in enumerate(chunks):
            if chunk["is_silent"]:
                transcript.completed_chunks = idx + 1
                pct = 15 + int(((idx + 1) / total_chunks) * 70)
                transcript.progress_percent = pct
                job.progress_percent = pct
                job.status_message = f"Skipped silent chunk {idx + 1} of {total_chunks} ({pct}%)"
                transcript.status_message = job.status_message
                session.commit()
                continue

            job.status_message = f"Transcribing chunk {idx + 1} of {total_chunks}..."
            transcript.status_message = job.status_message
            session.commit()

            stt_result = groq_service.transcribe_audio_chunk(
                chunk_path=chunk["path"],
                language=lang_arg,
                prompt=trailing_prompt,
            )
            transcript.model_name = stt_result.get("model")
            raw_chunk_lang = normalize_language_code(stt_result.get("language"))
            if not raw_chunk_lang and lang_arg:
                raw_chunk_lang = lang_arg
            if raw_chunk_lang and raw_chunk_lang not in detected_langs_ordered:
                detected_langs_ordered.append(raw_chunk_lang)
            if raw_chunk_lang and not transcript.detected_language:
                transcript.detected_language = raw_chunk_lang

            offset = chunk["start_offset"]
            chunk_segments = stt_result.get("segments") or []

            for raw_seg in chunk_segments:
                text = str(raw_seg.get("text") or "").strip()
                if not text:
                    continue

                abs_start = round(offset + float(raw_seg.get("start") or 0.0), 2)
                abs_end = round(offset + float(raw_seg.get("end") or 0.0), 2)
                if abs_end < abs_start:
                    abs_end = abs_start

                # Deduplicate overlap region from previous chunk (time + duplicate sentence check)
                if last_end_time >= 0 and abs_start < last_end_time - 0.15:
                    continue
                if (
                    all_segments
                    and last_end_time >= 0
                    and abs_start <= last_end_time + 1.5
                    and _normalize_overlap_text(text) == _normalize_overlap_text(all_segments[-1]["original_text"])
                ):
                    continue

                # Heuristic speaker turn shift on noticeable conversational pause (>= 1.8s)
                if last_end_time >= 0 and (abs_start - last_end_time) >= 1.8:
                    current_speaker_num = 2 if current_speaker_num == 1 else 1

                last_end_time = max(last_end_time, abs_end)

                all_segments.append(
                    {
                        "speaker_label": f"Speaker {current_speaker_num}",
                        "start_time": abs_start,
                        "end_time": abs_end,
                        "original_text": text,
                        "detected_language": raw_chunk_lang,
                        "confidence": _estimate_confidence(raw_seg.get("avg_logprob")),
                        "needs_review": _is_low_confidence(raw_seg, text),
                    }
                )

            if stt_result.get("text"):
                trailing_prompt = stt_result["text"][-300:]

            transcript.completed_chunks = idx + 1
            pct = 15 + int(((idx + 1) / total_chunks) * 70)
            transcript.progress_percent = pct
            job.progress_percent = pct
            job.status_message = f"Transcribed chunk {idx + 1} of {total_chunks} ({pct}%)"
            transcript.status_message = job.status_message
            session.commit()

        # Compute detected-language metadata and uncertainty indicator
        if detected_langs_ordered:
            transcript.detected_languages_json = json.dumps(detected_langs_ordered)
        confs = [s["confidence"] for s in all_segments if s.get("confidence") is not None]
        mean_conf = round(sum(confs) / len(confs), 3) if confs else None
        transcript.detected_language_confidence = mean_conf
        is_mixed = len(detected_langs_ordered) > 1
        unknown_detected = (
            transcript.source_language == "auto"
            and (
                not transcript.detected_language
                or transcript.detected_language not in SUPPORTED_LANGUAGE_CODES
            )
        )
        low_conf_lang = bool(
            transcript.source_language == "auto"
            and ((mean_conf is not None and mean_conf < 0.55) or is_mixed or unknown_detected)
        )
        transcript.language_detection_uncertain = low_conf_lang

        # 4. Optional separate translation preserving original_text
        translated_texts: list[str] | None = None
        if transcript.target_language and all_segments:
            src_lang = transcript.detected_language or transcript.source_language
            if transcript.target_language != src_lang:
                job.status_message = f"Translating {len(all_segments)} segments into {transcript.target_language}..."
                transcript.status_message = job.status_message
                job.progress_percent = 90
                transcript.progress_percent = 90
                session.commit()
                translated_texts = groq_service.translate_texts_batch(
                    [s["original_text"] for s in all_segments],
                    source_language=src_lang,
                    target_language=transcript.target_language,
                )

        # 5. Persist ordered segments
        for seg_idx, seg_data in enumerate(all_segments):
            segment_row = TranscriptSegment(
                transcript_id=transcript.id,
                recording_id=recording.id,
                segment_index=seg_idx,
                speaker_label=seg_data["speaker_label"],
                start_time=seg_data["start_time"],
                end_time=seg_data["end_time"],
                original_text=seg_data["original_text"],
                translated_text=translated_texts[seg_idx] if translated_texts else None,
                detected_language=seg_data.get("detected_language"),
                confidence=seg_data["confidence"],
                needs_review=seg_data["needs_review"],
            )
            session.add(segment_row)

        transcript.status = "completed"
        transcript.progress_percent = 100
        transcript.status_message = f"Completed {total_chunks} chunk(s) ({len(all_segments)} segments)."
        job.status = "completed"
        job.progress_percent = 100
        job.status_message = transcript.status_message
        recording.status = "completed"
        recording.audio_path = None
        succeeded = True
        session.commit()

        from app.services import issue_service, rag_service, translation_service

        if translated_texts and transcript.target_language:
            translation_service.safe_cache_transcript_translation(
                transcript=transcript,
                target_language=transcript.target_language,
                user_id=recording.user_id,
                db=session,
            )

        rag_service.safe_sync_recording_transcript(recording.id, session)
        issue_service.safe_post_transcription_issue_check(recording.id, session)

    except Exception as exc:
        logger.exception("Transcription pipeline failed for recording %s: %s", recording_id, exc)
        session.rollback()
        recording = session.query(Recording).filter(Recording.id == recording_id).first()
        transcript = session.query(Transcript).filter(Transcript.id == transcript_id).first()
        job = session.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
        err_text = str(exc)[:1000]
        if transcript:
            transcript.status = "failed"
            transcript.error_message = err_text
            transcript.status_message = f"Transcription failed: {err_text[:200]}"
        if job:
            job.status = "failed"
            job.error_message = err_text
            job.status_message = f"Failed: {err_text[:200]}"
        if recording:
            recording.status = "failed"
            recording.error_message = err_text
        session.commit()
        if recording:
            from app.services import issue_service

            issue_service.safe_post_transcription_issue_check(recording.id, session)
    finally:
        # Clean up temporary chunks always, and clean extracted WAV work_dir after successful processing
        if chunks_dir and chunks_dir.exists():
            shutil.rmtree(chunks_dir, ignore_errors=True)
        if succeeded and work_dir and work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
        if owns_session:
            session.close()


def recover_stalled_transcription_jobs(db: Session) -> int:
    """
    Mark interrupted in-flight transcription jobs/transcripts after an unexpected
    server restart so the UI can cleanly offer retry instead of spinning forever.
    """
    stalled_jobs = (
        db.query(ProcessingJob)
        .filter(
            ProcessingJob.job_type == "transcription",
            ProcessingJob.status.in_(["queued", "running", "processing"]),
        )
        .all()
    )
    stalled_transcripts = (
        db.query(Transcript)
        .filter(Transcript.status.in_(["queued", "processing"]))
        .all()
    )
    msg = "Transcription was interrupted by a server restart. Click Retry / Re-run Transcription to resume."
    count = 0
    for job in stalled_jobs:
        job.status = "failed"
        job.error_message = msg
        job.status_message = msg
        count += 1
    for tr in stalled_transcripts:
        tr.status = "failed"
        tr.error_message = msg
        tr.status_message = msg
        if tr.recording and tr.recording.status == "processing":
            tr.recording.status = "failed"
            tr.recording.error_message = msg
        count += 1
    if count:
        db.commit()
    return count
