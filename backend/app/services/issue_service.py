"""Phase 8 intelligent meeting issue, content safety, and technical quality monitoring service."""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.core.dependencies import ensure_utc
from app.core.languages import SUPPORTED_LANGUAGE_CODES
from app.models.issue import MeetingIssue
from app.models.meeting import Meeting
from app.models.recording import ProcessingJob, Recording, RecordingConsent, Transcript, TranscriptSegment
from app.models.summary import MeetingSummary
from app.models.user import User
from app.schemas.issue import (
    ISSUE_CATEGORIES,
    ISSUE_SEVERITIES,
    IssueAlertsSummaryResponse,
    IssueReportResponse,
    MeetingIssueRead,
)
from app.services import groq_service, reminder_service, summary_service

logger = logging.getLogger("meetmind.issues")

# Built-in configurable baseline rules (matched strictly with word boundaries)
DEFAULT_INAPPROPRIATE_TERMS = [
    "idiot",
    "stupid",
    "moron",
    "shut up",
    "loser",
    "trash",
    "damn",
    "hell",
    "crap",
    "bs",
    "bullshit",
    "bastard",
    "asshole",
]

SUSPICIOUS_PATTERNS: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"\b(share|send|give|tell)\b.{0,30}\b(password|passcode|otp|pin|secret key|api key|private key)\b", re.I),
        "Potential credential or secret solicitation detected",
        "The utterance appears to request sensitive credentials, OTPs, or secret keys. Verify authorization through secure channels.",
    ),
    (
        re.compile(r"\b(urgent|immediately)\b.{0,35}\b(wire transfer|gift card|bank account|crypto wallet)\b", re.I),
        "Unusual urgent financial transfer request pattern",
        "Potential concern requiring human review: the utterance combines urgency with a financial transfer reference.",
    ),
    (
        re.compile(r"\b(\d{3}-\d{2}-\d{4}|\d{16}|sk-[A-Za-z0-9]{16,}|gsk_[A-Za-z0-9]{16,})\b"),
        "Potentially confidential identifier or secret shared",
        "Potential concern requiring human review: the text matches a pattern resembling an ID number, card number, or API secret.",
    ),
]

THREAT_OR_HARASSMENT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(i will|gonna|going to)\s+(hurt|destroy|ruin|attack|fire)\s+(you|them|him|her)\b", re.I),
    re.compile(r"\b(you are|you're)\s+(worthless|pathetic|useless|incompetent)\b", re.I),
]


