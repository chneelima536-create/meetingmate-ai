# MeetMind AI

> **Intelligent Meetings. Meaningful Insights. Automated Actions.**

MeetMind AI is a full-stack Generative AI meeting management platform built with **React + Vite + Tailwind CSS** on the frontend and **FastAPI + SQLAlchemy + SQLite** on the backend.

---

## Features Implemented

- **Authentication & Security**: User registration, login, logout with JWT session revocation (`user_sessions`), `bcrypt` password hashing, cryptographic single-use 6-digit email OTP password reset (`5-minute` expiry, `60s` resend cooldown, `5`-attempt lockout, non-enumerating errors via configured SMTP), profile/avatar management, immutable `audit_logs`, HTTP security headers (`SecurityHeadersMiddleware`), per-IP sliding-window rate limiting (`RateLimitMiddleware`), and online SQLite backup endpoints (`/api/audit-logs/backup`, `/api/audit-logs/backups`).
- **Dashboard & Navigation**: Responsive SaaS shell with Light/Dark theme toggle, Notification Center, and Sidebar navigation (`Dashboard`, `Meetings`, `Schedule`, `Recordings`, `Summaries`, `Meeting Minutes`, `Tasks`, `Reminders`, `AI Assistant`, `Transcripts`, `Audio to Text`, `Text to Audio`, `Analytics & Moderation`, `Settings`, `Profile`).
- **Real-Time WebRTC Video Meetings**: Unique `mm-xxxx-xxxx` Meeting IDs, shareable invitation links, waiting room (Admit/Reject), host controls (Mute/Remove/Lock/End), screen sharing, camera switching, persisted WebSocket chat, and configurable STUN/TURN ICE servers.
- **Consent-Based Recording & Long Audio Processing**: Explicit participant consent prompt, visible `REC` badge, pause/resume/stop, immediate auto-stop on consent withdrawal, 4 MB chunked upload up to `1024 MB` (supporting 1-hour+ `.mp3`, `.wav`, `.m4a`, `.aac`, `.ogg`, `.flac`, `.mp4`, `.mov`, `.webm`, `.mkv`), HTTP Range streaming playback, asynchronous job UUID tracking (`/api/transcriptions/jobs/{job_ref}`), and startup stalled-job recovery.
- **Audio to Text & Text to Audio Converters**: Dedicated `/audio-to-text` workspace (drag-and-drop, metadata & duration preview, background transcription, editable/copyable output, TXT/PDF export, user history) and `/text-to-audio` neural TTS workspace (`edge-tts` with Male/Female voices across 15 languages, `0.5x`–`2.0x` speed, long-text chunking + `ffmpeg` MP3 concat, streaming player & MP3 download).
- **Multilingual Speech-to-Text & Translation**: Bundled `ffmpeg` audio extraction, chunked Groq Whisper STT (`GROQ_STT_MODEL`), 15 supported languages (`en`, `te`, `hi`, `ta`, `kn`, `ml`, `bn`, `mr`, `ur`, `es`, `fr`, `de`, `ja`, `zh`, `ar`), Whisper language normalization, auto-detect uncertainty flags, speaker identification & bulk rename, inline editing, non-destructive `ContentTranslation` caching (`/api/translations`), side-by-side original & translated summaries, and Unicode PDF / `.txt` / `.srt` / UTF-8 BOM `.csv` exports (`fpdf2` + `uharfbuzz`).
- **Generative AI Meeting Intelligence**: Grounded Groq LLM (`GROQ_CHAT_MODEL`) generation of **Short Summary**, **Detailed Summary**, **Executive Summary**, **Formal Meeting Minutes**, **Discussion Points**, normalized **Decisions**, **Action Items** (without inventing assignees/deadlines), **Unresolved Questions**, and **Follow-up Agenda**, with edit, regenerate, translate, and `.pdf`/`.md`/`.txt`/`.json` export.
- **Tasks & Reminders**: AI-extracted and manual tasks with priorities, due dates, team/mine scope, calendar view, activity history, custom scheduled reminders (`/api/reminders`), background scheduler, and confirmed delivery status (`delivered` / `partial` / `failed`).
- **MeetMind AI Assistant (RAG)**: Hugging Face embeddings (`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` with HF Inference API & offline fallback), persistent vector store (`NumPy+SQLite`, `USearch`, `ChromaDB`, or `FAISS`), privacy-scoped retrieval, and Groq Q&A with inline source citations.
- **Meeting Analytics & Moderation**: Meeting duration, participant attendance, transcript-based speaking time share, silence gap detection, audio & WebRTC connection quality telemetry, transcription failure reporting, repeated discussion detection, unresolved questions, and live WebSocket chat spam/abuse moderation.

---

## Project Structure

