"""Phase 6 RAG indexing, semantic search, privacy enforcement, and chatbot orchestration."""

from datetime import datetime, timezone
import json
import logging

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.core.dependencies import ensure_utc
from app.models.meeting import Meeting
from app.models.rag import RagChatMessage, RagChatSession
from app.models.recording import Recording, Transcript
from app.models.summary import ActionItem, MeetingSummary
from app.models.user import User
from app.schemas.rag import (
    ChatMessageRead,
    ChatSessionCreate,
    ChatSessionDetailRead,
    ChatSessionRead,
    RagChatRequest,
    RagChatResponse,
    RagIndexStatusRead,
    RagReindexResponse,
    SearchHitRead,
    SemanticSearchResponse,
)
from app.services import embedding_service, groq_service, summary_service, vector_store

logger = logging.getLogger("meetmind.rag")


def _authorized_scope(user: User, db: Session) -> dict[str, set[int]]:
    """Compute live SQLite sets of all meeting, recording, summary, and task IDs user can access."""
    meeting_ids = set(summary_service.authorized_meeting_ids_for_user(user, db))

    rec_filters = [Recording.user_id == user.id]
    if meeting_ids:
        rec_filters.append(Recording.meeting_id.in_(meeting_ids))
    recording_ids = {
        row[0] for row in db.query(Recording.id).filter(or_(*rec_filters)).all()
    }

    sum_filters = [MeetingSummary.created_by_id == user.id]
    if recording_ids:
        sum_filters.append(MeetingSummary.recording_id.in_(recording_ids))
    if meeting_ids:
        sum_filters.append(MeetingSummary.meeting_id.in_(meeting_ids))
    summary_ids = {
        row[0] for row in db.query(MeetingSummary.id).filter(or_(*sum_filters)).all()
    }

    task_filters = [
        ActionItem.owner_user_id == user.id,
        ActionItem.assignee_user_id == user.id,
    ]
    if recording_ids:
        task_filters.append(ActionItem.recording_id.in_(recording_ids))
    if meeting_ids:
        task_filters.append(ActionItem.meeting_id.in_(meeting_ids))
    task_ids = {
        row[0] for row in db.query(ActionItem.id).filter(or_(*task_filters)).all()
    }

    return {
        "meeting_ids": meeting_ids,
        "recording_ids": recording_ids,
        "summary_ids": summary_ids,
        "task_ids": task_ids,
    }


def _is_chunk_authorized(meta: dict, user: User, scope: dict[str, set[int]]) -> bool:
    """Strictly verify chunk authorization against live SQLite scope."""
    source_type = meta.get("source_type")
    if source_type == "transcript":
        rec_id = meta.get("recording_id")
        mtg_id = meta.get("meeting_id")
        return (rec_id in scope["recording_ids"]) or (mtg_id in scope["meeting_ids"])
    if source_type in {"summary", "minutes", "discussion_point", "decision"}:
        sum_id = meta.get("summary_id")
        rec_id = meta.get("recording_id")
        mtg_id = meta.get("meeting_id")
        return (
            (sum_id in scope["summary_ids"])
            or (rec_id in scope["recording_ids"])
            or (mtg_id in scope["meeting_ids"])
        )
    if source_type == "action_item":
        task_id = meta.get("task_id")
        mtg_id = meta.get("meeting_id")
        rec_id = meta.get("recording_id")
        return (
            (task_id in scope["task_ids"])
            or (mtg_id in scope["meeting_ids"])
            or (rec_id in scope["recording_ids"])
            or (meta.get("owner_user_id") == user.id)
            or (meta.get("assignee_user_id") == user.id)
        )
    return False


def _upsert_chunks(chunks: list[dict]) -> int:
    if not chunks:
        return 0
    embeddings = embedding_service.embed_texts([c["text"] for c in chunks])
    records = []
    for chunk, emb in zip(chunks, embeddings):
        records.append(
            {
                "chunk_id": chunk["chunk_id"],
                "text": chunk["text"],
                "metadata": chunk["metadata"],
                "embedding": emb,
            }
        )
    store = vector_store.get_vector_store()
    store.upsert(records)
    return len(records)