def _normalize_text(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", "", (text or "").lower()).split())


def _parse_seconds_from_mmss(ts: str | None) -> float | None:
    if not ts:
        return None
    parts = ts.strip().split(":")
    try:
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    except ValueError:
        return None
    return None


def _match_segment(
    segments: list[TranscriptSegment],
    quote: str | None,
    timestamp: str | None,
) -> TranscriptSegment | None:
    """Link an issue to the closest matching TranscriptSegment by quote substring or timestamp."""
    if not segments:
        return None
    if quote:
        q_low = quote.strip().lower()[:80]
        if len(q_low) >= 6:
            for seg in segments:
                if q_low in (seg.original_text or "").lower() or q_low in (seg.translated_text or "").lower():
                    return seg
    target_sec = _parse_seconds_from_mmss(timestamp)
    if target_sec is not None:
        return min(segments, key=lambda s: abs((s.start_time or 0.0) - target_sec))
    return None


def serialize_issue(issue: MeetingIssue) -> MeetingIssueRead:
    """Serialize a MeetingIssue ORM row with linked meeting, recording, and segment metadata."""
    return MeetingIssueRead(
        id=issue.id,
        meeting_id=issue.meeting_id,
        recording_id=issue.recording_id,
        transcript_id=issue.transcript_id,
        segment_id=issue.segment_id,
        segment_index=issue.segment.segment_index if issue.segment else None,
        created_by_id=issue.created_by_id,
        category=issue.category,
        severity=issue.severity,
        title=issue.title,
        explanation=issue.explanation,
        evidence_quote=issue.evidence_quote,
        speaker_label=issue.speaker_label,
        timestamp=issue.timestamp or "00:00",
        sensitivity=issue.sensitivity,
        detection_source=issue.detection_source,
        status=issue.status,
        resolution_note=issue.resolution_note,
        resolved_by_id=issue.resolved_by_id,
        resolved_by_name=issue.resolved_by.full_name if issue.resolved_by else None,
        resolved_at=ensure_utc(issue.resolved_at) if issue.resolved_at else None,
        meeting_title=issue.meeting.title if issue.meeting else None,
        meeting_code=issue.meeting.meeting_code if issue.meeting else None,
        recording_title=issue.recording.title if issue.recording else None,
        created_at=ensure_utc(issue.created_at),
        updated_at=ensure_utc(issue.updated_at),
    )


def get_authorized_issue(issue_id: int, user: User, db: Session) -> MeetingIssue:
    """Fetch a MeetingIssue if the user owns it, its recording, or belongs to its meeting."""
    issue = (
        db.query(MeetingIssue)
        .options(
            joinedload(MeetingIssue.meeting),
            joinedload(MeetingIssue.recording),
            joinedload(MeetingIssue.segment),
            joinedload(MeetingIssue.resolved_by),
        )
        .filter(MeetingIssue.id == issue_id)
        .first()
    )
    if issue is None:
        raise HTTPException(status_code=404, detail="Meeting issue not found.")
    if (
        issue.created_by_id == user.id
        or (issue.recording and issue.recording.user_id == user.id)
        or summary_service.is_user_authorized_for_meeting(issue.meeting_id, user, db)
    ):
        return issue
    raise HTTPException(status_code=403, detail="Not authorized to access this issue.")


def _collect_technical_and_rule_issues(
    db: Session,
    rec: Recording,
    transcript: Transcript | None,
    segments: list[TranscriptSegment],
    summary: MeetingSummary | None,
    jobs: list[ProcessingJob],
    sensitivity: str,
    custom_terms: list[str],
) -> list[dict]:
    """Run deterministic technical quality, media gap, repetition, and configurable rule checks."""
    findings: list[dict] = []

    # 1. Recording interruptions & consent/permission blocks
    err_low = (rec.error_message or "").lower()
    if rec.status == "failed" or "consent was withdrawn" in err_low or "stopped" in err_low:
        findings.append(
            {
                "category": "recording_interruption",
                "severity": "critical" if "consent" in err_low or rec.status == "failed" else "high",
                "title": "Recording interrupted or terminated prematurely",
                "explanation": (
                    rec.error_message
                    or "The recording ended with a failed or interrupted status before completion."
                ),
                "evidence_quote": rec.error_message or f"Recording status: {rec.status}",
                "speaker_label": None,
                "timestamp": summary_service.format_timestamp_mmss(rec.duration_seconds),
                "segment": None,
                "detection_source": "technical",
            }
        )
    elif rec.file_size_bytes == 0 and rec.status != "recording":
        findings.append(
            {
                "category": "recording_interruption",
                "severity": "high",
                "title": "Empty recording media file detected",
                "explanation": "No captured media bytes were stored for this recording.",
                "evidence_quote": "file_size_bytes = 0",
                "speaker_label": None,
                "timestamp": "00:00",
                "segment": None,
                "detection_source": "technical",
            }
        )
    elif rec.file_path and Path(rec.file_path).is_file() and rec.file_size_bytes > 0 and rec.duration_seconds is None:
        findings.append(
            {
                "category": "recording_interruption",
                "severity": "high",
                "title": "Possible corrupted recording or missing media duration",
                "explanation": "Media bytes exist on disk, but duration metadata could not be probed.",
                "evidence_quote": f"file_size_bytes={rec.file_size_bytes}, duration=unknown",
                "speaker_label": None,
                "timestamp": "00:00",
                "segment": None,
                "detection_source": "technical",
            }
        )

    # Check declined/withdrawn recording permissions on linked meeting
    if rec.meeting_id is not None:
        declined_consents = (
            db.query(RecordingConsent, User)
            .join(User, RecordingConsent.user_id == User.id)
            .filter(
                RecordingConsent.meeting_id == rec.meeting_id,
                RecordingConsent.status.in_(["declined", "withdrawn"]),
            )
            .all()
        )
        for consent_row, u in declined_consents:
            findings.append(
                {
                    "category": "recording_interruption",
                    "severity": "high",
                    "title": f"Recording permission {consent_row.status} by participant",
                    "explanation": (
                        f"{u.full_name} {consent_row.status} recording consent, restricting or halting recording."
                    ),
                    "evidence_quote": f"Consent status: {consent_row.status}",
                    "speaker_label": u.full_name,
                    "timestamp": "00:00",
                    "segment": None,
                    "detection_source": "technical",
                }
            )

    # 2. Transcription failures
    failed_jobs = [j for j in jobs if j.status == "failed"]
    if (transcript is not None and transcript.status == "failed") or failed_jobs:
        err_detail = (
            (transcript.error_message if transcript else None)
            or (failed_jobs[0].error_message if failed_jobs else None)
            or "Background speech-to-text processing job failed."
        )
        findings.append(
            {
                "category": "transcription_failure",
                "severity": "critical",
                "title": "Speech-to-text transcription failure detected",
                "explanation": f"Transcription encountered an error: {err_detail}. You can retry transcription.",
                "evidence_quote": err_detail[:500],
                "speaker_label": None,
                "timestamp": "00:00",
                "segment": None,
                "detection_source": "technical",
            }
        )

    # 3. Missing audio segments, unsupported language, speaker ID & audio/transcript mismatch
    if transcript is not None and transcript.status == "completed":
        if transcript.detected_language and transcript.detected_language.lower() not in SUPPORTED_LANGUAGE_CODES:
            findings.append(
                {
                    "category": "transcription_failure",
                    "severity": "medium",
                    "title": f"Unsupported or unrecognized detected language ({transcript.detected_language})",
                    "explanation": (
                        f"Speech recognition detected '{transcript.detected_language}', which is outside the "
                        "configured primary language list. Review transcript accuracy."
                    ),
                    "evidence_quote": f"detected_language={transcript.detected_language}",
                    "speaker_label": None,
                    "timestamp": "00:00",
                    "segment": None,
                    "detection_source": "technical",
                }
            )
        if not segments and (rec.duration_seconds or 0) > 5.0:
            findings.append(
                {
                    "category": "missing_audio",
                    "severity": "high",
                    "title": "Empty transcription result for non-empty recording",
                    "explanation": (
                        f"Recording duration is {round(rec.duration_seconds or 0, 1)}s, "
                        "but 0 transcript segments were produced. Audio may be muted, silent, or corrupted."
                    ),
                    "evidence_quote": "0 transcript segments generated",
                    "speaker_label": None,
                    "timestamp": "00:00",
                    "segment": None,
                    "detection_source": "technical",
                }
            )
        if segments and (rec.duration_seconds or 0) >= 60.0:
            covered = max((s.end_time or 0.0) for s in segments)
            if covered < (rec.duration_seconds * 0.15):
                findings.append(
                    {
                        "category": "missing_audio",
                        "severity": "medium",
                        "title": "Audio/transcript duration mismatch detected",
                        "explanation": (
                            f"Recording lasts {round(rec.duration_seconds or 0, 1)}s, while transcript segments "
                            f"only span up to {round(covered, 1)}s. Extended silence or dropped audio may be present."
                        ),
                        "evidence_quote": f"duration={round(rec.duration_seconds or 0, 1)}s vs covered={round(covered, 1)}s",
                        "speaker_label": None,
                        "timestamp": summary_service.format_timestamp_mmss(covered),
                        "segment": segments[-1],
                        "detection_source": "technical",
                    }
                )
        if len(segments) >= 4:
            unique_speakers = {
                (s.speaker_label or "").strip() for s in segments if (s.speaker_label or "").strip()
            }
            if not unique_speakers or unique_speakers.issubset({"Speaker 1", "Speaker"}):
                findings.append(
                    {
                        "category": "low_audio_quality",
                        "severity": "low",
                        "title": "Missing distinct speaker identification",
                        "explanation": (
                            "All segments are attributed to a single generic speaker label. "
                            "Consider renaming speakers in the Transcript Editor."
                        ),
                        "evidence_quote": f"Speakers found: {', '.join(sorted(unique_speakers)) or 'None'}",
                        "speaker_label": None,
                        "timestamp": "00:00",
                        "segment": segments[0],
                        "detection_source": "technical",
                    }
                )
        gap_threshold = 10.0 if sensitivity == "high" else (15.0 if sensitivity == "medium" else 30.0)
        for idx in range(1, len(segments)):
            prev_seg = segments[idx - 1]
            curr_seg = segments[idx]
            gap = (curr_seg.start_time or 0.0) - (prev_seg.end_time or 0.0)
            if gap >= gap_threshold:
                ts = summary_service.format_timestamp_mmss(prev_seg.end_time)
                findings.append(
                    {
                        "category": "missing_audio",
                        "severity": "medium" if gap < 45.0 else "high",
                        "title": f"Missing audio or extended silence gap ({round(gap, 1)}s)",
                        "explanation": (
                            f"A {round(gap, 1)}-second gap occurred between transcript segments "
                            f"({summary_service.format_timestamp_mmss(prev_seg.end_time)} to "
                            f"{summary_service.format_timestamp_mmss(curr_seg.start_time)})."
                        ),
                        "evidence_quote": f"Gap after: {prev_seg.original_text[:120]}",
                        "speaker_label": curr_seg.speaker_label,
                        "timestamp": ts,
                        "segment": curr_seg,
                        "detection_source": "technical",
                    }
                )

    # 4. Low-quality audio segments (confidence / needs_review)
    if segments:
        conf_threshold = 0.70 if sensitivity == "high" else (0.55 if sensitivity == "medium" else 0.40)
        low_segs = [
            seg
            for seg in segments
            if seg.needs_review or (seg.confidence is not None and seg.confidence < conf_threshold)
        ]
        min_count = 1 if sensitivity == "high" else (1 if sensitivity == "medium" else 2)
        if len(low_segs) >= min_count:
            # Flag up to 5 worst segments individually so each links cleanly
            worst = sorted(low_segs, key=lambda s: s.confidence if s.confidence is not None else 0.5)[:5]
            for seg in worst:
                conf_pct = f"{round((seg.confidence or 0) * 100)}%" if seg.confidence is not None else "low"
                findings.append(
                    {
                        "category": "low_audio_quality",
                        "severity": "medium" if (seg.confidence or 0.5) < 0.45 else "low",
                        "title": f"Low-confidence audio segment ({conf_pct} confidence)",
                        "explanation": (
                            "Speech recognition confidence was low or flagged for manual review, "
                            "which can indicate background noise, crosstalk, or unclear mic input."
                        ),
                        "evidence_quote": seg.original_text[:400],
                        "speaker_label": seg.speaker_label,
                        "timestamp": summary_service.format_timestamp_mmss(seg.start_time),
                        "segment": seg,
                        "detection_source": "technical",
                    }
                )

    # 5. Repeated spam or unwanted speech (duplicate consecutive/frequent utterances)
    if segments:
        repeat_threshold = 2 if sensitivity == "high" else 3
        streak = 1
        for idx in range(1, len(segments)):
            prev_norm = _normalize_text(segments[idx - 1].original_text)
            curr_norm = _normalize_text(segments[idx].original_text)
            if curr_norm and len(curr_norm) >= 4 and curr_norm == prev_norm:
                streak += 1
                if streak == repeat_threshold:
                    seg = segments[idx]
                    findings.append(
                        {
                            "category": "spam_repetition",
                            "severity": "medium",
                            "title": f"Repeated identical speech detected ({streak}x)",
                            "explanation": (
                                f'The phrase "{seg.original_text[:120]}" was repeated {streak} consecutive times, '
                                "indicating potential spam, audio looping, or unwanted repetition."
                            ),
                            "evidence_quote": seg.original_text[:400],
                            "speaker_label": seg.speaker_label,
                            "timestamp": summary_service.format_timestamp_mmss(seg.start_time),
                            "segment": seg,
                            "detection_source": "rule",
                        }
                    )
            else:
                streak = 1

    # 6. Configurable abusive / inappropriate language rules (checks original & translated text)
    all_terms = list(dict.fromkeys([t.lower() for t in DEFAULT_INAPPROPRIATE_TERMS + custom_terms if t.strip()]))
    if segments and all_terms:
        pattern = re.compile(
            r"\b(" + "|".join(re.escape(term) for term in all_terms) + r")\b",
            re.IGNORECASE,
        )
        for seg in segments:
            combined_txt = " ".join(
                part for part in [seg.original_text or "", seg.translated_text or ""] if part
            )
            match = pattern.search(combined_txt)
            if match:
                findings.append(
                    {
                        "category": "inappropriate_language",
                        "severity": "high" if match.group(0).lower() in [t.lower() for t in custom_terms] else "medium",
                        "title": f'Flagged term detected ("{match.group(0)}")',
                        "explanation": (
                            f'The transcript segment matched the configured content rule for "{match.group(0)}". '
                            "Review in context; legitimate speech is preserved."
                        ),
                        "evidence_quote": (seg.original_text or "")[:400],
                        "speaker_label": seg.speaker_label,
                        "timestamp": summary_service.format_timestamp_mmss(seg.start_time),
                        "segment": seg,
                        "detection_source": "rule",
                    }
                )

    # 7. Suspicious conversation pattern & threat/harassment heuristics (checks original & translated)
    for seg in segments:
        txt = seg.original_text or ""
        combined_txt = " ".join(part for part in [txt, seg.translated_text or ""] if part)
        for pat in THREAT_OR_HARASSMENT_PATTERNS:
            if pat.search(combined_txt):
                findings.append(
                    {
                        "category": "inappropriate_language",
                        "severity": "high",
                        "title": "Potential harassment or threatening phrasing detected",
                        "explanation": "Potential concern requiring human review: phrasing may indicate hostility or threats.",
                        "evidence_quote": txt[:400],
                        "speaker_label": seg.speaker_label,
                        "timestamp": summary_service.format_timestamp_mmss(seg.start_time),
                        "segment": seg,
                        "detection_source": "rule",
                    }
                )
        for pat, title, explanation in SUSPICIOUS_PATTERNS:
            if pat.search(combined_txt):
                findings.append(
                    {
                        "category": "suspicious_pattern",
                        "severity": "high",
                        "title": title,
                        "explanation": explanation,
                        "evidence_quote": txt[:400],
                        "speaker_label": seg.speaker_label,
                        "timestamp": summary_service.format_timestamp_mmss(seg.start_time),
                        "segment": seg,
                        "detection_source": "rule",
                    }
                )

    # 8. Unresolved questions from MeetingSummary (when available)
    if summary is not None:
        try:
            u_questions = json.loads(summary.unresolved_questions_json or "[]")
        except json.JSONDecodeError:
            u_questions = []
        for q in u_questions:
            q_str = str(q).strip()
            if not q_str:
                continue
            matched = _match_segment(segments, q_str[:30], None)
            ts = summary_service.format_timestamp_mmss(matched.start_time) if matched else "00:00"
            findings.append(
                {
                    "category": "unresolved_question",
                    "severity": "low" if sensitivity == "high" else "medium",
                    "title": f"Unresolved question: {q_str[:160]}",
                    "explanation": "This question was raised during the meeting without a recorded resolution.",
                    "evidence_quote": matched.original_text[:400] if matched else q_str,
                    "speaker_label": matched.speaker_label if matched else None,
                    "timestamp": ts,
                    "segment": matched,
                    "detection_source": "rule",
                }
            )

    return findings


def analyze_recording_issues(
    recording_id: int,
    current_user: User,
    db: Session,
    sensitivity: str | None = None,
    custom_terms: list[str] | None = None,
    preserve_reviewed: bool = True,
) -> IssueReportResponse:
    """Run deterministic + AI meeting issue detection on a recording and return its full report."""
    rec = summary_service.get_authorized_recording(recording_id, current_user, db)
    transcript = (
        db.query(Transcript)
        .options(joinedload(Transcript.segments))
        .filter(Transcript.recording_id == rec.id)
        .first()
    )
    segments = sorted(transcript.segments, key=lambda s: s.segment_index) if transcript else []
    summary = db.query(MeetingSummary).filter(MeetingSummary.recording_id == rec.id).first()
    jobs = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.recording_id == rec.id)
        .order_by(ProcessingJob.created_at.desc())
        .all()
    )

    chosen_sens = sensitivity or (
        current_user.preferences.issue_sensitivity if current_user.preferences else "medium"
    )
    if chosen_sens not in {"low", "medium", "high"}:
        chosen_sens = "medium"

    pref_terms: list[str] = []
    if current_user.preferences and current_user.preferences.custom_flagged_terms:
        pref_terms = [
            t.strip()
            for t in current_user.preferences.custom_flagged_terms.split(",")
            if t.strip()
        ]
    merged_terms = list(dict.fromkeys([*(custom_terms or []), *pref_terms]))

    # Track already-reviewed (dismissed/resolved) keys so false positives aren't re-opened
    reviewed_keys: set[tuple[str, str, str]] = set()
    if preserve_reviewed:
        existing_rows = db.query(MeetingIssue).filter(MeetingIssue.recording_id == rec.id).all()
        for row in existing_rows:
            if row.status in {"dismissed", "resolved"}:
                reviewed_keys.add((row.category, row.timestamp or "00:00", row.title.lower().strip()))
            else:
                db.delete(row)
    else:
        db.query(MeetingIssue).filter(MeetingIssue.recording_id == rec.id).delete()
    db.flush()

    candidates = _collect_technical_and_rule_issues(
        db=db,
        rec=rec,
        transcript=transcript,
        segments=segments,
        summary=summary,
        jobs=jobs,
        sensitivity=chosen_sens,
        custom_terms=merged_terms,
    )

    ai_used = False
    ai_note: str | None = None
    if transcript and transcript.status == "completed" and segments:
        lang = (
            current_user.preferred_language
            or transcript.detected_language
            or (transcript.source_language if transcript.source_language != "auto" else "en")
            or "en"
        )
        lines = [
            f"[{summary_service.format_timestamp_mmss(s.start_time)}] {s.speaker_label}: {s.original_text}"
            for s in segments
        ]
        decisions_list: list[dict] = []
        unresolved_list: list[str] = []
        if summary:
            try:
                decisions_list = json.loads(summary.decisions_json or "[]")
            except json.JSONDecodeError:
                decisions_list = []
            try:
                unresolved_list = json.loads(summary.unresolved_questions_json or "[]")
            except json.JSONDecodeError:
                unresolved_list = []

        meeting_title = rec.meeting.title if rec.meeting else rec.title
        meeting_desc = (rec.meeting.description or "") if rec.meeting else ""

        try:
            ai_out = groq_service.detect_meeting_issues(
                transcript_lines=lines,
                meeting_title=meeting_title,
                meeting_description=meeting_desc,
                decisions=decisions_list,
                unresolved_questions=unresolved_list,
                sensitivity=chosen_sens,
                language=lang,
            )
            ai_used = True
            for item in ai_out.get("issues") or []:
                if not isinstance(item, dict):
                    continue
                cat = str(item.get("category") or "").strip().lower()
                if cat not in ISSUE_CATEGORIES:
                    continue
                sev = str(item.get("severity") or "medium").strip().lower()
                if sev not in ISSUE_SEVERITIES:
                    sev = "medium"
                title = str(item.get("title") or "").strip()
                explanation = str(item.get("explanation") or "").strip()
                if not title or not explanation:
                    continue
                quote = str(item.get("evidence_quote") or "").strip() or None
                speaker = str(item.get("speaker_label") or "").strip() or None
                if speaker and speaker.lower() in {"null", "none"}:
                    speaker = None
                ts = str(item.get("timestamp") or "").strip() or "00:00"
                seg_match = _match_segment(segments, quote, ts)
                if seg_match and ts == "00:00":
                    ts = summary_service.format_timestamp_mmss(seg_match.start_time)
                candidates.append(
                    {
                        "category": cat,
                        "severity": sev,
                        "title": title[:250],
                        "explanation": explanation,
                        "evidence_quote": quote[:1000] if quote else None,
                        "speaker_label": speaker[:120] if speaker else (seg_match.speaker_label if seg_match else None),
                        "timestamp": ts[:32],
                        "segment": seg_match,
                        "detection_source": "ai",
                    }
                )
        except groq_service.GroqConfigError as exc:
            ai_note = f"Technical and rule-based checks ran; AI semantic scan skipped ({exc})."
        except Exception as exc:
            logger.warning("AI issue detection skipped for recording %s: %s", rec.id, exc)
            ai_note = f"Technical and rule-based checks ran; AI semantic scan unavailable ({exc})."
    else:
        ai_note = "Technical quality checks ran; AI transcript scan requires a completed transcript."

    seen_keys = set(reviewed_keys)
    new_high_issues: list[MeetingIssue] = []

    for c in candidates:
        key = (c["category"], c["timestamp"] or "00:00", c["title"].lower().strip())
        if key in seen_keys:
            continue
        seen_keys.add(key)

        seg = c.get("segment")
        row = MeetingIssue(
            meeting_id=rec.meeting_id,
            recording_id=rec.id,
            transcript_id=transcript.id if transcript else None,
            segment_id=seg.id if seg else None,
            created_by_id=current_user.id,
            category=c["category"],
            severity=c["severity"],
            title=c["title"][:250],
            explanation=c["explanation"],
            evidence_quote=c.get("evidence_quote"),
            speaker_label=c.get("speaker_label"),
            timestamp=c.get("timestamp") or "00:00",
            sensitivity=chosen_sens,
            detection_source=c.get("detection_source") or "rule",
            status="open",
        )
        db.add(row)
        db.flush()
        if row.severity in {"high", "critical"}:
            new_high_issues.append(row)

    # Dispatch dashboard/in-app alert for high-severity issues
    if new_high_issues:
        rec_title = rec.meeting.title if rec.meeting else rec.title
        reminder_service.create_in_app_notification(
            db=db,
            user_id=current_user.id,
            category="meeting_issue",
            severity="critical",
            title=f"{len(new_high_issues)} High-Severity Issue(s) in {rec_title}",
            message=f'Top alert: "{new_high_issues[0].title}" at [{new_high_issues[0].timestamp}].',
            link_url=f"/issues/{rec.id}",
            related_meeting_id=rec.meeting_id,
        )

    db.commit()
    return build_issue_report(
        recording_id=rec.id,
        current_user=current_user,
        db=db,
        sensitivity=chosen_sens,
        ai_used=ai_used,
        ai_note=ai_note,
    )


