import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  AlertTriangle,
  Check,
  Clock,
  Copy,
  Download,
  Edit3,
  FileAudio,
  FileText,
  Globe,
  Headphones,
  Languages,
  Loader2,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-react';
import ConfirmDialog from '../components/common/ConfirmDialog';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import {
  deleteRecording,
  downloadTranscriptFile,
  editTranscriptSegment,
  getRecordingStreamUrl,
  getTranscript,
  getUploadLimits,
  listRecordings,
  startTranscription,
  translateTranscript,
  uploadFileInChunks,
} from '../services/recordingService';

const AUDIO_EXTENSIONS = ['mp3', 'wav', 'm4a', 'aac', 'flac', 'ogg', 'webm'];

function formatBytes(bytes = 0) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function formatDuration(sec) {
  if (sec === null || sec === undefined || Number.isNaN(sec)) return '—';
  const total = Math.max(0, Math.round(sec));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n) => String(n).padStart(2, '0');
  return h > 0 ? `${pad(h)}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

export default function AudioToText() {
  const { recordingId: paramRecId } = useParams();
  const navigate = useNavigate();
  const { user, languages } = useAuth();
  const { showToast } = useToast();
  const fileInputRef = useRef(null);

  const [maxUploadMb, setMaxUploadMb] = useState(1024);
  const [history, setHistory] = useState([]);
  const [loadingHistory, setLoadingHistory] = useState(true);

  const [selectedRecId, setSelectedRecId] = useState(null);
  const activeRecId = paramRecId ? Number(paramRecId) : selectedRecId;
  const [transcript, setTranscript] = useState(null);
  const [loadingTranscript, setLoadingTranscript] = useState(false);

  // Selected local file staging & metadata preview
  const [dragActive, setDragActive] = useState(false);
  const [stagedFile, setStagedFile] = useState(null);
  const [stagedDuration, setStagedDuration] = useState(null);
  const [previewUrl, setPreviewUrl] = useState('');
  const [title, setTitle] = useState('');
  const [sourceLang, setSourceLang] = useState(() =>
    user?.preferences?.auto_detect_language === false
      ? user?.preferences?.meeting_speech_language || 'en'
      : 'auto'
  );
  const [translateTo, setTranslateTo] = useState('');

  // Upload & conversion progress
  const [converting, setConverting] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [translating, setTranslating] = useState(false);
  const [copied, setCopied] = useState(false);

  // Transcript output display & inline edit
  const [displayMode, setDisplayMode] = useState('plain'); // 'plain' | 'segments'
  const [includeTimestamps, setIncludeTimestamps] = useState(true);
  const [viewLangMode, setViewLangMode] = useState('bilingual'); // 'original' | 'translated' | 'bilingual'
  const [editingSegId, setEditingSegId] = useState(null);
  const [draftSegText, setDraftSegText] = useState('');
  const [draftSegSpeaker, setDraftSegSpeaker] = useState('');
  const [savingSeg, setSavingSeg] = useState(false);

  // Delete confirmation
  const [confirmDeleteItem, setConfirmDeleteItem] = useState(null);
  const [deletingItem, setDeletingItem] = useState(false);

  const loadHistory = useCallback(async () => {
    try {
      const list = await listRecordings({ media_type: 'audio' });
      setHistory(list || []);
      return list || [];
    } catch (err) {
      showToast(extractApiError(err, 'Failed to load conversion history.'), 'error');
      return [];
    } finally {
      setLoadingHistory(false);
    }
  }, [showToast]);

  useEffect(() => {
    let active = true;
    getUploadLimits()
      .then((res) => {
        if (active && res?.max_upload_size_mb) {
          setMaxUploadMb(res.max_upload_size_mb);
        }
      })
      .catch(() => {});

    listRecordings({ media_type: 'audio' })
      .then((list) => {
        if (!active) return;
        const safe = list || [];
        setHistory(safe);
        if (!paramRecId && safe.length > 0) {
          setSelectedRecId((prev) => prev || safe[0].id);
        }
      })
      .catch((err) => {
        if (active) showToast(extractApiError(err, 'Failed to load audio history.'), 'error');
      })
      .finally(() => {
        if (active) setLoadingHistory(false);
      });

    return () => {
      active = false;
    };
  }, [paramRecId, showToast]);

  useEffect(() => {
    if (!previewUrl) return undefined;
    return () => {
      URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  useEffect(() => {
    if (!activeRecId) return undefined;
    let active = true;
    getTranscript(activeRecId)
      .then((data) => {
        if (active) {
          setTranscript(data);
        }
      })
      .catch((err) => {
        if (!active) return;
        if (err?.response?.status === 404) {
          setTranscript(null);
        } else {
          showToast(extractApiError(err, 'Could not fetch transcription result.'), 'error');
        }
      })
      .finally(() => {
        if (active) setLoadingTranscript(false);
      });
    return () => {
      active = false;
    };
  }, [activeRecId, showToast]);

  // Poll queued/processing conversions every 2s so progress updates reliably across refreshes
  useEffect(() => {
    if (!activeRecId || !transcript) return undefined;
    if (transcript.status !== 'queued' && transcript.status !== 'processing') return undefined;

    const timer = window.setInterval(() => {
      getTranscript(activeRecId)
        .then((data) => {
          setTranscript(data);
          if (data.status === 'completed' || data.status === 'failed') {
            loadHistory();
          }
        })
        .catch(() => {});
    }, 2000);

    return () => window.clearInterval(timer);
  }, [activeRecId, transcript, loadHistory]);

  const activeRecording = useMemo(
    () => history.find((item) => item.id === activeRecId) || null,
    [history, activeRecId]
  );

  const plainTextOutput = useMemo(() => {
    const segs = transcript?.segments || [];
    if (segs.length === 0) return '';
    return segs
      .map((seg) => {
        const text =
          viewLangMode === 'translated' && seg.translated_text
            ? seg.translated_text
            : viewLangMode === 'bilingual' && seg.translated_text
              ? `${seg.original_text}\n[${transcript.target_language?.toUpperCase() || 'TR'}] ${seg.translated_text}`
              : seg.original_text;
        return includeTimestamps
          ? `[${formatDuration(seg.start_time)}] ${seg.speaker_label}: ${text}`
          : `${seg.speaker_label}: ${text}`;
      })
      .join('\n\n');
  }, [transcript, viewLangMode, includeTimestamps]);

  function handleSelectAudioFile(file) {
    if (!file) return;
    const ext = file.name.split('.').pop()?.toLowerCase() || '';
    if (!AUDIO_EXTENSIONS.includes(ext)) {
      showToast(
        `Unsupported audio format '.${ext}'. Supported: ${AUDIO_EXTENSIONS.join(', ').toUpperCase()}.`,
        'error'
      );
      return;
    }
    if (file.size <= 0) {
      showToast('Selected audio file is empty.', 'error');
      return;
    }
    if (file.size > maxUploadMb * 1024 * 1024) {
      showToast(`Audio file exceeds the ${maxUploadMb} MB limit.`, 'error');
      return;
    }

    const objUrl = URL.createObjectURL(file);
    setStagedFile(file);
    setPreviewUrl(objUrl);
    setStagedDuration(null);
    setTitle(file.name.replace(/\.[^/.]+$/, ''));

    const probeEl = document.createElement('audio');
    probeEl.preload = 'metadata';
    probeEl.src = objUrl;
    probeEl.onloadedmetadata = () => {
      if (Number.isFinite(probeEl.duration) && probeEl.duration > 0) {
        setStagedDuration(Math.round(probeEl.duration * 100) / 100);
      }
    };
  }

  async function handleConvert(event) {
    event.preventDefault();
    if (!stagedFile) {
      showToast('Select or drop an audio file first.', 'error');
      return;
    }

    setConverting(true);
    setUploadProgress(0);
    try {
      const uploaded = await uploadFileInChunks(
        stagedFile,
        title.trim() || stagedFile.name,
        (pct) => setUploadProgress(pct),
        { sourceType: 'converter', durationSeconds: stagedDuration }
      );

      const jobTranscript = await startTranscription(uploaded.id, {
        language: sourceLang,
        translate_to: translateTo || null,
      });

      setStagedFile(null);
      setPreviewUrl('');
      setStagedDuration(null);
      setTitle('');
      setUploadProgress(0);
      setSelectedRecId(uploaded.id);
      setTranscript(jobTranscript);
      navigate(`/audio-to-text/${uploaded.id}`, { replace: true });
      await loadHistory();
      showToast('Audio uploaded and conversion queued in background.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Audio conversion could not be started.'), 'error');
    } finally {
      setConverting(false);
    }
  }

  async function handleRerunConversion() {
    if (!activeRecId) return;
    setConverting(true);
    try {
      const started = await startTranscription(activeRecId, {
        language: sourceLang,
        translate_to: translateTo || null,
      });
      setTranscript(started);
      await loadHistory();
      showToast('Re-conversion started in background.', 'info');
    } catch (err) {
      showToast(extractApiError(err, 'Unable to start conversion.'), 'error');
    } finally {
      setConverting(false);
    }
  }

  async function handleTranslateResult(targetLang) {
    if (!activeRecId || !targetLang) return;
    setTranslating(true);
    try {
      const updated = await translateTranscript(activeRecId, targetLang);
      setTranscript(updated);
      if (viewLangMode === 'original') {
        setViewLangMode('bilingual');
      }
      showToast('Transcript translated (original text preserved).', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Translation failed.'), 'error');
    } finally {
      setTranslating(false);
    }
  }

  async function handleCopyText() {
    if (!plainTextOutput) return;
    try {
      await navigator.clipboard.writeText(plainTextOutput);
      setCopied(true);
      showToast('Transcript copied to clipboard.', 'success');
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      showToast('Clipboard access failed. Copy directly from the text box.', 'error');
    }
  }

  async function handleSaveSegment(segId) {
    setSavingSeg(true);
    try {
      const updatedSeg = await editTranscriptSegment(segId, {
        original_text: draftSegText.trim(),
        speaker_label: draftSegSpeaker.trim(),
        needs_review: false,
      });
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
      showToast(extractApiError(err, 'Could not update segment.'), 'error');
    } finally {
      setSavingSeg(false);
    }
  }

  async function handleConfirmDelete() {
    if (!confirmDeleteItem) return;
    setDeletingItem(true);
    try {
      await deleteRecording(confirmDeleteItem.id);
      setHistory((prev) => prev.filter((item) => item.id !== confirmDeleteItem.id));
      if (activeRecId === confirmDeleteItem.id) {
        setSelectedRecId(null);
        setTranscript(null);
        navigate('/audio-to-text', { replace: true });
      }
      setConfirmDeleteItem(null);
      showToast('Audio conversion deleted.', 'info');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to delete item.'), 'error');
    } finally {
      setDeletingItem(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* Header & Drag-Drop Audio Converter Card */}
      <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-white">
              <Headphones className="h-5 w-5 text-violet-400" />
              Audio to Text Converter
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              Convert MP3, WAV, M4A, AAC, FLAC, OGG, or audio WebM files (up to {maxUploadMb} MB,
              including 1-hour+ recordings) into accurate, editable transcripts.
            </p>
          </div>
          <Link
            to="/text-to-audio"
            className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            Open Text to Audio →
          </Link>
        </div>

        <form onSubmit={handleConvert} className="mt-5 space-y-4">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragActive(false);
              handleSelectAudioFile(e.dataTransfer.files?.[0]);
            }}
            onClick={() => !converting && fileInputRef.current?.click()}
            className={`flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed p-7 text-center transition ${
              dragActive
                ? 'border-violet-500 bg-violet-500/10'
                : 'border-slate-800 bg-[#111827]/60 hover:border-slate-700'
            }`}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept={AUDIO_EXTENSIONS.map((e) => `.${e}`).join(',')}
              onChange={(e) => handleSelectAudioFile(e.target.files?.[0])}
              className="hidden"
            />
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-violet-500/30 bg-violet-500/10 text-violet-400">
              <Upload className="h-6 w-6" />
            </div>
            <p className="mt-3 text-sm font-semibold text-white">
              {stagedFile ? stagedFile.name : 'Drag & drop an audio file here, or click to browse'}
            </p>
            <p className="mt-1 text-xs text-slate-400">
              {stagedFile
                ? `${formatBytes(stagedFile.size)} · Duration: ${formatDuration(stagedDuration)}`
                : 'Supports MP3, WAV, M4A, AAC, FLAC, OGG, and WebM audio with 4 MB chunked streaming'}
            </p>
          </div>

          {previewUrl && (
            <div className="rounded-xl border border-slate-800 bg-[#111827]/80 p-3">
              <p className="mb-2 text-[11px] font-medium text-slate-400">Local Audio Preview</p>
              <audio controls src={previewUrl} className="w-full" />
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label htmlFor="att-title" className="mb-1.5 block text-xs font-medium text-slate-300">
                Conversion Title
              </label>
              <input
                id="att-title"
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder={stagedFile?.name || 'e.g. Interview Recording'}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2.5 text-xs text-white placeholder-slate-500 outline-none focus:border-violet-500"
              />
            </div>

            <div>
              <label htmlFor="att-src" className="mb-1.5 block text-xs font-medium text-slate-300">
                Spoken Language
              </label>
              <select
                id="att-src"
                value={sourceLang}
                onChange={(e) => setSourceLang(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2.5 text-xs text-white outline-none focus:border-violet-500"
              >
                <option value="auto">Auto-Detect Language</option>
                {languages.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.name} ({l.native_name})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="att-tr" className="mb-1.5 block text-xs font-medium text-slate-300">
                Optional Translation
              </label>
              <select
                id="att-tr"
                value={translateTo}
                onChange={(e) => setTranslateTo(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2.5 text-xs text-white outline-none focus:border-violet-500"
              >
                <option value="">No Translation (Original Only)</option>
                {languages.map((l) => (
                  <option key={l.code} value={l.code}>
                    Translate to {l.name} ({l.native_name})
                  </option>
                ))}
              </select>
            </div>
          </div>

          {converting && (
            <div className="space-y-1.5">
              <div className="flex justify-between text-xs text-blue-200">
                <span>Uploading audio chunks safely...</span>
                <span>{uploadProgress}%</span>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
                <div
                  className="h-full bg-gradient-to-r from-violet-600 to-blue-500 transition-all"
                  style={{ width: `${uploadProgress}%` }}
                />
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-end gap-3">
            {stagedFile && !converting && (
              <button
                type="button"
                onClick={() => {
                  setStagedFile(null);
                  setPreviewUrl('');
                  setStagedDuration(null);
                  setTitle('');
                }}
                className="rounded-xl border border-slate-700 px-4 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
              >
                Clear File
              </button>
            )}
            <button
              type="submit"
              disabled={!stagedFile || converting}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2.5 text-xs font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-60"
            >
              {converting ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Sparkles className="h-4 w-4" />
              )}
              {converting ? `Uploading ${uploadProgress}%...` : 'Convert Audio to Text'}
            </button>
          </div>
        </form>
      </section>

      {/* Main Split: Active Output + Conversion History */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        {/* Output Workspace */}
        <section className="space-y-4 rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6 xl:col-span-2">
          {loadingTranscript ? (
            <div className="flex items-center justify-center py-14 text-xs text-slate-400">
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              Loading conversion result...
            </div>
          ) : !activeRecording ? (
            <div className="py-14 text-center">
              <FileAudio className="mx-auto h-9 w-9 text-slate-500" />
              <p className="mt-3 text-sm font-semibold text-white">No audio selected</p>
              <p className="mt-1 text-xs text-slate-400">
                Upload an audio file above or pick a previous conversion from the history panel.
              </p>
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-4">
                <div>
                  <h3 className="text-base font-bold text-white">{activeRecording.title}</h3>
                  <p className="mt-0.5 text-xs text-slate-400">
                    {activeRecording.original_filename || 'Audio file'} · Duration:{' '}
                    {formatDuration(activeRecording.duration_seconds)} ·{' '}
                    {formatBytes(activeRecording.file_size_bytes)}
                  </p>
                </div>

                {activeRecording.file_size_bytes > 0 && (
                  <audio
                    controls
                    src={getRecordingStreamUrl(activeRecording.id)}
                    className="h-9 max-w-xs"
                  />
                )}
              </div>

              {!transcript ? (
                <div className="rounded-xl border border-dashed border-slate-800 bg-[#111827]/50 p-8 text-center">
                  <p className="text-sm font-semibold text-white">Ready to Transcribe</p>
                  <p className="mt-1 text-xs text-slate-400">
                    Click below to start asynchronous speech-to-text conversion.
                  </p>
                  <button
                    type="button"
                    disabled={converting}
                    onClick={handleRerunConversion}
                    className="mt-4 inline-flex items-center gap-2 rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-500"
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    Start Conversion
                  </button>
                </div>
              ) : transcript.status === 'queued' || transcript.status === 'processing' ? (
                <div className="rounded-2xl border border-blue-500/30 bg-blue-500/10 p-5">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-semibold text-blue-200">
                    <span className="inline-flex items-center gap-2">
                      <Loader2 className="h-4 w-4 animate-spin" />
                      {transcript.status_message || 'Processing audio in background...'}
                    </span>
                    <div className="flex items-center gap-3">
                      {transcript.latest_job_uuid && (
                        <span className="rounded-md border border-blue-400/30 bg-blue-950/60 px-2 py-0.5 font-mono text-[10px]">
                          Job {transcript.latest_job_uuid.slice(0, 8)}
                        </span>
                      )}
                      <span>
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
                </div>
              ) : transcript.status === 'failed' ? (
                <div className="rounded-2xl border border-rose-500/30 bg-rose-500/10 p-5 text-xs text-rose-200">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="flex items-start gap-2.5">
                      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                      <div>
                        <p className="text-sm font-semibold">Conversion Failed</p>
                        <p className="mt-1 text-rose-300/90">{transcript.error_message}</p>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={handleRerunConversion}
                      className="rounded-xl border border-rose-400/40 bg-rose-500/20 px-3.5 py-1.5 font-semibold text-white hover:bg-rose-500/30"
                    >
                      Retry Conversion
                    </button>
                  </div>
                </div>
              ) : (
                <>
                  {/* Completed Output Toolbar */}
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-[11px] font-medium text-emerald-300">
                        <Globe className="h-3 w-3" />
                        {transcript.detected_language || transcript.source_language}
                      </span>
                      {transcript.target_language && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-blue-500/30 bg-blue-500/10 px-2.5 py-1 text-[11px] font-medium text-blue-300">
                          <Languages className="h-3 w-3" />
                          Translated: {transcript.target_language}
                        </span>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <select
                        aria-label="Translate converted text"
                        value={transcript.target_language || ''}
                        disabled={translating}
                        onChange={(e) => {
                          if (e.target.value) handleTranslateResult(e.target.value);
                        }}
                        className="rounded-xl border border-slate-700 bg-[#111827] px-3 py-1.5 text-xs text-slate-200 outline-none"
                      >
                        <option value="">
                          {translating ? 'Translating...' : 'Translate Output...'}
                        </option>
                        {languages.map((l) => (
                          <option key={l.code} value={l.code}>
                            {l.name} ({l.native_name})
                          </option>
                        ))}
                      </select>

                      <button
                        type="button"
                        onClick={handleCopyText}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                      >
                        {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                        {copied ? 'Copied' : 'Copy'}
                      </button>

                      <button
                        type="button"
                        onClick={() =>
                          downloadTranscriptFile(
                            activeRecId,
                            'txt',
                            viewLangMode,
                            transcript.target_language
                          )
                        }
                        className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                      >
                        <Download className="h-3.5 w-3.5" />
                        TXT
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          downloadTranscriptFile(
                            activeRecId,
                            'pdf',
                            viewLangMode,
                            transcript.target_language
                          )
                        }
                        className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                      >
                        <Download className="h-3.5 w-3.5" />
                        PDF
                      </button>
                      <Link
                        to={`/transcription/${activeRecId}`}
                        className="inline-flex items-center gap-1 rounded-xl border border-violet-500/40 bg-violet-500/10 px-3 py-1.5 text-xs font-medium text-violet-200 hover:bg-violet-500/20"
                      >
                        <FileText className="h-3.5 w-3.5" />
                        Full Editor
                      </Link>
                    </div>
                  </div>

                  {/* Display Mode Switcher */}
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex rounded-xl border border-slate-800 bg-[#111827] p-0.5 text-xs">
                      <button
                        type="button"
                        onClick={() => setDisplayMode('plain')}
                        className={`rounded-lg px-3 py-1 transition ${
                          displayMode === 'plain'
                            ? 'bg-violet-600 font-semibold text-white'
                            : 'text-slate-400 hover:text-white'
                        }`}
                      >
                        Combined Text
                      </button>
                      <button
                        type="button"
                        onClick={() => setDisplayMode('segments')}
                        className={`rounded-lg px-3 py-1 transition ${
                          displayMode === 'segments'
                            ? 'bg-violet-600 font-semibold text-white'
                            : 'text-slate-400 hover:text-white'
                        }`}
                      >
                        Edit Segments ({transcript.segments.length})
                      </button>
                    </div>

                    <div className="flex flex-wrap items-center gap-3">
                      {displayMode === 'plain' && (
                        <label className="inline-flex items-center gap-1.5 text-xs text-slate-300">
                          <input
                            type="checkbox"
                            checked={includeTimestamps}
                            onChange={(e) => setIncludeTimestamps(e.target.checked)}
                            className="rounded border-slate-700 bg-slate-900"
                          />
                          Timestamps
                        </label>
                      )}

                      <div className="flex rounded-xl border border-slate-800 bg-[#111827] p-0.5 text-xs">
                        {['original', 'translated', 'bilingual'].map((m) => (
                          <button
                            key={m}
                            type="button"
                            onClick={() => setViewLangMode(m)}
                            className={`rounded-lg px-2.5 py-1 capitalize transition ${
                              viewLangMode === m
                                ? 'bg-blue-600 font-semibold text-white'
                                : 'text-slate-400 hover:text-white'
                            }`}
                          >
                            {m}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>

                  {displayMode === 'plain' ? (
                    <textarea
                      id="audio-transcript-output"
                      readOnly
                      rows={12}
                      value={plainTextOutput || 'No speech detected in audio.'}
                      className="w-full rounded-xl border border-slate-800 bg-[#070b14] p-4 font-sans text-sm leading-relaxed text-slate-100 outline-none focus:border-violet-500"
                    />
                  ) : (
                    <div className="max-h-[480px] space-y-2.5 overflow-y-auto pr-1">
                      {transcript.segments.map((seg) => {
                        const isEditing = editingSegId === seg.id;
                        return (
                          <div
                            key={seg.id}
                            className="rounded-xl border border-slate-800 bg-[#111827]/70 p-3.5"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <div className="flex items-center gap-2 text-xs">
                                <span className="rounded-md bg-violet-500/15 px-2 py-0.5 font-mono text-[11px] text-violet-300">
                                  {formatDuration(seg.start_time)} – {formatDuration(seg.end_time)}
                                </span>
                                <span className="font-semibold text-blue-300">
                                  {seg.speaker_label}
                                </span>
                              </div>
                              {!isEditing && (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setEditingSegId(seg.id);
                                    setDraftSegText(seg.original_text);
                                    setDraftSegSpeaker(seg.speaker_label);
                                  }}
                                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2 py-1 text-[10px] text-slate-300 hover:bg-slate-800"
                                >
                                  <Edit3 className="h-3 w-3" />
                                  Edit
                                </button>
                              )}
                            </div>

                            {isEditing ? (
                              <div className="mt-2.5 space-y-2">
                                <input
                                  id={`segment-speaker-${seg.id}`}
                                  type="text"
                                  value={draftSegSpeaker}
                                  onChange={(e) => setDraftSegSpeaker(e.target.value)}
                                  className="w-full max-w-xs rounded-lg border border-slate-700 bg-[#0b1120] px-2.5 py-1 text-xs text-white outline-none"
                                />
                                <textarea
                                  id={`segment-text-${seg.id}`}
                                  rows={2}
                                  value={draftSegText}
                                  onChange={(e) => setDraftSegText(e.target.value)}
                                  className="w-full rounded-lg border border-slate-700 bg-[#0b1120] p-2 text-xs text-white outline-none"
                                />
                                <div className="flex justify-end gap-2">
                                  <button
                                    type="button"
                                    onClick={() => setEditingSegId(null)}
                                    className="rounded-lg border border-slate-700 px-2.5 py-1 text-xs text-slate-300"
                                  >
                                    Cancel
                                  </button>
                                  <button
                                    type="button"
                                    disabled={savingSeg}
                                    onClick={() => handleSaveSegment(seg.id)}
                                    className="rounded-lg bg-violet-600 px-2.5 py-1 text-xs font-semibold text-white"
                                  >
                                    Save
                                  </button>
                                </div>
                              </div>
                            ) : (
                              <div className="mt-2 space-y-1 text-sm text-slate-200">
                                {(viewLangMode === 'original' || viewLangMode === 'bilingual') && (
                                  <p>{seg.original_text}</p>
                                )}
                                {(viewLangMode === 'translated' || viewLangMode === 'bilingual') &&
                                  seg.translated_text && (
                                    <p className="rounded-lg border border-blue-500/20 bg-blue-500/5 px-2.5 py-1.5 text-xs text-blue-200">
                                      {seg.translated_text}
                                    </p>
                                  )}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </>
              )}
            </>
          )}
        </section>

        {/* Authenticated Audio Conversion History */}
        <aside className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-5">
          <div className="flex items-center justify-between border-b border-slate-800 pb-3">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
              <Clock className="h-4 w-4 text-violet-400" />
              Audio Conversion History ({history.length})
            </h3>
          </div>

          <div className="mt-3 max-h-[520px] space-y-2.5 overflow-y-auto pr-1">
            {loadingHistory ? (
              Array.from({ length: 3 }).map((_, idx) => (
                <div key={idx} className="h-16 animate-pulse rounded-xl bg-slate-900" />
              ))
            ) : history.length === 0 ? (
              <p className="py-8 text-center text-xs text-slate-500">
                No audio conversions yet. Upload an audio file above to begin.
              </p>
            ) : (
              history.map((item) => {
                const isSelected = item.id === activeRecId;
                const badge = item.transcript_status || item.status;
                return (
                  <div
                    key={item.id}
                    className={`rounded-xl border p-3 transition ${
                      isSelected
                        ? 'border-violet-500/50 bg-violet-500/10'
                        : 'border-slate-800 bg-[#111827]/70 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setLoadingTranscript(true);
                          setSelectedRecId(item.id);
                          navigate(`/audio-to-text/${item.id}`, { replace: true });
                        }}
                        className="min-w-0 flex-1 text-left"
                      >
                        <p className="truncate text-xs font-semibold text-white">{item.title}</p>
                        <p className="mt-0.5 text-[11px] text-slate-400">
                          {formatDuration(item.duration_seconds)} · {formatBytes(item.file_size_bytes)}
                        </p>
                        <span
                          className={`mt-1.5 inline-block rounded-full border px-2 py-0.5 text-[10px] font-medium capitalize ${
                            badge === 'completed'
                              ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                              : badge === 'failed'
                                ? 'border-rose-500/30 bg-rose-500/10 text-rose-300'
                                : 'border-blue-500/30 bg-blue-500/10 text-blue-300'
                          }`}
                        >
                          {badge === 'processing' && item.transcript_progress !== null
                            ? `processing ${item.transcript_progress}%`
                            : badge}
                        </span>
                      </button>

                      {item.user_id === user?.id && (
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteItem(item)}
                          title="Delete audio conversion"
                          className="rounded-lg p-1.5 text-slate-500 hover:bg-rose-500/10 hover:text-rose-300"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </aside>
      </div>

      <ConfirmDialog
        open={Boolean(confirmDeleteItem)}
        title="Delete Audio Conversion"
        message={`Delete "${confirmDeleteItem?.title || ''}" and its transcript permanently?`}
        confirmLabel="Delete"
        loading={deletingItem}
        onCancel={() => setConfirmDeleteItem(null)}
        onConfirm={handleConfirmDelete}
      />
    </div>
  );
}
