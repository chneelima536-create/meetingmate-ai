"""Phase 9 Unicode PDF, CSV, and Complete Multilingual Report Export Service."""

import csv
import io
import logging
from pathlib import Path

from fpdf import FPDF

from app.core.dependencies import ensure_utc
from app.core.languages import LANGUAGE_NAME_MAP

logger = logging.getLogger("meetmind.export")

FONT_CANDIDATES = [
    ("Nirmala", r"C:\Windows\Fonts\Nirmala.ttc"),
    ("ArialUni", r"C:\Windows\Fonts\ARIALUNI.TTF"),
    ("SegoeUI", r"C:\Windows\Fonts\segoeui.ttf"),
    ("Arial", r"C:\Windows\Fonts\arial.ttf"),
    ("DejaVu", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ("NotoSans", "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
]


class _UnicodePDF(FPDF):
    """FPDF subclass configured with shaped Unicode TrueType fonts for Indic/CJK/RTL/Latin scripts."""

    def __init__(self, doc_title: str = "MeetMind AI Report"):
        super().__init__()
        self.doc_title = doc_title
        self.set_auto_page_break(auto=True, margin=15)
        self.primary_font = "Helvetica"
        self.loaded_fonts: list[str] = []

        for family, path_str in FONT_CANDIDATES:
            path = Path(path_str)
            if path.is_file():
                try:
                    self.add_font(family, "", str(path))
                    self.loaded_fonts.append(family)
                except Exception as exc:
                    logger.debug("Skipping font %s: %s", path_str, exc)

        if self.loaded_fonts:
            self.primary_font = self.loaded_fonts[0]
            if len(self.loaded_fonts) > 1:
                try:
                    self.set_fallback_fonts(self.loaded_fonts[1:])
                except Exception:
                    pass
            try:
                self.set_text_shaping(True)
            except Exception:
                pass

    def use_body_font(self, size: int = 10) -> None:
        self.set_font(self.primary_font, size=size)

    def write_heading(self, text: str, size: int = 13) -> None:
        self.ln(2)
        self.set_x(self.l_margin)
        self.set_font(self.primary_font, size=size)
        self.set_text_color(45, 55, 110)
        self.multi_cell(self.epw, 7, text or "", new_x="LMARGIN", new_y="NEXT")
        self.set_text_color(20, 24, 38)
        self.ln(1)

    def write_paragraph(self, text: str, size: int = 10) -> None:
        self.use_body_font(size=size)
        for line in (text or "").splitlines() or [""]:
            clean = line.rstrip()
            self.set_x(self.l_margin)
            if not clean:
                self.ln(3)
                continue
            self.multi_cell(self.epw, 6, clean, new_x="LMARGIN", new_y="NEXT")


def build_unicode_pdf(title: str, subtitle: str, sections: list[tuple[str, str]]) -> bytes:
    """Render a structured document into Unicode PDF bytes supporting Telugu, Hindi, Tamil, etc."""
    pdf = _UnicodePDF(doc_title=title)
    pdf.add_page()
    pdf.set_text_color(20, 24, 38)
    pdf.write_heading(title, size=16)
    if subtitle:
        pdf.set_text_color(90, 100, 120)
        pdf.write_paragraph(subtitle, size=9)
        pdf.set_text_color(20, 24, 38)
        pdf.ln(2)

    for heading, body in sections:
        if heading:
            pdf.write_heading(heading, size=12)
        if body:
            pdf.write_paragraph(body, size=10)
        pdf.ln(2)

    raw = pdf.output()
    return bytes(raw) if isinstance(raw, (bytes, bytearray)) else str(raw).encode("latin-1")


def export_summary_pdf(summary, translated_payload: dict | None = None, lang: str | None = None) -> bytes:
    """Export MeetingSummaryRead (or translated overlay) into a formatted Unicode PDF."""
    data = translated_payload or {}
    used_lang = lang or summary.language
    lang_label = LANGUAGE_NAME_MAP.get(used_lang, used_lang)
    title = str(data.get("title") or summary.title)
    exec_sum = str(data.get("executive_summary") or summary.executive_summary)
    minutes = str(data.get("meeting_minutes") or summary.meeting_minutes)

    points = data.get("discussion_points")
    if not isinstance(points, list):
        points = [p.model_dump() for p in summary.discussion_points]
    decisions = data.get("decisions")
    if not isinstance(decisions, list):
        decisions = [d.model_dump() for d in summary.decisions]
    questions = data.get("unresolved_questions")
    if not isinstance(questions, list):
        questions = summary.unresolved_questions

    tr_tasks = data.get("action_items") if isinstance(data.get("action_items"), list) else None
    task_map = {}
    if tr_tasks:
        for idx, item in enumerate(tr_tasks):
            if isinstance(item, dict):
                tid = item.get("id")
                if tid is not None:
                    task_map[tid] = item
                elif idx < len(summary.action_items):
                    task_map[summary.action_items[idx].id] = item

    sections: list[tuple[str, str]] = [
        ("Executive Summary", exec_sum),
        ("Meeting Minutes", minutes),
    ]
    if points:
        pt_lines = []
        for idx, p in enumerate(points, start=1):
            ts = f"[{p.get('timestamp')}] " if p.get("timestamp") else ""
            pt_lines.append(f"{idx}. {ts}{p.get('topic', '')}: {p.get('details', '')}")
        sections.append(("Important Discussion Points", "\n".join(pt_lines)))
    if decisions:
        dec_lines = []
        for idx, d in enumerate(decisions, start=1):
            owner = f" (Owner: {d['owner']})" if d.get("owner") else ""
            dec_lines.append(f"{idx}. {d.get('decision', '')}{owner}")
            if d.get("context"):
                dec_lines.append(f"   Context: {d['context']}")
        sections.append(("Key Decisions", "\n".join(dec_lines)))
    if questions:
        sections.append(
            ("Open / Unresolved Questions", "\n".join(f"- {q}" for q in questions))
        )
    if summary.action_items:
        ai_lines = []
        for idx, t in enumerate(summary.action_items, start=1):
            tr = task_map.get(t.id, {})
            t_title = tr.get("title") or t.title
            due = ensure_utc(t.due_date).strftime("%Y-%m-%d") if t.due_date else "No deadline"
            who = t.assignee_name or "Unassigned"
            ai_lines.append(
                f"{idx}. [{t.status.upper()}] {t_title} | Assignee: {who} | Due: {due} | Priority: {t.priority}"
            )
        sections.append(("Action Items & Deadlines", "\n".join(ai_lines)))

    subtitle = (
        f"Format: {summary.summary_format.upper()} | Language: {lang_label} ({used_lang}) | "
        f"Generated: {ensure_utc(summary.generated_at).strftime('%Y-%m-%d %H:%M UTC')}"
    )
    if summary.participants:
        subtitle += f"\nParticipants: {', '.join(summary.participants)}"

    return build_unicode_pdf(title=title, subtitle=subtitle, sections=sections)


def export_transcript_pdf(
    recording_title: str,
    detected_language: str,
    target_language: str | None,
    segments: list[dict],
    version: str = "original",
) -> bytes:
    """Export transcript segments (original, translated, or bilingual) as Unicode PDF."""
    subtitle = f"Source Language: {detected_language}"
    if target_language:
        subtitle += f" | Translation Language: {target_language}"
    subtitle += f" | View: {version}"

    lines: list[str] = []
    for seg in segments:
        ts = f"[{seg['ts_label']}]"
        spk = seg.get("speaker_label") or "Speaker"
        orig = seg.get("original_text") or ""
        tr = seg.get("translated_text") or ""
        if version == "translated":
            lines.append(f"{ts} {spk}: {tr or orig}")
        elif version == "bilingual" and tr:
            lines.append(f"{ts} {spk}: {orig}")
            lines.append(f"    -> [{target_language or 'translated'}] {tr}")
        else:
            lines.append(f"{ts} {spk}: {orig}")

    return build_unicode_pdf(
        title=f"Transcript — {recording_title}",
        subtitle=subtitle,
        sections=[("Timestamped Transcript", "\n".join(lines) or "(No transcript segments.)")],
    )


def export_tasks_csv(tasks: list, translated_map: dict[int, dict] | None = None) -> bytes:
    """Export action items into UTF-8 with BOM CSV so Excel displays Indic/Unicode scripts cleanly."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "ID",
            "Title",
            "Description",
            "Assignee",
            "Priority",
            "Status",
            "Due Date",
            "Meeting",
            "Source Timestamp",
            "Overdue",
        ]
    )
    for t in tasks:
        tr = (translated_map or {}).get(t.id, {})
        writer.writerow(
            [
                t.id,
                tr.get("title") or t.title,
                tr.get("description") if tr.get("description") is not None else (t.description or ""),
                t.assignee_name or "Unassigned",
                t.priority,
                t.status,
                ensure_utc(t.due_date).strftime("%Y-%m-%d") if t.due_date else "",
                t.meeting_title or t.recording_title or "",
                t.source_timestamp or "",
                "Yes" if t.is_overdue else "No",
            ]
        )
    return buf.getvalue().encode("utf-8-sig")


def export_tasks_pdf(tasks: list, language: str = "en", translated_map: dict[int, dict] | None = None) -> bytes:
    """Export action items list as Unicode PDF."""
    lang_label = LANGUAGE_NAME_MAP.get(language, language)
    lines: list[str] = []
    for idx, t in enumerate(tasks, start=1):
        tr = (translated_map or {}).get(t.id, {})
        title = tr.get("title") or t.title
        desc = tr.get("description") if tr.get("description") is not None else t.description
        due = ensure_utc(t.due_date).strftime("%Y-%m-%d") if t.due_date else "No deadline"
        who = t.assignee_name or "Unassigned"
        lines.append(f"{idx}. [{t.status.upper()}] {title} — {who} | Priority: {t.priority} | Due: {due}")
        if desc:
            lines.append(f"   Notes: {desc}")
    return build_unicode_pdf(
        title="MeetMind AI — Action Items Report",
        subtitle=f"Language: {lang_label} ({language}) | Total Tasks: {len(tasks)}",
        sections=[("Tasks & Action Items", "\n".join(lines) or "No action items matched the selected filter.")],
    )
