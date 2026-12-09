"""Groq Cloud API integration for Speech-to-Text and Multilingual Translation."""

import json
import logging
import time
from pathlib import Path

from groq import APIConnectionError, APITimeoutError, Groq, InternalServerError, RateLimitError

from app.core.config import get_settings
from app.core.languages import LANGUAGE_NAME_MAP, normalize_language_code

logger = logging.getLogger("meetmind.groq")


class GroqConfigError(RuntimeError):
    """Raised when GROQ_API_KEY or model configuration is missing."""


class GroqAPIError(RuntimeError):
    """Raised when Groq API fails after retries."""


def _parse_json_content(raw_content: str | None) -> dict:
    """Parse Groq JSON output cleanly even if wrapped in markdown code fences."""
    text = (raw_content or "{}").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 2 and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    parsed = json.loads(text or "{}")
    if isinstance(parsed, dict):
        return parsed
    raise ValueError("Groq response was not a JSON object.")


def _get_groq_client() -> Groq:
    settings = get_settings()
    if not settings.GROQ_API_KEY.strip():
        raise GroqConfigError(
            "GROQ_API_KEY is not configured. Add a valid GROQ_API_KEY in backend/.env to run AI transcription and translation."
        )
    return Groq(api_key=settings.GROQ_API_KEY.strip(), timeout=90.0)


def transcribe_audio_chunk(
    chunk_path: Path,
    language: str | None = None,
    prompt: str | None = None,
    max_retries: int = 4,
) -> dict:
    """
    Transcribe a single audio chunk using the configured Groq STT model.
    Retries transient rate-limit and network failures with exponential backoff.
    """
    settings = get_settings()
    if not settings.GROQ_STT_MODEL.strip():
        raise GroqConfigError("GROQ_STT_MODEL is not configured.")

    client = _get_groq_client()

    kwargs: dict = {
        "model": settings.GROQ_STT_MODEL.strip(),
        "response_format": "verbose_json",
        "timestamp_granularities": ["segment"],
        "temperature": 0.0,
    }
    if language and language != "auto":
        kwargs["language"] = language
    if prompt and prompt.strip():
        kwargs["prompt"] = prompt.strip()[-400:]

    last_err: Exception | None = None
    for attempt in range(max_retries):
        try:
            with open(chunk_path, "rb") as audio_file:
                resp = client.audio.transcriptions.create(
                    file=(chunk_path.name, audio_file.read()),
                    **kwargs,
                )

            # Support both Pydantic model attributes and dict responses
            raw = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
            segments = raw.get("segments") or []
            detected_lang = raw.get("language")
            full_text = (raw.get("text") or "").strip()

            if not segments and full_text:
                segments = [{"start": 0.0, "end": 0.0, "text": full_text}]

            return {
                "language": detected_lang,
                "text": full_text,
                "segments": segments,
                "model": settings.GROQ_STT_MODEL.strip(),
            }
        except (RateLimitError, APIConnectionError, APITimeoutError, InternalServerError) as exc:
            last_err = exc
            wait_sec = 2 ** attempt
            logger.warning(
                "Groq STT attempt %d/%d failed (%s); retrying in %ds",
                attempt + 1,
                max_retries,
                exc,
                wait_sec,
            )
            time.sleep(wait_sec)
        except Exception as exc:
            raise GroqAPIError(f"Groq speech-to-text request failed: {exc}") from exc

    raise GroqAPIError(f"Groq speech-to-text failed after {max_retries} retries: {last_err}")