def _build_transcript_chunks(recording: Recording, transcript: Transcript) -> list[dict]:
    segments = sorted(transcript.segments, key=lambda s: s.segment_index)
    if not segments:
        return []

    meeting_title = recording.meeting.title if recording.meeting else recording.title
    meeting_code = recording.meeting.meeting_code if recording.meeting else None
    lang = transcript.detected_language or transcript.source_language

    chunks: list[dict] = []
    # Group up to 3 nearby segments (~450 chars) for richer semantic context while preserving start timestamp
    group: list = []
    group_chars = 0

    def flush_group(idx_num: int):
        if not group:
            return
        first = group[0]
        ts = summary_service.format_timestamp_mmss(first.start_time)
        speakers = list(dict.fromkeys(s.speaker_label for s in group if s.speaker_label))
        lines = []
        for s in group:
            s_ts = summary_service.format_timestamp_mmss(s.start_time)
            line = f"[{s_ts}] {s.speaker_label}: {s.original_text}"
            if s.translated_text:
                line += f" ({s.translated_text})"
            lines.append(line)
        body = "\n".join(lines)
        chunks.append(
            {
                "chunk_id": f"transcript:{recording.id}:grp:{idx_num}",
                "text": f"Meeting: {meeting_title}\n{body}",
                "metadata": {
                    "source_type": "transcript",
                    "owner_user_id": recording.user_id,
                    "meeting_id": recording.meeting_id,
                    "meeting_title": meeting_title,
                    "meeting_code": meeting_code,
                    "recording_id": recording.id,
                    "recording_title": recording.title,
                    "speaker": ", ".join(speakers) if speakers else None,
                    "timestamp": ts,
                    "language": lang,
                },
            }
        )

    grp_idx = 0
    for seg in segments:
        text_len = len(seg.original_text or "")
        if group and (len(group) >= 3 or group_chars + text_len > 450):
            flush_group(grp_idx)
            grp_idx += 1
            group = []
            group_chars = 0
        group.append(seg)
        group_chars += text_len
    if group:
        flush_group(grp_idx)

    return chunks


def _build_summary_chunks(summary: MeetingSummary) -> list[dict]:
    serialized = summary_service.serialize_summary(summary)
    meeting_title = serialized.meeting_title or serialized.title
    base_meta = {
        "owner_user_id": summary.created_by_id,
        "meeting_id": summary.meeting_id,
        "meeting_title": meeting_title,
        "meeting_code": serialized.meeting_code,
        "recording_id": summary.recording_id,
        "recording_title": serialized.recording_title,
        "summary_id": summary.id,
        "language": summary.language,
    }

    chunks: list[dict] = [
        {
            "chunk_id": f"summary:{summary.id}:exec",
            "text": f"Meeting Summary ({serialized.title}): {serialized.executive_summary}",
            "metadata": {**base_meta, "source_type": "summary"},
        },
        {
            "chunk_id": f"summary:{summary.id}:minutes",
            "text": f"Meeting Minutes ({serialized.title}):\n{serialized.meeting_minutes}",
            "metadata": {**base_meta, "source_type": "minutes"},
        },
    ]

    for idx, pt in enumerate(serialized.discussion_points):
        spk = ", ".join(pt.speakers) if pt.speakers else None
        chunks.append(
            {
                "chunk_id": f"summary:{summary.id}:point:{idx}",
                "text": f"Discussion Point ({serialized.title}) — {pt.topic}: {pt.details}",
                "metadata": {
                    **base_meta,
                    "source_type": "discussion_point",
                    "speaker": spk,
                    "timestamp": pt.timestamp,
                },
            }
        )

    for idx, dec in enumerate(serialized.decisions):
        ctx = f" Context: {dec.context}" if dec.context else ""
        chunks.append(
            {
                "chunk_id": f"summary:{summary.id}:decision:{idx}",
                "text": f"Decision ({serialized.title}): {dec.decision}.{ctx}",
                "metadata": {
                    **base_meta,
                    "source_type": "decision",
                    "speaker": dec.owner,
                    "timestamp": dec.timestamp,
                },
            }
        )

    return chunks