def build_issue_report(
    recording_id: int,
    current_user: User,
    db: Session,
    sensitivity: str | None = None,
    ai_used: bool = False,
    ai_note: str | None = None,
) -> IssueReportResponse:
    """Build a serialized IssueReportResponse for an authorized recording."""
    rec = summary_service.get_authorized_recording(recording_id, current_user, db)
    rows = (
        db.query(MeetingIssue)
        .options(
            joinedload(MeetingIssue.meeting),
            joinedload(MeetingIssue.recording),
            joinedload(MeetingIssue.segment),
            joinedload(MeetingIssue.resolved_by),
        )
        .filter(MeetingIssue.recording_id == rec.id)
        .order_by(MeetingIssue.timestamp.asc(), MeetingIssue.id.asc())
        .all()
    )
    serialized = [serialize_issue(r) for r in rows]
    counts_by_cat: dict[str, int] = {}
    open_count = 0
    high_count = 0
    resolved_count = 0
    dismissed_count = 0
    for item in serialized:
        counts_by_cat[item.category] = counts_by_cat.get(item.category, 0) + 1
        if item.status == "open":
            open_count += 1
            if item.severity == "high":
                high_count += 1
        elif item.status == "resolved":
            resolved_count += 1
        elif item.status == "dismissed":
            dismissed_count += 1

    eff_sens = sensitivity or (rows[0].sensitivity if rows else "medium")
    return IssueReportResponse(
        recording_id=rec.id,
        meeting_id=rec.meeting_id,
        title=rec.meeting.title if rec.meeting else rec.title,
        sensitivity=eff_sens,
        ai_analysis_used=ai_used or any(r.detection_source == "ai" for r in rows),
        ai_note=ai_note,
        total_issues=len(serialized),
        open_count=open_count,
        high_severity_count=high_count,
        resolved_count=resolved_count,
        dismissed_count=dismissed_count,
        counts_by_category=counts_by_cat,
        issues=serialized,
    )