def translate_texts_batch(
    texts: list[str],
    source_language: str,
    target_language: str,
    max_retries: int = 3,
    context_window: int = 2,
) -> list[str]:
    """
    Translate a list of transcript segments into target_language while preserving order,
    sentence context across chunk boundaries, speaker terminology, and rate-limit retries.
    """
    if not texts:
        return []

    settings = get_settings()
    if not settings.GROQ_CHAT_MODEL.strip():
        raise GroqConfigError("GROQ_CHAT_MODEL is not configured.")

    client = _get_groq_client()
    src_norm = normalize_language_code(source_language) if source_language and source_language != "auto" else "auto"
    tgt_norm = normalize_language_code(target_language) or target_language
    target_name = LANGUAGE_NAME_MAP.get(tgt_norm, target_language)
    source_name = (
        "auto-detected source language"
        if src_norm == "auto"
        else LANGUAGE_NAME_MAP.get(src_norm, source_language or "the original language")
    )

    system_prompt = (
        "You are a precise multilingual translator for meeting transcripts. "
        f"Translate EVERY item in 'segments' from {source_name} into {target_name} using the native script of {target_name} "
        "(for example Telugu in తెలుగు, Hindi in हिन्दी, Tamil in தமிழ், Kannada in ಕನ್ನಡ, Malayalam in മലയാളം, Bengali in বাংলা, Marathi in मराठी, Urdu in اردو, Japanese in 日本語, Chinese in 中文, Arabic in العربية). "
        "Use 'preceding_context' only to preserve sentence continuity, pronouns, and terminology across chunk boundaries—do NOT translate preceding_context in your output array. "
        "Preserve person names, dates, technical terms, and numbers accurately. Do not leave source-language sentences untranslated when source and target differ. "
        "Return ONLY valid JSON of the form {\"translations\": [\"...\", ...]} with the exact same array length as 'segments'."
    )

    results: list[str] = []
    batch_size = 15

    for idx in range(0, len(texts), batch_size):
        batch = texts[idx : idx + batch_size]
        preceding = texts[max(0, idx - context_window) : idx] if idx > 0 and context_window > 0 else []
        user_payload = json.dumps(
            {
                "source_language": source_name,
                "target_language": target_name,
                "preceding_context": preceding,
                "segments": batch,
            },
            ensure_ascii=False,
        )

        last_err: Exception | None = None
        translated_batch: list[str] | None = None
        for attempt in range(max_retries + 1):
            try:
                completion = client.chat.completions.create(
                    model=settings.GROQ_CHAT_MODEL.strip(),
                    temperature=0.1,
                    response_format={"type": "json_object"},
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_payload},
                    ],
                )
                content = completion.choices[0].message.content or "{}"
                parsed = _parse_json_content(content)
                items = parsed.get("translations")
                if isinstance(items, list) and len(items) == len(batch):
                    coerced: list[str] = []
                    for item in items:
                        if isinstance(item, dict):
                            coerced.append(str(item.get("translation") or item.get("text") or "").strip())
                        else:
                            coerced.append(str(item).strip())
                    translated_batch = coerced
                    break
                raise ValueError(
                    f"Translation response count ({len(items) if isinstance(items, list) else 'invalid'}) did not match input batch ({len(batch)})."
                )
            except (RateLimitError, APIConnectionError, APITimeoutError, InternalServerError) as exc:
                last_err = exc
                time.sleep(min(8, 2 ** attempt))
            except (ValueError, json.JSONDecodeError) as exc:
                last_err = exc
                if attempt >= 1:
                    break
            except Exception as exc:
                last_err = exc
                break

        if translated_batch is None:
            raise GroqAPIError(f"Groq translation failed: {last_err}")

        results.extend(translated_batch)

    return results