def _build_task_chunk(task: ActionItem) -> dict:
    meeting_title = task.meeting.title if task.meeting else (task.recording.title if task.recording else "Task")
    meeting_code = task.meeting.meeting_code if task.meeting else None
    due_str = ensure_utc(task.due_date).strftime("%Y-%m-%d") if task.due_date else "No deadline"
    who = task.assignee_name or "Unassigned"
    desc = f" Details: {task.description}" if task.description else ""
    quote = f' Quote: "{task.source_quote}"' if task.source_quote else ""
    text = (
        f"Action Item ({meeting_title}): {task.title}.{desc} "
        f"Assignee: {who}. Priority: {task.priority}. Status: {task.status}. Due: {due_str}.{quote}"
    )
    return {
        "chunk_id": f"task:{task.id}",
        "text": text,
        "metadata": {
            "source_type": "action_item",
            "owner_user_id": task.owner_user_id,
            "assignee_user_id": task.assignee_user_id,
            "meeting_id": task.meeting_id,
            "meeting_title": meeting_title,
            "meeting_code": meeting_code,
            "recording_id": task.recording_id,
            "recording_title": task.recording.title if task.recording else None,
            "summary_id": task.summary_id,
            "task_id": task.id,
            "speaker": who,
            "timestamp": task.source_timestamp,
        },
    }


def index_recording_transcript(recording_id: int, db: Session) -> int:
    """Index or refresh vector chunks for a completed transcript."""
    rec = (
        db.query(Recording)
        .options(joinedload(Recording.meeting))
        .filter(Recording.id == recording_id)
        .first()
    )
    transcript = (
        db.query(Transcript)
        .options(joinedload(Transcript.segments))
        .filter(Transcript.recording_id == recording_id)
        .first()
    )
    store = vector_store.get_vector_store()
    store.delete_where({"source_type": "transcript", "recording_id": recording_id})
    if rec is None or transcript is None or transcript.status != "completed":
        return 0
    chunks = _build_transcript_chunks(rec, transcript)
    return _upsert_chunks(chunks)


def index_summary(summary_id: int, db: Session) -> int:
    """Index or refresh vector chunks for a meeting summary, minutes, discussion points, and decisions."""
    summary = (
        db.query(MeetingSummary)
        .options(
            joinedload(MeetingSummary.recording),
            joinedload(MeetingSummary.meeting),
            joinedload(MeetingSummary.action_items).joinedload(ActionItem.meeting),
            joinedload(MeetingSummary.action_items).joinedload(ActionItem.recording),
        )
        .filter(MeetingSummary.id == summary_id)
        .first()
    )
    store = vector_store.get_vector_store()
    store.delete_where({"summary_id": summary_id})
    if summary is None:
        return 0
    chunks = _build_summary_chunks(summary)
    for task in summary.action_items or []:
        chunks.append(_build_task_chunk(task))
    return _upsert_chunks(chunks)


def index_action_item(task_id: int, db: Session) -> int:
    """Index or refresh a single action item vector chunk."""
    task = (
        db.query(ActionItem)
        .options(joinedload(ActionItem.meeting), joinedload(ActionItem.recording))
        .filter(ActionItem.id == task_id)
        .first()
    )
    store = vector_store.get_vector_store()
    store.delete_where({"task_id": task_id})
    if task is None:
        return 0
    return _upsert_chunks([_build_task_chunk(task)])


def delete_recording_index(recording_id: int) -> None:
    try:
        vector_store.get_vector_store().delete_where({"recording_id": recording_id})
    except Exception as exc:
        logger.warning("Vector cleanup skipped for recording %s: %s", recording_id, exc)


def delete_summary_index(summary_id: int) -> None:
    try:
        vector_store.get_vector_store().delete_where({"summary_id": summary_id})
    except Exception as exc:
        logger.warning("Vector cleanup skipped for summary %s: %s", summary_id, exc)


def delete_task_index(task_id: int) -> None:
    try:
        vector_store.get_vector_store().delete_where({"task_id": task_id})
    except Exception as exc:
        logger.warning("Vector cleanup skipped for task %s: %s", task_id, exc)


def safe_sync_recording_transcript(recording_id: int, db: Session) -> None:
    try:
        index_recording_transcript(recording_id, db)
    except Exception as exc:
        logger.warning("Non-fatal RAG transcript sync skipped (rec=%s): %s", recording_id, exc)


def safe_sync_summary(summary_id: int, db: Session) -> None:
    try:
        index_summary(summary_id, db)
    except Exception as exc:
        logger.warning("Non-fatal RAG summary sync skipped (summary=%s): %s", summary_id, exc)


