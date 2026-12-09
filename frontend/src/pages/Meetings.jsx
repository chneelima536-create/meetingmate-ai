import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Calendar,
  Clock,
  Copy,
  Globe,
  Lock,
  Play,
  Plus,
  Search,
  Sparkles,
  Users,
  Video,
  X,
} from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import {
  createMeeting,
  endMeeting,
  listMeetings,
  parseMeetingInput,
  startMeeting,
  updateMeetingLanguage,
} from '../services/meetingService';
import { getCopy } from '../utils/i18n';

const STATUS_BADGE = {
  active: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300',
  scheduled: 'border-blue-500/30 bg-blue-500/10 text-blue-300',
  completed: 'border-slate-700 bg-slate-800/80 text-slate-400',
};

export default function Meetings() {
  const { user, languages } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();
  const copy = getCopy(user?.preferred_language);
  const mLabels = copy.meeting;

  const [meetings, setMeetings] = useState([]);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState('all');
  const [searchQuery, setSearchQuery] = useState('');

  // Quick Join state
  const [joinInput, setJoinInput] = useState('');

  // Create Meeting modal state
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [scheduledAt, setScheduledAt] = useState('');
  const [waitingRoomEnabled, setWaitingRoomEnabled] = useState(true);
  const [startImmediately, setStartImmediately] = useState(true);
  const [meetingLang, setMeetingLang] = useState(
    user?.preferences?.meeting_speech_language || user?.preferred_language || 'en'
  );
  const [creating, setCreating] = useState(false);
  const [createdMeeting, setCreatedMeeting] = useState(null);

  const fetchMeetings = useCallback(async (filter = statusFilter, search = searchQuery) => {
    setLoading(true);
    try {
      const params = {};
      if (filter !== 'all') params.status = filter;
      if (search.trim()) params.search = search.trim();
      const data = await listMeetings(params);
      setMeetings(data);
    } catch (err) {
      showToast(extractApiError(err, 'Failed to load meetings.'), 'error');
    } finally {
      setLoading(false);
    }
  }, [showToast, statusFilter, searchQuery]);

  useEffect(() => {
    let active = true;
    const params = {};
    if (statusFilter !== 'all') params.status = statusFilter;
    if (searchQuery.trim()) params.search = searchQuery.trim();

    listMeetings(params)
      .then((data) => {
        if (active) setMeetings(data);
      })
      .catch((err) => {
        if (active) showToast(extractApiError(err, 'Failed to load meetings.'), 'error');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [statusFilter, searchQuery, showToast]);

  function handleJoinSubmit(event) {
    event.preventDefault();
    const { meetingCode, inviteToken } = parseMeetingInput(joinInput);
    if (!/^mm-[a-z0-9]{4}-[a-z0-9]{4}$/.test(meetingCode)) {
      showToast('Please enter a valid Meeting ID (e.g. mm-xxxx-xxxx) or invite link.', 'error');
      return;
    }
    const target = inviteToken
      ? `/meeting/${meetingCode}?invite=${encodeURIComponent(inviteToken)}`
      : `/meeting/${meetingCode}`;
    navigate(target);
  }

  async function handleCreateSubmit(event) {
    event.preventDefault();
    if (title.trim().length < 2) {
      showToast('Meeting title must be at least 2 characters.', 'error');
      return;
    }
    setCreating(true);
    try {
      const payload = {
        title: title.trim(),
        description: description.trim() || null,
        scheduled_at: scheduledAt ? new Date(scheduledAt).toISOString() : null,
        waiting_room_enabled: waitingRoomEnabled,
        start_immediately: startImmediately,
        language: meetingLang,
      };
      const created = await createMeeting(payload);
      setCreatedMeeting(created);
      showToast('Meeting room created!', 'success');
      fetchMeetings();
    } catch (err) {
      showToast(extractApiError(err, 'Could not create meeting.'), 'error');
    } finally {
      setCreating(false);
    }
  }

  function handleCopyInvite(link) {
    if (!link) return;
    navigator.clipboard?.writeText(link);
    showToast('Invitation link copied to clipboard.', 'success');
  }

  async function handleStartMeeting(code) {
    try {
      await startMeeting(code);
      navigate(`/meeting/${code}`);
    } catch (err) {
      showToast(extractApiError(err, 'Unable to start meeting.'), 'error');
    }
  }

  async function handleEndMeeting(code) {
    try {
      await endMeeting(code);
      showToast('Meeting marked as completed.', 'info');
      fetchMeetings();
    } catch (err) {
      showToast(extractApiError(err, 'Unable to end meeting.'), 'error');
    }
  }

  async function handleOverrideMeetingLanguage(code, nextLang) {
    try {
      const updated = await updateMeetingLanguage(code, nextLang);
      setMeetings((prev) => prev.map((m) => (m.meeting_code === code ? updated : m)));
      showToast(`Meeting language updated to ${nextLang.toUpperCase()}.`, 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Could not update meeting language.'), 'error');
    }
  }

  function resetCreateModal() {
    setShowCreateModal(false);
    setCreatedMeeting(null);
    setTitle('');
    setDescription('');
    setScheduledAt('');
    setStartImmediately(true);
  }

  return (
    <div className="space-y-6">
      {/* Top Action Bar: Create + Join by Code/Link */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="flex flex-col justify-between rounded-2xl border border-violet-500/30 bg-gradient-to-br from-violet-600/15 via-[#0b1120] to-blue-600/10 p-6">
          <div>
            <div className="inline-flex items-center gap-1.5 rounded-full border border-violet-500/30 bg-violet-500/15 px-2.5 py-0.5 text-[11px] font-medium text-violet-200">
              <Sparkles className="h-3 w-3" />
              WebRTC Video Room
            </div>
            <h2 className="mt-3 text-lg font-bold text-white">{mLabels.createMeeting}</h2>
            <p className="mt-1 text-xs text-slate-400">
              Start an instant room or schedule a meeting with a shareable invite link.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setShowCreateModal(true)}
            className="mt-5 inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110"
          >
            <Plus className="h-4 w-4" />
            {mLabels.createMeeting}
          </button>
        </div>

        <form
          onSubmit={handleJoinSubmit}
          className="flex flex-col justify-between rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6 lg:col-span-2"
        >
          <div>
            <h2 className="text-lg font-bold text-white">{mLabels.joinMeeting}</h2>
            <p className="mt-1 text-xs text-slate-400">
              Enter a Meeting ID (e.g. <code className="text-violet-300">mm-xxxx-xxxx</code>) or
              paste an invitation URL to enter the waiting room.
            </p>
          </div>

          <div className="mt-5 flex flex-col gap-3 sm:flex-row">
            <input
              type="text"
              value={joinInput}
              onChange={(e) => setJoinInput(e.target.value)}
              placeholder={mLabels.enterCodePlaceholder}
              className="flex-1 rounded-xl border border-slate-800 bg-[#111827] px-4 py-2.5 text-sm text-white placeholder-slate-500 outline-none focus:border-violet-500 focus:ring-2 focus:ring-violet-500/20"
            />
            <button
              type="submit"
              className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl border border-blue-500/40 bg-blue-600/20 px-5 py-2.5 text-sm font-semibold text-blue-200 transition hover:bg-blue-600/30"
            >
              <Video className="h-4 w-4" />
              {mLabels.joinRoom}
            </button>
          </div>
        </form>
      </section>

      {/* Filter & Search Bar */}
      <section className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div className="flex flex-wrap gap-2">
          {[
            { id: 'all', label: 'All Meetings' },
            { id: 'active', label: mLabels.active },
            { id: 'scheduled', label: mLabels.upcoming },
            { id: 'completed', label: mLabels.completed },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setStatusFilter(tab.id)}
              className={`rounded-xl px-3.5 py-2 text-xs font-semibold transition ${
                statusFilter === tab.id
                  ? 'border border-violet-500/40 bg-violet-600/20 text-white'
                  : 'border border-slate-800 bg-[#0b1120] text-slate-400 hover:text-slate-200'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="relative w-full sm:w-72">
          <Search className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-slate-500" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search by title or mm-xxxx-xxxx..."
            className="w-full rounded-xl border border-slate-800 bg-[#0b1120] py-2 pr-3 pl-10 text-xs text-white placeholder-slate-500 outline-none focus:border-violet-500"
          />
        </div>
      </section>

      {/* Meetings List */}
      <section className="space-y-3">
        {loading ? (
          Array.from({ length: 3 }).map((_, idx) => (
            <div
              key={idx}
              className="h-24 animate-pulse rounded-2xl border border-slate-800 bg-[#0b1120]"
            />
          ))
        ) : meetings.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-800 bg-[#0b1120]/70 p-10 text-center">
            <Video className="mx-auto h-8 w-8 text-slate-500" />
            <p className="mt-3 text-sm font-semibold text-white">No meetings found</p>
            <p className="mt-1 text-xs text-slate-400">
              Create your first video meeting or join an existing room using its Meeting ID.
            </p>
          </div>
        ) : (
          meetings.map((meeting) => {
            const isHost = meeting.host_id === user?.id;
            return (
              <div
                key={meeting.id}
                className="flex flex-col justify-between gap-4 rounded-2xl border border-slate-800/90 bg-[#0b1120] p-5 transition hover:border-slate-700 md:flex-row md:items-center"
              >
                <div className="min-w-0 space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold capitalize ${
                        STATUS_BADGE[meeting.status] || STATUS_BADGE.scheduled
                      }`}
                    >
                      {meeting.status}
                    </span>
                    <span className="rounded-md border border-slate-800 bg-[#111827] px-2 py-0.5 font-mono text-[11px] text-violet-300">
                      {meeting.meeting_code}
                    </span>
                    {meeting.is_locked && (
                      <span className="inline-flex items-center gap-1 rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[10px] text-amber-300">
                        <Lock className="h-3 w-3" />
                        Locked
                      </span>
                    )}
                    {isHost && (
                      <span className="rounded-full border border-violet-500/25 bg-violet-500/10 px-2 py-0.5 text-[10px] text-violet-300">
                        Host
                      </span>
                    )}
                    {isHost ? (
                      <select
                        aria-label={`Override language for ${meeting.title}`}
                        value={meeting.language || 'en'}
                        onChange={(e) =>
                          handleOverrideMeetingLanguage(meeting.meeting_code, e.target.value)
                        }
                        className="rounded-lg border border-slate-700 bg-[#111827] px-2 py-0.5 text-[10px] text-slate-200 outline-none focus:border-violet-500"
                      >
                        {languages.map((l) => (
                          <option key={l.code} value={l.code}>
                            {l.name} ({l.code})
                          </option>
                        ))}
                      </select>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] text-slate-300 uppercase">
                        <Globe className="h-3 w-3 text-blue-400" />
                        {meeting.language || 'en'}
                      </span>
                    )}
                  </div>

                  <h3 className="truncate text-base font-semibold text-white">{meeting.title}</h3>
                  {meeting.description && (
                    <p className="line-clamp-1 text-xs text-slate-400">{meeting.description}</p>
                  )}

                  <div className="flex flex-wrap items-center gap-4 text-[11px] text-slate-400">
                    <span className="inline-flex items-center gap-1">
                      <Users className="h-3.5 w-3.5 text-slate-500" />
                      {meeting.participant_count} admitted
                    </span>
                    {meeting.scheduled_at && (
                      <span className="inline-flex items-center gap-1">
                        <Calendar className="h-3.5 w-3.5 text-slate-500" />
                        {new Date(meeting.scheduled_at).toLocaleString()}
                      </span>
                    )}
                    {meeting.started_at && (
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3.5 w-3.5 text-slate-500" />
                        Started {new Date(meeting.started_at).toLocaleTimeString()}
                      </span>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2.5">
                  {meeting.invite_link && meeting.status !== 'completed' && (
                    <button
                      type="button"
                      onClick={() => handleCopyInvite(meeting.invite_link)}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 transition hover:bg-slate-800"
                    >
                      <Copy className="h-3.5 w-3.5" />
                      {mLabels.copyInvite}
                    </button>
                  )}

                  {meeting.status === 'scheduled' && isHost && (
                    <button
                      type="button"
                      onClick={() => handleStartMeeting(meeting.meeting_code)}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white transition hover:brightness-110"
                    >
                      <Play className="h-3.5 w-3.5" />
                      {mLabels.startNow}
                    </button>
                  )}

                  {meeting.status !== 'completed' && (meeting.status === 'active' || !isHost) && (
                    <button
                      type="button"
                      onClick={() => navigate(`/meeting/${meeting.meeting_code}`)}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white transition hover:brightness-110"
                    >
                      <Video className="h-3.5 w-3.5" />
                      {mLabels.joinRoom}
                    </button>
                  )}

                  {isHost && meeting.status !== 'completed' && (
                    <button
                      type="button"
                      onClick={() => handleEndMeeting(meeting.meeting_code)}
                      className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs font-medium text-rose-300 transition hover:bg-rose-500/20"
                    >
                      End
                    </button>
                  )}
                </div>
              </div>
            );
          })
        )}
      </section>

      {/* Create Meeting Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
          <div className="w-full max-w-lg rounded-2xl border border-slate-800 bg-[#0b1120] p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 pb-4">
              <h2 className="text-lg font-bold text-white">
                {createdMeeting ? 'Meeting Created' : mLabels.createMeeting}
              </h2>
              <button
                type="button"
                onClick={resetCreateModal}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {createdMeeting ? (
              <div className="mt-5 space-y-4">
                <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-4">
                  <p className="text-xs font-medium text-emerald-300">Room Ready</p>
                  <p className="mt-1 text-base font-bold text-white">{createdMeeting.title}</p>
                  <p className="mt-1 font-mono text-xs text-slate-300">
                    Meeting ID: {createdMeeting.meeting_code}
                  </p>
                </div>

                {createdMeeting.invite_link && (
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-slate-300">
                      Shareable Invitation Link
                    </label>
                    <div className="flex items-center gap-2">
                      <input
                        type="text"
                        readOnly
                        value={createdMeeting.invite_link}
                        className="flex-1 rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 font-mono text-xs text-slate-200"
                      />
                      <button
                        type="button"
                        onClick={() => handleCopyInvite(createdMeeting.invite_link)}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                      >
                        <Copy className="h-3.5 w-3.5" />
                        Copy
                      </button>
                    </div>
                  </div>
                )}

                <div className="flex justify-end gap-3 pt-2">
                  <button
                    type="button"
                    onClick={resetCreateModal}
                    className="rounded-xl border border-slate-700 px-4 py-2 text-xs font-semibold text-slate-300 hover:bg-slate-800"
                  >
                    Done
                  </button>
                  <button
                    type="button"
                    onClick={() => navigate(`/meeting/${createdMeeting.meeting_code}`)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2 text-xs font-semibold text-white hover:brightness-110"
                  >
                    <Video className="h-3.5 w-3.5" />
                    Enter Meeting Room
                  </button>
                </div>
              </div>
            ) : (
              <form onSubmit={handleCreateSubmit} className="mt-5 space-y-4">
                <div>
                  <label htmlFor="m-title" className="mb-1.5 block text-xs font-medium text-slate-300">
                    Meeting Title
                  </label>
                  <input
                    id="m-title"
                    type="text"
                    required
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="e.g. Sprint Planning & AI Review"
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white placeholder-slate-500 outline-none focus:border-violet-500"
                  />
                </div>

                <div>
                  <label htmlFor="m-desc" className="mb-1.5 block text-xs font-medium text-slate-300">
                    Agenda / Description (Optional)
                  </label>
                  <textarea
                    id="m-desc"
                    rows={2}
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="Key topics for this session..."
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2 text-sm text-white placeholder-slate-500 outline-none focus:border-violet-500"
                  />
                </div>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <label htmlFor="m-lang" className="mb-1.5 block text-xs font-medium text-slate-300">
                      Meeting Language
                    </label>
                    <select
                      id="m-lang"
                      value={meetingLang}
                      onChange={(e) => setMeetingLang(e.target.value)}
                      className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-sm text-white outline-none focus:border-violet-500"
                    >
                      {languages.map((l) => (
                        <option key={l.code} value={l.code}>
                          {l.name} ({l.native_name})
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label htmlFor="m-sched" className="mb-1.5 block text-xs font-medium text-slate-300">
                      Schedule Date &amp; Time (Optional)
                    </label>
                    <input
                      id="m-sched"
                      type="datetime-local"
                      value={scheduledAt}
                      onChange={(e) => {
                        setScheduledAt(e.target.value);
                        if (e.target.value) setStartImmediately(false);
                      }}
                      className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none focus:border-violet-500"
                    />
                  </div>
                </div>

                <div className="space-y-2.5">
                  <label className="flex cursor-pointer items-center justify-between rounded-xl border border-slate-800 bg-[#111827]/70 px-3.5 py-2.5">
                    <span className="text-xs font-medium text-slate-200">
                      Enable Waiting Room (host admits guests)
                    </span>
                    <input
                      type="checkbox"
                      checked={waitingRoomEnabled}
                      onChange={(e) => setWaitingRoomEnabled(e.target.checked)}
                      className="h-4 w-4 accent-violet-600"
                    />
                  </label>

                  <label className="flex cursor-pointer items-center justify-between rounded-xl border border-slate-800 bg-[#111827]/70 px-3.5 py-2.5">
                    <span className="text-xs font-medium text-slate-200">
                      Start meeting immediately
                    </span>
                    <input
                      type="checkbox"
                      checked={startImmediately}
                      onChange={(e) => setStartImmediately(e.target.checked)}
                      className="h-4 w-4 accent-violet-600"
                    />
                  </label>
                </div>

                <div className="flex justify-end gap-3 pt-2">
                  <button
                    type="button"
                    onClick={resetCreateModal}
                    className="rounded-xl border border-slate-700 px-4 py-2 text-xs font-semibold text-slate-300 hover:bg-slate-800"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={creating}
                    className="rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-60"
                  >
                    {creating ? 'Creating...' : mLabels.createMeeting}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
