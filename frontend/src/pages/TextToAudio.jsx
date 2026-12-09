import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Clock,
  Download,
  FileText,
  Globe,
  Headphones,
  Loader2,
  Play,
  Sparkles,
  Trash2,
  Volume2,
} from 'lucide-react';
import ConfirmDialog from '../components/common/ConfirmDialog';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import { getTranscript, listRecordings } from '../services/recordingService';
import {
  deleteTtsItem,
  generateTtsAudio,
  getTtsDownloadUrl,
  getTtsStreamUrl,
  getTtsVoices,
  listTtsHistory,
} from '../services/ttsService';

const SPEED_PRESETS = [0.75, 1.0, 1.25, 1.5, 2.0];
const MAX_TEXT_CHARS = 50000;

function formatBytes(bytes = 0) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDuration(sec) {
  if (sec === null || sec === undefined || Number.isNaN(sec)) return '—';
  const total = Math.max(0, Math.round(sec));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export default function TextToAudio() {
  const { user, languages } = useAuth();
  const { showToast } = useToast();

  const [voiceCatalog, setVoiceCatalog] = useState([]);
  const [history, setHistory] = useState([]);
  const [loadingHistory, setLoadingHistory] = useState(true);
  const [completedRecordings, setCompletedRecordings] = useState([]);

  // Composer state
  const [title, setTitle] = useState('');
  const [text, setText] = useState('');
  const [language, setLanguage] = useState(user?.preferred_language || 'en');
  const [gender, setGender] = useState('female');
  const [voiceName, setVoiceName] = useState('');
  const [speed, setSpeed] = useState(1.0);
  const [generating, setGenerating] = useState(false);
  const [importingId, setImportingId] = useState('');

  // Active playback item
  const [activeItem, setActiveItem] = useState(null);
  const [confirmDeleteItem, setConfirmDeleteItem] = useState(null);
  const [deletingItem, setDeletingItem] = useState(false);

  const loadHistory = useCallback(async () => {
    try {
      const list = await listTtsHistory();
      setHistory(list || []);
      return list || [];
    } catch (err) {
      showToast(extractApiError(err, 'Failed to load Text-to-Audio history.'), 'error');
      return [];
    } finally {
      setLoadingHistory(false);
    }
  }, [showToast]);

  useEffect(() => {
    let active = true;
    Promise.all([getTtsVoices(), listTtsHistory(), listRecordings()])
      .then(([voices, hist, recs]) => {
        if (!active) return;
        setVoiceCatalog(voices || []);
        const safeHist = hist || [];
        setHistory(safeHist);
        if (safeHist.length > 0) {
          setActiveItem((prev) => prev || safeHist[0]);
        }
        setCompletedRecordings((recs || []).filter((r) => r.transcript_status === 'completed'));
      })
      .catch((err) => {
        if (active) showToast(extractApiError(err, 'Failed to load TTS workspace.'), 'error');
      })
      .finally(() => {
        if (active) setLoadingHistory(false);
      });

    return () => {
      active = false;
    };
  }, [showToast]);

  const availableLanguages = useMemo(() => {
    if (voiceCatalog.length > 0) return voiceCatalog;
    return languages.map((l) => ({
      code: l.code,
      name: l.name,
      native_name: l.native_name,
      voices: [],
    }));
  }, [voiceCatalog, languages]);

  const voicesForSelection = useMemo(() => {
    const langObj = voiceCatalog.find((item) => item.code === language);
    if (!langObj || !Array.isArray(langObj.voices)) return [];
    const filtered = langObj.voices.filter((v) => v.gender === gender);
    return filtered.length > 0 ? filtered : langObj.voices;
  }, [voiceCatalog, language, gender]);

  const effectiveVoiceId = useMemo(() => {
    if (voicesForSelection.some((v) => v.voice_id === voiceName)) {
      return voiceName;
    }
    return voicesForSelection[0]?.voice_id || '';
  }, [voicesForSelection, voiceName]);

  const estimatedChunks = useMemo(() => {
    const len = text.trim().length;
    return len === 0 ? 0 : Math.ceil(len / 1800);
  }, [text]);

  async function handleImportTranscript(recId) {
    setImportingId(recId);
    if (!recId) return;
    try {
      const tr = await getTranscript(Number(recId));
      const segments = tr?.segments || [];
      if (segments.length === 0) {
        showToast('Selected transcript has no segments yet.', 'info');
        return;
      }
      const joined = segments.map((s) => s.translated_text || s.original_text).join('\n');
      setText(joined.slice(0, MAX_TEXT_CHARS));
      const rec = completedRecordings.find((r) => String(r.id) === String(recId));
      if (rec && !title.trim()) {
        setTitle(`${rec.title} Audio`);
      }
      const detected = tr.target_language || tr.detected_language;
      if (detected && availableLanguages.some((l) => l.code === detected)) {
        setLanguage(detected);
      }
      showToast('Transcript text loaded into Text-to-Audio composer.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Could not import transcript.'), 'error');
    } finally {
      setImportingId('');
    }
  }

  async function handleGenerate(event) {
    event.preventDefault();
    if (!text.trim()) {
      showToast('Enter or paste text to convert into speech.', 'error');
      return;
    }

    setGenerating(true);
    try {
      const created = await generateTtsAudio({
        title: title.trim() || null,
        text: text.trim(),
        language,
        gender,
        voice_name: effectiveVoiceId || null,
        speed: Number(speed) || 1.0,
      });
      setActiveItem(created);
      await loadHistory();
      showToast('Speech MP3 generated successfully.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Text-to-Audio generation failed.'), 'error');
    } finally {
      setGenerating(false);
    }
  }

  async function handleConfirmDelete() {
    if (!confirmDeleteItem) return;
    setDeletingItem(true);
    try {
      await deleteTtsItem(confirmDeleteItem.id);
      setHistory((prev) => prev.filter((item) => item.id !== confirmDeleteItem.id));
      if (activeItem?.id === confirmDeleteItem.id) {
        setActiveItem(null);
      }
      setConfirmDeleteItem(null);
      showToast('Audio generation removed.', 'info');
    } catch (err) {
      showToast(extractApiError(err, 'Unable to delete item.'), 'error');
    } finally {
      setDeletingItem(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* Header & Generator Card */}
      <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-white">
              <Volume2 className="h-5 w-5 text-violet-400" />
              Text to Audio Converter
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              Synthesize natural multilingual speech MP3 files across 15 languages with male/female
              voices, speed control, and automatic long-text chunk merging.
            </p>
          </div>
          <Link
            to="/audio-to-text"
            className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <Headphones className="h-3.5 w-3.5" />
            Open Audio to Text →
          </Link>
        </div>

        <form onSubmit={handleGenerate} className="mt-5 space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="tts-title" className="mb-1.5 block text-xs font-medium text-slate-300">
                Audio Title (Optional)
              </label>
              <input
                id="tts-title"
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g. Q3 Product Briefing Audio"
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-xs text-white placeholder-slate-500 outline-none focus:border-violet-500"
              />
            </div>

            <div>
              <label htmlFor="tts-import" className="mb-1.5 block text-xs font-medium text-slate-300">
                Quick Import from Transcript
              </label>
              <select
                id="tts-import"
                value={importingId}
                onChange={(e) => handleImportTranscript(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-xs text-slate-200 outline-none focus:border-violet-500"
              >
                <option value="">Load text from a completed recording...</option>
                {completedRecordings.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.title}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
              <label htmlFor="tts-text" className="text-xs font-medium text-slate-300">
                Text to Convert into Speech
              </label>
              <span className="text-[11px] text-slate-400">
                {text.length.toLocaleString()} / {MAX_TEXT_CHARS.toLocaleString()} chars
                {estimatedChunks > 1 ? ` · ${estimatedChunks} chunks auto-merged` : ''}
              </span>
            </div>
            <textarea
              id="tts-text"
              rows={7}
              required
              maxLength={MAX_TEXT_CHARS}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Enter or paste meeting notes, announcements, scripts, or multilingual text here..."
              className="w-full rounded-xl border border-slate-800 bg-[#070b14] p-4 text-sm leading-relaxed text-white placeholder-slate-500 outline-none focus:border-violet-500"
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <label htmlFor="tts-lang" className="mb-1.5 block text-xs font-medium text-slate-300">
                Language
              </label>
              <select
                id="tts-lang"
                value={language}
                onChange={(e) => {
                  setLanguage(e.target.value);
                  setVoiceName('');
                }}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2.5 text-xs text-white outline-none focus:border-violet-500"
              >
                {availableLanguages.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.name} ({l.native_name})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <span className="mb-1.5 block text-xs font-medium text-slate-300">Voice Style</span>
              <div className="grid grid-cols-2 gap-1.5 rounded-xl border border-slate-800 bg-[#111827] p-1">
                {['female', 'male'].map((g) => (
                  <button
                    key={g}
                    type="button"
                    onClick={() => {
                      setGender(g);
                      setVoiceName('');
                    }}
                    className={`rounded-lg py-1.5 text-xs font-semibold capitalize transition ${
                      gender === g
                        ? 'bg-violet-600 text-white'
                        : 'text-slate-400 hover:text-white'
                    }`}
                  >
                    {g}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <label htmlFor="tts-voice" className="mb-1.5 block text-xs font-medium text-slate-300">
                Neural Voice
              </label>
              <select
                id="tts-voice"
                value={effectiveVoiceId}
                onChange={(e) => setVoiceName(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2.5 text-xs text-white outline-none focus:border-violet-500"
              >
                {voicesForSelection.length === 0 ? (
                  <option value="">Default Voice</option>
                ) : (
                  voicesForSelection.map((v) => (
                    <option key={v.voice_id} value={v.voice_id}>
                      {v.label}
                    </option>
                  ))
                )}
              </select>
            </div>

            <div>
              <div className="mb-1.5 flex items-center justify-between text-xs font-medium text-slate-300">
                <label htmlFor="tts-speed">Speed</label>
                <span className="font-mono text-violet-300">{Number(speed).toFixed(2)}x</span>
              </div>
              <input
                id="tts-speed"
                type="range"
                min="0.5"
                max="2.0"
                step="0.05"
                value={speed}
                onChange={(e) => setSpeed(Number(e.target.value))}
                className="w-full accent-violet-500"
              />
              <div className="mt-1 flex justify-between gap-1">
                {SPEED_PRESETS.map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => setSpeed(preset)}
                    className={`rounded px-1.5 py-0.5 text-[10px] font-medium transition ${
                      Math.abs(speed - preset) < 0.01
                        ? 'bg-violet-600/30 text-violet-200'
                        : 'text-slate-500 hover:text-slate-300'
                    }`}
                  >
                    {preset}x
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="flex justify-end gap-3 pt-1">
            {text && !generating && (
              <button
                type="button"
                onClick={() => {
                  setText('');
                  setTitle('');
                }}
                className="rounded-xl border border-slate-700 px-4 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
              >
                Clear
              </button>
            )}
            <button
              type="submit"
              disabled={!text.trim() || generating}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2.5 text-xs font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-60"
            >
              {generating ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Sparkles className="h-4 w-4" />
              )}
              {generating ? 'Synthesizing Audio...' : 'Generate Speech MP3'}
            </button>
          </div>
        </form>
      </section>

      {/* Active Player & History */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        {/* Player & Script Preview */}
        <section className="space-y-4 rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6 xl:col-span-2">
          {!activeItem ? (
            <div className="py-14 text-center">
              <Volume2 className="mx-auto h-9 w-9 text-slate-500" />
              <p className="mt-3 text-sm font-semibold text-white">No generated audio selected</p>
              <p className="mt-1 text-xs text-slate-400">
                Enter text above and click &ldquo;Generate Speech MP3&rdquo;, or select an item
                from your history.
              </p>
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800 pb-4">
                <div>
                  <h3 className="text-base font-bold text-white">{activeItem.title}</h3>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
                    <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 font-medium text-emerald-300">
                      <Globe className="h-3 w-3" />
                      {activeItem.language.toUpperCase()}
                    </span>
                    <span className="rounded-full border border-blue-500/30 bg-blue-500/10 px-2.5 py-0.5 font-medium text-blue-300 capitalize">
                      {activeItem.voice_gender} · {activeItem.voice_name}
                    </span>
                    <span className="rounded-full border border-slate-700 bg-slate-900 px-2.5 py-0.5 text-slate-300">
                      {activeItem.speed_rate}x speed · {formatDuration(activeItem.duration_seconds)}{' '}
                      · {formatBytes(activeItem.file_size_bytes)}
                    </span>
                  </div>
                </div>

                <a
                  href={getTtsDownloadUrl(activeItem.id)}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white hover:brightness-110"
                >
                  <Download className="h-3.5 w-3.5" />
                  Download MP3
                </a>
              </div>

              <div className="rounded-xl border border-slate-800 bg-[#111827]/80 p-4">
                <audio
                  key={activeItem.id}
                  controls
                  src={getTtsStreamUrl(activeItem.id)}
                  className="w-full"
                />
              </div>

              <div>
                <div className="mb-1.5 flex items-center justify-between">
                  <span className="flex items-center gap-1.5 text-xs font-medium text-slate-300">
                    <FileText className="h-3.5 w-3.5 text-violet-400" />
                    Source Text ({activeItem.chunk_count} chunk
                    {activeItem.chunk_count === 1 ? '' : 's'})
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setTitle(activeItem.title);
                      setText(activeItem.input_text);
                      setLanguage(activeItem.language);
                      setGender(activeItem.voice_gender);
                      setVoiceName(activeItem.voice_name);
                      setSpeed(activeItem.speed_rate);
                      showToast('Loaded audio script back into composer.', 'info');
                    }}
                    className="text-xs font-medium text-violet-400 hover:text-violet-300"
                  >
                    Reuse in Composer
                  </button>
                </div>
                <p className="max-h-56 overflow-y-auto whitespace-pre-line rounded-xl border border-slate-800 bg-[#070b14] p-4 text-xs leading-relaxed text-slate-300">
                  {activeItem.input_text}
                </p>
              </div>
            </>
          )}
        </section>

        {/* Conversion History */}
        <aside className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-5">
          <div className="flex items-center justify-between border-b border-slate-800 pb-3">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
              <Clock className="h-4 w-4 text-violet-400" />
              Audio History ({history.length})
            </h3>
          </div>

          <div className="mt-3 max-h-[500px] space-y-2.5 overflow-y-auto pr-1">
            {loadingHistory ? (
              Array.from({ length: 3 }).map((_, idx) => (
                <div key={idx} className="h-16 animate-pulse rounded-xl bg-slate-900" />
              ))
            ) : history.length === 0 ? (
              <p className="py-8 text-center text-xs text-slate-500">
                No synthesized audio files yet.
              </p>
            ) : (
              history.map((item) => {
                const isSelected = activeItem?.id === item.id;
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
                        onClick={() => setActiveItem(item)}
                        className="min-w-0 flex-1 text-left"
                      >
                        <p className="truncate text-xs font-semibold text-white">{item.title}</p>
                        <p className="mt-0.5 text-[11px] text-slate-400">
                          {item.language.toUpperCase()} · {item.voice_gender} ·{' '}
                          {formatDuration(item.duration_seconds)}
                        </p>
                        <span className="mt-1 inline-flex items-center gap-1 text-[10px] text-violet-300">
                          <Play className="h-2.5 w-2.5" />
                          {formatBytes(item.file_size_bytes)}
                        </span>
                      </button>

                      <button
                        type="button"
                        onClick={() => setConfirmDeleteItem(item)}
                        title="Delete generated audio"
                        className="rounded-lg p-1.5 text-slate-500 hover:bg-rose-500/10 hover:text-rose-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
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
        title="Delete Generated Speech"
        message={`Permanently delete "${confirmDeleteItem?.title || ''}" and its MP3 file?`}
        confirmLabel="Delete"
        loading={deletingItem}
        onCancel={() => setConfirmDeleteItem(null)}
        onConfirm={handleConfirmDelete}
      />
    </div>
  );
}