def safe_sync_task(task_id: int, db: Session) -> None:
    try:
        index_action_item(task_id, db)
    except Exception as exc:
        logger.warning("Non-fatal RAG task sync skipped (task=%s): %s", task_id, exc)


def safe_delete_recording_vectors(recording_id: int) -> None:
    delete_recording_index(recording_id)


def safe_delete_summary_vectors(summary_id: int) -> None:
    delete_summary_index(summary_id)


def safe_delete_task_vectors(task_id: int) -> None:
    delete_task_index(task_id)


def reindex_user_knowledge(user: User, db: Session) -> RagReindexResponse:
    """Re-index all authorized transcripts, summaries, decisions, and tasks for the user."""
    scope = _authorized_scope(user, db)
    all_chunks: list[dict] = []

    if scope["recording_ids"]:
        recordings = (
            db.query(Recording)
            .options(joinedload(Recording.meeting))
            .filter(Recording.id.in_(scope["recording_ids"]))
            .all()
        )
        rec_map = {r.id: r for r in recordings}
        transcripts = (
            db.query(Transcript)
            .options(joinedload(Transcript.segments))
            .filter(
                Transcript.recording_id.in_(scope["recording_ids"]),
                Transcript.status == "completed",
            )
            .all()
        )
        for tr in transcripts:
            rec = rec_map.get(tr.recording_id)
            if rec:
                all_chunks.extend(_build_transcript_chunks(rec, tr))

    if scope["summary_ids"]:
        summaries = (
            db.query(MeetingSummary)
            .options(
                joinedload(MeetingSummary.recording),
                joinedload(MeetingSummary.meeting),
                joinedload(MeetingSummary.action_items),
            )
            .filter(MeetingSummary.id.in_(scope["summary_ids"]))
            .all()
        )
        for s in summaries:
            all_chunks.extend(_build_summary_chunks(s))

    if scope["task_ids"]:
        tasks = (
            db.query(ActionItem)
            .options(joinedload(ActionItem.meeting), joinedload(ActionItem.recording))
            .filter(ActionItem.id.in_(scope["task_ids"]))
            .all()
        )
        for t in tasks:
            all_chunks.append(_build_task_chunk(t))

    total = _upsert_chunks(all_chunks)
    counts: dict[str, int] = {}
    for c in all_chunks:
        st = c["metadata"]["source_type"]
        counts[st] = counts.get(st, 0) + 1

    store = vector_store.get_vector_store()
    return RagReindexResponse(
        indexed_chunks=total,
        backend=store.backend_name,
        embedding_model=embedding_service.get_embedding_model_name(),
        counts_by_type=counts,
    )


def _ensure_missing_indexed(user: User, db: Session) -> None:
    """Incrementally index any authorized completed transcripts, summaries, or tasks missing from the vector store."""
    scope = _authorized_scope(user, db)
    if not (scope["recording_ids"] or scope["summary_ids"] or scope["task_ids"]):
        return
    store = vector_store.get_vector_store()
    items = store.list_metadata()
    indexed_tr_recs = {
        int(it["metadata"]["recording_id"])
        for it in items
        if (it.get("metadata") or {}).get("source_type") == "transcript"
        and (it.get("metadata") or {}).get("recording_id") is not None
    }
    indexed_sums = {
        int(it["metadata"]["summary_id"])
        for it in items
        if (it.get("metadata") or {}).get("source_type") in {"summary", "minutes", "discussion_point", "decision"}
        and (it.get("metadata") or {}).get("summary_id") is not None
    }
    indexed_tasks = {
        int(it["metadata"]["task_id"])
        for it in items
        if (it.get("metadata") or {}).get("source_type") == "action_item"
        and (it.get("metadata") or {}).get("task_id") is not None
    }

    chunks: list[dict] = []
    missing_recs = scope["recording_ids"] - indexed_tr_recs
    if missing_recs:
        transcripts = (
            db.query(Transcript)
            .options(joinedload(Transcript.segments), joinedload(Transcript.recording).joinedload(Recording.meeting))
            .filter(Transcript.recording_id.in_(missing_recs), Transcript.status == "completed")
            .all()
        )
        for tr in transcripts:
            if tr.recording:
                chunks.extend(_build_transcript_chunks(tr.recording, tr))

    missing_sums = scope["summary_ids"] - indexed_sums
    if missing_sums:
        summaries = (
            db.query(MeetingSummary)
            .options(
                joinedload(MeetingSummary.recording),
                joinedload(MeetingSummary.meeting),
                joinedload(MeetingSummary.action_items),
            )
            .filter(MeetingSummary.id.in_(missing_sums))
            .all()
        )
        for s in summaries:
            chunks.extend(_build_summary_chunks(s))

    missing_tasks = scope["task_ids"] - indexed_tasks
    if missing_tasks:
        tasks = (
            db.query(ActionItem)
            .options(joinedload(ActionItem.meeting), joinedload(ActionItem.recording))
            .filter(ActionItem.id.in_(missing_tasks))
            .all()
        )
        for t in tasks:
            chunks.append(_build_task_chunk(t))

    if chunks:
        _upsert_chunks(chunks)