def get_dashboard_issue_alerts(user: User, db: Session) -> IssueAlertsSummaryResponse:
    """Return authorized open meeting issue counts and top alerts for Dashboard."""
    meeting_ids = summary_service.authorized_meeting_ids_for_user(user, db)
    rows = (
        db.query(MeetingIssue)
        .options(
            joinedload(MeetingIssue.meeting),
            joinedload(MeetingIssue.recording),
            joinedload(MeetingIssue.segment),
            joinedload(MeetingIssue.resolved_by),
        )
        .outerjoin(Recording, MeetingIssue.recording_id == Recording.id)
        .filter(
            MeetingIssue.status == "open",
            or_(
                MeetingIssue.created_by_id == user.id,
                Recording.user_id == user.id,
                MeetingIssue.meeting_id.in_(meeting_ids) if meeting_ids else False,
            ),
        )
        .distinct()
        .order_by(MeetingIssue.severity == "high", MeetingIssue.created_at.desc())
        .all()
    )
    high_open = sum(1 for r in rows if r.severity == "high")
    crit_open = sum(1 for r in rows if r.severity == "critical")
    med_open = sum(1 for r in rows if r.severity == "medium")
    sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    sorted_rows = sorted(
        rows,
        key=lambda r: (sev_rank.get(r.severity, 3), -r.id),
    )
    return IssueAlertsSummaryResponse(
        total_open=len(rows),
        critical_severity_open=crit_open,
        high_severity_open=high_open + crit_open,
        medium_severity_open=med_open,
        recent_alerts=[serialize_issue(r) for r in sorted_rows[:5]],
    )


