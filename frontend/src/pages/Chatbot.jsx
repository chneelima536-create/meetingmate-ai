import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Bot,
  Calendar,
  CheckSquare,
  ChevronDown,
  ChevronUp,
  Database,
  FileAudio,
  FileText,
  Filter,
  Gavel,
  Globe,
  Languages,
  Loader2,
  MessageSquarePlus,
  RefreshCw,
  Search,
  Send,
  Sparkles,
  Trash2,
  User,
} from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import { listMeetings } from '../services/meetingService';
import { listRecordings } from '../services/recordingService';
import {
  deleteChatSession,
  getChatSessionDetail,
  getRagStatus,
  listChatSessions,
  reindexRagKnowledge,
  searchMeetingKnowledge,
  sendRagChatMessage,
} from '../services/ragService';
import { translateChatMessage } from '../services/translationService';

const SOURCE_TYPE_META = {
  transcript: {
    label: 'Transcript',
    badge: 'border-blue-500/30 bg-blue-500/15 text-blue-300',
  },
  summary: {
    label: 'Summary',
    badge: 'border-violet-500/30 bg-violet-500/15 text-violet-300',
  },
  minutes: {
    label: 'Minutes',
    badge: 'border-indigo-500/30 bg-indigo-500/15 text-indigo-300',
  },
  discussion_point: {
    label: 'Discussion',
    badge: 'border-cyan-500/30 bg-cyan-500/15 text-cyan-300',
  },
  decision: {
    label: 'Decision',
    badge: 'border-emerald-500/30 bg-emerald-500/15 text-emerald-300',
  },
  action_item: {
    label: 'Action Item',
    badge: 'border-amber-500/30 bg-amber-500/15 text-amber-300',
  },
};

const ALL_SOURCE_TYPES = Object.keys(SOURCE_TYPE_META);

const STARTER_PROMPTS = [
  'What key decisions were made across my recent meetings?',
  'Summarize all pending action items, assignees, and deadlines.',
  'మా గత మీటింగ్‌లో తీసుకున్న ముఖ్య నిర్ణయాలు ఏమిటి? (Telugu)',
  'पिछली मीटिंग के मुख्य निर्णय और कार्य बिंदु बताएं। (Hindi)',
];

