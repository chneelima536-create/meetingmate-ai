import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  Bell,
  Check,
  CheckCircle2,
  Clock,
  Plus,
  RefreshCw,
  Trash2,
} from 'lucide-react';
import ConfirmDialog from '../components/common/ConfirmDialog';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import { listMeetings } from '../services/meetingService';
import {
  createReminder,
  deleteReminder,
  listReminders,
  scanReminders,
  updateReminder,
} from '../services/reminderService';
import { listTasks } from '../services/taskService';

const DELIVERY_BADGE = {
  delivered: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300',
  partial: 'border-amber-500/30 bg-amber-500/10 text-amber-300',
  failed: 'border-rose-500/30 bg-rose-500/10 text-rose-300',
  pending: 'border-slate-700 bg-slate-800 text-slate-300',
};

export default function Reminders() {
  const { showToast } = useToast();

  const [reminders, setReminders] = useState([]);
  const [dueTasks, setDueTasks] = useState([]);
  const [meetings, setMeetings] = useState([]);
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);

  // Create reminder state
  const [title, setTitle] = useState('');
  const [notes, setNotes] = useState('');
  const [remindAt, setRemindAt] = useState('');
  const [channel, setChannel] = useState('in_app');
  const [meetingId, setMeetingId] = useState('');
  const [creating, setCreating] = useState(false);

  const [confirmDelete, setConfirmDelete] = useState(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [remList, taskList, mtgList] = await Promise.all([
        listReminders(),
        listTasks(),
        listMeetings(),
      ]);
      setReminders(remList || []);
      setDueTasks((taskList || []).filter((t) => t.status !== 'completed' && t.due_date));
      setMeetings(mtgList || []);
    } catch (err) {
      showToast(extractApiError(err, 'Failed to load reminders.'), 'error');
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    let active = true;
    Promise.all([listReminders(), listTasks(), listMeetings()])
      .then(([remList, taskList, mtgList]) => {
        if (!active) return;
        setReminders(remList || []);
        setDueTasks((taskList || []).filter((t) => t.status !== 'completed' && t.due_date));
        setMeetings(mtgList || []);
      })
      .catch((err) => {
        if (active) showToast(extractApiError(err, 'Failed to load reminders.'), 'error');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [showToast]);

  async function handleCreate(event) {
    event.preventDefault();
    if (title.trim().length < 2 || !remindAt) {
      showToast('Provide a reminder title and schedule time.', 'error');
      return;
    }
    setCreating(true);
    try {
      await createReminder({
        title: title.trim(),
        notes: notes.trim() || null,
        remind_at: new Date(remindAt).toISOString(),
        channel,
        meeting_id: meetingId ? Number(meetingId) : null,
      });
      setTitle('');
      setNotes('');
      setRemindAt('');
      setMeetingId('');
      showToast('Reminder scheduled.', 'success');
      await loadData();
    } catch (err) {
      showToast(extractApiError(err, 'Could not create reminder.'), 'error');
    } finally {
      setCreating(false);
    }
  }

  async function handleRunScan() {
    setScanning(true);
    try {
      const res = await scanReminders();
      await loadData();
      const total =
        (res.upcoming_sent || 0) +
        (res.overdue_sent || 0) +
        (res.custom_reminders_triggered || 0);
      showToast(
        total > 0
          ? `Processed ${total} due reminder(s) (${res.emails_sent || 0} email confirmed).`
          : 'No reminders are due right now.',
        'info'
      );
    } catch (err) {
      showToast(extractApiError(err, 'Reminder scan failed.'), 'error');
    } finally {
      setScanning(false);
    }
  }

  async function handleMarkDone(rem) {
    try {
      await updateReminder(rem.id, { status: 'completed' });
      await loadData();
      showToast('Reminder marked completed.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Could not update reminder.'), 'error');
    }
  }

  async function handleConfirmDelete() {
    if (!confirmDelete) return;
    try {
      await deleteReminder(confirmDelete.id);
      setConfirmDelete(null);
      await loadData();
      showToast('Reminder deleted.', 'info');
    } catch (err) {
      showToast(extractApiError(err, 'Could not delete reminder.'), 'error');
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6 sm:flex-row sm:items-center">
        <div>
          <h2 className="flex items-center gap-2 text-xl font-bold text-white">
            <Bell className="h-5 w-5 text-violet-400" />
            Reminders &amp; Delivery Tracking
          </h2>
          <p className="mt-1 text-sm text-slate-400">
            Schedule reminders for meetings or tasks with confirmed in-app and optional SMTP delivery status.
          </p>
        </div>
        <button
          type="button"
          onClick={handleRunScan}
          disabled={scanning}
          className="inline-flex items-center gap-2 rounded-xl border border-violet-500/30 bg-violet-500/10 px-4 py-2 text-xs font-semibold text-violet-200 hover:bg-violet-500/20 disabled:opacity-60"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${scanning ? 'animate-spin' : ''}`} />
          Run Reminder Check Now
        </button>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Create Reminder Form */}
        <form
          onSubmit={handleCreate}
          className="space-y-4 rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6"
        >
          <h3 className="text-base font-semibold text-white">Schedule New Reminder</h3>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Title *</label>
            <input
              type="text"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Follow up on API contract"
              className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3 py-2 text-sm text-white outline-none focus:border-violet-500"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Remind At *</label>
            <input
              type="datetime-local"
              required
              value={remindAt}
              onChange={(e) => setRemindAt(e.target.value)}
              className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3 py-2 text-sm text-white outline-none focus:border-violet-500"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Channel</label>
            <select
              value={channel}
              onChange={(e) => setChannel(e.target.value)}
              className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3 py-2 text-sm text-white outline-none focus:border-violet-500"
            >
              <option value="in_app">In-App Notification</option>
              <option value="email">Email (requires SMTP)</option>
              <option value="both">In-App + Email</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">
              Link Meeting (optional)
            </label>
            <select
              value={meetingId}
              onChange={(e) => setMeetingId(e.target.value)}
              className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3 py-2 text-sm text-white outline-none focus:border-violet-500"
            >
              <option value="">None</option>
              {meetings.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.title} ({m.meeting_code})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Notes</label>
            <textarea
              rows={2}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Optional reminder details..."
              className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3 py-2 text-sm text-white outline-none focus:border-violet-500"
            />
          </div>

          <button
            type="submit"
            disabled={creating}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:brightness-110 disabled:opacity-60"
          >
            <Plus className="h-4 w-4" />
            {creating ? 'Scheduling...' : 'Create Reminder'}
          </button>
        </form>

        {/* Scheduled Reminders + Task Deadlines */}
        <div className="space-y-6 lg:col-span-2">
          <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
            <h3 className="text-base font-semibold text-white">
              Scheduled Reminders ({reminders.length})
            </h3>
            {loading ? (
              <p className="py-6 text-sm text-slate-400">Loading reminders...</p>
            ) : reminders.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">
                No custom reminders yet. Create one on the left or manage task deadlines below.
              </p>
            ) : (
              <div className="mt-4 space-y-3">
                {reminders.map((rem) => (
                  <div
                    key={rem.id}
                    className="flex flex-col justify-between gap-3 rounded-xl border border-slate-800 bg-[#0f172a]/70 p-4 sm:flex-row sm:items-center"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] font-medium text-slate-300 uppercase">
                          {rem.status}
                        </span>
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-medium uppercase ${
                            DELIVERY_BADGE[rem.delivery_status] || DELIVERY_BADGE.pending
                          }`}
                        >
                          Delivery: {rem.delivery_status}
                        </span>
                        <span className="text-[11px] text-slate-400">Channel: {rem.channel}</span>
                      </div>
                      <h4 className="mt-1.5 text-sm font-semibold text-white">{rem.title}</h4>
                      <p className="mt-0.5 flex items-center gap-1 text-xs text-slate-400">
                        <Clock className="h-3.5 w-3.5" />
                        {new Date(rem.remind_at).toLocaleString()}
                        {rem.meeting_title ? ` · ${rem.meeting_title}` : ''}
                      </p>
                      {rem.delivery_error && (
                        <p className="mt-1 text-xs text-amber-300">{rem.delivery_error}</p>
                      )}
                    </div>

                    <div className="flex items-center gap-2">
                      {rem.status !== 'completed' && (
                        <button
                          type="button"
                          onClick={() => handleMarkDone(rem)}
                          className="inline-flex items-center gap-1 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/20"
                        >
                          <Check className="h-3.5 w-3.5" />
                          Done
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => setConfirmDelete(rem)}
                        className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-2 text-rose-300 hover:bg-rose-500/20"
                        aria-label="Delete reminder"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-white">
                Upcoming &amp; Overdue Task Deadlines ({dueTasks.length})
              </h3>
              <Link to="/tasks" className="text-xs font-semibold text-violet-400 hover:text-violet-300">
                Open Task Board →
              </Link>
            </div>
            <div className="mt-4 space-y-2.5">
              {dueTasks.length === 0 ? (
                <p className="text-xs text-slate-500">No open tasks with deadlines.</p>
              ) : (
                dueTasks.slice(0, 8).map((t) => (
                  <div
                    key={t.id}
                    className="flex items-center justify-between gap-3 rounded-xl border border-slate-800 bg-[#070b14] px-4 py-3 text-xs"
                  >
                    <div className="flex items-center gap-2.5">
                      {t.is_overdue ? (
                        <AlertTriangle className="h-4 w-4 text-rose-400" />
                      ) : (
                        <CheckCircle2 className="h-4 w-4 text-blue-400" />
                      )}
                      <div>
                        <p className="font-semibold text-slate-100">{t.title}</p>
                        <p className="text-slate-400">
                          {t.assignee_name || 'Unassigned'} · Due{' '}
                          {new Date(t.due_date).toLocaleDateString()}
                        </p>
                      </div>
                    </div>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                        t.is_overdue
                          ? 'bg-rose-500/15 text-rose-300'
                          : 'bg-blue-500/15 text-blue-300'
                      }`}
                    >
                      {t.is_overdue ? 'Overdue' : 'Upcoming'}
                    </span>
                  </div>
                ))
              )}
            </div>
          </section>
        </div>
      </div>

      <ConfirmDialog
        open={Boolean(confirmDelete)}
        title="Delete Reminder"
        message={`Delete reminder "${confirmDelete?.title}"?`}
        confirmLabel="Delete"
        onConfirm={handleConfirmDelete}
        onCancel={() => setConfirmDelete(null)}
      />
    </div>
  );
}