def check_realtime_meeting_utterance(
    meeting: Meeting,
    text: str,
    speaker_label: str | None,
    timestamp: str | None,
    current_user: User,
    db: Session,
    sensitivity: str | None = None,
) -> list[MeetingIssueRead]:
    """
    Fast non-blocking real-time check for an active meeting utterance/caption.
    Flags high-severity inappropriate language or suspicious credential/secret patterns immediately.
    """
    chosen_sens = sensitivity or (
        current_user.preferences.issue_sensitivity if current_user.preferences else "medium"
    )
    pref_terms: list[str] = []
    if current_user.preferences and current_user.preferences.custom_flagged_terms:
        pref_terms = [
            t.strip()
            for t in current_user.preferences.custom_flagged_terms.split(",")
            if t.strip()
        ]
    all_terms = list(dict.fromkeys([t.lower() for t in DEFAULT_INAPPROPRIATE_TERMS + pref_terms if t.strip()]))
    ts = (timestamp or "00:00")[:32]
    speaker = (speaker_label or current_user.full_name)[:120]

    detected: list[dict] = []
    if all_terms:
        pat = re.compile(r"\b(" + "|".join(re.escape(t) for t in all_terms) + r")\b", re.I)
        m = pat.search(text or "")
        if m:
            detected.append(
                {
                    "category": "inappropriate_language",
                    "severity": "high",
                    "title": f'Live flagged term detected ("{m.group(0)}")',
                    "explanation": "Matched configurable inappropriate content rule during live meeting.",
                }
            )

    for pat in THREAT_OR_HARASSMENT_PATTERNS:
        if pat.search(text or ""):
            detected.append(
                {
                    "category": "inappropriate_language",
                    "severity": "critical",
                    "title": "Live harassment or threatening phrasing detected",
                    "explanation": "Potential concern requiring human review during live meeting.",
                }
            )

    for pat, title, explanation in SUSPICIOUS_PATTERNS:
        if pat.search(text or ""):
            detected.append(
                {
                    "category": "suspicious_pattern",
                    "severity": "high",
                    "title": title,
                    "explanation": explanation,
                }
            )

    created_rows: list[MeetingIssue] = []
    for item in detected:
        row = MeetingIssue(
            meeting_id=meeting.id,
            recording_id=None,
            transcript_id=None,
            segment_id=None,
            created_by_id=current_user.id,
            category=item["category"],
            severity=item["severity"],
            title=item["title"][:250],
            explanation=item["explanation"],
            evidence_quote=text[:500],
            speaker_label=speaker,
            timestamp=ts,
            sensitivity=chosen_sens,
            detection_source="realtime",
            status="open",
        )
        db.add(row)
        db.flush()
        created_rows.append(row)

    if created_rows:
        reminder_service.create_in_app_notification(
            db=db,
            user_id=meeting.host_id,
            category="meeting_issue",
            severity="critical",
            title=f"Live Alert in {meeting.title}",
            message=f"{created_rows[0].title} ({speaker} at {ts})",
            link_url="/issues",
            related_meeting_id=meeting.id,
        )
        db.commit()
        for r in created_rows:
            db.refresh(r)

    return [serialize_issue(r) for r in created_rows]