```text
meeting mate/
├── .env.example
├── .gitignore
├── PROJECT_PROGRESS.md
├── README.md
├── backend/
│   ├── .env.example
│   ├── requirements.txt
│   ├── meetmind.db
│   └── app/
│       ├── main.py
│       ├── core/          # config, security, middleware (rate-limit & headers), JWT dependencies, languages
│       ├── database/      # SQLAlchemy engine, non-destructive SQLite column migrations
│       ├── models/        # User, Meeting, Recording, Transcript, Summary, Decision, ActionItem, ContentTranslation, Reminder, Notification, RAG, Issue, AuditLog
│       ├── routers/       # auth, users, dashboard, meetings, recordings, transcription, translations, tts, summaries, tasks, reminders, notifications, issues, rag, audit, health
│       ├── schemas/       # Pydantic request/response schemas
│       ├── services/      # groq_service, summary_service, transcription_service, translation_service, tts_service, export_service, email_service, backup_service, rag_service, reminder_service, issue_service, analytics_service, audit_service
│       ├── websocket/     # WebRTC signaling, waiting room, live chat & spam moderation
│       ├── tests/         # Pytest suite
│       └── Dockerfile     # Production container build (Python 3.12 + ffmpeg)
└── frontend/
    ├── .env.example
    ├── Dockerfile
    ├── nginx.conf
    ├── vercel.json
    ├── package.json
    ├── vite.config.js
    └── src/
        ├── App.jsx
        ├── index.css
        ├── components/    # common (Avatar, ConfirmDialog, ProtectedRoute), layout (Sidebar, TopBar), meeting
        ├── context/       # AuthContext, ThemeContext, ToastContext
        ├── pages/         # Landing, Register, Login, ForgotPassword, Dashboard, Meetings, Schedule, CreateMeeting, JoinMeeting, MeetingRoom, Recordings, Transcription, AudioToText, TextToAudio, Summaries, MeetingMinutes, Tasks, Reminders, Chatbot, Issues, Profile, Settings
        ├── services/      # Axios API clients
        └── utils/         # i18n, meetingRecorder
```

---

## Installation & Environment Setup (Windows PowerShell)

### 1. Configure Environment Variables

Copy the environment templates and fill in your credentials (never commit `.env` files; `.gitignore` already excludes them):

```powershell
Copy-Item .env.example backend\.env
Copy-Item frontend\.env.example frontend\.env
```

