import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  AlertOctagon,
  CheckCircle2,
  Clock,
  Download,
  FileAudio,
  Languages,
  Loader2,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  XCircle,
} from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import {
  analyzeRecordingIssues,
  deleteIssue,
  exportIssueReportFile,
  getRecordingIssueReport,
  listIssues,
  updateIssueStatus,
} from '../services/issueService';
import { listRecordings, startTranscription } from '../services/recordingService';
import { translateRecordingIssues } from '../services/translationService';
import { getMeetingAnalytics, listMeetings } from '../services/meetingService';

const SEVERITY_BADGES = {
  critical: 'border-rose-500/60 bg-rose-500/25 text-rose-200',
  high: 'border-orange-500/50 bg-orange-500/20 text-orange-200',
  medium: 'border-amber-500/40 bg-amber-500/15 text-amber-200',
  low: 'border-slate-600 bg-slate-800 text-slate-300',
};

const CATEGORY_LABELS = {
  off_topic: 'Off-Topic',
  spam_repetition: 'Spam / Repetition',
  inappropriate_language: 'Unwanted Language',
  suspicious_pattern: 'Suspicious Pattern',
  contradiction: 'Contradiction',
  unresolved_question: 'Unresolved Question',
  risk: 'Meeting Risk',
  recording_interruption: 'Recording Error',
  transcription_failure: 'Transcription Failure',
  missing_audio: 'Missing Audio',
  low_audio_quality: 'Audio / Speaker Quality',
};

const RETRY_CATEGORIES = new Set([
  'transcription_failure',
  'missing_audio',
  'low_audio_quality',
]);