def safe_post_transcription_issue_check(recording_id: int, db: Session) -> None:
    """
    Non-blocking deterministic quality & rule check invoked automatically after transcription.
    Never fails the transcription pipeline and does not make external AI calls.
    """
    try:
        rec = (
            db.query(Recording)
            .options(joinedload(Recording.meeting))
            .filter(Recording.id == recording_id)
            .first()
        )
        if rec is None:
            return
        owner = (
            db.query(User)
            .options(joinedload(User.preferences))
            .filter(User.id == rec.user_id)
            .first()
        )
        if owner is None:
            return

        transcript = (
            db.query(Transcript)
            .options(joinedload(Transcript.segments))
            .filter(Transcript.recording_id == rec.id)
            .first()
        )
        segments = sorted(transcript.segments, key=lambda s: s.segment_index) if transcript else []
        jobs = (
            db.query(ProcessingJob)
            .filter(ProcessingJob.recording_id == rec.id)
            .order_by(ProcessingJob.created_at.desc())
            .all()
        )
        sens = owner.preferences.issue_sensitivity if owner.preferences else "medium"
        pref_terms = (
            [t.strip() for t in owner.preferences.custom_flagged_terms.split(",") if t.strip()]
            if owner.preferences and owner.preferences.custom_flagged_terms
            else []
        )
        candidates = _collect_technical_and_rule_issues(
            db=db,
            rec=rec,
            transcript=transcript,
            segments=segments,
            summary=None,
            jobs=jobs,
            sensitivity=sens,
            custom_terms=pref_terms,
        )
        if not candidates:
            return

        existing_keys = {
            (r.category, r.timestamp or "00:00", r.title.lower().strip())
            for r in db.query(MeetingIssue).filter(MeetingIssue.recording_id == rec.id).all()
        }
        high_alerts: list[MeetingIssue] = []
        for c in candidates:
            key = (c["category"], c["timestamp"] or "00:00", c["title"].lower().strip())
            if key in existing_keys:
                continue
            existing_keys.add(key)
            seg = c.get("segment")
            row = MeetingIssue(
                meeting_id=rec.meeting_id,
                recording_id=rec.id,
                transcript_id=transcript.id if transcript else None,
                segment_id=seg.id if seg else None,
                created_by_id=owner.id,
                category=c["category"],
                severity=c["severity"],
                title=c["title"][:250],
                explanation=c["explanation"],
                evidence_quote=c.get("evidence_quote"),
                speaker_label=c.get("speaker_label"),
                timestamp=c.get("timestamp") or "00:00",
                sensitivity=sens,
                detection_source=c.get("detection_source") or "technical",
                status="open",
            )
            db.add(row)
            db.flush()
            if row.severity in {"high", "critical"}:
                high_alerts.append(row)

        if high_alerts:
            reminder_service.create_in_app_notification(
                db=db,
                user_id=owner.id,
                category="meeting_issue",
                severity="critical",
                title=f"Recording/Transcript Alert: {rec.title}",
                message=f'Detected "{high_alerts[0].title}" at [{high_alerts[0].timestamp}].',
                link_url=f"/issues/{rec.id}",
                related_meeting_id=rec.meeting_id,
            )
        db.commit()
    except Exception as exc:
        logger.warning("Non-fatal post-transcription issue check skipped (rec=%s): %s", recording_id, exc)
        try:
            db.rollback()
        except Exception:
            pass