def translate_structured_payload(
    payload: dict,
    source_language: str,
    target_language: str,
    instructions: str = "",
) -> dict:
    """Translate arbitrary structured meeting JSON (issue reports, action items, etc.) into target_language."""
    settings = get_settings()
    if not settings.GROQ_CHAT_MODEL.strip():
        raise GroqConfigError("GROQ_CHAT_MODEL is not configured.")

    client = _get_groq_client()
    model = settings.GROQ_CHAT_MODEL.strip()
    src_norm = normalize_language_code(source_language) if source_language and source_language != "auto" else "auto"
    tgt_norm = normalize_language_code(target_language) or target_language
    src_name = LANGUAGE_NAME_MAP.get(src_norm, source_language or "the source language")
    tgt_name = LANGUAGE_NAME_MAP.get(tgt_norm, target_language)

    extra = f" {instructions.strip()}" if instructions.strip() else ""
    system_prompt = (
        f"You are an accurate multilingual meeting intelligence translator. Translate human-readable text fields in the JSON from {src_name} into {tgt_name}.{extra} "
        "Preserve all IDs, timestamps, person names, technical identifiers, status/severity codes, dates, and array lengths unchanged. "
        "Return ONLY valid JSON matching the input structure."
    )
    return _chat_json_with_retries(
        client,
        model,
        system_prompt,
        json.dumps(payload, ensure_ascii=False),
        temperature=0.1,
    )


def _chat_json_with_retries(
    client: Groq,
    model: str,
    system_prompt: str,
    user_payload: str,
    temperature: float = 0.2,
    max_retries: int = 2,
) -> dict:
    """Execute a Groq chat completion expecting a JSON object, retrying transient failures."""
    last_err: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            completion = client.chat.completions.create(
                model=model,
                temperature=temperature,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_payload},
                ],
            )
            content = completion.choices[0].message.content or "{}"
            return _parse_json_content(content)
        except (RateLimitError, APIConnectionError, APITimeoutError, InternalServerError) as exc:
            last_err = exc
            time.sleep(2 ** attempt)
        except Exception as exc:
            last_err = exc
            break
    raise GroqAPIError(f"Groq chat analysis failed: {last_err}")


def _condense_long_transcript(
    client: Groq,
    model: str,
    transcript_lines: list[str],
    language_name: str,
) -> str:
    """Condense very long transcripts into timestamped section digests before final synthesis."""
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in transcript_lines:
        if current_len + len(line) > 16000 and current:
            chunks.append("\n".join(current))
            current = [line]
            current_len = len(line)
        else:
            current.append(line)
            current_len += len(line) + 1
    if current:
        chunks.append("\n".join(current))

    digests: list[str] = []
    sys_prompt = (
        f"You condense meeting transcript sections in {language_name}. "
        "Preserve all speaker names, timestamps ([MM:SS]), key topics, decisions, deadlines, and assigned tasks. "
        'Return ONLY valid JSON: {"digest": "..."}'
    )
    for idx, chunk_text in enumerate(chunks, start=1):
        res = _chat_json_with_retries(
            client,
            model,
            sys_prompt,
            json.dumps({"section": idx, "transcript": chunk_text}, ensure_ascii=False),
            temperature=0.1,
        )
        digest = str(res.get("digest") or "").strip()
        if digest:
            digests.append(f"--- Section {idx} ---\n{digest}")
    return "\n\n".join(digests)


