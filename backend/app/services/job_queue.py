"""Persistent SQLite-backed background worker pool for long-audio transcription & translation."""

from concurrent.futures import ThreadPoolExecutor
import logging
import threading

from sqlalchemy.orm import sessionmaker

from app.database.connection import SessionLocal
from app.models.recording import ProcessingJob, Transcript

logger = logging.getLogger("meetmind.job_queue")

_POOL_LOCK = threading.Lock()
_EXECUTOR: ThreadPoolExecutor | None = None
_ACTIVE_JOB_IDS: set[int] = set()


def _get_executor() -> ThreadPoolExecutor:
    global _EXECUTOR
    with _POOL_LOCK:
        if _EXECUTOR is None:
            _EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="meetmind-worker")
        return _EXECUTOR


def start_worker() -> None:
    """Initialize background worker pool and recover any interrupted queued/running transcription jobs."""
    _get_executor()
    recover_pending_jobs()


def stop_worker(wait: bool = False) -> None:
    """Shut down background worker pool gracefully."""
    global _EXECUTOR
    with _POOL_LOCK:
        if _EXECUTOR is not None:
            _EXECUTOR.shutdown(wait=wait, cancel_futures=False)
            _EXECUTOR = None
        _ACTIVE_JOB_IDS.clear()


def _session_factory_from_bind(bind):
    if bind is None:
        return SessionLocal
    return sessionmaker(autocommit=False, autoflush=False, bind=bind)


def _run_transcription_task(
    recording_id: int,
    transcript_id: int,
    job_id: int,
    bind=None,
) -> None:
    from app.services import transcription_service

    factory = _session_factory_from_bind(bind)
    with factory() as db:
        try:
            transcription_service.run_transcription_pipeline(
                recording_id=recording_id,
                transcript_id=transcript_id,
                job_id=job_id,
                db=db,
            )
        finally:
            with _POOL_LOCK:
                _ACTIVE_JOB_IDS.discard(job_id)


def _run_translation_task(
    recording_id: int,
    target_language: str,
    user_id: int,
    job_id: int,
    source_language: str | None = None,
    force: bool = False,
    bind=None,
) -> None:
    from app.models.user import User
    from app.services import translation_service

    factory = _session_factory_from_bind(bind)
    with factory() as db:
        try:
            job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
            user = db.query(User).filter(User.id == user_id).first()
            if job is None or user is None:
                return
            job.status = "processing"
            job.attempts += 1
            job.progress_percent = 15
            job.status_message = f"Translating transcript segments into {target_language}..."
            db.commit()

            translation_service.translate_transcript_for_recording(
                recording_id=recording_id,
                target_language=target_language,
                current_user=user,
                db=db,
                source_language=source_language,
                force=force,
                existing_job=job,
            )
        except Exception as exc:
            logger.warning("Background translation job %s failed: %s", job_id, exc)
            db.rollback()
            job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
            if job is not None and job.status != "failed":
                job.status = "failed"
                job.error_message = str(getattr(exc, "detail", exc))[:1000]
                job.status_message = f"Translation failed: {job.error_message}"
                db.commit()
        finally:
            with _POOL_LOCK:
                _ACTIVE_JOB_IDS.discard(job_id)


def enqueue_transcription_job(
    recording_id: int,
    transcript_id: int,
    job_id: int,
    bind=None,
) -> None:
    """Submit a transcription job to the persistent background worker pool."""
    with _POOL_LOCK:
        if job_id in _ACTIVE_JOB_IDS:
            return
        _ACTIVE_JOB_IDS.add(job_id)
    executor = _get_executor()
    executor.submit(_run_transcription_task, recording_id, transcript_id, job_id, bind)


def enqueue_translation_job(
    recording_id: int,
    target_language: str,
    user_id: int,
    job_id: int,
    source_language: str | None = None,
    force: bool = False,
    bind=None,
) -> None:
    """Submit an async transcript translation job to the background worker pool."""
    with _POOL_LOCK:
        if job_id in _ACTIVE_JOB_IDS:
            return
        _ACTIVE_JOB_IDS.add(job_id)
    executor = _get_executor()
    executor.submit(
        _run_translation_task,
        recording_id,
        target_language,
        user_id,
        job_id,
        source_language,
        force,
        bind,
    )


def recover_pending_jobs() -> int:
    """Re-enqueue any queued/interrupted transcription jobs found in SQLite after a restart."""
    recovered = 0
    try:
        with SessionLocal() as db:
            interrupted = (
                db.query(ProcessingJob)
                .filter(
                    ProcessingJob.job_type == "transcription",
                    ProcessingJob.status.in_(["queued", "running", "processing"]),
                )
                .order_by(ProcessingJob.id.asc())
                .all()
            )
            for job in interrupted:
                tr = (
                    db.query(Transcript)
                    .filter(Transcript.recording_id == job.recording_id)
                    .first()
                )
                if tr is None:
                    job.status = "failed"
                    job.error_message = "Associated transcript record missing."
                    continue
                job.status = "queued"
                job.status_message = "Resuming queued transcription after server startup..."
                tr.status = "queued"
                tr.status_message = job.status_message
                db.commit()
                enqueue_transcription_job(job.recording_id, tr.id, job.id)
                recovered += 1
    except Exception as exc:
        logger.warning("Job recovery skipped: %s", exc)
    return recovered
