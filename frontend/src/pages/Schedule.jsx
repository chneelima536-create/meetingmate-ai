import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Calendar, Clock, Copy, Play, Plus, RefreshCw, Video } from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import { listMeetings, startMeeting } from '../services/meetingService';

export default function Schedule() {
  const { user } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();

  const [meetings, setMeetings] = useState([]);
  const [loading, setLoading] = useState(true);

  const loadMeetings = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listMeetings();
      setMeetings(data || []);
    } catch (err) {
      showToast(extractApiError(err, 'Unable to load scheduled meetings.'), 'error');
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    let active = true;
    listMeetings()
      .then((data) => {
        if (active) setMeetings(data || []);
      })
      .catch((err) => {
        if (active) showToast(extractApiError(err, 'Unable to load scheduled meetings.'), 'error');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [showToast]);

  const upcoming = useMemo(() => {
    return meetings
      .filter((m) => m.status === 'scheduled' || m.status === 'active')
      .sort((a, b) => {
        const ta = new Date(a.scheduled_at || a.created_at).getTime();
        const tb = new Date(b.scheduled_at || b.created_at).getTime();
        return ta - tb;
      });
  }, [meetings]);

  const past = useMemo(
    () => meetings.filter((m) => m.status === 'completed').slice(0, 10),
    [meetings]
  );

  async function handleStart(code) {
    try {
      await startMeeting(code);
      navigate(`/meeting/${code}`);
    } catch (err) {
      showToast(extractApiError(err, 'Could not start meeting.'), 'error');
    }
  }

  function handleCopyInvite(link) {
    if (!link) return;
    navigator.clipboard?.writeText(link);
    showToast('Invitation link copied.', 'success');
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6 sm:flex-row sm:items-center">
        <div>
          <h2 className="text-xl font-bold text-white">Meeting Schedule</h2>
          <p className="mt-1 text-sm text-slate-400">
            Upcoming, live, and recently completed meetings across your workspace.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={loadMeetings}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
          <Link
            to="/meetings/create"
            className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white shadow-lg shadow-violet-600/20 hover:brightness-110"
          >
            <Plus className="h-3.5 w-3.5" />
            Schedule Meeting
          </Link>
        </div>
      </div>

      <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
        <h3 className="flex items-center gap-2 text-base font-semibold text-white">
          <Calendar className="h-4 w-4 text-violet-400" />
          Upcoming &amp; Live ({upcoming.length})
        </h3>

        {loading ? (
          <p className="py-8 text-center text-sm text-slate-400">Loading schedule...</p>
        ) : upcoming.length === 0 ? (
          <div className="mt-4 rounded-xl border border-dashed border-slate-800 bg-[#070b14] p-8 text-center">
            <p className="text-sm text-slate-400">No upcoming or active meetings scheduled.</p>
            <Link
              to="/meetings/create"
              className="mt-3 inline-flex items-center gap-1.5 text-xs font-semibold text-violet-400 hover:text-violet-300"
            >
              <Plus className="h-3.5 w-3.5" />
              Schedule your next meeting
            </Link>
          </div>
        ) : (
          <div className="mt-4 space-y-3">
            {upcoming.map((m) => {
              const isHost = m.host_id === user?.id;
              return (
                <div
                  key={m.id}
                  className="flex flex-col justify-between gap-4 rounded-xl border border-slate-800 bg-[#0f172a]/70 p-4 sm:flex-row sm:items-center"
                >
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                          m.status === 'active'
                            ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                            : 'border-blue-500/30 bg-blue-500/10 text-blue-300'
                        }`}
                      >
                        {m.status}
                      </span>
                      <span className="font-mono text-xs text-slate-400">{m.meeting_code}</span>
                      <span className="text-xs text-slate-500">Host: {m.host_name}</span>
                    </div>
                    <h4 className="mt-1.5 text-sm font-semibold text-white">{m.title}</h4>
                    <p className="mt-1 flex items-center gap-1.5 text-xs text-slate-400">
                      <Clock className="h-3.5 w-3.5 text-slate-500" />
                      {m.scheduled_at
                        ? new Date(m.scheduled_at).toLocaleString()
                        : 'Instant / Unscheduled'}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {m.invite_link && (
                      <button
                        type="button"
                        onClick={() => handleCopyInvite(m.invite_link)}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
                      >
                        <Copy className="h-3.5 w-3.5" />
                        Copy Invite
                      </button>
                    )}
                    {isHost && m.status === 'scheduled' ? (
                      <button
                        type="button"
                        onClick={() => handleStart(m.meeting_code)}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white hover:brightness-110"
                      >
                        <Play className="h-3.5 w-3.5" />
                        Start
                      </button>
                    ) : (
                      <Link
                        to={`/meeting/${m.meeting_code}`}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white hover:brightness-110"
                      >
                        <Video className="h-3.5 w-3.5" />
                        Join Room
                      </Link>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {past.length > 0 && (
        <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
          <h3 className="text-base font-semibold text-white">Recently Completed</h3>
          <div className="mt-4 divide-y divide-slate-800/80">
            {past.map((m) => (
              <div key={m.id} className="flex items-center justify-between py-3 text-sm">
                <div>
                  <p className="font-medium text-slate-200">{m.title}</p>
                  <p className="text-xs text-slate-400">
                    {m.meeting_code} · Ended{' '}
                    {m.ended_at ? new Date(m.ended_at).toLocaleString() : '—'}
                  </p>
                </div>
                <Link
                  to="/summaries"
                  className="text-xs font-medium text-violet-400 hover:text-violet-300"
                >
                  View Insights →
                </Link>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