def analyze_meeting_transcript(
    transcript_lines: list[str],
    meeting_title: str,
    participants: list[str],
    summary_format: str = "medium",
    language: str = "en",
    reference_date: str = "",
) -> dict:
    """
    Generate transcript-grounded AI summary, formal meeting minutes,
    important discussion points, detected decisions, and action items with assignees/deadlines.
    """
    if not transcript_lines:
        raise ValueError("Cannot analyze an empty transcript.")

    settings = get_settings()
    if not settings.GROQ_CHAT_MODEL.strip():
        raise GroqConfigError("GROQ_CHAT_MODEL is not configured.")

    client = _get_groq_client()
    model = settings.GROQ_CHAT_MODEL.strip()
    lang_name = LANGUAGE_NAME_MAP.get(language, language or "English")

    raw_text = "\n".join(transcript_lines)
    if len(raw_text) > 24000:
        transcript_input = _condense_long_transcript(client, model, transcript_lines, lang_name)
    else:
        transcript_input = raw_text

    format_guidance = {
        "short": "Keep executive_summary concise (2-4 sentences) and highlight only top-level outcomes.",
        "medium": "Write a balanced executive_summary (1-2 clear paragraphs) with solid context and key outcomes.",
        "detailed": "Write a comprehensive executive_summary covering nuances, rationale, risks, and full context.",
    }.get(summary_format, "Write a balanced executive_summary.")

    system_prompt = (
        "You are MeetMind AI, an expert executive meeting intelligence assistant. "
        "Analyze ONLY the provided meeting transcript and metadata. Do not hallucinate facts, names, or deadlines. "
        "NEVER invent deadlines or responsible persons: leave due_date and assignee_name null unless explicitly stated. "
        f"Write all prose outputs in {lang_name}. {format_guidance} "
        "Return ONLY valid JSON matching this exact schema:\n"
        "{\n"
        '  "short_summary": "concise 2-3 sentence brief",\n'
        '  "detailed_summary": "comprehensive multi-paragraph summary covering context, rationale, and outcomes",\n'
        '  "executive_summary": "summary matching the requested summary_format",\n'
        '  "meeting_minutes": "markdown string with sections: Overview, Attendees, Key Discussion, Decisions, Action Items, Next Steps",\n'
        '  "discussion_points": [\n'
        '    {"topic": "string", "details": "string", "speakers": ["string"], "timestamp": "MM:SS or null"}\n'
        "  ],\n"
        '  "decisions": [\n'
        '    {"decision": "string", "context": "string or null", "owner": "string or null", "timestamp": "MM:SS or null"}\n'
        "  ],\n"
        '  "unresolved_questions": ["string"],\n'
        '  "follow_up_agenda": ["agenda topic or next-meeting item grounded in transcript"],\n'
        '  "action_items": [\n'
        "    {\n"
        '      "title": "short imperative task title",\n'
        '      "description": "task details grounded in transcript or null",\n'
        '      "assignee_name": "speaker/person name if explicitly stated, else null",\n'
        '      "due_date": "YYYY-MM-DD if explicitly stated or inferable from reference_date, else null",\n'
        '      "priority": "low | medium | high",\n'
        '      "source_quote": "short exact quote from transcript or null",\n'
        '      "source_timestamp": "MM:SS or null"\n'
        "    }\n"
        "  ]\n"
        "}"
    )

    user_payload = json.dumps(
        {
            "meeting_title": meeting_title,
            "participants": participants,
            "summary_format": summary_format,
            "output_language": lang_name,
            "reference_date": reference_date,
            "transcript": transcript_input,
        },
        ensure_ascii=False,
    )

    parsed = _chat_json_with_retries(client, model, system_prompt, user_payload, temperature=0.2)
    exec_sum = str(parsed.get("executive_summary") or "").strip()
    short_sum = str(parsed.get("short_summary") or "").strip() or exec_sum
    detailed_sum = str(parsed.get("detailed_summary") or "").strip() or exec_sum
    return {
        "short_summary": short_sum,
        "detailed_summary": detailed_sum,
        "executive_summary": exec_sum or short_sum,
        "meeting_minutes": str(parsed.get("meeting_minutes") or "").strip(),
        "discussion_points": parsed.get("discussion_points") or [],
        "decisions": parsed.get("decisions") or [],
        "unresolved_questions": parsed.get("unresolved_questions") or [],
        "follow_up_agenda": parsed.get("follow_up_agenda") or [],
        "action_items": parsed.get("action_items") or [],
        "model": model,
    }


def translate_meeting_summary_payload(
    payload: dict,
    source_language: str,
    target_language: str,
) -> dict:
    """Translate structured summary fields into target_language while preserving JSON structure."""
    settings = get_settings()
    if not settings.GROQ_CHAT_MODEL.strip():
        raise GroqConfigError("GROQ_CHAT_MODEL is not configured.")

    client = _get_groq_client()
    model = settings.GROQ_CHAT_MODEL.strip()
    src_name = LANGUAGE_NAME_MAP.get(source_language, source_language or "the source language")
    tgt_name = LANGUAGE_NAME_MAP.get(target_language, target_language)

    system_prompt = (
        f"You translate structured meeting intelligence JSON from {src_name} into {tgt_name}. "
        "Preserve all person names, timestamps, dates, priorities, and array lengths exactly. "
        "Return ONLY valid JSON with keys: short_summary, detailed_summary, executive_summary, meeting_minutes, "
        "discussion_points, decisions, unresolved_questions, follow_up_agenda, "
        "action_items (each with title and description translated)."
    )
    user_payload = json.dumps(payload, ensure_ascii=False)
    return _chat_json_with_retries(client, model, system_prompt, user_payload, temperature=0.1)