def format_issue_report_export(report: IssueReportResponse, fmt: str) -> tuple[str, str, str]:
    """Render an IssueReportResponse into md, txt, or json export payload."""
    if fmt == "json":
        return (
            report.model_dump_json(indent=2),
            "application/json",
            f"meeting_issues_{report.recording_id}.json",
        )

    lines: list[str] = []
    if fmt == "md":
        lines.append(f"# Meeting Issue Report — {report.title}")
        lines.append(
            f"**Sensitivity:** {report.sensitivity} | **Total Issues:** {report.total_issues} | "
            f"**Open:** {report.open_count} | **High Severity:** {report.high_severity_count} | "
            f"**Resolved:** {report.resolved_count} | **Dismissed:** {report.dismissed_count}"
        )
        lines.append("")
        for issue in report.issues:
            lines.append(
                f"### [{issue.timestamp}] {issue.title} "
                f"(`{issue.category}` · {issue.severity.upper()} · {issue.status})"
            )
            if issue.speaker_label:
                lines.append(f"- **Speaker:** {issue.speaker_label}")
            lines.append(f"- **Explanation:** {issue.explanation}")
            if issue.evidence_quote:
                lines.append(f'- **Evidence:** "{issue.evidence_quote}"')
            if issue.resolution_note:
                lines.append(f"- **Resolution Note:** {issue.resolution_note}")
            lines.append("")
        return "\n".join(lines), "text/markdown", f"meeting_issues_{report.recording_id}.md"

    lines.append("MEETMIND AI — MEETING ISSUE REPORT")
    lines.append(f"Title: {report.title}")
    lines.append(
        f"Sensitivity: {report.sensitivity.upper()} | Total: {report.total_issues} | "
        f"Open: {report.open_count} | High: {report.high_severity_count}"
    )
    lines.append("=" * 64)
    lines.append("")
    for idx, issue in enumerate(report.issues, start=1):
        lines.append(
            f"{idx}. [{issue.timestamp}] [{issue.severity.upper()}] [{issue.category}] "
            f"({issue.status}) {issue.title}"
        )
        if issue.speaker_label:
            lines.append(f"   Speaker: {issue.speaker_label}")
        lines.append(f"   Explanation: {issue.explanation}")
        if issue.evidence_quote:
            lines.append(f'   Evidence: "{issue.evidence_quote}"')
        if issue.resolution_note:
            lines.append(f"   Resolution Note: {issue.resolution_note}")
        lines.append("")
    return "\n".join(lines), "text/plain", f"meeting_issues_{report.recording_id}.txt"