Key backend variables (`backend/.env`):
- `SECRET_KEY`: Random secret for JWT signing (`python -c "import secrets; print(secrets.token_urlsafe(32))"`)
- `DATABASE_URL`: Defaults to `sqlite:///./meetmind.db`
- `GROQ_API_KEY`: From [Groq Console](https://console.groq.com/keys) (optional for local non-AI testing; required for live STT, summaries, translation, and AI Assistant answers)
- `GROQ_CHAT_MODEL`: e.g. `llama-3.3-70b-versatile`
- `GROQ_STT_MODEL`: e.g. `whisper-large-v3-turbo`
- `HF_EMBEDDING_MODEL` / `HF_API_TOKEN`: Hugging Face embedding model configuration
- `STUN_URLS`, `TURN_URL`, `TURN_USERNAME`, `TURN_CREDENTIAL`: WebRTC ICE servers
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`: Optional email delivery for reminders

### 2. Backend Setup & Run (FastAPI + SQLite)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### 3. Frontend Setup & Run (React + Vite + Tailwind CSS)

Open a second PowerShell terminal:

```powershell
cd frontend
npm install
npm run dev
```

Application URLs:
- Frontend App: `http://localhost:5173`
- Backend Health: `http://127.0.0.1:8000/api/health`
- Interactive Swagger / OpenAPI Docs: `http://127.0.0.1:8000/docs`

### 4. Running Tests & Build Verification

```powershell
# Backend tests
cd backend
.\.venv\Scripts\python.exe -m pytest -v

# Frontend lint & production build
cd frontend
npm run lint
npm run build
```

---

## WebRTC STUN / TURN Requirements

- **Local / Same-LAN Testing**: Default Google STUN (`stun:stun.l.google.com:19302`) resolves host and reflexive ICE candidates.
- **Production / Symmetric NAT / Corporate Firewalls**: Peer-to-peer WebRTC calls across strict NATs or mobile networks require a **TURN relay server** (e.g., `coturn`, Metered, or Cloudflare TURN). Configure `TURN_URL`, `TURN_USERNAME`, and `TURN_CREDENTIAL` in `backend/.env`; `/api/meetings/{meeting_code}/ice-config` serves them automatically to admitted room participants.
- **Browser Permissions**: Camera, microphone, and screen sharing (`getUserMedia` / `getDisplayMedia`) require `https://` in production (or `http://localhost` during local development).

---

## API Overview

Full interactive schemas are available at `http://127.0.0.1:8000/docs`. Main route groups:

- **Auth & Users**: `/api/auth/register`, `/api/auth/login`, `/api/auth/logout`, `/api/auth/forgot-password`, `/api/auth/verify-otp`, `/api/auth/reset-password`, `/api/auth/sessions`, `/api/users/me`, `/api/users/me/preferences`, `/api/users/me/avatar`
- **Dashboard, Audit & Backups**: `/api/dashboard/overview`, `/api/audit-logs`, `/api/audit-logs/backup`, `/api/audit-logs/backups`
- **Meetings & Analytics**: `/api/meetings`, `/api/meetings/{code}/join`, `/api/meetings/{code}/start`, `/api/meetings/{code}/end`, `/api/meetings/{code}/language`, `/api/meetings/{code}/participants/action`, `/api/meetings/{code}/invitations`, `/api/meetings/{code}/ice-config`, `/api/meetings/{code}/analytics`, `/api/meetings/{code}/connection-quality`, `/ws/meetings/{code}`
- **Consent & Recordings**: `/api/recordings/limits`, `/api/recordings/meeting/{code}/request-consent`, `/api/recordings/meeting/{code}/consent`, `/api/recordings/meeting/{code}/start`, `/api/recordings/upload/init`, `/api/recordings/{id}/chunks`, `/api/recordings/{id}/finalize`, `/api/recordings/{id}/stream`, `/api/recordings/{id}/download`
- **Transcription, Jobs & Translation**: `/api/transcriptions/recordings/{id}/start`, `/api/transcriptions/jobs/{job_ref}`, `/api/transcriptions/recordings/{id}/jobs`, `/api/transcriptions/recordings/{id}`, `/api/transcriptions/recordings/{id}/translate`, `/api/transcriptions/segments/{id}`, `/api/transcriptions/recordings/{id}/download`, `/api/translations/*`, `/api/translations/reports/recordings/{id}/export`
- **Text to Audio (TTS)**: `/api/tts/voices`, `/api/tts/generate`, `/api/tts/history`, `/api/tts/{id}/stream`, `/api/tts/{id}/download`, `/api/tts/{id}`
- **AI Summaries & Minutes**: `/api/summaries`, `/api/summaries/recordings/{id}/generate`, `/api/summaries/{id}`, `/api/summaries/{id}/translate`, `/api/summaries/{id}/export`
- **Tasks, Reminders & Notifications**: `/api/tasks`, `/api/tasks/stats`, `/api/tasks/export`, `/api/tasks/extract/recordings/{id}`, `/api/reminders`, `/api/reminders/scan`, `/api/notifications`
- **RAG Assistant**: `/api/rag/status`, `/api/rag/reindex`, `/api/rag/search`, `/api/rag/sessions`, `/api/rag/chat`
- **Issue Detection & Moderation**: `/api/issues`, `/api/issues/recordings/{id}/analyze`, `/api/issues/recordings/{id}/report`, `/api/issues/recordings/{id}/export`

---

## Known Limitations & Operational Notes

- **External AI Key Required for Live Inference**: Speech-to-text, summarization, translation, and RAG answer generation require a configured `GROQ_API_KEY` in `backend/.env` (the backend returns structured validation errors rather than fabricating outputs when omitted).
- **WebRTC NAT Traversal**: Cross-network peer-to-peer media requires a configured STUN/TURN server (`TURN_URL`, `TURN_USERNAME`, `TURN_CREDENTIAL`).
- **Single-Worker WebSocket State**: In-memory `RoomConnectionManager` and per-process sliding-window rate limits target single-worker ASGI deployment (`--workers 1`).
- **Unicode PDF Shaping**: Shaped Unicode PDF exports rely on system TrueType/OpenType fonts (Windows `Nirmala.ttc`/`ARIALUNI.TTF` or Linux `DejaVuSans.ttf`/`NotoSans-Regular.ttf`).

---

## Deployment Guide

Included deployment artifacts: [render.yaml](render.yaml), [backend/Dockerfile](backend/Dockerfile), [frontend/Dockerfile](frontend/Dockerfile), [frontend/nginx.conf](frontend/nginx.conf), and [frontend/vercel.json](frontend/vercel.json).

1. **Database**: Switch `DATABASE_URL` in `backend/.env` to a managed PostgreSQL instance (`postgresql+psycopg2://...` or `postgres://...`, auto-normalized) for production, or retain SQLite with persistent storage & backups.
2. **Backend (ASGI)**: Serve FastAPI with Uvicorn behind TLS (`https://` + `wss://` proxy headers), configuring `ENVIRONMENT=production`, a strong `SECRET_KEY`, `FRONTEND_URL`, `CORS_ORIGINS`, `CORS_ORIGIN_REGEX`, `GROQ_API_KEY`, and `SMTP_*` env vars:
   ```powershell
   uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-for-ips='*'
   ```
   *(Use `--workers 1` when using in-memory `RoomConnectionManager`, or pair multiple workers with Redis pub/sub for WebSocket signaling.)*
3. **Frontend (Static SPA)**: Build with `npm run build` in `frontend/` and deploy `frontend/dist/` via Vercel (`frontend/vercel.json`), Render (`render.yaml`), or Nginx (`frontend/nginx.conf`), setting `VITE_API_BASE_URL` to your HTTPS backend origin.
4. **TURN Server**: Deploy `coturn` (or managed TURN) over TLS (`turns:`) and set `TURN_URL`, `TURN_USERNAME`, and `TURN_CREDENTIAL`.