def expand_multilingual_search_query(query: str) -> str:
    """Translate/expand a multilingual query into English search keywords when Groq is configured."""
    settings = get_settings()
    if not settings.GROQ_API_KEY.strip() or not settings.GROQ_CHAT_MODEL.strip():
        return query
    try:
        client = _get_groq_client()
        parsed = _chat_json_with_retries(
            client,
            settings.GROQ_CHAT_MODEL.strip(),
            (
                "Translate the user's search query into concise English search keywords while keeping "
                "all proper nouns and dates. Return ONLY JSON: {\"english_query\": \"...\"}"
            ),
            json.dumps({"query": query}, ensure_ascii=False),
            temperature=0.0,
            max_retries=1,
        )
        eng = str(parsed.get("english_query") or "").strip()
        if eng and eng.lower() != query.strip().lower():
            return f"{query} {eng}"
    except Exception:
        pass
    return query


def answer_rag_question(
    question: str,
    context_chunks: list[dict] | None = None,
    conversation_history: list[dict] | None = None,
    target_language: str = "auto",
    meeting_scope_title: str | None = None,
    preferred_language: str | None = None,
    contexts: list[dict] | None = None,
    language: str | None = None,
    scope_label: str | None = None,
) -> dict:
    """
    Answer a user question using retrieved meeting context (RAG) and Groq Cloud LLM.
    Supports English, Telugu, Hindi, Tamil, and all 15 configured languages while
    preserving meeting references and transcript timestamps.
    """
    settings = get_settings()
    if not settings.GROQ_CHAT_MODEL.strip():
        raise GroqConfigError("GROQ_CHAT_MODEL is not configured.")

    client = _get_groq_client()
    model = settings.GROQ_CHAT_MODEL.strip()

    chunks = context_chunks if context_chunks is not None else (contexts or [])
    chosen_lang = language if language is not None else target_language
    scope_title = meeting_scope_title or scope_label

    if chosen_lang and chosen_lang != "auto":
        norm = normalize_language_code(chosen_lang) or chosen_lang
        lang_name = LANGUAGE_NAME_MAP.get(norm, chosen_lang)
        lang_instruction = f"You MUST write your entire answer in {lang_name}."
    elif preferred_language and preferred_language in LANGUAGE_NAME_MAP:
        pref_name = LANGUAGE_NAME_MAP[preferred_language]
        lang_instruction = (
            "Respond in the exact same language and script as the user's latest question "
            f"(for example: English, Telugu, Hindi, Tamil, etc.). If the question is language-ambiguous, use {pref_name}."
        )
    else:
        lang_instruction = (
            "Respond in the exact same language and script as the user's latest question "
            "(for example: English, Telugu, Hindi, Tamil, etc.)."
        )

    scope_note = (
        f"The conversation is currently scoped to meeting '{scope_title}'."
        if scope_title
        else "The user is asking across all of their authorized meetings."
    )

    system_prompt = (
        "You are MeetMind AI Assistant, a privacy-preserving multilingual meeting intelligence RAG chatbot. "
        f"{scope_note} {lang_instruction} "
        "Answer ONLY using the provided retrieved meeting context and prior conversation history. "
        "Preserve meeting titles, speaker names, and exact transcript timestamps when citing evidence, "
        "and cite each referenced item inline using bracket numbers like [1] or [2]. "
        "If the retrieved context does not contain enough information to answer, clearly state in the target language "
        "that no matching details were found in the authorized meetings—NEVER invent facts, names, or deadlines. "
        'Return ONLY valid JSON of the form {"answer": "...", "language_code": "en|te|hi|ta|..."}.'
    )

    formatted_context = []
    for idx, chunk in enumerate(chunks, start=1):
        formatted_context.append(
            {
                "ref": f"[{idx}]",
                "source_type": chunk.get("source_type"),
                "meeting_title": chunk.get("meeting_title") or chunk.get("recording_title"),
                "meeting_code": chunk.get("meeting_code"),
                "speaker": chunk.get("speaker"),
                "timestamp": chunk.get("timestamp"),
                "content": chunk.get("text"),
            }
        )

    messages = [{"role": "system", "content": system_prompt}]
    for turn in (conversation_history or [])[-8:]:
        role = turn.get("role")
        content = str(turn.get("content") or "").strip()
        if role in {"user", "assistant"} and content:
            messages.append({"role": role, "content": content})

    user_payload = json.dumps(
        {
            "question": question,
            "retrieved_context": formatted_context,
        },
        ensure_ascii=False,
    )
    messages.append({"role": "user", "content": user_payload})

    last_err: Exception | None = None
    for attempt in range(3):
        try:
            completion = client.chat.completions.create(
                model=model,
                temperature=0.2,
                response_format={"type": "json_object"},
                messages=messages,
            )
            raw = completion.choices[0].message.content or "{}"
            parsed = json.loads(raw)
            answer = str(parsed.get("answer") or "").strip()
            if not answer:
                answer = "I could not find relevant details in your authorized meeting records."
            return {
                "answer": answer,
                "detected_language": normalize_language_code(str(parsed.get("language_code") or "").strip()) or None,
                "model": model,
            }
        except (RateLimitError, APIConnectionError, APITimeoutError, InternalServerError) as exc:
            last_err = exc
            time.sleep(2 ** attempt)
        except Exception as exc:
            last_err = exc
            break

    raise GroqAPIError(f"Groq RAG chat failed: {last_err}")