def get_index_status(user: User, db: Session) -> RagIndexStatusRead:
    """Return authorized vector chunk counts for the authenticated user."""
    try:
        _ensure_missing_indexed(user, db)
    except Exception as exc:
        logger.warning("Lazy index sync skipped during status check: %s", exc)
    scope = _authorized_scope(user, db)
    store = vector_store.get_vector_store()
    items = store.list_metadata()

    counts: dict[str, int] = {}
    total = 0
    for item in items:
        meta = item.get("metadata") or {}
        if _is_chunk_authorized(meta, user, scope):
            st = str(meta.get("source_type") or "unknown")
            counts[st] = counts.get(st, 0) + 1
            total += 1

    return RagIndexStatusRead(
        backend=store.backend_name,
        embedding_model=embedding_service.get_embedding_model_name(),
        total_chunks=total,
        counts_by_type=counts,
    )


def _ensure_indexed_if_empty(user: User, db: Session) -> None:
    _ensure_missing_indexed(user, db)


def _to_search_hit(raw: dict) -> SearchHitRead:
    meta = raw.get("metadata") or {}
    text = str(raw.get("text") or "")
    snippet = text if len(text) <= 260 else f"{text[:257]}..."
    return SearchHitRead(
        chunk_id=str(raw["chunk_id"]),
        source_type=str(meta.get("source_type") or "transcript"),
        score=float(raw.get("score") or 0.0),
        text=text,
        snippet=snippet,
        meeting_id=meta.get("meeting_id"),
        meeting_title=meta.get("meeting_title"),
        meeting_code=meta.get("meeting_code"),
        recording_id=meta.get("recording_id"),
        recording_title=meta.get("recording_title"),
        summary_id=meta.get("summary_id"),
        task_id=meta.get("task_id"),
        speaker=meta.get("speaker"),
        timestamp=meta.get("timestamp"),
        language=meta.get("language"),
    )


def search_knowledge(
    user: User,
    db: Session,
    query: str,
    top_k: int = 8,
    source_types: list[str] | None = None,
    meeting_id: int | None = None,
    recording_id: int | None = None,
    enable_multilingual_expansion: bool = True,
) -> SemanticSearchResponse:
    """Perform privacy-enforced semantic search across transcripts, summaries, decisions, and tasks."""
    if meeting_id is not None and not summary_service.is_user_authorized_for_meeting(meeting_id, user, db):
        raise HTTPException(status_code=403, detail="Not authorized to search this meeting.")
    if recording_id is not None:
        summary_service.get_authorized_recording(recording_id, user, db)

    _ensure_indexed_if_empty(user, db)

    scope = _authorized_scope(user, db)
    store = vector_store.get_vector_store()

    where: dict = {}
    if source_types:
        where["source_type"] = source_types[0] if len(source_types) == 1 else list(source_types)
    if meeting_id is not None:
        where["meeting_id"] = meeting_id
    if recording_id is not None:
        where["recording_id"] = recording_id

    queries = [query]
    if enable_multilingual_expansion and any(ord(ch) > 127 for ch in query):
        expanded = groq_service.expand_multilingual_search_query(query)
        if expanded and expanded != query:
            queries.append(expanded)

    best_by_chunk: dict[str, dict] = {}
    fetch_k = max(top_k * 12, 200)
    for q_text in queries:
        q_emb = embedding_service.embed_query(q_text)
        raw_hits = store.query(q_emb, top_k=fetch_k, where=where or None)
        for hit in raw_hits:
            meta = hit.get("metadata") or {}
            if not _is_chunk_authorized(meta, user, scope):
                continue
            cid = hit["chunk_id"]
            if cid not in best_by_chunk or hit["score"] > best_by_chunk[cid]["score"]:
                best_by_chunk[cid] = hit

    ranked = sorted(best_by_chunk.values(), key=lambda h: h["score"], reverse=True)[:top_k]
    hits = [_to_search_hit(h) for h in ranked]

    return SemanticSearchResponse(
        query=query,
        total_hits=len(hits),
        backend=store.backend_name,
        embedding_model=embedding_service.get_embedding_model_name(),
        hits=hits,
    )