function SourceCitationCard({ hit, index }) {
  const [expanded, setExpanded] = useState(false);
  const meta = SOURCE_TYPE_META[hit.source_type] || SOURCE_TYPE_META.transcript;
  const pct = Math.round((hit.score || 0) * 100);

  return (
    <div className="rounded-xl border border-slate-800 bg-[#0f172a]/80 p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          {index !== undefined && (
            <span className="inline-flex h-5 w-5 items-center justify-center rounded-md bg-violet-600/25 font-mono text-[10px] font-bold text-violet-300">
              {index + 1}
            </span>
          )}
          <span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${meta.badge}`}>
            {meta.label}
          </span>
          {hit.meeting_title && (
            <span className="font-medium text-slate-200">
              {hit.meeting_title}
              {hit.meeting_code ? ` (${hit.meeting_code})` : ''}
            </span>
          )}
          {!hit.meeting_title && hit.recording_title && (
            <span className="font-medium text-slate-200">{hit.recording_title}</span>
          )}
          {hit.speaker && <span className="text-slate-400">· {hit.speaker}</span>}
          {hit.timestamp && (
            <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
              {hit.timestamp}
            </span>
          )}
        </div>

        <span className="rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
          {pct}% match
        </span>
      </div>

      <p className="mt-2 leading-relaxed text-slate-300">
        {expanded ? hit.text : hit.snippet}
      </p>

      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          {hit.recording_id && (
            <>
              <Link
                to={`/summaries/${hit.recording_id}`}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-slate-200 transition hover:border-violet-500/40 hover:text-white"
              >
                <FileText className="h-3 w-3 text-violet-400" />
                View Summary
              </Link>
              <Link
                to={`/transcription/${hit.recording_id}`}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-slate-200 transition hover:border-blue-500/40 hover:text-white"
              >
                <FileAudio className="h-3 w-3 text-blue-400" />
                View Transcript
              </Link>
            </>
          )}
          {hit.source_type === 'action_item' && (
            <Link
              to="/tasks"
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-slate-200 transition hover:border-amber-500/40 hover:text-white"
            >
              <CheckSquare className="h-3 w-3 text-amber-400" />
              Open Tasks
            </Link>
          )}
        </div>

        {hit.text && hit.text.length > (hit.snippet?.length || 0) && (
          <button
            type="button"
            onClick={() => setExpanded((prev) => !prev)}
            className="inline-flex items-center gap-1 text-[11px] font-medium text-violet-400 hover:text-violet-300"
          >
            {expanded ? (
              <>
                Show less <ChevronUp className="h-3 w-3" />
              </>
            ) : (
              <>
                Full excerpt <ChevronDown className="h-3 w-3" />
              </>
            )}
          </button>
        )}
      </div>
    </div>
  );
}

export default function Chatbot() {
  const { user, languages } = useAuth();
  const { showToast } = useToast();
  const messagesEndRef = useRef(null);

  const [mode, setMode] = useState('chat'); // 'chat' | 'search'

  // Index & Metadata
  const [indexStatus, setIndexStatus] = useState(null);
  const [reindexing, setReindexing] = useState(false);
  const [meetings, setMeetings] = useState([]);
  const [recordings, setRecordings] = useState([]);

  // Scope & Filters
  const [scopeType, setScopeType] = useState('all'); // 'all' | 'meeting' | 'recording'
  const [selectedMeetingId, setSelectedMeetingId] = useState('');
  const [selectedRecordingId, setSelectedRecordingId] = useState('');
  const [selectedSourceTypes, setSelectedSourceTypes] = useState([]);
  const [chatLanguage, setChatLanguage] = useState('auto');

  // Chat state
  const [sessions, setSessions] = useState([]);
  const [activeSessionId, setActiveSessionId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [loadingSession, setLoadingSession] = useState(false);
  const [questionInput, setQuestionInput] = useState('');
  const [sending, setSending] = useState(false);
  const [openCitations, setOpenCitations] = useState({});
  const [msgTranslations, setMsgTranslations] = useState({});
  const [translatingMsgId, setTranslatingMsgId] = useState(null);

  // Semantic Search state
  const [searchQuery, setSearchQuery] = useState('');
  const [searchTopK, setSearchTopK] = useState(10);
  const [searching, setSearching] = useState(false);
  const [searchResponse, setSearchResponse] = useState(null);

  useEffect(() => {
    let active = true;
    Promise.all([getRagStatus(), listChatSessions(), listMeetings(), listRecordings()])
      .then(([statusData, sessionList, meetingList, recordingList]) => {
        if (!active) return;
        setIndexStatus(statusData);
        setSessions(sessionList);
        setMeetings(meetingList);
        setRecordings(recordingList);
      })
      .catch((err) => {
        if (active) showToast(extractApiError(err, 'Failed to load AI assistant workspace.'), 'error');
      });

    return () => {
      active = false;
    };
  }, [showToast]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, sending]);

  const effectiveMeetingId =
    scopeType === 'meeting' && selectedMeetingId ? Number(selectedMeetingId) : null;
  const effectiveRecordingId =
    scopeType === 'recording' && selectedRecordingId ? Number(selectedRecordingId) : null;

  const activeScopeLabel = useMemo(() => {
    if (effectiveMeetingId) {
      const m = meetings.find((item) => item.id === effectiveMeetingId);
      return m ? `Meeting: ${m.title}` : 'Selected Meeting';
    }
    if (effectiveRecordingId) {
      const r = recordings.find((item) => item.id === effectiveRecordingId);
      return r ? `Recording: ${r.title}` : 'Selected Recording';
    }
    return 'All Authorized Meetings';
  }, [effectiveMeetingId, effectiveRecordingId, meetings, recordings]);

  async function handleReindex() {
    setReindexing(true);
    try {
      const res = await reindexRagKnowledge();
      setIndexStatus({
        backend: res.backend,
        embedding_model: res.embedding_model,
        total_chunks: res.indexed_chunks,
        counts_by_type: res.counts_by_type,
      });
      showToast(`Indexed ${res.indexed_chunks} knowledge chunks (${res.backend}).`, 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to re-index meeting knowledge.'), 'error');
    } finally {
      setReindexing(false);
    }
  }

  async function handleSelectSession(sessionId) {
    setActiveSessionId(sessionId);
    setLoadingSession(true);
    try {
      const detail = await getChatSessionDetail(sessionId);
      setMessages(detail.messages || []);
      if (detail.meeting_id) {
        setScopeType('meeting');
        setSelectedMeetingId(String(detail.meeting_id));
        setSelectedRecordingId('');
      } else if (detail.recording_id) {
        setScopeType('recording');
        setSelectedRecordingId(String(detail.recording_id));
        setSelectedMeetingId('');
      } else {
        setScopeType('all');
        setSelectedMeetingId('');
        setSelectedRecordingId('');
      }
      if (detail.language) {
        setChatLanguage(detail.language);
      }
      setMode('chat');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to load chat session.'), 'error');
    } finally {
      setLoadingSession(false);
    }
  }

  function handleStartNewChat() {
    setActiveSessionId(null);
    setMessages([]);
    setMode('chat');
  }

  async function handleDeleteSession(event, sessionId) {
    event.stopPropagation();
    try {
      await deleteChatSession(sessionId);
      setSessions((prev) => prev.filter((s) => s.id !== sessionId));
      if (activeSessionId === sessionId) {
        setActiveSessionId(null);
        setMessages([]);
      }
      showToast('Chat session deleted.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to delete chat session.'), 'error');
    }
  }

  function toggleSourceType(type) {
    setSelectedSourceTypes((prev) =>
      prev.includes(type) ? prev.filter((item) => item !== type) : [...prev, type]
    );
  }

  async function handleSendQuestion(overridePrompt = null) {
    const text = (overridePrompt ?? questionInput).trim();
    if (!text || sending) return;

    if (!overridePrompt) setQuestionInput('');
    setSending(true);

    // Optimistic user bubble
    const tempId = `temp-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      {
        id: tempId,
        role: 'user',
        content: text,
        citations: [],
        created_at: new Date().toISOString(),
      },
    ]);

    try {
      const res = await sendRagChatMessage({
        message: text,
        session_id: activeSessionId,
        meeting_id: activeSessionId ? null : effectiveMeetingId,
        recording_id: activeSessionId ? null : effectiveRecordingId,
        language: chatLanguage,
        top_k: 6,
        source_types: selectedSourceTypes.length > 0 ? selectedSourceTypes : null,
      });

      setActiveSessionId(res.session.id);
      setMessages((prev) => [
        ...prev.filter((m) => m.id !== tempId),
        res.user_message,
        res.assistant_message,
      ]);

      setSessions((prev) => {
        const without = prev.filter((s) => s.id !== res.session.id);
        return [res.session, ...without];
      });

      // Auto-expand citations on newest assistant reply if citations exist
      if (res.assistant_message?.citations?.length > 0) {
        setOpenCitations((prev) => ({ ...prev, [res.assistant_message.id]: true }));
      }
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== tempId));
      if (!overridePrompt) setQuestionInput(text);
      showToast(extractApiError(err, 'AI Assistant could not process your question.'), 'error');
    } finally {
      setSending(false);
    }
  }

  async function handleRunSearch(event) {
    event?.preventDefault();
    const q = searchQuery.trim();
    if (!q || searching) return;
    setSearching(true);
    try {
      const res = await searchMeetingKnowledge({
        query: q,
        top_k: searchTopK,
        source_types: selectedSourceTypes.length > 0 ? selectedSourceTypes : null,
        meeting_id: effectiveMeetingId,
        recording_id: effectiveRecordingId,
      });
      setSearchResponse(res);
    } catch (err) {
      showToast(extractApiError(err, 'Semantic search failed.'), 'error');
    } finally {
      setSearching(false);
    }
  }

  async function handleTranslateChatMessage(msgId, targetLang) {
    if (!msgId || !targetLang) return;
    setTranslatingMsgId(msgId);
    try {
      const res = await translateChatMessage(msgId, targetLang);
      setMsgTranslations((prev) => ({
        ...prev,
        [msgId]: {
          target_language: res.target_language,
          text: res.payload?.translated_content || '',
        },
      }));
      showToast(`Response translated to ${targetLang.toUpperCase()}.`, 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Could not translate response.'), 'error');
    } finally {
      setTranslatingMsgId(null);
    }
  }

  return (
    <div className="space-y-5">
      {/* Header & Index Bar */}
      <section className="flex flex-col justify-between gap-4 rounded-2xl border border-slate-800/80 bg-[#0b1120] p-5 lg:flex-row lg:items-center">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-violet-500/30 bg-violet-500/10 px-2.5 py-0.5 text-[11px] font-medium text-violet-300">
              <Sparkles className="h-3 w-3" />
              Phase 6 · Semantic Search &amp; RAG
            </span>
            {indexStatus && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                <Database className="h-3 w-3" />
                {indexStatus.total_chunks} indexed chunks ({indexStatus.backend})
              </span>
            )}
          </div>
          <h2 className="mt-2 text-xl font-bold text-white">MeetMind AI Assistant</h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Ask questions or run multilingual semantic search across your authorized transcripts,
            summaries, minutes, decisions, and action items.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div className="inline-flex rounded-xl border border-slate-800 bg-[#111827] p-1">
            <button
              type="button"
              onClick={() => setMode('chat')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                mode === 'chat'
                  ? 'bg-gradient-to-r from-violet-600 to-blue-600 text-white shadow'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              <Bot className="h-3.5 w-3.5" />
              AI Chatbot
            </button>
            <button
              type="button"
              onClick={() => setMode('search')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                mode === 'search'
                  ? 'bg-gradient-to-r from-violet-600 to-blue-600 text-white shadow'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              <Search className="h-3.5 w-3.5" />
              Semantic Search
            </button>
          </div>

          <button
            type="button"
            onClick={handleReindex}
            disabled={reindexing}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-200 transition hover:border-violet-500/40 hover:bg-slate-800 disabled:opacity-60"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${reindexing ? 'animate-spin' : ''}`} />
            {reindexing ? 'Syncing Index...' : 'Sync Knowledge'}
          </button>
        </div>
      </section>

      {/* Main Workspace Grid */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left Sidebar: Scope Controls & Sessions */}
        <aside className="space-y-4 lg:col-span-4 xl:col-span-3">
          {/* Context Scope Card */}
          <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-4">
            <div className="flex items-center gap-2 text-xs font-semibold tracking-wider text-slate-400 uppercase">
              <Filter className="h-3.5 w-3.5 text-violet-400" />
              Knowledge Scope
            </div>

            <div className="mt-3 space-y-3">
              <div>
                <label className="mb-1 block text-[11px] font-medium text-slate-400">
                  Search Target
                </label>
                <select
                  value={scopeType}
                  disabled={mode === 'chat' && activeSessionId !== null}
                  onChange={(e) => {
                    setScopeType(e.target.value);
                    setSelectedMeetingId('');
                    setSelectedRecordingId('');
                  }}
                  className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-slate-200 outline-none focus:border-violet-500 disabled:opacity-60"
                >
                  <option value="all">All Authorized Meetings</option>
                  <option value="meeting">Specific Meeting</option>
                  <option value="recording">Specific Recording</option>
                </select>
              </div>

              {scopeType === 'meeting' && (
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-slate-400">
                    Choose Meeting
                  </label>
                  <select
                    value={selectedMeetingId}
                    disabled={mode === 'chat' && activeSessionId !== null}
                    onChange={(e) => setSelectedMeetingId(e.target.value)}
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-slate-200 outline-none focus:border-violet-500 disabled:opacity-60"
                  >
                    <option value="">Select a meeting...</option>
                    {meetings.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.title} ({m.meeting_code})
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {scopeType === 'recording' && (
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-slate-400">
                    Choose Recording
                  </label>
                  <select
                    value={selectedRecordingId}
                    disabled={mode === 'chat' && activeSessionId !== null}
                    onChange={(e) => setSelectedRecordingId(e.target.value)}
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-slate-200 outline-none focus:border-violet-500 disabled:opacity-60"
                  >
                    <option value="">Select a recording...</option>
                    {recordings.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.title}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div>
                <label className="mb-1 flex items-center gap-1.5 text-[11px] font-medium text-slate-400">
                  <Globe className="h-3 w-3" />
                  Answer Language
                </label>
                <select
                  value={chatLanguage}
                  onChange={(e) => setChatLanguage(e.target.value)}
                  className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-slate-200 outline-none focus:border-violet-500"
                >
                  <option value="auto">Auto (Match Question)</option>
                  {languages.map((lang) => (
                    <option key={lang.code} value={lang.code}>
                      {lang.name} ({lang.native_name})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <span className="mb-1.5 block text-[11px] font-medium text-slate-400">
                  Filter Source Types
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {ALL_SOURCE_TYPES.map((type) => {
                    const active = selectedSourceTypes.includes(type);
                    const meta = SOURCE_TYPE_META[type];
                    return (
                      <button
                        key={type}
                        type="button"
                        onClick={() => toggleSourceType(type)}
                        className={`rounded-lg border px-2 py-1 text-[11px] font-medium transition ${
                          active
                            ? meta.badge
                            : 'border-slate-800 bg-[#111827] text-slate-400 hover:border-slate-700 hover:text-slate-200'
                        }`}
                      >
                        {meta.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>

          {/* Chat Sessions History */}
          <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-4">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold tracking-wider text-slate-400 uppercase">
                Conversations
              </span>
              <button
                type="button"
                onClick={handleStartNewChat}
                className="inline-flex items-center gap-1 rounded-lg bg-violet-600/20 px-2.5 py-1 text-[11px] font-semibold text-violet-300 transition hover:bg-violet-600/30"
              >
                <MessageSquarePlus className="h-3.5 w-3.5" />
                New Chat
              </button>
            </div>

            {sessions.length === 0 ? (
              <p className="mt-4 text-xs text-slate-500">
                No conversations yet. Ask a question to start a persistent meeting chat.
              </p>
            ) : (
              <div className="mt-3 max-h-80 space-y-1.5 overflow-y-auto pr-1">
                {sessions.map((s) => {
                  const isActive = s.id === activeSessionId;
                  return (
                    <div
                      key={s.id}
                      onClick={() => handleSelectSession(s.id)}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') handleSelectSession(s.id);
                      }}
                      className={`group flex cursor-pointer items-start justify-between gap-2 rounded-xl border px-3 py-2.5 transition ${
                        isActive
                          ? 'border-violet-500/40 bg-violet-600/15 text-white'
                          : 'border-slate-800/80 bg-[#111827]/60 text-slate-300 hover:border-slate-700 hover:bg-[#111827]'
                      }`}
                    >
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-xs font-semibold">{s.title}</p>
                        <p className="mt-0.5 truncate text-[10px] text-slate-400">
                          {s.meeting_title
                            ? `Meeting: ${s.meeting_title}`
                            : s.recording_title
                              ? `Recording: ${s.recording_title}`
                              : 'All meetings'}{' '}
                          · {s.message_count} msgs
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={(e) => handleDeleteSession(e, s.id)}
                        aria-label="Delete session"
                        className="rounded p-1 text-slate-500 opacity-0 transition group-hover:opacity-100 hover:bg-rose-500/15 hover:text-rose-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </aside>

        {/* Right Main Panel */}
        <main className="lg:col-span-8 xl:col-span-9">
          {mode === 'chat' ? (
            <div className="flex h-[680px] flex-col rounded-2xl border border-slate-800/80 bg-[#0b1120]">
              {/* Chat Scope Header */}
              <div className="flex items-center justify-between border-b border-slate-800/80 px-5 py-3.5">
                <div className="flex items-center gap-2.5">
                  <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-violet-600 to-blue-600">
                    <Bot className="h-4 w-4 text-white" />
                  </div>
                  <div>
                    <p className="text-sm font-semibold text-white">{activeScopeLabel}</p>
                    <p className="text-[11px] text-slate-400">
                      Grounded in your authorized meeting data · Citations attached
                    </p>
                  </div>
                </div>
                {activeSessionId && (
                  <button
                    type="button"
                    onClick={handleStartNewChat}
                    className="rounded-lg border border-slate-700 px-2.5 py-1 text-[11px] font-medium text-slate-300 hover:bg-slate-800"
                  >
                    Switch Scope
                  </button>
                )}
              </div>

              {/* Message Thread */}
              <div className="flex-1 space-y-4 overflow-y-auto p-5">
                {loadingSession ? (
                  <div className="flex h-full items-center justify-center text-xs text-slate-400">
                    <Loader2 className="mr-2 h-4 w-4 animate-spin text-violet-400" />
                    Loading conversation...
                  </div>
                ) : messages.length === 0 ? (
                  <div className="flex h-full flex-col items-center justify-center text-center">
                    <div className="flex h-14 w-14 items-center justify-center rounded-2xl border border-violet-500/30 bg-violet-500/10">
                      <Sparkles className="h-6 w-6 text-violet-400" />
                    </div>
                    <h3 className="mt-4 text-base font-semibold text-white">
                      Ask MeetMind AI Anything About Your Meetings
                    </h3>
                    <p className="mt-1.5 max-w-md text-xs leading-relaxed text-slate-400">
                      Query transcripts, executive summaries, formal minutes, decisions, and action
                      items in any supported language. Every answer cites its source meetings and
                      timestamps.
                    </p>

                    <div className="mt-6 grid w-full max-w-2xl gap-2.5 sm:grid-cols-2">
                      {STARTER_PROMPTS.map((prompt) => (
                        <button
                          key={prompt}
                          type="button"
                          onClick={() => handleSendQuestion(prompt)}
                          className="rounded-xl border border-slate-800 bg-[#111827]/80 p-3 text-left text-xs text-slate-300 transition hover:border-violet-500/40 hover:bg-[#111827] hover:text-white"
                        >
                          {prompt}
                        </button>
                      ))}
                    </div>
                  </div>
                ) : (
                  messages.map((msg) => {
                    const isUser = msg.role === 'user';
                    const citations = msg.citations || [];
                    const citationsOpen = Boolean(openCitations[msg.id]);

                    return (
                      <div
                        key={msg.id}
                        className={`flex gap-3 ${isUser ? 'justify-end' : 'justify-start'}`}
                      >
                        {!isUser && (
                          <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-violet-500/30 bg-violet-500/15">
                            <Bot className="h-4 w-4 text-violet-300" />
                          </div>
                        )}

                        <div
                          className={`max-w-[85%] space-y-2.5 ${
                            isUser ? 'items-end text-right' : 'items-start'
                          }`}
                        >
                          <div
                            className={`rounded-2xl px-4 py-3 text-sm leading-relaxed whitespace-pre-wrap ${
                              isUser
                                ? 'bg-gradient-to-r from-violet-600 to-blue-600 text-white shadow-lg shadow-violet-600/15'
                                : 'border border-slate-800 bg-[#111827] text-slate-200'
                            }`}
                          >
                            {msg.content}
                            {!isUser && msgTranslations[msg.id]?.text && (
                              <div className="mt-2.5 rounded-xl border border-blue-500/25 bg-blue-500/5 p-2.5 text-xs text-blue-100">
                                <span className="mb-1 block text-[10px] font-semibold text-blue-300 uppercase">
                                  Translated ({msgTranslations[msg.id].target_language})
                                </span>
                                {msgTranslations[msg.id].text}
                              </div>
                            )}
                          </div>

                          {!isUser && typeof msg.id === 'number' && (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <Languages className="h-3.5 w-3.5 text-blue-400" />
                              <select
                                aria-label="Translate assistant reply"
                                defaultValue=""
                                disabled={translatingMsgId === msg.id}
                                onChange={(e) => {
                                  if (e.target.value) handleTranslateChatMessage(msg.id, e.target.value);
                                  e.target.value = '';
                                }}
                                className="rounded-lg border border-slate-800 bg-[#111827]/90 px-2 py-1 text-[11px] text-slate-300 outline-none hover:border-blue-500/40"
                              >
                                <option value="" disabled>
                                  {translatingMsgId === msg.id ? 'Translating...' : 'Translate reply...'}
                                </option>
                                {languages.map((lang) => (
                                  <option key={lang.code} value={lang.code}>
                                    {lang.name} ({lang.native_name})
                                  </option>
                                ))}
                              </select>
                            </div>
                          )}

                          {!isUser && citations.length > 0 && (
                            <div className="space-y-2">
                              <button
                                type="button"
                                onClick={() =>
                                  setOpenCitations((prev) => ({
                                    ...prev,
                                    [msg.id]: !prev[msg.id],
                                  }))
                                }
                                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-[#111827]/80 px-2.5 py-1 text-[11px] font-medium text-violet-300 transition hover:border-violet-500/40"
                              >
                                <Gavel className="h-3 w-3" />
                                {citations.length} Source Citation
                                {citations.length === 1 ? '' : 's'}
                                {citationsOpen ? (
                                  <ChevronUp className="h-3 w-3" />
                                ) : (
                                  <ChevronDown className="h-3 w-3" />
                                )}
                              </button>

                              {citationsOpen && (
                                <div className="grid gap-2">
                                  {citations.map((hit, idx) => (
                                    <SourceCitationCard
                                      key={`${msg.id}-${hit.chunk_id}`}
                                      hit={hit}
                                      index={idx}
                                    />
                                  ))}
                                </div>
                              )}
                            </div>
                          )}
                        </div>

                        {isUser && (
                          <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-slate-700 bg-slate-800">
                            <User className="h-4 w-4 text-slate-300" />
                          </div>
                        )}
                      </div>
                    );
                  })
                )}

                {sending && (
                  <div className="flex items-center gap-3">
                    <div className="flex h-8 w-8 items-center justify-center rounded-xl border border-violet-500/30 bg-violet-500/15">
                      <Loader2 className="h-4 w-4 animate-spin text-violet-300" />
                    </div>
                    <div className="rounded-2xl border border-slate-800 bg-[#111827] px-4 py-2.5 text-xs text-slate-400">
                      Searching vector index &amp; synthesizing grounded answer...
                    </div>
                  </div>
                )}

                <div ref={messagesEndRef} />
              </div>

              {/* Input Composer */}
              <div className="border-t border-slate-800/80 p-4">
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    handleSendQuestion();
                  }}
                  className="flex items-end gap-2.5"
                >
                  <textarea
                    rows={2}
                    value={questionInput}
                    onChange={(e) => setQuestionInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.shiftKey) {
                        e.preventDefault();
                        handleSendQuestion();
                      }
                    }}
                    placeholder={`Ask ${user?.full_name ? 'about your meetings' : 'a question'} (e.g., "What decisions were made last week?")...`}
                    className="flex-1 resize-none rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white placeholder-slate-500 outline-none focus:border-violet-500"
                  />
                  <button
                    type="submit"
                    disabled={sending || !questionInput.trim()}
                    className="inline-flex h-11 items-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 text-xs font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-50"
                  >
                    <Send className="h-3.5 w-3.5" />
                    Ask AI
                  </button>
                </form>
              </div>
            </div>
          ) : (
            /* Semantic Search View */
            <div className="space-y-4 rounded-2xl border border-slate-800/80 bg-[#0b1120] p-5">
              <form onSubmit={handleRunSearch} className="flex flex-col gap-3 sm:flex-row">
                <div className="relative flex-1">
                  <Search className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Search across meetings by meaning (e.g., 'API release deadline', 'budget approval', 'Telugu/Hindi queries')..."
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] py-2.5 pr-4 pl-10 text-sm text-white placeholder-slate-500 outline-none focus:border-violet-500"
                  />
                </div>

                <select
                  value={searchTopK}
                  onChange={(e) => setSearchTopK(Number(e.target.value))}
                  aria-label="Top results count"
                  className="rounded-xl border border-slate-800 bg-[#111827] px-3 py-2.5 text-xs text-slate-200 outline-none focus:border-violet-500"
                >
                  <option value={5}>Top 5</option>
                  <option value={10}>Top 10</option>
                  <option value={20}>Top 20</option>
                </select>

                <button
                  type="submit"
                  disabled={searching || !searchQuery.trim()}
                  className="inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2.5 text-xs font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-50"
                >
                  {searching ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Search className="h-4 w-4" />
                  )}
                  Search
                </button>
              </form>

              <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                <span className="inline-flex items-center gap-1 rounded-lg border border-slate-800 bg-[#111827] px-2.5 py-1">
                  <Calendar className="h-3 w-3 text-violet-400" />
                  Scope: {activeScopeLabel}
                </span>
                {selectedSourceTypes.length > 0 && (
                  <span>
                    Filtering: {selectedSourceTypes.map((t) => SOURCE_TYPE_META[t]?.label || t).join(', ')}
                  </span>
                )}
              </div>

              {!searchResponse ? (
                <div className="rounded-xl border border-dashed border-slate-800 bg-[#111827]/40 p-10 text-center">
                  <Search className="mx-auto h-7 w-7 text-slate-500" />
                  <p className="mt-3 text-sm font-medium text-slate-300">
                    Multilingual Vector Search Ready
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    Enter a natural-language query to retrieve semantically matching meeting
                    segments, decisions, summaries, and tasks.
                  </p>
                </div>
              ) : searchResponse.hits.length === 0 ? (
                <div className="rounded-xl border border-slate-800 bg-[#111827]/50 p-8 text-center">
                  <p className="text-sm font-medium text-slate-300">
                    No matching meeting chunks found for &ldquo;{searchResponse.query}&rdquo;.
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    Try clearing source-type filters or clicking Sync Knowledge above.
                  </p>
                </div>
              ) : (
                <div className="space-y-3">
                  <div className="flex items-center justify-between text-xs text-slate-400">
                    <span>
                      Found <strong className="text-white">{searchResponse.total_hits}</strong>{' '}
                      ranked match{searchResponse.total_hits === 1 ? '' : 'es'}
                    </span>
                    <span className="font-mono text-[11px] text-slate-500">
                      {searchResponse.backend} · {searchResponse.embedding_model}
                    </span>
                  </div>
                  <div className="grid gap-3">
                    {searchResponse.hits.map((hit, idx) => (
                      <SourceCitationCard key={hit.chunk_id} hit={hit} index={idx} />
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
