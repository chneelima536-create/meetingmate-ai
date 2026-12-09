import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  CalendarCheck,
  Check,
  ClipboardList,
  Download,
  Edit3,
  FileText,
  Gavel,
  HelpCircle,
  Sparkles,
} from 'lucide-react';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import {
  exportSummaryFile,
  getSummaryByRecording,
  listSummaries,
  updateSummary,
} from '../services/summaryService';

export default function MeetingMinutes() {
  const { recordingId: paramRecId } = useParams();
  const navigate = useNavigate();
  const { showToast } = useToast();

  const [summaries, setSummaries] = useState([]);
  const [selectedRecId, setSelectedRecId] = useState(paramRecId ? Number(paramRecId) : null);
  const activeRecId = paramRecId ? Number(paramRecId) : selectedRecId;
  const [activeSummary, setActiveSummary] = useState(null);
  const [loading, setLoading] = useState(true);

  const [editing, setEditing] = useState(false);
  const [draftMinutes, setDraftMinutes] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let active = true;
    listSummaries()
      .then((list) => {
        if (!active) return;
        const rows = list || [];
        setSummaries(rows);
        if (!paramRecId && rows.length > 0) {
          setSelectedRecId((prev) => prev || rows[0].recording_id);
        }
      })
      .catch((err) => {
        if (active) showToast(extractApiError(err, 'Failed to load meeting minutes.'), 'error');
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
        setActiveSummary(data);
        setDraftMinutes(data.meeting_minutes || '');
      })
      .catch(() => {
        if (active) setActiveSummary(null);
      });
    return () => {
      active = false;
    };
  }, [activeRecId]);

  async function handleSaveMinutes() {
    if (!activeSummary) return;
    setSaving(true);
    try {
      const updated = await updateSummary(activeSummary.id, {
        meeting_minutes: draftMinutes.trim() || activeSummary.meeting_minutes,
      });
      setActiveSummary(updated);
      setEditing(false);
      showToast('Meeting minutes updated.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Could not update meeting minutes.'), 'error');
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6 sm:flex-row sm:items-center">
        <div>
          <h2 className="flex items-center gap-2 text-xl font-bold text-white">
            <ClipboardList className="h-5 w-5 text-violet-400" />
            Meeting Minutes
          </h2>
          <p className="mt-1 text-sm text-slate-400">
            Formal structured minutes, key decisions, unresolved questions, and follow-up agenda.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {summaries.length > 0 && (
            <select
              value={activeRecId || ''}
              onChange={(e) => {
                const rid = Number(e.target.value);
                setSelectedRecId(rid);
                navigate(`/minutes/${rid}`);
              }}
              className="rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-2 text-xs font-medium text-white outline-none focus:border-violet-500"
            >
              {summaries.map((s) => (
                <option key={s.id} value={s.recording_id}>
                  {s.title} ({s.language.toUpperCase()})
                </option>
              ))}
            </select>
          )}
          <Link
            to="/summaries"
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800"
          >
            <Sparkles className="h-3.5 w-3.5 text-violet-400" />
            AI Summaries
          </Link>
        </div>
      </div>

      {loading ? (
        <div className="rounded-2xl border border-slate-800 bg-[#0b1120] p-12 text-center text-sm text-slate-400">
          Loading meeting minutes...
        </div>
      ) : !activeSummary ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-[#0b1120] p-12 text-center">
          <FileText className="mx-auto h-10 w-10 text-slate-600" />
          <p className="mt-3 text-sm font-medium text-slate-300">No meeting minutes found yet.</p>
          <p className="mt-1 text-xs text-slate-400">
            Generate an AI summary from a completed transcript to create formal meeting minutes.
          </p>
          <Link
            to="/summaries"
            className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white"
          >
            Go to AI Summaries
          </Link>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="space-y-4 rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6 lg:col-span-2">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-4">
              <div>
                <h3 className="text-lg font-bold text-white">{activeSummary.title}</h3>
                <p className="mt-0.5 text-xs text-slate-400">
                  Generated {new Date(activeSummary.generated_at).toLocaleString()} · Language:{' '}
                  {activeSummary.language.toUpperCase()}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {!editing ? (
                  <button
                    type="button"
                    onClick={() => {
                      setDraftMinutes(activeSummary.meeting_minutes || '');
                      setEditing(true);
                    }}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
                  >
                    <Edit3 className="h-3.5 w-3.5" />
                    Edit Minutes
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={handleSaveMinutes}
                    disabled={saving}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
                  >
                    <Check className="h-3.5 w-3.5" />
                    {saving ? 'Saving...' : 'Save'}
                  </button>
                )}
                {['md', 'txt', 'pdf'].map((fmt) => (
                  <button
                    key={fmt}
                    type="button"
                    onClick={() => exportSummaryFile(activeSummary.id, fmt)}
                    className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-200 uppercase hover:bg-slate-800"
                  >
                    <Download className="h-3 w-3" />
                    {fmt}
                  </button>
                ))}
              </div>
            </div>

            {editing ? (
              <textarea
                rows={16}
                value={draftMinutes}
                onChange={(e) => setDraftMinutes(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#070b14] p-4 font-mono text-xs leading-relaxed text-slate-100 outline-none focus:border-violet-500"
              />
            ) : (
              <pre className="whitespace-pre-wrap font-sans text-sm leading-relaxed text-slate-200">
                {activeSummary.meeting_minutes}
              </pre>
            )}
          </div>

          <div className="space-y-4">
            <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-5">
              <h4 className="flex items-center gap-2 text-sm font-semibold text-white">
                <Gavel className="h-4 w-4 text-emerald-400" />
                Recorded Decisions ({activeSummary.decisions?.length || 0})
              </h4>
              <div className="mt-3 space-y-2.5">
                {activeSummary.decisions?.length ? (
                  activeSummary.decisions.map((d, idx) => (
                    <div
                      key={idx}
                      className="rounded-xl border border-slate-800 bg-[#0f172a]/70 p-3 text-xs"
                    >
                      <p className="font-semibold text-slate-100">{d.decision}</p>
                      {(d.owner || d.timestamp) && (
                        <p className="mt-1 text-[11px] text-slate-400">
                          {[d.owner, d.timestamp].filter(Boolean).join(' · ')}
                        </p>
                      )}
                    </div>
                  ))
                ) : (
                  <p className="text-xs text-slate-500">No explicit decisions recorded.</p>
                )}
              </div>
            </section>

            <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-5">
              <h4 className="flex items-center gap-2 text-sm font-semibold text-white">
                <CalendarCheck className="h-4 w-4 text-blue-400" />
                Follow-up Agenda ({activeSummary.follow_up_agenda?.length || 0})
              </h4>
              <ul className="mt-3 list-disc space-y-1.5 pl-4 text-xs text-slate-300">
                {activeSummary.follow_up_agenda?.length ? (
                  activeSummary.follow_up_agenda.map((item, idx) => <li key={idx}>{item}</li>)
                ) : (
                  <li className="list-none text-slate-500">No follow-up agenda items.</li>
                )}
              </ul>
            </section>

            <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-5">
              <h4 className="flex items-center gap-2 text-sm font-semibold text-white">
                <HelpCircle className="h-4 w-4 text-amber-400" />
                Unresolved Questions ({activeSummary.unresolved_questions?.length || 0})
              </h4>
              <ul className="mt-3 list-disc space-y-1.5 pl-4 text-xs text-slate-300">
                {activeSummary.unresolved_questions?.length ? (
                  activeSummary.unresolved_questions.map((q, idx) => <li key={idx}>{q}</li>)
                ) : (
                  <li className="list-none text-slate-500">No open questions flagged.</li>
                )}
              </ul>
            </section>
          </div>
        </div>
      )}
    </div>
  );
}