def semantic_search(payload, user: User, db: Session) -> SemanticSearchResponse:
    """Schema-backed entry point for privacy-enforced semantic search."""
    return search_knowledge(
        user=user,
        db=db,
        query=payload.query,
        top_k=payload.top_k,
        source_types=payload.source_types,
        meeting_id=payload.meeting_id,
        recording_id=payload.recording_id,
        enable_multilingual_expansion=True,
    )


# --- Chatbot Conversation Sessions & RAG Q&A ---


def _serialize_message(msg: RagChatMessage) -> ChatMessageRead:
    citations: list[SearchHitRead] = []
    if msg.citations_json:
        try:
            raw = json.loads(msg.citations_json)
            if isinstance(raw, list):
                citations = [SearchHitRead(**item) for item in raw if isinstance(item, dict)]
        except Exception:
            citations = []
    return ChatMessageRead(
        id=msg.id,
        session_id=msg.session_id,
        role=msg.role,
        content=msg.content,
        language=msg.language,
        citations=citations,
        retrieved_count=msg.retrieved_count,
        model_name=msg.model_name,
        created_at=ensure_utc(msg.created_at),
    )


def _serialize_session(session: RagChatSession, message_count: int | None = None) -> ChatSessionRead:
    count = message_count if message_count is not None else len(session.messages or [])
    return ChatSessionRead(
        id=session.id,
        user_id=session.user_id,
        title=session.title,
        meeting_id=session.meeting_id,
        meeting_title=session.meeting.title if session.meeting else None,
        meeting_code=session.meeting.meeting_code if session.meeting else None,
        recording_id=session.recording_id,
        recording_title=session.recording.title if session.recording else None,
        language=session.language,
        message_count=count,
        created_at=ensure_utc(session.created_at),
        updated_at=ensure_utc(session.updated_at),
    )


def _get_authorized_session(session_id: int, user: User, db: Session) -> RagChatSession:
    session = (
        db.query(RagChatSession)
        .options(
            joinedload(RagChatSession.meeting),
            joinedload(RagChatSession.recording),
            joinedload(RagChatSession.messages),
        )
        .filter(RagChatSession.id == session_id)
        .first()
    )
    if session is None:
        raise HTTPException(status_code=404, detail="Chat session not found.")
    if session.user_id != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to access this chat session.")
    return session


def list_chat_sessions(user: User, db: Session) -> list[ChatSessionRead]:
    rows = (
        db.query(RagChatSession)
        .options(
            joinedload(RagChatSession.meeting),
            joinedload(RagChatSession.recording),
            joinedload(RagChatSession.messages),
        )
        .filter(RagChatSession.user_id == user.id)
        .order_by(RagChatSession.updated_at.desc())
        .all()
    )
    return [_serialize_session(row) for row in rows]


def create_chat_session(user: User, db: Session, payload: ChatSessionCreate) -> ChatSessionRead:
    meeting_id = payload.meeting_id
    recording_id = payload.recording_id

    if meeting_id is not None and not summary_service.is_user_authorized_for_meeting(meeting_id, user, db):
        raise HTTPException(status_code=403, detail="Not authorized to scope chat to this meeting.")
    if recording_id is not None:
        rec = summary_service.get_authorized_recording(recording_id, user, db)
        meeting_id = meeting_id or rec.meeting_id

    title = (payload.title or "").strip() or "New Meeting Chat"
    session = RagChatSession(
        user_id=user.id,
        title=title[:200],
        meeting_id=meeting_id,
        recording_id=recording_id,
        language=payload.language,
    )
    db.add(session)
    db.commit()
    loaded = _get_authorized_session(session.id, user, db)
    return _serialize_session(loaded)