def extract_tasks_from_transcript(
    transcript_lines: list[str],
    meeting_title: str,
    participants: list[str],
    language: str = "en",
    reference_date: str = "",
) -> dict:
    """Extract grounded action items, assignees, deadlines, and priorities directly from transcript."""
    if not transcript_lines:
        raise ValueError("Cannot extract tasks from an empty transcript.")

    settings = get_settings()
    if not settings.GROQ_CHAT_MODEL.strip():
        raise GroqConfigError("GROQ_CHAT_MODEL is not configured.")

    client = _get_groq_client()
    model = settings.GROQ_CHAT_MODEL.strip()
    lang_name = LANGUAGE_NAME_MAP.get(language, language or "English")

    raw_text = "\n".join(transcript_lines)
    transcript_input = (
        _condense_long_transcript(client, model, transcript_lines, lang_name)
        if len(raw_text) > 24000
        else raw_text
    )

    system_prompt = (
        "You are MeetMind AI, an expert meeting task extractor. "
        "Extract ONLY genuine action items, commitments, and follow-ups explicitly supported by the transcript. "
        f"Write task titles and descriptions in {lang_name}. "
        "Do not invent deadlines or assignees that are not stated or clearly implied. "
        "Return ONLY valid JSON:\n"
        '{\n  "action_items": [\n    {\n'
        '      "title": "short imperative task title",\n'
        '      "description": "task details or null",\n'
        '      "assignee_name": "participant/speaker name or null",\n'
        '      "due_date": "YYYY-MM-DD if stated or inferable from reference_date, else null",\n'
        '      "priority": "low | medium | high",\n'
        '      "source_quote": "short exact quote from transcript or null",\n'
        '      "source_timestamp": "MM:SS or null"\n'
        "    }\n  ]\n}"
    )
    user_payload = json.dumps(
        {
            "meeting_title": meeting_title,
            "participants": participants,
            "output_language": lang_name,
            "reference_date": reference_date,
            "transcript": transcript_input,
        },
        ensure_ascii=False,
    )
    parsed = _chat_json_with_retries(client, model, system_prompt, user_payload, temperature=0.1)
    return {
        "action_items": parsed.get("action_items") or [],
        "model": model,
    }


