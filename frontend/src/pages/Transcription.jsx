import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  AlertTriangle,
  Check,
  Download,
  Edit3,
  FileAudio,
  Globe,
  Languages,
  Loader2,
  Mic,
  Search,
  ShieldAlert,
  Sparkles,
  UserCheck,
} from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import {
  downloadTranscriptFile,
  editTranscriptSegment,
  getRecordingStreamUrl,
  getTranscript,
  listRecordings,
  renameSpeakerBulk,
  startTranscription,
  translateTranscript,
} from '../services/recordingService';
import { exportCompleteMeetingReport, translateSegment } from '../services/translationService';

function formatTs(seconds) {
  const total = Math.max(0, Math.floor(seconds || 0));
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  const pad = (n) => String(n).padStart(2, '0');
  return hrs > 0 ? `${pad(hrs)}:${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`;
}

export default function Transcription() {
  const { recordingId: paramRecId } = useParams();
  const [searchParams] = useSearchParams();
  const highlightedSegmentId = searchParams.get('segment') ? Number(searchParams.get('segment')) : null;
  const navigate = useNavigate();
  const { user, languages } = useAuth();
  const { showToast } = useToast();
  const mediaPlayerRef = useRef(null);

  const [recordings, setRecordings] = useState([]);
  const [selectedRecId, setSelectedRecId] = useState(null);
  const activeRecId = paramRecId ? Number(paramRecId) : selectedRecId;
  const [transcript, setTranscript] = useState(null);
  const [loadingTranscript, setLoadingTranscript] = useState(false);

  // Transcription launch config
  const [sourceLang, setSourceLang] = useState(() =>
    user?.preferences?.auto_detect_language === false
      ? user?.preferences?.meeting_speech_language || 'en'
      : 'auto'
  );
  const [translateTo, setTranslateTo] = useState(
    user?.preferences?.translation_target_language || ''
  );
  const [segmentTranslations, setSegmentTranslations] = useState({});
  const [translatingSegId, setTranslatingSegId] = useState(null);
  const [startingJob, setStartingJob] = useState(false);

  // Editor state
  const [searchTerm, setSearchTerm] = useState('');
  const [viewMode, setViewMode] = useState('bilingual'); // 'original' | 'translated' | 'bilingual'
  const [editingSegId, setEditingSegId] = useState(null);
  const [editDraftText, setEditDraftText] = useState('');
  const [editDraftSpeaker, setEditDraftSpeaker] = useState('');
  const [savingSeg, setSavingSeg] = useState(false);
  const [translating, setTranslating] = useState(false);
  const [translationError, setTranslationError] = useState('');
  const [translatingTarget, setTranslatingTarget] = useState('');

  // Bulk speaker rename
  const [renameOld, setRenameOld] = useState('');
  const [renameNew, setRenameNew] = useState('');

  useEffect(() => {
    let active = true;
    listRecordings()
      .then((list) => {
        if (!active) return;
        setRecordings(list);
        if (!paramRecId && list.length > 0) {
          setSelectedRecId((prev) => prev || list[0].id);
        }
      })
      .catch((err) => {
        if (active) showToast(extractApiError(err, 'Failed to load recordings.'), 'error');
      });
    return () => {
      active = false;
    };
  }, [paramRecId, showToast]);

  useEffect(() => {
    if (!activeRecId) return;
    let active = true;
    getTranscript(activeRecId)
      .then((data) => {
        if (active) {
          setSegmentTranslations({});
          setTranslationError('');
          setTranscript(data);
          if (data?.target_language) {
            setTranslateTo(data.target_language);
          }
        }
      })
      .catch((err) => {
        if (!active) return;
        setSegmentTranslations({});
        setTranslationError('');
        if (err?.response?.status === 404) {
          setTranscript(null);
        } else {
          showToast(extractApiError(err, 'Failed to fetch transcript.'), 'error');
        }
      })
      .finally(() => {
        if (active) setLoadingTranscript(false);
      });
    return () => {
      active = false;
    };
  }, [activeRecId, showToast]);

  // Poll while queued/processing
  useEffect(() => {
    if (!activeRecId || !transcript) return;
    if (transcript.status !== 'queued' && transcript.status !== 'processing') return;

    const timer = setInterval(() => {
      getTranscript(activeRecId)
        .then((data) => setTranscript(data))
        .catch(() => {});
    }, 2000);

    return () => clearInterval(timer);
  }, [activeRecId, transcript]);

  const selectedRecording = useMemo(
    () => recordings.find((r) => r.id === activeRecId) || null,
    [recordings, activeRecId]
  );

  const uniqueSpeakers = useMemo(() => {
    const set = new Set((transcript?.segments || []).map((s) => s.speaker_label));
    return Array.from(set);
  }, [transcript]);

  const filteredSegments = useMemo(() => {
    const segs = transcript?.segments || [];
    const q = searchTerm.trim().toLowerCase();
    if (!q) return segs;
    return segs.filter(
      (s) =>
        s.original_text.toLowerCase().includes(q) ||
        (s.translated_text || '').toLowerCase().includes(q) ||
        s.speaker_label.toLowerCase().includes(q)
    );
  }, [transcript, searchTerm]);

  async function handleStartTranscription() {
    if (!activeRecId) return;
    setStartingJob(true);
    try {
      const created = await startTranscription(activeRecId, {
        language: sourceLang,
        translate_to: translateTo || null,
      });
      setTranscript(created);
      showToast('Background transcription started.', 'info');
    } catch (err) {
      showToast(extractApiError(err, 'Could not start transcription.'), 'error');
    } finally {
      setStartingJob(false);
    }
  }

  async function handleTranslateExisting(targetLang, force = false) {
    if (!activeRecId || !targetLang) return;
    setTranslating(true);
    setTranslationError('');
    setTranslatingTarget(targetLang);
    try {
      const updated = await translateTranscript(activeRecId, targetLang, { force });
      setTranscript(updated);
      setTranslateTo(targetLang);
      if (viewMode === 'original') {
        setViewMode('bilingual');
      }
      const langObj = languages.find((l) => l.code === targetLang);
      const langLabel = langObj ? `${langObj.name} (${langObj.native_name})` : targetLang.toUpperCase();
      showToast(`Transcript translated to ${langLabel} (original preserved).`, 'success');
    } catch (err) {
      const msg = extractApiError(err, 'Translation failed. Check your Groq API configuration and try again.');
      setTranslationError(msg);
      showToast(msg, 'error');
    } finally {
      setTranslating(false);
      setTranslatingTarget('');
    }
  }

  async function handleTranslateSingleSegment(segId) {
    const tgt = translateTo || transcript?.target_language || user?.preferences?.translation_target_language || 'en';
    setTranslatingSegId(segId);
    setTranslationError('');
    try {
      const res = await translateSegment(segId, tgt);
      setSegmentTranslations((prev) => ({
        ...prev,
        [segId]: {
          target_language: res.target_language,
          text: res.payload?.translated_text || '',
        },
      }));
      showToast(`Section translated to ${tgt.toUpperCase()} (original preserved).`, 'success');
    } catch (err) {
      const msg = extractApiError(err, 'Section translation failed.');
      setTranslationError(msg);
      showToast(msg, 'error');
    } finally {
      setTranslatingSegId(null);
    }
  }

  function startEditingSegment(seg) {
    setEditingSegId(seg.id);
    setEditDraftText(seg.original_text);
    setEditDraftSpeaker(seg.speaker_label);
  }

  async function handleSaveSegment(segId, markReviewed = false) {
    setSavingSeg(true);
    try {
      const payload = {
        original_text: editDraftText.trim(),
        speaker_label: editDraftSpeaker.trim(),
      };
      if (markReviewed) payload.needs_review = false;
      const updatedSeg = await editTranscriptSegment(segId, payload);
      setTranscript((prev) =>
        prev
          ? {
              ...prev,
              segments: prev.segments.map((s) => (s.id === segId ? updatedSeg : s)),
            }
          : prev
      );
      setEditingSegId(null);
      showToast('Transcript segment updated.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to save segment.'), 'error');
    } finally {
      setSavingSeg(false);
    }
  }

  async function handleMarkReviewed(segId) {
    try {
      const updatedSeg = await editTranscriptSegment(segId, { needs_review: false });
      setTranscript((prev) =>
        prev
          ? {
              ...prev,
              segments: prev.segments.map((s) => (s.id === segId ? updatedSeg : s)),
            }
          : prev
      );
    } catch (err) {
      showToast(extractApiError(err, 'Failed to update review flag.'), 'error');
    }
  }

  async function handleBulkRename(event) {
    event.preventDefault();
    if (!activeRecId || !renameOld || !renameNew.trim()) return;
    try {
      const updated = await renameSpeakerBulk(activeRecId, renameOld, renameNew.trim());
      setTranscript(updated);
      setRenameOld('');
      setRenameNew('');
      showToast('Speaker label updated across transcript.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Unable to rename speaker.'), 'error');
    }
  }

  function seekToTimestamp(sec) {
    const player = mediaPlayerRef.current;
    if (!player) return;
    player.currentTime = Math.max(0, sec);
    player.play().catch(() => {});
  }

  return (
    <div className="space-y-6">
      {/* Recording Selector & Transcription Launch */}
      <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
        <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
          <div className="grid flex-1 grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label htmlFor="tr-rec" className="mb-1.5 block text-xs font-medium text-slate-300">
                Select Recording
              </label>
              <select
                id="tr-rec"
                value={activeRecId || ''}
                onChange={(e) => {
                  const id = Number(e.target.value);
                  setLoadingTranscript(true);
                  setSelectedRecId(id);
                  navigate(`/transcription/${id}`, { replace: true });
                }}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2.5 text-xs text-white outline-none focus:border-violet-500"
              >
                {recordings.length === 0 ? (
                  <option value="">No recordings available</option>
                ) : (
                  recordings.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.title} ({r.status})
                    </option>
                  ))
                )}
              </select>
            </div>

            <div>
              <label htmlFor="tr-lang" className="mb-1.5 block text-xs font-medium text-slate-300">
                Spoken Language
              </label>
              <select
                id="tr-lang"
                value={sourceLang}
                onChange={(e) => setSourceLang(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2.5 text-xs text-white outline-none focus:border-violet-500"
              >
                <option value="auto">Auto-Detect Spoken Language</option>
                {languages.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.name} ({l.native_name})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="tr-target" className="mb-1.5 block text-xs font-medium text-slate-300">
                Optional Translation
              </label>
              <select
                id="tr-target"
                value={translateTo}
                disabled={translating}
                onChange={(e) => {
                  const nextLang = e.target.value;
                  setTranslateTo(nextLang);
                  if (transcript?.status === 'completed') {
                    if (nextLang) {
                      handleTranslateExisting(nextLang);
                    } else {
                      setViewMode('original');
                    }
                  }
                }}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2.5 text-xs text-white outline-none focus:border-violet-500 disabled:opacity-60"
              >
                <option value="">Original Language Only</option>
                {languages.map((l) => (
                  <option key={l.code} value={l.code}>
                    Translate to {l.name} ({l.native_name})
                  </option>
                ))}
              </select>
            </div>
          </div>

          <button
            type="button"
            disabled={
              !activeRecId ||
              startingJob ||
              transcript?.status === 'queued' ||
              transcript?.status === 'processing'
            }
            onClick={handleStartTranscription}
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2.5 text-xs font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-60"
          >
            <Sparkles className="h-4 w-4" />
            {transcript?.status === 'queued' || transcript?.status === 'processing'
              ? `Processing (${transcript.progress_percent}%)...`
              : transcript
                ? 'Re-run Groq Transcription'
                : 'Transcribe with Groq AI'}
          </button>
        </div>

        {/* Embedded Media Player synced to timestamp clicks */}
        {selectedRecording && selectedRecording.file_size_bytes > 0 && (
          <div className="mt-5 rounded-xl border border-slate-800 bg-[#111827]/70 p-3">
            {selectedRecording.media_type === 'audio' ? (
              <audio
                ref={mediaPlayerRef}
                controls
                src={getRecordingStreamUrl(selectedRecording.id)}
                className="w-full"
              />
            ) : (
              <video
                ref={mediaPlayerRef}
                controls
                src={getRecordingStreamUrl(selectedRecording.id)}
                className="max-h-64 w-full rounded-lg bg-black"
              />
            )}
          </div>
        )}
      </section>

      {/* Progress / Error / Empty States */}
      {loadingTranscript ? (
        <div className="flex items-center justify-center rounded-2xl border border-slate-800 bg-[#0b1120] p-10 text-xs text-slate-400">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          Loading transcript...
        </div>
      ) : !selectedRecording ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-[#0b1120]/70 p-10 text-center">
          <FileAudio className="mx-auto h-8 w-8 text-slate-500" />
          <p className="mt-3 text-sm font-semibold text-white">No recordings selected</p>
          <p className="mt-1 text-xs text-slate-400">
            Upload a recording or record a meeting first from the Recordings or Meetings page.
          </p>
        </div>
      ) : !transcript ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-[#0b1120]/70 p-10 text-center">
          <Mic className="mx-auto h-8 w-8 text-violet-400" />
          <p className="mt-3 text-sm font-semibold text-white">Ready to Transcribe</p>
          <p className="mt-1 text-xs text-slate-400">
            Click &ldquo;Transcribe with Groq AI&rdquo; above to process audio chunks and generate a
            timestamped transcript.
          </p>
        </div>
      ) : (
        <>
          {/* Progress Bar / Error Banner */}
          {(transcript.status === 'queued' || transcript.status === 'processing') && (
            <div className="rounded-2xl border border-blue-500/30 bg-blue-500/10 p-5">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-semibold text-blue-200">
                <span className="inline-flex items-center gap-2">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  {transcript.status_message ||
                    `Transcribing audio chunks (${transcript.completed_chunks}/${transcript.total_chunks || '?'})`}
                </span>
                <div className="flex items-center gap-3">
                  {transcript.latest_job_uuid && (
                    <span className="rounded-md border border-blue-400/30 bg-blue-950/50 px-2 py-0.5 font-mono text-[10px] text-blue-300">
                      Job {transcript.latest_job_uuid.slice(0, 8)}
                    </span>
                  )}
                  <span className="text-[11px] text-blue-300">
                    Chunks {transcript.completed_chunks}/{transcript.total_chunks || '?'}
                  </span>
                  <span>{transcript.progress_percent}%</span>
                </div>
              </div>
              <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-slate-800">
                <div
                  className="h-full bg-gradient-to-r from-violet-600 to-blue-500 transition-all"
                  style={{ width: `${transcript.progress_percent}%` }}
                />
              </div>
              <p className="mt-2 text-[11px] text-blue-200/80">
                Asynchronous background transcription is running. Refreshing this page or navigating away will not interrupt progress.
              </p>
            </div>
          )}

          {transcript.status === 'failed' && (
            <div className="rounded-2xl border border-rose-500/30 bg-rose-500/10 p-5 text-sm text-rose-200">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="flex items-start gap-2.5">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                  <div>
                    <p className="font-semibold">Transcription failed</p>
                    <p className="mt-1 text-xs text-rose-300/90">{transcript.error_message}</p>
                  </div>
                </div>
                <button
                  type="button"
                  disabled={startingJob}
                  onClick={handleStartTranscription}
                  className="rounded-xl border border-rose-400/40 bg-rose-500/20 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-500/30 disabled:opacity-50"
                >
                  Retry Transcription
                </button>
              </div>
            </div>
          )}

          {/* Transcript Editor Toolbar */}
          {transcript.status === 'completed' && (
            <section className="space-y-4 rounded-2xl border border-slate-800/90 bg-[#0b1120] p-5">
              {transcript.language_detection_uncertain && (
                <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-200">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
                  <div>
                    <p className="font-semibold">Automatic language detection uncertain</p>
                    <p className="mt-0.5 text-amber-200/80">
                      Detected languages:{' '}
                      {(transcript.detected_languages || [transcript.detected_language]).filter(Boolean).join(', ') ||
                        'unknown'}
                      . AI transcription and translation are assistive and may contain mistakes — review or select an explicit spoken language above if needed.
                    </p>
                  </div>
                </div>
              )}
              <div className="flex flex-col justify-between gap-4 border-b border-slate-800 pb-4 lg:flex-row lg:items-center">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-[11px] font-medium text-emerald-300">
                    <Globe className="h-3 w-3" />
                    Detected: {(transcript.detected_languages?.length ? transcript.detected_languages.join(' + ') : transcript.detected_language || transcript.source_language)}
                  </span>
                  {transcript.target_language && (
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-blue-500/30 bg-blue-500/10 px-2.5 py-1 text-[11px] font-medium text-blue-300">
                      <Languages className="h-3 w-3" />
                      Translated: {transcript.target_language}
                    </span>
                  )}
                  <span className="text-xs text-slate-400">
                    {transcript.segments.length} segments · Click any timestamp to jump in media
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <select
                    aria-label="Translate transcript"
                    value={transcript.target_language || ''}
                    disabled={translating}
                    onChange={(e) => {
                      if (e.target.value) handleTranslateExisting(e.target.value);
                    }}
                    className="rounded-xl border border-slate-700 bg-[#111827] px-3 py-1.5 text-xs text-slate-200 outline-none disabled:opacity-60"
                  >
                    <option value="">
                      {translating
                        ? `Translating to ${translatingTarget.toUpperCase()}...`
                        : 'Select translation language...'}
                    </option>
                    {languages.map((l) => (
                      <option key={l.code} value={l.code}>
                        {l.name} ({l.native_name})
                      </option>
                    ))}
                  </select>

                  {transcript.target_language && (
                    <button
                      type="button"
                      disabled={translating}
                      onClick={() => handleTranslateExisting(transcript.target_language, true)}
                      className="inline-flex items-center gap-1 rounded-xl border border-blue-500/30 bg-blue-500/10 px-2.5 py-1.5 text-xs font-medium text-blue-200 hover:bg-blue-500/20 disabled:opacity-50"
                      title="Refresh translation in the current target language"
                    >
                      {translating ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Languages className="h-3.5 w-3.5" />
                      )}
                      {translating ? 'Translating...' : 'Refresh'}
                    </button>
                  )}

                  <button
                    type="button"
                    onClick={() =>
                      downloadTranscriptFile(activeRecId, 'txt', viewMode, transcript.target_language)
                    }
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                  >
                    <Download className="h-3.5 w-3.5" />
                    TXT
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      downloadTranscriptFile(activeRecId, 'srt', viewMode, transcript.target_language)
                    }
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                  >
                    <Download className="h-3.5 w-3.5" />
                    SRT
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      downloadTranscriptFile(activeRecId, 'pdf', viewMode, transcript.target_language)
                    }
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                  >
                    <Download className="h-3.5 w-3.5" />
                    PDF
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      exportCompleteMeetingReport(
                        activeRecId,
                        'pdf',
                        transcript.target_language || user?.preferred_language || 'en'
                      )
                    }
                    className="inline-flex items-center gap-1.5 rounded-xl border border-violet-500/40 bg-violet-500/10 px-3 py-1.5 text-xs font-medium text-violet-200 hover:bg-violet-500/20"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Full Report PDF
                  </button>
                  <Link
                    to={`/issues/${activeRecId}`}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/20"
                  >
                    <ShieldAlert className="h-3.5 w-3.5" />
                    Issue Report
                  </Link>
                  <Link
                    to={`/summaries/${activeRecId}`}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:brightness-110"
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    AI Summary &amp; Tasks
                  </Link>
                </div>
              </div>

              {/* Translation Loading / Error Status */}
              {translating && (
                <div className="flex items-center gap-2 rounded-xl border border-blue-500/30 bg-blue-500/10 px-4 py-3 text-xs text-blue-200">
                  <Loader2 className="h-4 w-4 animate-spin shrink-0" />
                  <span>
                    Translating transcript segments into{' '}
                    {languages.find((l) => l.code === translatingTarget)?.name || translatingTarget.toUpperCase()}...
                    Original text is preserved.
                  </span>
                </div>
              )}

              {translationError && !translating && (
                <div className="flex items-start justify-between gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
                  <div className="flex items-start gap-2">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-300" />
                    <div>
                      <p className="font-semibold">Translation failed</p>
                      <p className="mt-0.5 text-rose-200/90">{translationError}</p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setTranslationError('')}
                    className="rounded px-2 py-0.5 text-[11px] text-rose-300 hover:bg-rose-500/20"
                  >
                    Dismiss
                  </button>
                </div>
              )}

              {/* Search, View Toggle, Bulk Speaker Rename */}
              <div className="flex flex-col justify-between gap-3 xl:flex-row xl:items-center">
                <div className="flex flex-1 flex-wrap items-center gap-3">
                  <div className="relative w-full sm:w-64">
                    <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
                    <input
                      type="text"
                      value={searchTerm}
                      onChange={(e) => setSearchTerm(e.target.value)}
                      placeholder="Search transcript or speaker..."
                      className="w-full rounded-xl border border-slate-800 bg-[#111827] py-1.5 pr-3 pl-9 text-xs text-white placeholder-slate-500 outline-none focus:border-violet-500"
                    />
                  </div>

                  <div className="flex rounded-xl border border-slate-800 bg-[#111827] p-0.5 text-xs">
                    {['original', 'translated', 'bilingual'].map((mode) => (
                      <button
                        key={mode}
                        type="button"
                        onClick={() => setViewMode(mode)}
                        className={`rounded-lg px-2.5 py-1 capitalize transition ${
                          viewMode === mode
                            ? 'bg-violet-600 font-semibold text-white'
                            : 'text-slate-400 hover:text-white'
                        }`}
                      >
                        {mode}
                      </button>
                    ))}
                  </div>
                </div>

                {uniqueSpeakers.length > 0 && (
                  <form onSubmit={handleBulkRename} className="flex flex-wrap items-center gap-2">
                    <select
                      value={renameOld}
                      onChange={(e) => setRenameOld(e.target.value)}
                      className="rounded-xl border border-slate-800 bg-[#111827] px-2.5 py-1.5 text-xs text-slate-200"
                    >
                      <option value="">Rename speaker...</option>
                      {uniqueSpeakers.map((sp) => (
                        <option key={sp} value={sp}>
                          {sp}
                        </option>
                      ))}
                    </select>
                    <input
                      type="text"
                      value={renameNew}
                      onChange={(e) => setRenameNew(e.target.value)}
                      placeholder="New participant name"
                      className="w-40 rounded-xl border border-slate-800 bg-[#111827] px-2.5 py-1.5 text-xs text-white placeholder-slate-500 outline-none focus:border-violet-500"
                    />
                    <button
                      type="submit"
                      className="rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                    >
                      Apply
                    </button>
                  </form>
                )}
              </div>

              {/* Segments List */}
              <div className="space-y-3 pt-2">
                {filteredSegments.length === 0 ? (
                  <p className="py-6 text-center text-xs text-slate-500">
                    No transcript segments match your search.
                  </p>
                ) : (
                  filteredSegments.map((seg) => {
                    const isEditing = editingSegId === seg.id;
                    const isHighlighted = highlightedSegmentId === seg.id;
                    return (
                      <div
                        key={seg.id}
                        id={`seg-${seg.id}`}
                        className={`rounded-xl border p-4 transition ${
                          isHighlighted
                            ? 'border-violet-500 bg-violet-500/10 ring-1 ring-violet-500/50'
                            : seg.needs_review
                              ? 'border-amber-500/40 bg-amber-500/5'
                              : 'border-slate-800 bg-[#111827]/70'
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <button
                              type="button"
                              onClick={() => seekToTimestamp(seg.start_time)}
                              className="rounded-lg border border-violet-500/30 bg-violet-500/10 px-2 py-0.5 font-mono text-[11px] font-medium text-violet-300 hover:bg-violet-500/20"
                              title="Jump playback to this timestamp"
                            >
                              {formatTs(seg.start_time)} – {formatTs(seg.end_time)}
                            </button>

                            <span className="text-xs font-semibold text-blue-300">
                              {seg.speaker_label}
                            </span>

                            {seg.needs_review && (
                              <span className="inline-flex items-center gap-1 rounded-full border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-[10px] font-medium text-amber-200">
                                <AlertTriangle className="h-3 w-3" />
                                Low confidence · Review
                              </span>
                            )}
                            {seg.is_edited && (
                              <span className="rounded-full border border-slate-700 bg-slate-800 px-2 py-0.5 text-[10px] text-slate-400">
                                Edited
                              </span>
                            )}
                          </div>

                          <div className="flex items-center gap-1.5">
                            {seg.needs_review && !isEditing && (
                              <button
                                type="button"
                                onClick={() => handleMarkReviewed(seg.id)}
                                className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-2 py-1 text-[10px] font-medium text-emerald-300 hover:bg-emerald-500/20"
                              >
                                <UserCheck className="h-3 w-3" />
                                Mark Reviewed
                              </button>
                            )}
                            {!isEditing && (
                              <>
                                <button
                                  type="button"
                                  disabled={translatingSegId === seg.id}
                                  onClick={() => handleTranslateSingleSegment(seg.id)}
                                  className="inline-flex items-center gap-1 rounded-lg border border-blue-500/30 bg-blue-500/10 px-2 py-1 text-[10px] font-medium text-blue-300 hover:bg-blue-500/20 disabled:opacity-50"
                                >
                                  <Languages className="h-3 w-3" />
                                  {translatingSegId === seg.id ? 'Translating...' : 'Translate'}
                                </button>
                                <button
                                  type="button"
                                  onClick={() => startEditingSegment(seg)}
                                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2 py-1 text-[10px] font-medium text-slate-300 hover:bg-slate-800"
                                >
                                  <Edit3 className="h-3 w-3" />
                                  Edit
                                </button>
                              </>
                            )}
                          </div>
                        </div>

                        {isEditing ? (
                          <div className="mt-3 space-y-2.5">
                            <input
                              type="text"
                              value={editDraftSpeaker}
                              onChange={(e) => setEditDraftSpeaker(e.target.value)}
                              className="w-full max-w-xs rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-1.5 text-xs text-white outline-none focus:border-violet-500"
                              placeholder="Speaker label"
                            />
                            <textarea
                              rows={2}
                              value={editDraftText}
                              onChange={(e) => setEditDraftText(e.target.value)}
                              className="w-full rounded-lg border border-slate-700 bg-[#0b1120] px-3 py-2 text-xs text-white outline-none focus:border-violet-500"
                            />
                            <div className="flex justify-end gap-2">
                              <button
                                type="button"
                                onClick={() => setEditingSegId(null)}
                                className="rounded-lg border border-slate-700 px-3 py-1 text-xs text-slate-300 hover:bg-slate-800"
                              >
                                Cancel
                              </button>
                              <button
                                type="button"
                                disabled={savingSeg}
                                onClick={() => handleSaveSegment(seg.id, true)}
                                className="inline-flex items-center gap-1 rounded-lg bg-violet-600 px-3 py-1 text-xs font-semibold text-white hover:bg-violet-500"
                              >
                                <Check className="h-3.5 w-3.5" />
                                Save
                              </button>
                            </div>
                          </div>
                        ) : (
                          <div className="mt-2.5 space-y-1.5 text-sm leading-relaxed">
                            {(viewMode === 'original' || viewMode === 'bilingual') && (
                              <p className="text-slate-100">{seg.original_text}</p>
                            )}
                            {(viewMode === 'translated' || viewMode === 'bilingual') &&
                              seg.translated_text && (
                                <p className="rounded-lg border border-blue-500/20 bg-blue-500/5 px-3 py-1.5 text-xs text-blue-200">
                                  <span className="mr-1.5 font-semibold text-blue-400">
                                    Translation:
                                  </span>
                                  {seg.translated_text}
                                </p>
                              )}
                            {segmentTranslations[seg.id]?.text && (
                              <p className="rounded-lg border border-violet-500/25 bg-violet-500/5 px-3 py-1.5 text-xs text-violet-200">
                                <span className="mr-1.5 font-semibold text-violet-300">
                                  Section ({segmentTranslations[seg.id].target_language.toUpperCase()}):
                                </span>
                                {segmentTranslations[seg.id].text}
                              </p>
                            )}
                            {viewMode === 'translated' && !seg.translated_text && (
                              <p className="rounded-lg border border-slate-800 bg-[#0b1120] px-3 py-2 text-xs italic text-slate-400">
                                Not translated yet. Select a target language from the translation dropdown above to translate this segment.
                              </p>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
