import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  AlertCircle,
  Calendar,
  Check,
  CheckCircle2,
  ClipboardList,
  Download,
  Edit3,
  FileText,
  Gavel,
  Globe,
  HelpCircle,
  Languages,
  ListChecks,
  Loader2,
  MessageSquareText,
  Sparkles,
  Trash2,
  UserCheck,
  Users,
} from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import { listRecordings } from '../services/recordingService';
import {
  deleteSummary,
  exportSummaryFile,
  generateSummary,
  getSummaryByRecording,
  listSummaries,
  translateSummary,
  updateSummary,
} from '../services/summaryService';
import { confirmTask, listAssignableUsers, updateTask } from '../services/taskService';
import {
  exportCompleteMeetingReport,
  translateSummarySideBySide,
} from '../services/translationService';

const FORMAT_OPTIONS = [
  { value: 'short', label: 'Short (Executive Brief)' },
  { value: 'medium', label: 'Medium (Balanced)' },
  { value: 'detailed', label: 'Detailed (Comprehensive)' },
];

const PRIORITY_STYLES = {
  high: 'border-rose-500/40 bg-rose-500/15 text-rose-300',
  medium: 'border-amber-500/40 bg-amber-500/15 text-amber-300',
  low: 'border-slate-600 bg-slate-800 text-slate-300',
};

function toDateInputValue(isoString) {
  if (!isoString) return '';
  return String(isoString).slice(0, 10);
}