def detect_meeting_issues(
    transcript_lines: list[str],
    meeting_title: str,
    meeting_description: str = "",
    decisions: list[dict] | None = None,
    unresolved_questions: list[str] | None = None,
    sensitivity: str = "medium",
    language: str = "en",
) -> dict:
    """
    Analyze meeting transcript for off-topic segments, spam/repetition, inappropriate language,
    suspicious patterns, contradictory statements, unresolved questions, and meeting risks.
    Returns neutral, evidence-backed findings without unsupported participant claims.
    """
    if not transcript_lines:
        return {"issues": [], "model": None}

    settings = get_settings()
    if not settings.GROQ_CHAT_MODEL.strip():
        raise GroqConfigError("GROQ_CHAT_MODEL is not configured.")

    client = _get_groq_client()
    model = settings.GROQ_CHAT_MODEL.strip()
    lang_name = LANGUAGE_NAME_MAP.get(language, language or "English")

    raw_text = "\n".join(transcript_lines)
    transcript_input = (
        _condense_long_transcript(client, model, transcript_lines, lang_name)
        if len(raw_text) > 24000
        else raw_text
    )

    sens_guidance = {
        "low": "Report ONLY clear, high-confidence, material issues (high or strong medium severity). Ignore minor tangents.",
        "medium": "Report meaningful off-topic tangents, contradictions, risks, unresolved questions, spam, or inappropriate/suspicious patterns.",
        "high": "Perform thorough monitoring and flag even subtle off-topic shifts, repetitions, ambiguities, contradictions, or risks.",
    }.get(sensitivity, "Use balanced detection.")

    system_prompt = (
        "You are MeetMind AI Issue & Quality Monitor. "
        "Analyze ONLY the provided transcript and meeting metadata. "
        f"Write titles and explanations in {lang_name}. {sens_guidance} "
        "CRITICAL SAFETY & ACCURACY RULES:\n"
        "1. NEVER invent quotes, timestamps, or events not present in the transcript.\n"
        "2. NEVER make unsupported accusations about participant intent or character; frame suspicious patterns as potential concerns requiring human review.\n"
        "3. Do NOT treat ordinary polite disagreement or constructive criticism as misconduct or harassment.\n"
        "4. Every issue MUST include a neutral explanation, exact evidence_quote from the transcript, and timestamp (MM:SS).\n"
        "5. Allowed categories ONLY: off_topic, spam_repetition, inappropriate_language, suspicious_pattern, contradiction, unresolved_question, risk.\n"
        "6. Allowed severities ONLY: low, medium, high, critical.\n"
        "Return ONLY valid JSON matching:\n"
        '{\n  "issues": [\n    {\n'
        '      "category": "off_topic|spam_repetition|inappropriate_language|suspicious_pattern|contradiction|unresolved_question|risk",\n'
        '      "severity": "low|medium|high|critical",\n'
        '      "title": "short clear issue title",\n'
        '      "explanation": "neutral evidence-based explanation",\n'
        '      "evidence_quote": "exact short quote from transcript",\n'
        '      "speaker_label": "speaker name or null",\n'
        '      "timestamp": "MM:SS"\n'
        "    }\n  ]\n}"
    )

    user_payload = json.dumps(
        {
            "meeting_title": meeting_title,
            "meeting_description": meeting_description or "",
            "sensitivity": sensitivity,
            "decisions": decisions or [],
            "unresolved_questions": unresolved_questions or [],
            "transcript": transcript_input,
        },
        ensure_ascii=False,
    )
    parsed = _chat_json_with_retries(client, model, system_prompt, user_payload, temperature=0.1)
    return {
        "issues": parsed.get("issues") or [],
        "model": model,
    }