export default function Issues() {
  const { recordingId: paramRecId } = useParams();
  const navigate = useNavigate();
  const { user, languages } = useAuth();
  const { showToast } = useToast();

  const [recordings, setRecordings] = useState([]);
  const [meetingsList, setMeetingsList] = useState([]);
  const [selectedMeetingCode, setSelectedMeetingCode] = useState('');
  const [meetingAnalytics, setMeetingAnalytics] = useState(null);
  const [selectedRecId, setSelectedRecId] = useState(null);
  const activeRecId = paramRecId ? Number(paramRecId) : selectedRecId;

  const [report, setReport] = useState(null);
  const [allIssues, setAllIssues] = useState([]);
  const [loading, setLoading] = useState(true);
  const [analyzing, setAnalyzing] = useState(false);

  // Scan configuration
  const [sensitivity, setSensitivity] = useState(
    user?.preferences?.issue_sensitivity || 'medium'
  );
  const [customTermsInput, setCustomTermsInput] = useState(
    user?.preferences?.custom_flagged_terms || ''
  );

  // Filters
  const [statusFilter, setStatusFilter] = useState('all'); // 'all' | 'open' | 'resolved' | 'dismissed'
  const [severityFilter, setSeverityFilter] = useState('all');
  const [categoryFilter, setCategoryFilter] = useState('all');
  const [search, setSearch] = useState('');

  // Reviewer note input per issue
  const [noteByIssue, setNoteByIssue] = useState({});
  const [retryingRecId, setRetryingRecId] = useState(null);
  const [translatedReport, setTranslatedReport] = useState(null);
  const [translatingReport, setTranslatingReport] = useState(false);

  useEffect(() => {
    let active = true;
    Promise.all([listRecordings(), listIssues(), listMeetings()])
      .then(([recs, issueList, mtgs]) => {
        if (!active) return;
        const safeRecs = recs || [];
        const safeMtgs = mtgs || [];
        setRecordings(safeRecs);
        setAllIssues(issueList || []);
        setMeetingsList(safeMtgs);
        if (safeMtgs.length > 0) {
          setSelectedMeetingCode((prev) => prev || safeMtgs[0].meeting_code);
        }
        if (!paramRecId && safeRecs.length > 0) {
          setSelectedRecId((prev) => prev || safeRecs[0].id);
        }
      })
      .catch((err) => {
        if (active) showToast(extractApiError(err, 'Failed to load recordings and issues.'), 'error');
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
    getRecordingIssueReport(activeRecId)
      .then((data) => {
        if (active) setReport(data);
      })
      .catch(() => {
        if (active) setReport(null);
      });
    return () => {
      active = false;
    };
  }, [activeRecId]);

  useEffect(() => {
    if (!selectedMeetingCode) {
      return;
    }
    let active = true;
    getMeetingAnalytics(selectedMeetingCode)
      .then((data) => {
        if (active) setMeetingAnalytics(data);
      })
      .catch(() => {
        if (active) setMeetingAnalytics(null);
      });
    return () => {
      active = false;
    };
  }, [selectedMeetingCode]);

  const activeAnalytics = selectedMeetingCode && meetingAnalytics?.meeting_code === selectedMeetingCode ? meetingAnalytics : null;

  const activeReport = activeRecId && report?.recording_id === activeRecId ? report : null;

  const displayedSourceIssues = useMemo(() => {
    if (activeReport) {
      return activeReport.issues || [];
    }
    return allIssues;
  }, [activeReport, allIssues]);

  const filteredIssues = useMemo(() => {
    const q = search.trim().toLowerCase();
    return displayedSourceIssues.filter((item) => {
      if (statusFilter !== 'all' && item.status !== statusFilter) return false;
      if (severityFilter !== 'all' && item.severity !== severityFilter) return false;
      if (categoryFilter !== 'all' && item.category !== categoryFilter) return false;
      if (q) {
        const hay = `${item.title} ${item.explanation} ${item.evidence_quote || ''} ${item.speaker_label || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [displayedSourceIssues, statusFilter, severityFilter, categoryFilter, search]);

  const kpis = useMemo(() => {
    const open = displayedSourceIssues.filter((i) => i.status === 'open').length;
    const criticalHigh = displayedSourceIssues.filter(
      (i) => i.status === 'open' && (i.severity === 'critical' || i.severity === 'high')
    ).length;
    const resolved = displayedSourceIssues.filter((i) => i.status === 'resolved').length;
    const dismissed = displayedSourceIssues.filter((i) => i.status === 'dismissed').length;
    return { open, criticalHigh, resolved, dismissed };
  }, [displayedSourceIssues]);

  async function handleRunAnalysis() {
    if (!activeRecId) {
      showToast('Select a recording first to run issue detection.', 'error');
      return;
    }
    setAnalyzing(true);
    try {
      const terms = customTermsInput
        .split(',')
        .map((t) => t.trim())
        .filter(Boolean);
      const result = await analyzeRecordingIssues(activeRecId, {
        sensitivity,
        custom_terms: terms.length > 0 ? terms : null,
        preserve_reviewed: true,
      });
      setReport(result);
      const updatedAll = await listIssues();
      setAllIssues(updatedAll);
      showToast(
        result.ai_note ||
          `Scan complete: ${result.open_count} open issue(s) identified (${result.high_severity_count} high/critical).`,
        result.high_severity_count > 0 ? 'info' : 'success'
      );
    } catch (err) {
      showToast(extractApiError(err, 'Failed to run meeting issue analysis.'), 'error');
    } finally {
      setAnalyzing(false);
    }
  }

  async function handleUpdateStatus(issueId, nextStatus) {
    try {
      const note = noteByIssue[issueId];
      const updated = await updateIssueStatus(issueId, {
        status: nextStatus,
        ...(note !== undefined ? { resolution_note: note } : {}),
      });
      setReport((prev) =>
        prev
          ? {
              ...prev,
              issues: prev.issues.map((i) => (i.id === issueId ? updated : i)),
            }
          : prev
      );
      setAllIssues((prev) => prev.map((i) => (i.id === issueId ? updated : i)));
      showToast(
        nextStatus === 'resolved'
          ? 'Issue marked as reviewed / resolved.'
          : nextStatus === 'dismissed'
            ? 'False positive dismissed.'
            : 'Issue reopened.',
        'success'
      );
    } catch (err) {
      showToast(extractApiError(err, 'Failed to update issue status.'), 'error');
    }
  }

  async function handleDelete(issueId) {
    try {
      await deleteIssue(issueId);
      setReport((prev) =>
        prev
          ? { ...prev, issues: prev.issues.filter((i) => i.id !== issueId) }
          : prev
      );
      setAllIssues((prev) => prev.filter((i) => i.id !== issueId));
      showToast('Issue removed.', 'info');
    } catch (err) {
      showToast(extractApiError(err, 'Could not delete issue.'), 'error');
    }
  }

  async function handleRetryTranscription(recId) {
    if (!recId) return;
    setRetryingRecId(recId);
    try {
      await startTranscription(recId, {
        language: user?.preferences?.meeting_speech_language || 'auto',
      });
      showToast('Transcription retry queued in the background.', 'success');
      navigate(`/transcription/${recId}`);
    } catch (err) {
      showToast(extractApiError(err, 'Could not retry transcription.'), 'error');
    } finally {
      setRetryingRecId(null);
    }
  }

  async function handleTranslateReport(targetLang) {
    if (!activeRecId || !targetLang) return;
    setTranslatingReport(true);
    try {
      const res = await translateRecordingIssues(activeRecId, targetLang);
      const mapById = {};
      for (const item of res.payload?.issues || []) {
        if (item?.id != null) mapById[item.id] = item;
      }
      setTranslatedReport({ target_language: res.target_language, byId: mapById });
      showToast(`Issue report translated to ${targetLang.toUpperCase()}.`, 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Issue report translation failed.'), 'error');
    } finally {
      setTranslatingReport(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* Meeting Analytics Overview */}
      <section className="space-y-4 rounded-2xl border border-slate-800/80 bg-[#0b1120] p-5">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
          <div>
            <h2 className="text-base font-bold text-white">Meeting Analytics &amp; Moderation</h2>
            <p className="text-xs text-slate-400">
              Duration, participant attendance, speaking time, quality issues, and chat moderation.
            </p>
          </div>
          {meetingsList.length > 0 && (
            <select
              value={selectedMeetingCode}
              onChange={(e) => setSelectedMeetingCode(e.target.value)}
              className="rounded-xl border border-slate-800 bg-[#070b14] px-3 py-2 text-xs text-white outline-none focus:border-violet-500"
            >
              {meetingsList.map((m) => (
                <option key={m.id} value={m.meeting_code}>
                  {m.title} ({m.meeting_code})
                </option>
              ))}
            </select>
          )}
        </div>

        {activeAnalytics && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
              <div className="rounded-xl border border-slate-800 bg-[#0f172a]/70 p-3">
                <p className="text-[11px] text-slate-400">Duration</p>
                <p className="mt-1 text-base font-bold text-white">
                  {activeAnalytics.duration_formatted}
                </p>
              </div>
              <div className="rounded-xl border border-slate-800 bg-[#0f172a]/70 p-3">
                <p className="text-[11px] text-slate-400">Attendance</p>
                <p className="mt-1 text-base font-bold text-white">
                  {activeAnalytics.admitted_participants}/{activeAnalytics.total_participants}
                </p>
              </div>
              <div className="rounded-xl border border-slate-800 bg-[#0f172a]/70 p-3">
                <p className="text-[11px] text-slate-400">Silence Gaps</p>
                <p className="mt-1 text-base font-bold text-white">
                  {activeAnalytics.silence_gaps_count}
                </p>
              </div>
              <div className="rounded-xl border border-slate-800 bg-[#0f172a]/70 p-3">
                <p className="text-[11px] text-slate-400">Audio / Conn Issues</p>
                <p className="mt-1 text-base font-bold text-white">
                  {activeAnalytics.audio_quality_issues_count + activeAnalytics.connection_issues_count}
                </p>
              </div>
              <div className="rounded-xl border border-slate-800 bg-[#0f172a]/70 p-3">
                <p className="text-[11px] text-slate-400">Repeated / Spam</p>
                <p className="mt-1 text-base font-bold text-white">
                  {activeAnalytics.repeated_discussion_count}
                </p>
              </div>
              <div className="rounded-xl border border-slate-800 bg-[#0f172a]/70 p-3">
                <p className="text-[11px] text-slate-400">Open Questions</p>
                <p className="mt-1 text-base font-bold text-white">
                  {activeAnalytics.unresolved_questions_count}
                </p>
              </div>
            </div>

            {activeAnalytics.speaking_time?.length > 0 && (
              <div className="rounded-xl border border-slate-800 bg-[#070b14] p-4">
                <p className="text-xs font-semibold text-slate-300">Speaking Time Breakdown</p>
                <div className="mt-2.5 space-y-2">
                  {activeAnalytics.speaking_time.map((spk) => (
                    <div key={spk.speaker_label} className="space-y-1 text-xs">
                      <div className="flex justify-between text-slate-300">
                        <span>{spk.speaker_label}</span>
                        <span>
                          {spk.duration_seconds}s ({spk.share_percent}%)
                        </span>
                      </div>
                      <div className="h-1.5 overflow-hidden rounded-full bg-slate-800">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-violet-500 to-blue-500"
                          style={{ width: `${Math.min(100, spk.share_percent)}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {/* Header & Scan Controls */}
      <section className="space-y-4 rounded-2xl border border-slate-800/80 bg-[#0b1120] p-5">
        <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-center">
          <div>
            <div className="inline-flex items-center gap-1.5 rounded-full border border-violet-500/30 bg-violet-500/10 px-2.5 py-0.5 text-[11px] font-medium text-violet-300">
              <ShieldAlert className="h-3 w-3" />
              Phase 8 · AI Issue &amp; Content Monitoring
            </div>
            <h2 className="mt-2 text-lg font-bold text-white">
              Meeting Issue Detection &amp; Quality Reports
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Monitor unwanted content, suspicious patterns, recording errors, and transcription
              quality with timestamped evidence. Legitimate conversation is always preserved.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {activeRecId && (
              <>
                <select
                  aria-label="Translate issue report"
                  defaultValue=""
                  disabled={translatingReport}
                  onChange={(e) => {
                    if (e.target.value) handleTranslateReport(e.target.value);
                    e.target.value = '';
                  }}
                  className="rounded-xl border border-slate-700 bg-[#111827] px-3 py-2 text-xs text-slate-200 outline-none"
                >
                  <option value="" disabled>
                    {translatingReport ? 'Translating...' : 'Translate Report...'}
                  </option>
                  {languages.map((lang) => (
                    <option key={lang.code} value={lang.code}>
                      {lang.name} ({lang.native_name})
                    </option>
                  ))}
                </select>
                {translatedReport && (
                  <button
                    type="button"
                    onClick={() => setTranslatedReport(null)}
                    className="inline-flex items-center gap-1 rounded-xl border border-blue-500/30 bg-blue-500/10 px-2.5 py-2 text-xs font-medium text-blue-200 hover:bg-blue-500/20"
                  >
                    <Languages className="h-3.5 w-3.5" />
                    Show Original
                  </button>
                )}
                <button
                  type="button"
                  onClick={() =>
                    exportIssueReportFile(activeRecId, 'pdf', translatedReport?.target_language || null)
                  }
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
                >
                  <Download className="h-3.5 w-3.5" />
                  PDF
                </button>
                <button
                  type="button"
                  onClick={() =>
                    exportIssueReportFile(activeRecId, 'md', translatedReport?.target_language || null)
                  }
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
                >
                  <Download className="h-3.5 w-3.5" />
                  MD
                </button>
                <button
                  type="button"
                  onClick={() =>
                    exportIssueReportFile(activeRecId, 'txt', translatedReport?.target_language || null)
                  }
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
                >
                  <Download className="h-3.5 w-3.5" />
                  TXT
                </button>
                <button
                  type="button"
                  onClick={() =>
                    exportIssueReportFile(activeRecId, 'json', translatedReport?.target_language || null)
                  }
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
                >
                  <Download className="h-3.5 w-3.5" />
                  JSON
                </button>
              </>
            )}

            <button
              type="button"
              onClick={handleRunAnalysis}
              disabled={analyzing || !activeRecId}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white shadow-lg shadow-violet-600/20 hover:brightness-110 disabled:opacity-50"
            >
              {analyzing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" />
              )}
              {analyzing ? 'Scanning Recording...' : 'Run Issue Detection'}
            </button>
          </div>
        </div>

        {/* Recording Selector, Sensitivity, Custom Flagged Rules */}
        <div className="grid grid-cols-1 gap-3 border-t border-slate-800 pt-4 md:grid-cols-3">
          <div>
            <label htmlFor="issue-rec" className="mb-1 block text-[11px] font-medium text-slate-400">
              Recording Scope
            </label>
            <select
              id="issue-rec"
              value={activeRecId || ''}
              onChange={(e) => {
                const val = e.target.value ? Number(e.target.value) : null;
                setSelectedRecId(val);
                if (val) navigate(`/issues/${val}`);
                else navigate('/issues');
              }}
              className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none focus:border-violet-500"
            >
              <option value="">All Workspace Recordings</option>
              {recordings.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.title} ({r.status})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="issue-sens" className="mb-1 block text-[11px] font-medium text-slate-400">
              Detection Sensitivity
            </label>
            <select
              id="issue-sens"
              value={sensitivity}
              onChange={(e) => setSensitivity(e.target.value)}
              className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none focus:border-violet-500"
            >
              <option value="low">Low (Critical &amp; high-confidence only)</option>
              <option value="medium">Medium (Balanced monitoring)</option>
              <option value="high">High (Strict quality &amp; content rules)</option>
            </select>
          </div>

          <div>
            <label htmlFor="issue-terms" className="mb-1 block text-[11px] font-medium text-slate-400">
              Custom Flagged Terms (comma-separated)
            </label>
            <input
              id="issue-terms"
              type="text"
              value={customTermsInput}
              onChange={(e) => setCustomTermsInput(e.target.value)}
              placeholder="e.g., confidential, leaked password, off-record"
              className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white placeholder-slate-500 outline-none focus:border-violet-500"
            />
          </div>
        </div>

        {report?.ai_note && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200">
            {report.ai_note}
          </div>
        )}
      </section>

      {/* KPI Strip */}
      <section className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-4">
          <p className="text-xs text-slate-400">Open Issues</p>
          <p className="mt-1.5 text-2xl font-bold text-white">{kpis.open}</p>
        </div>
        <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-4">
          <p className="text-xs text-slate-400">Critical / High Alerts</p>
          <p className="mt-1.5 text-2xl font-bold text-rose-400">{kpis.criticalHigh}</p>
        </div>
        <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-4">
          <p className="text-xs text-slate-400">Reviewed / Resolved</p>
          <p className="mt-1.5 text-2xl font-bold text-emerald-400">{kpis.resolved}</p>
        </div>
        <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-4">
          <p className="text-xs text-slate-400">Dismissed False Positives</p>
          <p className="mt-1.5 text-2xl font-bold text-slate-300">{kpis.dismissed}</p>
        </div>
      </section>

      {/* Filter Toolbar */}
      <section className="flex flex-wrap items-center gap-3 rounded-2xl border border-slate-800/80 bg-[#0b1120] p-4">
        <div className="relative flex-1 min-w-52">
          <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search issue titles, explanations, quotes, speakers..."
            className="w-full rounded-xl border border-slate-800 bg-[#111827] py-2 pr-3 pl-9 text-xs text-white placeholder-slate-500 outline-none focus:border-violet-500"
          />
        </div>

        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none"
        >
          <option value="all">All Statuses</option>
          <option value="open">Open</option>
          <option value="resolved">Reviewed / Resolved</option>
          <option value="dismissed">Dismissed</option>
        </select>

        <select
          aria-label="Filter by severity"
          value={severityFilter}
          onChange={(e) => setSeverityFilter(e.target.value)}
          className="rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none"
        >
          <option value="all">All Severities</option>
          <option value="critical">Critical</option>
          <option value="high">High</option>
          <option value="medium">Medium</option>
          <option value="low">Low</option>
        </select>

        <select
          aria-label="Filter by category"
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
          className="rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none"
        >
          <option value="all">All Categories</option>
          {Object.entries(CATEGORY_LABELS).map(([k, label]) => (
            <option key={k} value={k}>
              {label}
            </option>
          ))}
        </select>
      </section>

      {/* Issues List */}
      <section className="space-y-3">
        {loading ? (
          <div className="flex items-center justify-center rounded-2xl border border-slate-800 bg-[#0b1120] p-12 text-xs text-slate-400">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            Loading meeting issue reports...
          </div>
        ) : filteredIssues.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-800 bg-[#0b1120]/70 p-10 text-center">
            <ShieldCheck className="mx-auto h-8 w-8 text-emerald-400" />
            <p className="mt-3 text-sm font-semibold text-white">No issues match the current filters</p>
            <p className="mt-1 text-xs text-slate-400">
              Select a recording and click Run Issue Detection to scan transcripts and media quality.
            </p>
          </div>
        ) : (
          filteredIssues.map((issue) => (
            <div
              key={issue.id}
              className={`rounded-2xl border p-5 transition ${
                issue.status === 'open' && (issue.severity === 'critical' || issue.severity === 'high')
                  ? 'border-rose-500/40 bg-rose-500/5'
                  : 'border-slate-800/90 bg-[#0b1120]'
              }`}
            >
              <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-start">
                <div className="min-w-0 flex-1 space-y-2.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[10px] font-semibold uppercase ${
                        SEVERITY_BADGES[issue.severity] || SEVERITY_BADGES.medium
                      }`}
                    >
                      <AlertOctagon className="h-3 w-3" />
                      {issue.severity}
                    </span>

                    <span className="rounded-full border border-violet-500/30 bg-violet-500/10 px-2.5 py-0.5 text-[10px] font-medium text-violet-300">
                      {CATEGORY_LABELS[issue.category] || issue.category}
                    </span>

                    <span className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-slate-300">
                      <Clock className="h-3 w-3" />
                      {issue.timestamp || '00:00'}
                    </span>

                    {issue.speaker_label && (
                      <span className="rounded-full border border-blue-500/30 bg-blue-500/10 px-2 py-0.5 text-[10px] text-blue-300">
                        Speaker: {issue.speaker_label}
                      </span>
                    )}

                    <span className="rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] text-slate-400 uppercase">
                      {issue.detection_source}
                    </span>

                    {issue.status !== 'open' && (
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold capitalize ${
                          issue.status === 'resolved'
                            ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
                            : 'border-slate-600 bg-slate-800 text-slate-400'
                        }`}
                      >
                        {issue.status === 'resolved' ? 'Reviewed / Resolved' : 'Dismissed'}
                      </span>
                    )}
                  </div>

                  <h3 className="text-sm font-semibold text-white">
                    {translatedReport?.byId?.[issue.id]?.title || issue.title}
                  </h3>
                  <p className="text-xs leading-relaxed text-slate-300">
                    {translatedReport?.byId?.[issue.id]?.explanation || issue.explanation}
                  </p>

                  {issue.evidence_quote && (
                    <div className="rounded-xl border border-slate-800 bg-[#111827]/70 px-3.5 py-2.5 text-xs text-slate-300">
                      <span className="font-semibold text-slate-400">Evidence: </span>
                      &ldquo;
                      {translatedReport?.byId?.[issue.id]?.evidence_quote || issue.evidence_quote}
                      &rdquo;
                    </div>
                  )}

                  {issue.resolution_note && (
                    <p className="text-[11px] text-emerald-300/90">
                      Reviewer note ({issue.resolved_by_name || 'Reviewer'}): {issue.resolution_note}
                    </p>
                  )}

                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    {issue.recording_id && (
                      <Link
                        to={
                          issue.segment_id
                            ? `/transcription/${issue.recording_id}?segment=${issue.segment_id}`
                            : `/transcription/${issue.recording_id}`
                        }
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:border-blue-500/40 hover:text-white"
                      >
                        <FileAudio className="h-3 w-3 text-blue-400" />
                        View Transcript Section
                      </Link>
                    )}

                    {issue.recording_id && RETRY_CATEGORIES.has(issue.category) && (
                      <button
                        type="button"
                        disabled={retryingRecId === issue.recording_id}
                        onClick={() => handleRetryTranscription(issue.recording_id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/15 px-2.5 py-1 text-[11px] font-medium text-amber-200 hover:bg-amber-500/25 disabled:opacity-50"
                      >
                        <RefreshCw
                          className={`h-3 w-3 ${retryingRecId === issue.recording_id ? 'animate-spin' : ''}`}
                        />
                        Retry Transcription
                      </button>
                    )}
                  </div>
                </div>

                {/* Review Actions & Notes */}
                <div className="flex w-full flex-col gap-2 lg:w-64">
                  <input
                    type="text"
                    value={noteByIssue[issue.id] ?? issue.resolution_note ?? ''}
                    onChange={(e) =>
                      setNoteByIssue((prev) => ({ ...prev, [issue.id]: e.target.value }))
                    }
                    placeholder="Add reviewer note..."
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-1.5 text-xs text-white placeholder-slate-500 outline-none focus:border-violet-500"
                  />

                  <div className="flex flex-wrap items-center gap-1.5">
                    {issue.status !== 'resolved' && (
                      <button
                        type="button"
                        onClick={() => handleUpdateStatus(issue.id, 'resolved')}
                        className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-1.5 text-[11px] font-semibold text-emerald-200 hover:bg-emerald-500/25"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Mark Reviewed
                      </button>
                    )}

                    {issue.status !== 'dismissed' && (
                      <button
                        type="button"
                        onClick={() => handleUpdateStatus(issue.id, 'dismissed')}
                        className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-[11px] font-semibold text-slate-300 hover:bg-slate-800"
                      >
                        <XCircle className="h-3.5 w-3.5" />
                        Dismiss
                      </button>
                    )}

                    {issue.status !== 'open' && (
                      <button
                        type="button"
                        onClick={() => handleUpdateStatus(issue.id, 'open')}
                        className="inline-flex items-center gap-1 rounded-lg border border-violet-500/30 bg-violet-500/15 px-2.5 py-1.5 text-[11px] font-semibold text-violet-200 hover:bg-violet-500/25"
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        Reopen
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => handleDelete(issue.id)}
                      title="Delete issue"
                      className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            </div>
          ))
        )}
      </section>
    </div>
  );
}