export default function Summaries() {
  const { recordingId: paramRecId } = useParams();
  const navigate = useNavigate();
  const { user, languages } = useAuth();
  const { showToast } = useToast();

  const [recordings, setRecordings] = useState([]);
  const [summariesList, setSummariesList] = useState([]);
  const [selectedRecId, setSelectedRecId] = useState(null);
  const activeRecId = paramRecId ? Number(paramRecId) : selectedRecId;

  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [translating, setTranslating] = useState(false);

  // Generation controls
  const [summaryFormat, setSummaryFormat] = useState(
    user?.preferences?.summary_format || 'medium'
  );
  const [outputLanguage, setOutputLanguage] = useState(() => {
    const pref = user?.preferences?.summary_output_language;
    return pref && pref !== 'auto' ? pref : '';
  });
  const [sideBySideData, setSideBySideData] = useState(null);
  const [loadingSideBySide, setLoadingSideBySide] = useState(false);
  const [sideBySideLang, setSideBySideLang] = useState(
    user?.preferences?.translation_target_language || ''
  );
  const [translateLang, setTranslateLang] = useState('');

  // Inline editing state
  const [editing, setEditing] = useState(false);
  const [draftTitle, setDraftTitle] = useState('');
  const [draftExecSummary, setDraftExecSummary] = useState('');
  const [draftMinutes, setDraftMinutes] = useState('');
  const [savingEdit, setSavingEdit] = useState(false);

  // Assignees for inline task assignment
  const [assignees, setAssignees] = useState([]);

  const refreshSummariesList = useCallback(async () => {
    try {
      const list = await listSummaries();
      setSummariesList(list);
    } catch {
      // ignore non-critical list refresh errors
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([listRecordings(), listSummaries()])
      .then(([recs, sums]) => {
        if (!active) return;
        setRecordings(recs);
        setSummariesList(sums);
        if (!paramRecId) {
          const completedRec =
            recs.find((r) => r.transcript_status === 'completed') || recs[0];
          if (completedRec) {
            setSelectedRecId((prev) => prev || completedRec.id);
          } else if (sums.length > 0) {
            setSelectedRecId((prev) => prev || sums[0].recording_id);
          }
        }
      })
      .catch((err) => {
        if (active) showToast(extractApiError(err, 'Failed to load recordings.'), 'error');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [paramRecId, showToast]);

  useEffect(() => {
    if (!activeRecId) return;
    let active = true;
    getSummaryByRecording(activeRecId)
      .then((data) => {
        if (!active) return;
        setSideBySideData(null);
        setTranslateLang('');
        setSummary(data);
        setDraftTitle(data.title);
        setDraftExecSummary(data.executive_summary);
        setDraftMinutes(data.meeting_minutes);
      })
      .catch((err) => {
        if (!active) return;
        setSideBySideData(null);
        setTranslateLang('');
        if (err?.response?.status === 404) {
          setSummary(null);
        } else {
          showToast(extractApiError(err, 'Failed to load AI summary.'), 'error');
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [activeRecId, showToast]);

  useEffect(() => {
    let active = true;
    listAssignableUsers(summary?.meeting_id || null)
      .then((list) => {
        if (active) setAssignees(list);
      })
      .catch(() => {
        if (active) setAssignees([]);
      });
    return () => {
      active = false;
    };
  }, [summary?.meeting_id]);

  const selectedRecording = useMemo(
    () => recordings.find((r) => r.id === activeRecId) || null,
    [recordings, activeRecId]
  );

  async function handleGenerate() {
    if (!activeRecId) return;
    setGenerating(true);
    try {
      const data = await generateSummary(activeRecId, {
        summary_format: summaryFormat,
        language: outputLanguage || null,
        replace_unconfirmed_tasks: true,
      });
      setSummary(data);
      setDraftTitle(data.title);
      setDraftExecSummary(data.executive_summary);
      setDraftMinutes(data.meeting_minutes);
      await refreshSummariesList();
      showToast('AI meeting summary, minutes, decisions & tasks generated.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to generate AI summary.'), 'error');
    } finally {
      setGenerating(false);
    }
  }

  async function handleSaveEdits() {
    if (!summary) return;
    setSavingEdit(true);
    try {
      const updated = await updateSummary(summary.id, {
        title: draftTitle.trim() || summary.title,
        executive_summary: draftExecSummary.trim() || summary.executive_summary,
        meeting_minutes: draftMinutes.trim() || summary.meeting_minutes,
      });
      setSummary(updated);
      setEditing(false);
      await refreshSummariesList();
      showToast('Summary and meeting minutes updated.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to save edits.'), 'error');
    } finally {
      setSavingEdit(false);
    }
  }

  async function handleTranslate(targetLang) {
    if (!summary || !targetLang) return;
    setTranslating(true);
    try {
      const updated = await translateSummary(summary.id, targetLang);
      setSummary(updated);
      setDraftExecSummary(updated.executive_summary);
      setDraftMinutes(updated.meeting_minutes);
      await refreshSummariesList();
      showToast('Summary translated successfully.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Translation failed.'), 'error');
    } finally {
      setTranslating(false);
    }
  }

  async function handleOpenSideBySide(targetLang) {
    if (!summary || !targetLang) return;
    setLoadingSideBySide(true);
    try {
      const res = await translateSummarySideBySide(summary.id, targetLang);
      setSideBySideData(res);
      showToast('Side-by-side comparison ready (original preserved).', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Side-by-side translation failed.'), 'error');
    } finally {
      setLoadingSideBySide(false);
    }
  }

  async function handleDelete() {
    if (!summary) return;
    try {
      await deleteSummary(summary.id);
      setSummary(null);
      await refreshSummariesList();
      showToast('Summary deleted.', 'info');
    } catch (err) {
      showToast(extractApiError(err, 'Could not delete summary.'), 'error');
    }
  }

  async function handleConfirmTask(taskId) {
    try {
      const updated = await confirmTask(taskId);
      setSummary((prev) =>
        prev
          ? {
              ...prev,
              action_items: prev.action_items.map((t) => (t.id === taskId ? updated : t)),
            }
          : prev
      );
      showToast('Action item confirmed.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to confirm task.'), 'error');
    }
  }

  async function handleInlineTaskUpdate(taskId, patch) {
    try {
      const updated = await updateTask(taskId, patch);
      setSummary((prev) =>
        prev
          ? {
              ...prev,
              action_items: prev.action_items.map((t) => (t.id === taskId ? updated : t)),
            }
          : prev
      );
      showToast('Task updated.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to update task.'), 'error');
    }
  }

  return (
    <div className="space-y-6">
      {/* Generation Controls */}
      <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
        <div className="flex flex-col justify-between gap-4 xl:flex-row xl:items-end">
          <div className="grid flex-1 grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label htmlFor="sum-rec" className="mb-1.5 block text-xs font-medium text-slate-300">
                Select Recording / Transcript
              </label>
              <select
                id="sum-rec"
                value={activeRecId || ''}
                onChange={(e) => {
                  const id = Number(e.target.value);
                  setLoading(true);
                  setEditing(false);
                  setSelectedRecId(id);
                  navigate(`/summaries/${id}`, { replace: true });
                }}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2.5 text-xs text-white outline-none focus:border-violet-500"
              >
                {recordings.length === 0 ? (
                  <option value="">No recordings available</option>
                ) : (
                  recordings.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.title} ({r.transcript_status === 'completed' ? 'Transcript Ready' : r.transcript_status || 'No Transcript'})
                    </option>
                  ))
                )}
              </select>
            </div>

            <div>
              <label htmlFor="sum-format" className="mb-1.5 block text-xs font-medium text-slate-300">
                Summary Format
              </label>
              <select
                id="sum-format"
                value={summaryFormat}
                onChange={(e) => setSummaryFormat(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2.5 text-xs text-white outline-none focus:border-violet-500"
              >
                {FORMAT_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="sum-lang" className="mb-1.5 block text-xs font-medium text-slate-300">
                Output Language
              </label>
              <select
                id="sum-lang"
                value={outputLanguage}
                onChange={(e) => setOutputLanguage(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2.5 text-xs text-white outline-none focus:border-violet-500"
              >
                <option value="">Auto (Transcript / Preferred)</option>
                {languages.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.name} ({l.native_name})
                  </option>
                ))}
              </select>
            </div>
          </div>

          <button
            type="button"
            disabled={!activeRecId || generating}
            onClick={handleGenerate}
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2.5 text-xs font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-60"
          >
            {generating ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Sparkles className="h-4 w-4" />
            )}
            {generating
              ? 'Analyzing Meeting...'
              : summary
                ? 'Regenerate AI Summary'
                : 'Generate AI Summary'}
          </button>
        </div>

        {/* Quick Pills for Saved Summaries */}
        {summariesList.length > 0 && (
          <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-800/80 pt-4">
            <span className="text-[11px] font-medium text-slate-400">Saved summaries:</span>
            {summariesList.slice(0, 6).map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  setLoading(true);
                  setEditing(false);
                  setSelectedRecId(item.recording_id);
                  navigate(`/summaries/${item.recording_id}`, { replace: true });
                }}
                className={`rounded-lg border px-2.5 py-1 text-[11px] font-medium transition ${
                  item.recording_id === activeRecId
                    ? 'border-violet-500/40 bg-violet-500/15 text-violet-200'
                    : 'border-slate-800 bg-[#111827] text-slate-400 hover:border-slate-700 hover:text-slate-200'
                }`}
              >
                {item.title}
              </button>
            ))}
          </div>
        )}
      </section>

      {/* Main Content */}
      {loading ? (
        <div className="flex items-center justify-center rounded-2xl border border-slate-800 bg-[#0b1120] p-12 text-xs text-slate-400">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          Loading AI meeting intelligence...
        </div>
      ) : !selectedRecording && !summary ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-[#0b1120]/70 p-10 text-center">
          <FileText className="mx-auto h-8 w-8 text-slate-500" />
          <p className="mt-3 text-sm font-semibold text-white">No recordings available</p>
          <p className="mt-1 text-xs text-slate-400">
            Record a meeting or upload audio/video on the Recordings page, transcribe it, then generate AI insights.
          </p>
          <Link
            to="/recordings"
            className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-500"
          >
            Go to Recordings
          </Link>
        </div>
      ) : !summary ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-[#0b1120]/70 p-10 text-center">
          <Sparkles className="mx-auto h-8 w-8 text-violet-400" />
          <p className="mt-3 text-sm font-semibold text-white">
            {selectedRecording?.transcript_status === 'completed'
              ? 'Transcript Ready for AI Analysis'
              : 'Complete Transcription First'}
          </p>
          <p className="mt-1 max-w-lg mx-auto text-xs text-slate-400">
            {selectedRecording?.transcript_status === 'completed'
              ? 'Click "Generate AI Summary" above to produce an executive summary, formal meeting minutes, key discussion points, decisions, and action items.'
              : 'This recording needs a completed speech-to-text transcript before AI summaries and action items can be generated.'}
          </p>
          {selectedRecording?.transcript_status !== 'completed' && activeRecId && (
            <Link
              to={`/transcription/${activeRecId}`}
              className="mt-4 inline-flex items-center gap-1.5 rounded-xl border border-violet-500/40 bg-violet-500/15 px-4 py-2 text-xs font-semibold text-violet-200 hover:bg-violet-500/25"
            >
              Open Transcription
            </Link>
          )}
        </div>
      ) : (
        <div className="space-y-6">
          {/* Header & Toolbar */}
          <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
            <div className="flex flex-col justify-between gap-4 border-b border-slate-800 pb-4 lg:flex-row lg:items-center">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded-full border border-violet-500/30 bg-violet-500/10 px-2.5 py-0.5 text-[11px] font-medium text-violet-300 capitalize">
                    {summary.summary_format} Format
                  </span>
                  <span className="inline-flex items-center gap-1 rounded-full border border-blue-500/30 bg-blue-500/10 px-2.5 py-0.5 text-[11px] font-medium text-blue-300">
                    <Globe className="h-3 w-3" />
                    {summary.language}
                  </span>
                  {summary.meeting_code && (
                    <span className="rounded-full border border-slate-700 bg-slate-900 px-2.5 py-0.5 font-mono text-[11px] text-slate-300">
                      {summary.meeting_code}
                    </span>
                  )}
                </div>

                {editing ? (
                  <input
                    type="text"
                    value={draftTitle}
                    onChange={(e) => setDraftTitle(e.target.value)}
                    className="mt-2 w-full max-w-lg rounded-xl border border-slate-700 bg-[#111827] px-3 py-1.5 text-lg font-bold text-white outline-none focus:border-violet-500"
                  />
                ) : (
                  <h2 className="mt-2 text-xl font-bold text-white">{summary.title}</h2>
                )}

                {summary.participants.length > 0 && (
                  <p className="mt-1 flex items-center gap-1.5 text-xs text-slate-400">
                    <Users className="h-3.5 w-3.5 text-slate-500" />
                    Participants: {summary.participants.join(', ')}
                  </p>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Compare side-by-side"
                  value={sideBySideLang}
                  disabled={loadingSideBySide}
                  onChange={(e) => {
                    const lang = e.target.value;
                    setSideBySideLang(lang);
                    if (lang) handleOpenSideBySide(lang);
                  }}
                  className="rounded-xl border border-violet-500/30 bg-violet-500/10 px-3 py-1.5 text-xs text-violet-200 outline-none"
                >
                  <option value="" disabled>
                    {loadingSideBySide ? 'Loading Side-by-Side...' : 'Side-by-Side View...'}
                  </option>
                  {languages.map((l) => (
                    <option key={l.code} value={l.code} className="bg-[#111827] text-slate-200">
                      Compare in {l.name} ({l.native_name})
                    </option>
                  ))}
                </select>

                <select
                  aria-label="Translate summary"
                  value={translateLang}
                  disabled={translating}
                  onChange={(e) => {
                    const lang = e.target.value;
                    setTranslateLang(lang);
                    if (lang) handleTranslate(lang);
                  }}
                  className="rounded-xl border border-slate-700 bg-[#111827] px-3 py-1.5 text-xs text-slate-200 outline-none"
                >
                  <option value="" disabled>
                    {translating ? 'Translating...' : 'Translate Summary...'}
                  </option>
                  {languages.map((l) => (
                    <option key={l.code} value={l.code}>
                      {l.name} ({l.native_name})
                    </option>
                  ))}
                </select>

                <button
                  type="button"
                  onClick={() => exportSummaryFile(summary.id, 'pdf')}
                  className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                >
                  <Download className="h-3.5 w-3.5" />
                  PDF
                </button>
                <button
                  type="button"
                  onClick={() => exportSummaryFile(summary.id, 'md')}
                  className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                >
                  <Download className="h-3.5 w-3.5" />
                  MD
                </button>
                <button
                  type="button"
                  onClick={() => exportSummaryFile(summary.id, 'txt')}
                  className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                >
                  <Download className="h-3.5 w-3.5" />
                  TXT
                </button>
                <button
                  type="button"
                  onClick={() =>
                    exportCompleteMeetingReport(summary.recording_id, 'pdf', summary.language)
                  }
                  className="inline-flex items-center gap-1 rounded-xl border border-blue-500/30 bg-blue-500/10 px-3 py-1.5 text-xs font-medium text-blue-200 hover:bg-blue-500/20"
                >
                  <Download className="h-3.5 w-3.5" />
                  Full Report PDF
                </button>

                {!editing ? (
                  <button
                    type="button"
                    onClick={() => setEditing(true)}
                    className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                  >
                    <Edit3 className="h-3.5 w-3.5" />
                    Edit
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      onClick={() => setEditing(false)}
                      className="rounded-xl border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
                    >
                      Cancel
                    </button>
                    <button
                      type="button"
                      disabled={savingEdit}
                      onClick={handleSaveEdits}
                      className="inline-flex items-center gap-1 rounded-xl bg-violet-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-violet-500"
                    >
                      <Check className="h-3.5 w-3.5" />
                      Save
                    </button>
                  </>
                )}

                <button
                  type="button"
                  onClick={handleDelete}
                  title="Delete summary"
                  className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            </div>

            {/* Executive Summary */}
            <div className="mt-5">
              <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
                <Languages className="h-4 w-4 text-violet-400" />
                Executive Summary
              </h3>
              {editing ? (
                <textarea
                  rows={5}
                  value={draftExecSummary}
                  onChange={(e) => setDraftExecSummary(e.target.value)}
                  className="mt-2 w-full rounded-xl border border-slate-700 bg-[#111827] p-3 text-sm text-slate-100 outline-none focus:border-violet-500"
                />
              ) : (
                <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-slate-200">
                  {summary.executive_summary}
                </p>
              )}

              {/* Short & Detailed Summary Views */}
              {!editing && (summary.short_summary || summary.detailed_summary) && (
                <div className="mt-4 grid grid-cols-1 gap-4 border-t border-slate-800 pt-4 md:grid-cols-2">
                  {summary.short_summary && (
                    <div className="rounded-xl border border-slate-800 bg-[#111827]/70 p-4">
                      <p className="text-[11px] font-semibold tracking-wider text-violet-300 uppercase">
                        Short Summary
                      </p>
                      <p className="mt-1.5 text-xs leading-relaxed text-slate-300">
                        {summary.short_summary}
                      </p>
                    </div>
                  )}
                  {summary.detailed_summary && (
                    <div className="rounded-xl border border-slate-800 bg-[#111827]/70 p-4">
                      <p className="text-[11px] font-semibold tracking-wider text-blue-300 uppercase">
                        Detailed Summary
                      </p>
                      <p className="mt-1.5 whitespace-pre-line text-xs leading-relaxed text-slate-300">
                        {summary.detailed_summary}
                      </p>
                    </div>
                  )}
                </div>
              )}
            </div>
          </section>

          {sideBySideData && (
            <section className="space-y-4 rounded-2xl border border-violet-500/30 bg-[#0b1120] p-6">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
                <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
                  <Languages className="h-4 w-4 text-violet-400" />
                  Side-by-Side Comparison ({sideBySideData.original_language?.toUpperCase()} vs{' '}
                  {sideBySideData.target_language?.toUpperCase()})
                </h3>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      exportSummaryFile(summary.id, 'pdf', sideBySideData.target_language)
                    }
                    className="inline-flex items-center gap-1 rounded-lg border border-blue-500/30 bg-blue-500/10 px-2.5 py-1 text-[11px] font-medium text-blue-200 hover:bg-blue-500/20"
                  >
                    <Download className="h-3 w-3" />
                    Export {sideBySideData.target_language?.toUpperCase()} PDF
                  </button>
                  <button
                    type="button"
                    onClick={() => setSideBySideData(null)}
                    className="rounded-lg border border-slate-700 px-2.5 py-1 text-[11px] text-slate-300 hover:bg-slate-800"
                  >
                    Close Comparison
                  </button>
                </div>
              </div>
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                <div className="space-y-3 rounded-xl border border-slate-800 bg-[#111827]/70 p-4">
                  <span className="inline-block rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] font-semibold text-slate-300 uppercase">
                    Original ({sideBySideData.original_language})
                  </span>
                  <p className="whitespace-pre-line text-xs leading-relaxed text-slate-200">
                    {sideBySideData.original?.executive_summary}
                  </p>
                  <div className="border-t border-slate-800 pt-2">
                    <p className="text-[11px] font-semibold text-slate-400">Minutes</p>
                    <p className="mt-1 whitespace-pre-wrap text-xs text-slate-300">
                      {sideBySideData.original?.meeting_minutes}
                    </p>
                  </div>
                </div>
                <div className="space-y-3 rounded-xl border border-blue-500/25 bg-blue-500/5 p-4">
                  <span className="inline-block rounded-full border border-blue-500/30 bg-blue-500/15 px-2 py-0.5 text-[10px] font-semibold text-blue-200 uppercase">
                    Translated ({sideBySideData.target_language})
                  </span>
                  <p className="whitespace-pre-line text-xs leading-relaxed text-slate-100">
                    {sideBySideData.translated?.executive_summary}
                  </p>
                  <div className="border-t border-blue-500/20 pt-2">
                    <p className="text-[11px] font-semibold text-blue-300">Minutes</p>
                    <p className="mt-1 whitespace-pre-wrap text-xs text-slate-200">
                      {sideBySideData.translated?.meeting_minutes}
                    </p>
                  </div>
                </div>
              </div>
            </section>
          )}

          {/* Discussion Points & Detected Decisions Grid */}
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            {/* Important Discussion Points */}
            <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
              <h3 className="flex items-center gap-2 text-base font-semibold text-white">
                <MessageSquareText className="h-4 w-4 text-blue-400" />
                Important Discussion Points ({summary.discussion_points.length})
              </h3>
              {summary.discussion_points.length === 0 ? (
                <p className="mt-3 text-xs text-slate-500">No discussion points recorded.</p>
              ) : (
                <div className="mt-4 space-y-3">
                  {summary.discussion_points.map((point, idx) => (
                    <div
                      key={`${point.topic}-${idx}`}
                      className="rounded-xl border border-slate-800 bg-[#111827]/70 p-4"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h4 className="text-sm font-semibold text-white">{point.topic}</h4>
                        {point.timestamp && (
                          <span className="rounded-md border border-violet-500/30 bg-violet-500/10 px-2 py-0.5 font-mono text-[10px] text-violet-300">
                            {point.timestamp}
                          </span>
                        )}
                      </div>
                      <p className="mt-1.5 text-xs leading-relaxed text-slate-300">
                        {point.details}
                      </p>
                      {point.speakers?.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {point.speakers.map((spk) => (
                            <span
                              key={spk}
                              className="rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] text-slate-400"
                            >
                              {spk}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </section>

            {/* Decision Detection & Unresolved Questions */}
            <section className="space-y-5">
              <div className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
                <h3 className="flex items-center gap-2 text-base font-semibold text-white">
                  <Gavel className="h-4 w-4 text-emerald-400" />
                  Detected Decisions ({summary.decisions.length})
                </h3>
                {summary.decisions.length === 0 ? (
                  <p className="mt-3 text-xs text-slate-500">
                    No explicit decisions were detected in this transcript.
                  </p>
                ) : (
                  <div className="mt-4 space-y-3">
                    {summary.decisions.map((dec, idx) => (
                      <div
                        key={`${dec.decision}-${idx}`}
                        className="rounded-xl border border-emerald-500/20 bg-emerald-500/5 p-4"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <p className="text-sm font-medium text-emerald-100">{dec.decision}</p>
                          {dec.timestamp && (
                            <span className="shrink-0 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] text-emerald-300">
                              {dec.timestamp}
                            </span>
                          )}
                        </div>
                        {dec.context && (
                          <p className="mt-1.5 text-xs text-slate-300">{dec.context}</p>
                        )}
                        {dec.owner && (
                          <p className="mt-2 text-[11px] font-medium text-emerald-300/90">
                            Owner: {dec.owner}
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {summary.unresolved_questions.length > 0 && (
                <div className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
                  <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
                    <HelpCircle className="h-4 w-4 text-amber-400" />
                    Open / Unresolved Questions
                  </h3>
                  <ul className="mt-3 space-y-2">
                    {summary.unresolved_questions.map((q, idx) => (
                      <li
                        key={idx}
                        className="flex items-start gap-2 rounded-xl border border-amber-500/20 bg-amber-500/5 px-3 py-2 text-xs text-amber-100"
                      >
                        <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
                        <span>{q}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {summary.follow_up_agenda?.length > 0 && (
                <div className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
                  <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
                    <Calendar className="h-4 w-4 text-blue-400" />
                    Follow-up Agenda
                  </h3>
                  <ul className="mt-3 list-disc space-y-1.5 pl-4 text-xs text-slate-300">
                    {summary.follow_up_agenda.map((item, idx) => (
                      <li key={idx}>{item}</li>
                    ))}
                  </ul>
                </div>
              )}
            </section>
          </div>

          {/* Automatic Meeting Minutes */}
          <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
            <h3 className="flex items-center gap-2 text-base font-semibold text-white">
              <ClipboardList className="h-4 w-4 text-cyan-400" />
              Meeting Minutes
            </h3>
            {editing ? (
              <textarea
                rows={10}
                value={draftMinutes}
                onChange={(e) => setDraftMinutes(e.target.value)}
                className="mt-3 w-full rounded-xl border border-slate-700 bg-[#111827] p-3 font-mono text-xs text-slate-100 outline-none focus:border-violet-500"
              />
            ) : (
              <div className="mt-3 whitespace-pre-wrap rounded-xl border border-slate-800 bg-[#111827]/70 p-4 text-xs leading-relaxed text-slate-200">
                {summary.meeting_minutes}
              </div>
            )}
          </section>

          {/* Extracted Action Items & Assignment */}
          <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="flex items-center gap-2 text-base font-semibold text-white">
                <ListChecks className="h-4 w-4 text-violet-400" />
                Extracted Action Items ({summary.action_items.length})
              </h3>
              <Link
                to="/tasks"
                className="text-xs font-semibold text-violet-400 hover:text-violet-300"
              >
                Manage All Tasks &amp; Deadlines &rarr;
              </Link>
            </div>

            {summary.action_items.length === 0 ? (
              <p className="mt-4 text-xs text-slate-500">
                No action items were extracted from this meeting.
              </p>
            ) : (
              <div className="mt-4 space-y-3">
                {summary.action_items.map((task) => (
                  <div
                    key={task.id}
                    className="rounded-xl border border-slate-800 bg-[#111827]/80 p-4"
                  >
                    <div className="flex flex-col justify-between gap-3 lg:flex-row lg:items-start">
                      <div className="space-y-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            onClick={() =>
                              handleInlineTaskUpdate(task.id, {
                                status: task.status === 'completed' ? 'pending' : 'completed',
                              })
                            }
                            className={`flex h-5 w-5 items-center justify-center rounded-md border transition ${
                              task.status === 'completed'
                                ? 'border-emerald-500 bg-emerald-500 text-white'
                                : 'border-slate-600 hover:border-violet-400'
                            }`}
                            title="Toggle completion"
                          >
                            {task.status === 'completed' && <Check className="h-3.5 w-3.5" />}
                          </button>

                          <span
                            className={`text-sm font-semibold ${
                              task.status === 'completed'
                                ? 'text-slate-500 line-through'
                                : 'text-white'
                            }`}
                          >
                            {task.title}
                          </span>

                          <span
                            className={`rounded-full border px-2 py-0.5 text-[10px] font-medium capitalize ${
                              PRIORITY_STYLES[task.priority] || PRIORITY_STYLES.medium
                            }`}
                          >
                            {task.priority}
                          </span>

                          {task.is_confirmed ? (
                            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] text-emerald-300">
                              <CheckCircle2 className="h-3 w-3" />
                              Confirmed
                            </span>
                          ) : (
                            <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[10px] text-amber-300">
                              AI Suggested
                            </span>
                          )}
                        </div>

                        {task.description && (
                          <p className="text-xs text-slate-300">{task.description}</p>
                        )}
                        {task.source_quote && (
                          <p className="text-[11px] italic text-slate-400">
                            {task.source_timestamp ? `[${task.source_timestamp}] ` : ''}
                            &ldquo;{task.source_quote}&rdquo;
                          </p>
                        )}
                      </div>

                      {/* Quick Assignee, Deadline & Confirm Controls */}
                      <div className="flex flex-wrap items-center gap-2">
                        <select
                          aria-label={`Assign ${task.title}`}
                          value={task.assignee_user_id || ''}
                          onChange={(e) => {
                            const val = e.target.value;
                            if (!val) {
                              handleInlineTaskUpdate(task.id, {
                                assignee_user_id: null,
                                assignee_name: null,
                              });
                            } else {
                              const picked = assignees.find((u) => u.id === Number(val));
                              handleInlineTaskUpdate(task.id, {
                                assignee_user_id: Number(val),
                                assignee_name: picked?.full_name || null,
                              });
                            }
                          }}
                          className="rounded-lg border border-slate-700 bg-[#0b1120] px-2.5 py-1.5 text-xs text-slate-200 outline-none"
                        >
                          <option value="">
                            {task.assignee_name ? `Speaker: ${task.assignee_name}` : 'Unassigned'}
                          </option>
                          {assignees.map((u) => (
                            <option key={u.id} value={u.id}>
                              {u.full_name}
                            </option>
                          ))}
                        </select>

                        <div className="relative flex items-center">
                          <Calendar className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-slate-500" />
                          <input
                            type="date"
                            aria-label={`Deadline for ${task.title}`}
                            value={toDateInputValue(task.due_date)}
                            onChange={(e) =>
                              handleInlineTaskUpdate(task.id, {
                                due_date: e.target.value
                                  ? `${e.target.value}T17:00:00Z`
                                  : null,
                              })
                            }
                            className="rounded-lg border border-slate-700 bg-[#0b1120] py-1.5 pr-2 pl-8 text-xs text-slate-200 outline-none"
                          />
                        </div>

                        {!task.is_confirmed && (
                          <button
                            type="button"
                            onClick={() => handleConfirmTask(task.id)}
                            className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/25"
                          >
                            <UserCheck className="h-3.5 w-3.5" />
                            Confirm
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
