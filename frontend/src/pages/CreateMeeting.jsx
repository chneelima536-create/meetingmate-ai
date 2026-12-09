import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Calendar, CheckCircle2, Copy, Mail, Plus, Video } from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import { createMeeting, createMeetingInvitation } from '../services/meetingService';

export default function CreateMeeting() {
  const { user, languages } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();

  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [scheduledAt, setScheduledAt] = useState('');
  const [waitingRoomEnabled, setWaitingRoomEnabled] = useState(true);
  const [startImmediately, setStartImmediately] = useState(true);
  const [language, setLanguage] = useState(
    user?.preferences?.meeting_speech_language || user?.preferred_language || 'en'
  );
  const [inviteEmail, setInviteEmail] = useState('');
  const [creating, setCreating] = useState(false);
  const [createdMeeting, setCreatedMeeting] = useState(null);
  const [customInviteLink, setCustomInviteLink] = useState('');

  async function handleSubmit(event) {
    event.preventDefault();
    if (title.trim().length < 2) {
      showToast('Meeting title must be at least 2 characters.', 'error');
      return;
    }
    setCreating(true);
    try {
      const created = await createMeeting({
        title: title.trim(),
        description: description.trim() || null,
        scheduled_at: scheduledAt ? new Date(scheduledAt).toISOString() : null,
        waiting_room_enabled: waitingRoomEnabled,
        start_immediately: startImmediately,
        language,
      });
      if (inviteEmail.trim()) {
        try {
          const inv = await createMeetingInvitation(created.meeting_code, {
            invitee_email: inviteEmail.trim(),
          });
          setCustomInviteLink(inv.invite_link);
        } catch {
          // primary invite link is still returned
        }
      }
      setCreatedMeeting(created);
      showToast('Meeting room created successfully!', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Unable to create meeting.'), 'error');
    } finally {
      setCreating(false);
    }
  }

  function handleCopy(text) {
    if (!text) return;
    navigator.clipboard?.writeText(text);
    showToast('Copied to clipboard.', 'success');
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6 sm:p-8">
        <h2 className="text-xl font-bold text-white">Create or Schedule a Meeting</h2>
        <p className="mt-1 text-sm text-slate-400">
          Generate a unique MeetMind ID, configurable waiting room, and shareable invitation link.
        </p>

        {!createdMeeting ? (
          <form onSubmit={handleSubmit} className="mt-6 space-y-5">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">
                Meeting Title *
              </label>
              <input
                type="text"
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g. Weekly Product Architecture Sync"
                className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              />
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">
                Agenda / Description
              </label>
              <textarea
                rows={3}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Topics, goals, or background context..."
                className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              />
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-slate-300">
                  <Calendar className="h-3.5 w-3.5 text-violet-400" />
                  Schedule Date &amp; Time (optional)
                </label>
                <input
                  type="datetime-local"
                  value={scheduledAt}
                  onChange={(e) => {
                    setScheduledAt(e.target.value);
                    if (e.target.value) setStartImmediately(false);
                  }}
                  className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
                />
              </div>

              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-300">
                  Primary Meeting Language
                </label>
                <select
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                  className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
                >
                  {languages.map((lang) => (
                    <option key={lang.code} value={lang.code}>
                      {lang.name} ({lang.native_name})
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-slate-300">
                <Mail className="h-3.5 w-3.5 text-blue-400" />
                Participant Email to Invite (optional)
              </label>
              <input
                type="email"
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                placeholder="teammate@company.com"
                className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              />
            </div>

            <div className="flex flex-wrap gap-5 pt-1">
              <label className="flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={waitingRoomEnabled}
                  onChange={(e) => setWaitingRoomEnabled(e.target.checked)}
                  className="rounded border-slate-700"
                />
                Enable Waiting Room (host admits participants)
              </label>
              <label className="flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={startImmediately}
                  onChange={(e) => setStartImmediately(e.target.checked)}
                  className="rounded border-slate-700"
                />
                Start room immediately
              </label>
            </div>

            <div className="flex flex-wrap items-center gap-3 pt-2">
              <button
                type="submit"
                disabled={creating}
                className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2.5 text-sm font-semibold text-white shadow-lg shadow-violet-600/20 hover:brightness-110 disabled:opacity-60"
              >
                <Plus className="h-4 w-4" />
                {creating ? 'Creating Room...' : 'Create Meeting Room'}
              </button>
              <Link
                to="/meetings"
                className="rounded-xl border border-slate-700 bg-slate-900 px-4 py-2.5 text-xs font-semibold text-slate-200 hover:bg-slate-800"
              >
                Back to Meetings
              </Link>
            </div>
          </form>
        ) : (
          <div className="mt-6 space-y-5 rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-5">
            <div className="flex items-center gap-2 text-emerald-300">
              <CheckCircle2 className="h-5 w-5" />
              <span className="text-sm font-semibold">Room Ready: {createdMeeting.title}</span>
            </div>

            <div className="space-y-2 text-xs">
              <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-2.5">
                <div>
                  <span className="text-slate-400">Meeting ID: </span>
                  <span className="font-mono font-semibold text-white">
                    {createdMeeting.meeting_code}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => handleCopy(createdMeeting.meeting_code)}
                  className="inline-flex items-center gap-1 text-violet-400 hover:text-violet-300"
                >
                  <Copy className="h-3.5 w-3.5" />
                  Copy ID
                </button>
              </div>

              {(customInviteLink || createdMeeting.invite_link) && (
                <div className="flex items-center justify-between gap-3 rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-2.5">
                  <span className="truncate font-mono text-slate-300">
                    {customInviteLink || createdMeeting.invite_link}
                  </span>
                  <button
                    type="button"
                    onClick={() => handleCopy(customInviteLink || createdMeeting.invite_link)}
                    className="inline-flex shrink-0 items-center gap-1 text-violet-400 hover:text-violet-300"
                  >
                    <Copy className="h-3.5 w-3.5" />
                    Copy Invite Link
                  </button>
                </div>
              )}
            </div>

            <div className="flex flex-wrap gap-3">
              <button
                type="button"
                onClick={() => navigate(`/meeting/${createdMeeting.meeting_code}`)}
                className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2.5 text-sm font-semibold text-white hover:brightness-110"
              >
                <Video className="h-4 w-4" />
                Enter Live Meeting Room
              </button>
              <Link
                to="/schedule"
                className="rounded-xl border border-slate-700 bg-slate-900 px-4 py-2.5 text-xs font-semibold text-slate-200 hover:bg-slate-800"
              >
                View Schedule
              </Link>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
