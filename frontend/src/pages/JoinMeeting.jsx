import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowRight, KeyRound, Video } from 'lucide-react';
import { useToast } from '../hooks/useToast';
import { listMeetings, parseMeetingInput } from '../services/meetingService';

export default function JoinMeeting() {
  const { showToast } = useToast();
  const navigate = useNavigate();

  const [joinInput, setJoinInput] = useState('');
  const [recentRooms, setRecentRooms] = useState([]);

  useEffect(() => {
    listMeetings()
      .then((list) => {
        setRecentRooms((list || []).filter((m) => m.status !== 'completed').slice(0, 6));
      })
      .catch(() => {});
  }, []);

  function handleJoin(event) {
    event.preventDefault();
    const { meetingCode, inviteToken } = parseMeetingInput(joinInput);
    if (!/^mm-[a-z0-9]{4}-[a-z0-9]{4}$/.test(meetingCode)) {
      showToast('Enter a valid Meeting ID (mm-xxxx-xxxx) or invitation URL.', 'error');
      return;
    }
    const target = inviteToken
      ? `/meeting/${meetingCode}?invite=${encodeURIComponent(inviteToken)}`
      : `/meeting/${meetingCode}`;
    navigate(target);
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <form
        onSubmit={handleJoin}
        className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6 sm:p-8"
      >
        <div className="flex items-center gap-2 text-violet-400">
          <KeyRound className="h-5 w-5" />
          <span className="text-xs font-semibold tracking-wider uppercase">Join Video Room</span>
        </div>
        <h2 className="mt-2 text-xl font-bold text-white">Join a Meeting</h2>
        <p className="mt-1 text-sm text-slate-400">
          Paste a MeetMind Meeting ID (for example <code className="text-slate-200">mm-abcd-1234</code>) or full invite link.
        </p>

        <div className="mt-5 flex flex-col gap-3 sm:flex-row">
          <input
            type="text"
            required
            value={joinInput}
            onChange={(e) => setJoinInput(e.target.value)}
            placeholder="mm-xxxx-xxxx or https://.../meetings/join/mm-xxxx-xxxx?invite=..."
            className="flex-1 rounded-xl border border-slate-800 bg-[#070b14] px-4 py-3 text-sm text-white outline-none focus:border-violet-500"
          />
          <button
            type="submit"
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-6 py-3 text-sm font-semibold text-white shadow-lg shadow-violet-600/20 hover:brightness-110"
          >
            Join Room
            <ArrowRight className="h-4 w-4" />
          </button>
        </div>
      </form>

      {recentRooms.length > 0 && (
        <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
          <h3 className="text-base font-semibold text-white">Your Active &amp; Scheduled Rooms</h3>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {recentRooms.map((m) => (
              <div
                key={m.id}
                className="flex items-center justify-between gap-3 rounded-xl border border-slate-800 bg-[#0f172a]/70 p-4"
              >
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold text-white">{m.title}</p>
                  <p className="font-mono text-xs text-slate-400">{m.meeting_code}</p>
                </div>
                <Link
                  to={`/meeting/${m.meeting_code}`}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-violet-500/30 bg-violet-500/10 px-3 py-1.5 text-xs font-semibold text-violet-300 hover:bg-violet-500/20"
                >
                  <Video className="h-3.5 w-3.5" />
                  Join
                </Link>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