def get_chat_session_detail(session_id: int, user: User, db: Session) -> ChatSessionDetailRead:
    session = _get_authorized_session(session_id, user, db)
    base = _serialize_session(session)
    return ChatSessionDetailRead(
        **base.model_dump(),
        messages=[_serialize_message(m) for m in sorted(session.messages, key=lambda m: m.id)],
    )


def delete_chat_session(session_id: int, user: User, db: Session) -> None:
    session = _get_authorized_session(session_id, user, db)
    db.delete(session)
    db.commit()


def ask_chatbot(user: User, db: Session, payload: RagChatRequest) -> RagChatResponse:
    """Execute a RAG chatbot turn: retrieve authorized context, query Groq LLM, and save history."""
    if payload.session_id is not None:
        session = _get_authorized_session(payload.session_id, user, db)
    else:
        default_title = payload.message[:60] + ("..." if len(payload.message) > 60 else "")
        created = create_chat_session(
            user,
            db,
            ChatSessionCreate(
                title=default_title,
                meeting_id=payload.meeting_id,
                recording_id=payload.recording_id,
                language=payload.language,
            ),
        )
        session = _get_authorized_session(created.id, user, db)

    meeting_id = payload.meeting_id if payload.meeting_id is not None else session.meeting_id
    recording_id = payload.recording_id if payload.recording_id is not None else session.recording_id
    target_lang = payload.language if payload.language != "auto" else session.language

    search_res = search_knowledge(
        user=user,
        db=db,
        query=payload.message,
        top_k=payload.top_k,
        source_types=payload.source_types,
        meeting_id=meeting_id,
        recording_id=recording_id,
        enable_multilingual_expansion=True,
    )

    history = [
        {"role": m.role, "content": m.content}
        for m in sorted(session.messages, key=lambda m: m.id)[-8:]
    ]

    meeting_scope_title = session.meeting.title if session.meeting else None
    if meeting_scope_title is None and meeting_id is not None:
        mtg = db.query(Meeting).filter(Meeting.id == meeting_id).first()
        if mtg:
            meeting_scope_title = mtg.title

    if not search_res.hits and not history:
        llm_out = {
            "answer": (
                "I could not find relevant details in your authorized meeting transcripts, "
                "summaries, decisions, or action items for that question."
            ),
            "detected_language": target_lang if target_lang != "auto" else None,
            "model": "grounded-fallback",
        }
    else:
        try:
            llm_out = groq_service.answer_rag_question(
                question=payload.message,
                context_chunks=[h.model_dump() for h in search_res.hits],
                conversation_history=history,
                target_language=target_lang,
                meeting_scope_title=meeting_scope_title,
                preferred_language=user.preferred_language,
            )
        except groq_service.GroqConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"AI Chatbot error: {exc}") from exc

    user_msg = RagChatMessage(
        session_id=session.id,
        role="user",
        content=payload.message,
        language=target_lang if target_lang != "auto" else None,
        citations_json="[]",
        retrieved_count=0,
    )
    assistant_msg = RagChatMessage(
        session_id=session.id,
        role="assistant",
        content=llm_out["answer"],
        language=llm_out.get("detected_language") or (target_lang if target_lang != "auto" else None),
        citations_json=json.dumps([h.model_dump() for h in search_res.hits], ensure_ascii=False),
        retrieved_count=len(search_res.hits),
        model_name=llm_out.get("model"),
    )
    db.add(user_msg)
    db.add(assistant_msg)
    session.updated_at = datetime.now(timezone.utc)
    if session.title == "New Meeting Chat":
        session.title = payload.message[:60] + ("..." if len(payload.message) > 60 else "")
    db.commit()

    refreshed = _get_authorized_session(session.id, user, db)
    return RagChatResponse(
        session=_serialize_session(refreshed),
        user_message=_serialize_message(user_msg),
        assistant_message=_serialize_message(assistant_msg),
        backend=search_res.backend,
        embedding_model=search_res.embedding_model,
    )
