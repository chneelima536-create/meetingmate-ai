import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  AlertTriangle,
  BarChart3,
  Bell,
  Calendar,
  CalendarDays,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Download,
  Edit3,
  FileText,
  History,
  Languages,
  List,
  ListTodo,
  Loader2,
  Plus,
  Search,
  Sparkles,
  Trash2,
  User,
  UserCheck,
  Users,
  X,
} from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import { listMeetings } from '../services/meetingService';
import { listRecordings } from '../services/recordingService';
import {
  confirmTask,
  createTask,
  deleteTask,
  exportTasksFile,
  extractTasksFromRecording,
  getTaskHistory,
  getTaskStats,
  listAssignableUsers,
  listTasks,
  updateTask,
} from '../services/taskService';
import { translateTaskItem } from '../services/translationService';
import { updateMyPreferences } from '../services/userService';

const PRIORITY_BADGES = {
  high: 'border-rose-500/40 bg-rose-500/15 text-rose-300',
  medium: 'border-amber-500/40 bg-amber-500/15 text-amber-300',
  low: 'border-slate-600 bg-slate-800 text-slate-300',
};

function toDateInput(isoString) {
  if (!isoString) return '';
  return String(isoString).slice(0, 10);
}

function formatDueDate(isoString) {
  if (!isoString) return 'No deadline';
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) return 'No deadline';
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

function buildCalendarDays(year, month) {
  const firstDay = new Date(year, month, 1);
  const startWeekday = firstDay.getDay();
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const cells = [];
  for (let i = 0; i < startWeekday; i += 1) {
    cells.push(null);
  }
  for (let d = 1; d <= daysInMonth; d += 1) {
    const key = `${year}-${String(month + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
    cells.push({ day: d, key });
  }
  return cells;
}

export default function Tasks() {
  const { user, languages, refreshUser } = useAuth();
  const { showToast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();

  const [tasks, setTasks] = useState([]);
  const [taskStats, setTaskStats] = useState(null);
  const [assignees, setAssignees] = useState([]);
  const [meetings, setMeetings] = useState([]);
  const [recordings, setRecordings] = useState([]);
  const [loading, setLoading] = useState(true);

  // Dashboard Scope & View
  const initialScope = searchParams.get('scope') === 'mine' ? 'mine' : 'team';
  const [scope, setScope] = useState(initialScope); // 'team' | 'mine'
  const [viewMode, setViewMode] = useState('list'); // 'list' | 'calendar'
  const [calMonth, setCalMonth] = useState(() => {
    const now = new Date();
    return { year: now.getFullYear(), month: now.getMonth() };
  });

  // Filters
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [priorityFilter, setPriorityFilter] = useState('all');
  const [meetingFilter, setMeetingFilter] = useState('');
  const [assigneeFilter, setAssigneeFilter] = useState('');
  const [overdueOnly, setOverdueOnly] = useState(false);

  // New Task Modal
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [newMeetingId, setNewMeetingId] = useState('');
  const [newAssigneeUserId, setNewAssigneeUserId] = useState('');
  const [newAssigneeName, setNewAssigneeName] = useState('');
  const [newPriority, setNewPriority] = useState('medium');
  const [newDueDate, setNewDueDate] = useState('');
  const [creating, setCreating] = useState(false);

  // Extract from Transcript Modal
  const [showExtractModal, setShowExtractModal] = useState(false);
  const [extractRecId, setExtractRecId] = useState('');
  const [extracting, setExtracting] = useState(false);

  // Task History & Details Modal
  const [historyTask, setHistoryTask] = useState(null);
  const [historyItems, setHistoryItems] = useState([]);
  const [loadingHistory, setLoadingHistory] = useState(false);

  // Task Details / Edit Modal
  const [detailTask, setDetailTask] = useState(null);
  const [editTitle, setEditTitle] = useState('');
  const [editDesc, setEditDesc] = useState('');
  const [editNote, setEditNote] = useState('');
  const [savingDetail, setSavingDetail] = useState(false);
  const [taskTranslation, setTaskTranslation] = useState(null);
  const [translatingTask, setTranslatingTask] = useState(false);

  // Reminder Settings Quick Modal
  const [showReminderModal, setShowReminderModal] = useState(false);
  const [prefReminderOn, setPrefReminderOn] = useState(
    user?.preferences?.reminder_notifications ?? true
  );
  const [prefEmailOn, setPrefEmailOn] = useState(
    user?.preferences?.email_notifications ?? true
  );
  const [prefLeadHours, setPrefLeadHours] = useState(
    user?.preferences?.reminder_lead_hours ?? 24
  );
  const [savingReminderPrefs, setSavingReminderPrefs] = useState(false);

  const loadTasksAndStats = useCallback(() => {
    const params = { scope };
    if (statusFilter === 'overdue') {
      params.overdue_only = true;
    } else if (statusFilter !== 'all') {
      params.status = statusFilter;
    }
    if (priorityFilter !== 'all') params.priority = priorityFilter;
    if (overdueOnly) params.overdue_only = true;
    if (meetingFilter) params.meeting_id = Number(meetingFilter);
    if (assigneeFilter) params.assignee_user_id = Number(assigneeFilter);
    if (search.trim()) params.search = search.trim();

    const statsParams = { scope };
    if (meetingFilter) statsParams.meeting_id = Number(meetingFilter);

    return Promise.all([listTasks(params), getTaskStats(statsParams)]);
  }, [scope, statusFilter, priorityFilter, overdueOnly, meetingFilter, assigneeFilter, search]);

  useEffect(() => {
    let active = true;
    loadTasksAndStats()
      .then(([taskData, statsData]) => {
        if (!active) return;
        setTasks(taskData);
        setTaskStats(statsData);
      })
      .catch((err) => {
        if (active) showToast(extractApiError(err, 'Failed to load tasks.'), 'error');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [loadTasksAndStats, showToast]);

  useEffect(() => {
    let active = true;
    Promise.all([listAssignableUsers(), listMeetings(), listRecordings()])
      .then(([usersList, meetingsList, recList]) => {
        if (!active) return;
        setAssignees(usersList);
        setMeetings(meetingsList);
        const completedRecs = (recList || []).filter((r) => r.transcript_status === 'completed');
        setRecordings(completedRecs);
        if (completedRecs.length > 0) {
          setExtractRecId(String(completedRecs[0].id));
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const stats = useMemo(() => {
    const pending = tasks.filter((t) => t.status === 'pending').length;
    const inProgress = tasks.filter((t) => t.status === 'in_progress').length;
    const completed = tasks.filter((t) => t.status === 'completed').length;
    const overdue = tasks.filter((t) => t.is_overdue).length;
    return { total: tasks.length, pending, inProgress, completed, overdue };
  }, [tasks]);

  const tasksByDate = useMemo(() => {
    const map = {};
    for (const t of tasks) {
      if (!t.due_date) continue;
      const key = toDateInput(t.due_date);
      if (!map[key]) map[key] = [];
      map[key].push(t);
    }
    return map;
  }, [tasks]);

  const calendarCells = useMemo(
    () => buildCalendarDays(calMonth.year, calMonth.month),
    [calMonth]
  );

  async function refreshStats() {
    try {
      const statsData = await getTaskStats({
        scope,
        ...(meetingFilter ? { meeting_id: Number(meetingFilter) } : {}),
      });
      setTaskStats(statsData);
    } catch {
      // non-critical
    }
  }

  async function handleCreateTask(event) {
    event.preventDefault();
    if (!newTitle.trim()) return;
    setCreating(true);
    try {
      const pickedUser = assignees.find((u) => u.id === Number(newAssigneeUserId));
      const created = await createTask({
        title: newTitle.trim(),
        description: newDesc.trim() || null,
        meeting_id: newMeetingId ? Number(newMeetingId) : null,
        assignee_user_id: newAssigneeUserId ? Number(newAssigneeUserId) : null,
        assignee_name: pickedUser?.full_name || newAssigneeName.trim() || null,
        priority: newPriority,
        due_date: newDueDate ? `${newDueDate}T17:00:00Z` : null,
      });
      setTasks((prev) => [created, ...prev]);
      setShowCreateModal(false);
      setNewTitle('');
      setNewDesc('');
      setNewMeetingId('');
      setNewAssigneeUserId('');
      setNewAssigneeName('');
      setNewPriority('medium');
      setNewDueDate('');
      showToast('Action item created.', 'success');
      refreshStats();
    } catch (err) {
      showToast(extractApiError(err, 'Could not create action item.'), 'error');
    } finally {
      setCreating(false);
    }
  }

  async function handleExtractFromTranscript(event) {
    event.preventDefault();
    if (!extractRecId) return;
    setExtracting(true);
    try {
      const created = await extractTasksFromRecording(Number(extractRecId));
      if (created.length > 0) {
        setTasks((prev) => [...created, ...prev]);
        showToast(`Extracted ${created.length} new task(s) from transcript.`, 'success');
        refreshStats();
      } else {
        showToast('No additional new tasks found in that transcript.', 'info');
      }
      setShowExtractModal(false);
    } catch (err) {
      showToast(extractApiError(err, 'Failed to extract tasks from transcript.'), 'error');
    } finally {
      setExtracting(false);
    }
  }

  async function handleUpdate(taskId, patch) {
    try {
      const updated = await updateTask(taskId, patch);
      setTasks((prev) => prev.map((t) => (t.id === taskId ? updated : t)));
      showToast('Task updated.', 'success');
      refreshStats();
    } catch (err) {
      showToast(extractApiError(err, 'Failed to update task.'), 'error');
    }
  }

  async function handleConfirm(taskId) {
    try {
      const updated = await confirmTask(taskId);
      setTasks((prev) => prev.map((t) => (t.id === taskId ? updated : t)));
      showToast('AI action item confirmed.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to confirm task.'), 'error');
    }
  }

  async function handleDelete(taskId) {
    try {
      await deleteTask(taskId);
      setTasks((prev) => prev.filter((t) => t.id !== taskId));
      showToast('Action item removed.', 'info');
      refreshStats();
    } catch (err) {
      showToast(extractApiError(err, 'Failed to delete task.'), 'error');
    }
  }

  async function handleOpenHistory(task) {
    setHistoryTask(task);
    setLoadingHistory(true);
    try {
      const items = await getTaskHistory(task.id);
      setHistoryItems(items);
    } catch (err) {
      showToast(extractApiError(err, 'Failed to load task history.'), 'error');
      setHistoryItems([]);
    } finally {
      setLoadingHistory(false);
    }
  }

  function handleOpenDetail(task) {
    setDetailTask(task);
    setEditTitle(task.title || '');
    setEditDesc(task.description || '');
    setEditNote('');
    setLoadingHistory(true);
    getTaskHistory(task.id)
      .then((items) => setHistoryItems(items))
      .catch(() => setHistoryItems([]))
      .finally(() => setLoadingHistory(false));
  }

  async function handleSaveDetail(event) {
    event.preventDefault();
    if (!detailTask || !editTitle.trim()) return;
    setSavingDetail(true);
    try {
      const updated = await updateTask(detailTask.id, {
        title: editTitle.trim(),
        description: editDesc.trim() || null,
        ...(editNote.trim() ? { note: editNote.trim() } : {}),
      });
      setTasks((prev) => prev.map((t) => (t.id === detailTask.id ? updated : t)));
      setDetailTask(updated);
      setEditNote('');
      const refreshedHist = await getTaskHistory(detailTask.id);
      setHistoryItems(refreshedHist);
      showToast('Task details & note saved.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to update task details.'), 'error');
    } finally {
      setSavingDetail(false);
    }
  }

  async function handleSaveReminderPrefs(event) {
    event.preventDefault();
    setSavingReminderPrefs(true);
    try {
      await updateMyPreferences({
        reminder_notifications: prefReminderOn,
        email_notifications: prefEmailOn,
        reminder_lead_hours: Number(prefLeadHours) || 24,
      });
      await refreshUser();
      setShowReminderModal(false);
      showToast('Reminder preferences saved.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Could not save reminder settings.'), 'error');
    } finally {
      setSavingReminderPrefs(false);
    }
  }

  async function handleTranslateDetailTask(targetLang) {
    if (!detailTask || !targetLang) return;
    setTranslatingTask(true);
    try {
      const res = await translateTaskItem(detailTask.id, targetLang);
      setTaskTranslation({
        target_language: res.target_language,
        title: res.payload?.title || '',
        description: res.payload?.description || '',
      });
      showToast(`Task translated to ${targetLang.toUpperCase()}.`, 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Task translation failed.'), 'error');
    } finally {
      setTranslatingTask(false);
    }
  }

  function buildExportParams() {
    const params = { scope };
    if (statusFilter !== 'all' && statusFilter !== 'overdue') params.status = statusFilter;
    if (priorityFilter !== 'all') params.priority = priorityFilter;
    if (meetingFilter) params.meeting_id = Number(meetingFilter);
    return params;
  }

  const monthLabel = new Date(calMonth.year, calMonth.month, 1).toLocaleDateString(undefined, {
    month: 'long',
    year: 'numeric',
  });

  return (
    <div className="space-y-6">
      {/* Scope & View Header */}
      <section className="flex flex-col justify-between gap-4 rounded-2xl border border-slate-800/80 bg-[#0b1120] p-5 sm:flex-row sm:items-center">
        <div>
          <h2 className="text-lg font-bold text-white">Smart Task Monitoring &amp; Reminders</h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Track individual or team tasks, visualize deadlines on the calendar, and inspect completion history.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {/* Individual vs Team Dashboard Switch */}
          <div className="inline-flex rounded-xl border border-slate-800 bg-[#111827] p-1">
            <button
              type="button"
              onClick={() => {
                setScope('mine');
                setSearchParams({ scope: 'mine' });
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                scope === 'mine'
                  ? 'bg-violet-600 text-white'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              <User className="h-3.5 w-3.5" />
              My Tasks
            </button>
            <button
              type="button"
              onClick={() => {
                setScope('team');
                setSearchParams({ scope: 'team' });
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                scope === 'team'
                  ? 'bg-violet-600 text-white'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              <Users className="h-3.5 w-3.5" />
              Team Tasks
            </button>
          </div>

          {/* List vs Calendar Switch */}
          <div className="inline-flex rounded-xl border border-slate-800 bg-[#111827] p-1">
            <button
              type="button"
              onClick={() => setViewMode('list')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                viewMode === 'list'
                  ? 'bg-blue-600 text-white'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              <List className="h-3.5 w-3.5" />
              List
            </button>
            <button
              type="button"
              onClick={() => setViewMode('calendar')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                viewMode === 'calendar'
                  ? 'bg-blue-600 text-white'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              <CalendarDays className="h-3.5 w-3.5" />
              Calendar
            </button>
            <button
              type="button"
              onClick={() => {
                setPrefReminderOn(user?.preferences?.reminder_notifications ?? true);
                setPrefEmailOn(user?.preferences?.email_notifications ?? true);
                setPrefLeadHours(user?.preferences?.reminder_lead_hours ?? 24);
                setShowReminderModal(true);
              }}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:border-violet-500/40 hover:text-white"
            >
              <Bell className="h-3.5 w-3.5 text-violet-400" />
              Reminders
            </button>
          </div>

          <div className="inline-flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => exportTasksFile('csv', buildExportParams())}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
            >
              <Download className="h-3.5 w-3.5" />
              CSV
            </button>
            <button
              type="button"
              onClick={() => exportTasksFile('pdf', buildExportParams())}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
            >
              <Download className="h-3.5 w-3.5" />
              PDF
            </button>
          </div>
        </div>
      </section>

      {/* KPI Strip */}
      <section className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-4">
          <p className="text-xs text-slate-400">Open Tasks</p>
          <p className="mt-1.5 text-2xl font-bold text-white">{stats.pending + stats.inProgress}</p>
        </div>
        <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-4">
          <p className="text-xs text-slate-400">In Progress</p>
          <p className="mt-1.5 text-2xl font-bold text-blue-400">{stats.inProgress}</p>
        </div>
        <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-4">
          <p className="text-xs text-slate-400">Completed</p>
          <p className="mt-1.5 text-2xl font-bold text-emerald-400">{stats.completed}</p>
        </div>
        <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-4">
          <p className="text-xs text-slate-400">Overdue Deadlines</p>
          <p className="mt-1.5 text-2xl font-bold text-rose-400">{stats.overdue}</p>
        </div>
        <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-4">
          <p className="flex items-center gap-1.5 text-xs text-slate-400">
            <BarChart3 className="h-3.5 w-3.5 text-violet-400" />
            Completion Rate
          </p>
          <p className="mt-1.5 text-2xl font-bold text-violet-300">
            {taskStats ? `${taskStats.completion_rate}%` : '0%'}
          </p>
        </div>
      </section>

      {/* Team Breakdown Strip (in Team scope) */}
      {scope === 'team' && taskStats?.by_assignee?.length > 0 && (
        <section className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-4">
          <p className="mb-2.5 text-xs font-semibold tracking-wider text-slate-400 uppercase">
            Team Workload &amp; Completion
          </p>
          <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            {taskStats.by_assignee.slice(0, 8).map((member) => {
              const rate = member.total > 0 ? Math.round((member.completed / member.total) * 100) : 0;
              return (
                <div
                  key={member.assignee_name}
                  className="rounded-xl border border-slate-800 bg-[#111827]/70 p-3"
                >
                  <div className="flex items-center justify-between text-xs">
                    <span className="truncate font-semibold text-white">{member.assignee_name}</span>
                    <span className="font-mono text-[11px] text-violet-300">{rate}%</span>
                  </div>
                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-violet-500 to-emerald-400"
                      style={{ width: `${rate}%` }}
                    />
                  </div>
                  <p className="mt-1.5 text-[10px] text-slate-400">
                    {member.completed}/{member.total} done
                    {member.overdue > 0 ? ` · ${member.overdue} overdue` : ''}
                  </p>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* Filter Toolbar */}
      <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-5">
        <div className="flex flex-col justify-between gap-4 xl:flex-row xl:items-center">
          <div className="flex flex-1 flex-wrap items-center gap-2.5">
            <div className="relative w-full sm:w-56">
              <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search tasks or assignees..."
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
              <option value="pending">Pending</option>
              <option value="in_progress">In Progress</option>
              <option value="completed">Completed</option>
              <option value="overdue">Overdue</option>
            </select>

            <select
              aria-label="Filter by priority"
              value={priorityFilter}
              onChange={(e) => setPriorityFilter(e.target.value)}
              className="rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none"
            >
              <option value="all">All Priorities</option>
              <option value="high">High Priority</option>
              <option value="medium">Medium Priority</option>
              <option value="low">Low Priority</option>
            </select>

            <select
              aria-label="Filter by meeting"
              value={meetingFilter}
              onChange={(e) => setMeetingFilter(e.target.value)}
              className="rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none"
            >
              <option value="">All Meetings</option>
              {meetings.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.title}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter by assignee"
              value={assigneeFilter}
              onChange={(e) => setAssigneeFilter(e.target.value)}
              className="rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none"
            >
              <option value="">All Users</option>
              {assignees.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.full_name}
                </option>
              ))}
            </select>

            <button
              type="button"
              onClick={() => setOverdueOnly((v) => !v)}
              className={`rounded-xl border px-3 py-2 text-xs font-medium transition ${
                overdueOnly
                  ? 'border-rose-500/40 bg-rose-500/15 text-rose-200'
                  : 'border-slate-800 bg-[#111827] text-slate-400 hover:text-slate-200'
              }`}
            >
              Overdue Only
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {recordings.length > 0 && (
              <button
                type="button"
                onClick={() => setShowExtractModal(true)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-violet-500/40 bg-violet-500/15 px-3.5 py-2 text-xs font-semibold text-violet-200 hover:bg-violet-500/25"
              >
                <Sparkles className="h-3.5 w-3.5" />
                Extract from Transcript
              </button>
            )}
            <button
              type="button"
              onClick={() => setShowCreateModal(true)}
              className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white shadow-lg shadow-violet-600/20 hover:brightness-110"
            >
              <Plus className="h-4 w-4" />
              New Action Item
            </button>
            <button
              type="button"
              onClick={() => {
                setPrefReminderOn(user?.preferences?.reminder_notifications ?? true);
                setPrefEmailOn(user?.preferences?.email_notifications ?? true);
                setPrefLeadHours(user?.preferences?.reminder_lead_hours ?? 24);
                setShowReminderModal(true);
              }}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:border-violet-500/40 hover:text-white"
            >
              <Bell className="h-3.5 w-3.5 text-violet-400" />
              Reminders
            </button>
          </div>

          <div className="inline-flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => exportTasksFile('csv', buildExportParams())}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
            >
              <Download className="h-3.5 w-3.5" />
              CSV
            </button>
            <button
              type="button"
              onClick={() => exportTasksFile('pdf', buildExportParams())}
              className="inline-flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
            >
              <Download className="h-3.5 w-3.5" />
              PDF
            </button>
          </div>
        </div>
      </section>

      {/* Calendar or List View */}
      {viewMode === 'calendar' ? (
        <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-5">
          <div className="mb-4 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-base font-semibold text-white">
              <CalendarDays className="h-4 w-4 text-violet-400" />
              {monthLabel}
            </h3>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() =>
                  setCalMonth((prev) =>
                    prev.month === 0
                      ? { year: prev.year - 1, month: 11 }
                      : { year: prev.year, month: prev.month - 1 }
                  )
                }
                className="rounded-lg border border-slate-700 bg-slate-900 p-1.5 text-slate-300 hover:text-white"
                aria-label="Previous month"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() =>
                  setCalMonth((prev) =>
                    prev.month === 11
                      ? { year: prev.year + 1, month: 0 }
                      : { year: prev.year, month: prev.month + 1 }
                  )
                }
                className="rounded-lg border border-slate-700 bg-slate-900 p-1.5 text-slate-300 hover:text-white"
                aria-label="Next month"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          </div>

          <div className="grid grid-cols-7 gap-2 text-center text-[11px] font-semibold text-slate-400">
            {['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].map((d) => (
              <div key={d} className="py-1">
                {d}
              </div>
            ))}
          </div>

          <div className="mt-1 grid grid-cols-7 gap-2">
            {calendarCells.map((cell, idx) => {
              if (!cell) {
                return <div key={`empty-${idx}`} className="min-h-24 rounded-xl bg-[#070b14]/40" />;
              }
              const dayTasks = tasksByDate[cell.key] || [];
              return (
                <div
                  key={cell.key}
                  className="min-h-24 rounded-xl border border-slate-800/80 bg-[#111827]/60 p-2"
                >
                  <p className="text-[11px] font-semibold text-slate-300">{cell.day}</p>
                  <div className="mt-1.5 space-y-1">
                    {dayTasks.map((t) => (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() => handleOpenHistory(t)}
                        className={`block w-full truncate rounded px-1.5 py-0.5 text-left text-[10px] font-medium ${
                          t.status === 'completed'
                            ? 'bg-emerald-500/20 text-emerald-300 line-through'
                            : t.is_overdue
                              ? 'bg-rose-500/25 text-rose-200'
                              : 'bg-violet-500/20 text-violet-200'
                        }`}
                        title={`${t.title} (${t.assignee_name || 'Unassigned'})`}
                      >
                        {t.title}
                      </button>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      ) : (
        <section className="space-y-3">
          {loading ? (
            <div className="flex items-center justify-center rounded-2xl border border-slate-800 bg-[#0b1120] p-12 text-xs text-slate-400">
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              Loading action items...
            </div>
          ) : tasks.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-800 bg-[#0b1120]/70 p-10 text-center">
              <ListTodo className="mx-auto h-8 w-8 text-slate-500" />
              <p className="mt-3 text-sm font-semibold text-white">No action items found</p>
              <p className="mt-1 text-xs text-slate-400">
                Generate an AI summary, extract tasks from a transcript, or create a manual task above.
              </p>
              <div className="mt-4 flex justify-center gap-2">
                <Link
                  to="/summaries"
                  className="inline-flex items-center gap-1.5 rounded-xl border border-violet-500/30 bg-violet-500/15 px-4 py-2 text-xs font-semibold text-violet-200 hover:bg-violet-500/25"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  Open AI Summaries
                </Link>
              </div>
            </div>
          ) : (
            tasks.map((task) => (
              <div
                key={task.id}
                className={`rounded-2xl border p-5 transition ${
                  task.is_overdue
                    ? 'border-rose-500/40 bg-rose-500/5'
                    : 'border-slate-800/90 bg-[#0b1120]'
                }`}
              >
                <div className="flex flex-col justify-between gap-4 xl:flex-row xl:items-center">
                  <div className="min-w-0 flex-1 space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          handleUpdate(task.id, {
                            status: task.status === 'completed' ? 'pending' : 'completed',
                          })
                        }
                        className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-md border transition ${
                          task.status === 'completed'
                            ? 'border-emerald-500 bg-emerald-500 text-white'
                            : 'border-slate-600 hover:border-violet-400'
                        }`}
                        title="Toggle completed"
                      >
                        {task.status === 'completed' && <Check className="h-3.5 w-3.5" />}
                      </button>

                      <button
                        type="button"
                        onClick={() => handleOpenDetail(task)}
                        className={`text-left text-sm font-semibold transition hover:text-violet-300 ${
                          task.status === 'completed' ? 'text-slate-500 line-through' : 'text-white'
                        }`}
                      >
                        {task.title}
                      </button>

                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-medium capitalize ${
                          PRIORITY_BADGES[task.priority] || PRIORITY_BADGES.medium
                        }`}
                      >
                        {task.priority}
                      </span>

                      {task.is_overdue && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-rose-500/40 bg-rose-500/20 px-2 py-0.5 text-[10px] font-semibold text-rose-200">
                          <AlertTriangle className="h-3 w-3" />
                          Overdue
                        </span>
                      )}

                      {task.is_ai_generated && !task.is_confirmed ? (
                        <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[10px] text-amber-300">
                          AI Suggested
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] text-emerald-300">
                          <CheckCircle2 className="h-3 w-3" />
                          Confirmed
                        </span>
                      )}
                    </div>

                    {task.description && (
                      <p className="text-xs text-slate-300">{task.description}</p>
                    )}

                    <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-400">
                      {(task.meeting_title || task.recording_title) && (
                        <span className="inline-flex items-center gap-1 text-slate-300">
                          <FileText className="h-3 w-3 text-violet-400" />
                          {task.meeting_title || task.recording_title}
                        </span>
                      )}
                      {task.recording_id && (
                        <Link
                          to={`/summaries/${task.recording_id}`}
                          className="text-violet-400 hover:text-violet-300"
                        >
                          View Summary
                        </Link>
                      )}
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3 w-3" />
                        Due: {formatDueDate(task.due_date)}
                      </span>
                      {task.source_quote && (
                        <span className="italic text-slate-400">
                          {task.source_timestamp ? `[${task.source_timestamp}] ` : ''}
                          &ldquo;{task.source_quote}&rdquo;
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Task Assignment, Deadline, Status & Actions */}
                  <div className="flex flex-wrap items-center gap-2">
                    <select
                      aria-label={`Status for ${task.title}`}
                      value={task.status}
                      onChange={(e) => handleUpdate(task.id, { status: e.target.value })}
                      className="rounded-lg border border-slate-700 bg-[#111827] px-2.5 py-1.5 text-xs text-slate-200 outline-none"
                    >
                      <option value="pending">Pending</option>
                      <option value="in_progress">In Progress</option>
                      <option value="completed">Completed</option>
                    </select>

                    <select
                      aria-label={`Priority for ${task.title}`}
                      value={task.priority}
                      onChange={(e) => handleUpdate(task.id, { priority: e.target.value })}
                      className="rounded-lg border border-slate-700 bg-[#111827] px-2.5 py-1.5 text-xs text-slate-200 outline-none"
                    >
                      <option value="low">Low</option>
                      <option value="medium">Medium</option>
                      <option value="high">High</option>
                    </select>

                    <select
                      aria-label={`Assignee for ${task.title}`}
                      value={task.assignee_user_id || ''}
                      onChange={(e) => {
                        const val = e.target.value;
                        if (!val) {
                          handleUpdate(task.id, {
                            assignee_user_id: null,
                            assignee_name: null,
                          });
                        } else {
                          const picked = assignees.find((u) => u.id === Number(val));
                          handleUpdate(task.id, {
                            assignee_user_id: Number(val),
                            assignee_name: picked?.full_name || null,
                          });
                        }
                      }}
                      className="rounded-lg border border-slate-700 bg-[#111827] px-2.5 py-1.5 text-xs text-slate-200 outline-none"
                    >
                      <option value="">
                        {task.assignee_name ? task.assignee_name : 'Unassigned'}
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
                        aria-label={`Due date for ${task.title}`}
                        value={toDateInput(task.due_date)}
                        onChange={(e) =>
                          handleUpdate(task.id, {
                            due_date: e.target.value ? `${e.target.value}T17:00:00Z` : null,
                          })
                        }
                        className="rounded-lg border border-slate-700 bg-[#111827] py-1.5 pr-2 pl-8 text-xs text-slate-200 outline-none"
                      />
                    </div>

                    {task.is_ai_generated && !task.is_confirmed && (
                      <button
                        type="button"
                        onClick={() => handleConfirm(task.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/25"
                      >
                        <UserCheck className="h-3.5 w-3.5" />
                        Confirm
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => handleOpenDetail(task)}
                      title="Edit task details & notes"
                      className="rounded-lg border border-slate-700 bg-slate-900 p-1.5 text-slate-300 hover:text-white"
                    >
                      <Edit3 className="h-4 w-4" />
                    </button>

                    <button
                      type="button"
                      onClick={() => handleOpenHistory(task)}
                      title="Task completion & activity history"
                      className="rounded-lg border border-slate-700 bg-slate-900 p-1.5 text-slate-300 hover:text-white"
                    >
                      <History className="h-4 w-4" />
                    </button>

                    <button
                      type="button"
                      onClick={() => handleDelete(task.id)}
                      title="Delete task"
                      className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              </div>
            ))
          )}
        </section>
      )}

      {/* Create Action Item Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
          <div className="w-full max-w-lg rounded-2xl border border-slate-800 bg-[#0b1120] p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <h3 className="text-base font-semibold text-white">Create Action Item</h3>
              <button
                type="button"
                onClick={() => setShowCreateModal(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <form onSubmit={handleCreateTask} className="mt-4 space-y-4">
              <div>
                <label htmlFor="task-title" className="mb-1 block text-xs font-medium text-slate-300">
                  Task Title *
                </label>
                <input
                  id="task-title"
                  type="text"
                  required
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="e.g., Share finalized Q3 roadmap deck"
                  className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none focus:border-violet-500"
                />
              </div>

              <div>
                <label htmlFor="task-desc" className="mb-1 block text-xs font-medium text-slate-300">
                  Description
                </label>
                <textarea
                  id="task-desc"
                  rows={2}
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  placeholder="Optional details or acceptance criteria..."
                  className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none focus:border-violet-500"
                />
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="task-meeting" className="mb-1 block text-xs font-medium text-slate-300">
                    Link to Meeting
                  </label>
                  <select
                    id="task-meeting"
                    value={newMeetingId}
                    onChange={(e) => setNewMeetingId(e.target.value)}
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none"
                  >
                    <option value="">No specific meeting</option>
                    {meetings.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.title}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="task-priority" className="mb-1 block text-xs font-medium text-slate-300">
                    Priority
                  </label>
                  <select
                    id="task-priority"
                    value={newPriority}
                    onChange={(e) => setNewPriority(e.target.value)}
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none"
                  >
                    <option value="low">Low</option>
                    <option value="medium">Medium</option>
                    <option value="high">High</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="task-assignee" className="mb-1 block text-xs font-medium text-slate-300">
                    Assign To User
                  </label>
                  <select
                    id="task-assignee"
                    value={newAssigneeUserId}
                    onChange={(e) => setNewAssigneeUserId(e.target.value)}
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none"
                  >
                    <option value="">Select user or enter name</option>
                    {assignees.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.full_name}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="task-due" className="mb-1 block text-xs font-medium text-slate-300">
                    Deadline
                  </label>
                  <input
                    id="task-due"
                    type="date"
                    value={newDueDate}
                    onChange={(e) => setNewDueDate(e.target.value)}
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none"
                  />
                </div>
              </div>

              {!newAssigneeUserId && (
                <div>
                  <label htmlFor="task-assignee-name" className="mb-1 block text-xs font-medium text-slate-300">
                    Or Assignee Name
                  </label>
                  <input
                    id="task-assignee-name"
                    type="text"
                    value={newAssigneeName}
                    onChange={(e) => setNewAssigneeName(e.target.value)}
                    placeholder="e.g., Rahul Verma"
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none"
                  />
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowCreateModal(false)}
                  className="rounded-xl border border-slate-700 px-4 py-2 text-xs text-slate-300 hover:bg-slate-800"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creating}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-60"
                >
                  {creating && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Create Task
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Extract Tasks from Transcript Modal */}
      {showExtractModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-[#0b1120] p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <h3 className="text-base font-semibold text-white">Extract Tasks from Transcript</h3>
              <button
                type="button"
                onClick={() => setShowExtractModal(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleExtractFromTranscript} className="mt-4 space-y-4">
              <div>
                <label htmlFor="extract-rec" className="mb-1 block text-xs font-medium text-slate-300">
                  Completed Transcript Recording
                </label>
                <select
                  id="extract-rec"
                  value={extractRecId}
                  onChange={(e) => setExtractRecId(e.target.value)}
                  className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none"
                >
                  {recordings.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.title}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowExtractModal(false)}
                  className="rounded-xl border border-slate-700 px-4 py-2 text-xs text-slate-300 hover:bg-slate-800"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={extracting || !extractRecId}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-60"
                >
                  {extracting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Extract Tasks
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Task Activity & Completion History Modal */}
      {historyTask && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
          <div className="w-full max-w-lg rounded-2xl border border-slate-800 bg-[#0b1120] p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <div>
                <h3 className="text-base font-semibold text-white">Task History</h3>
                <p className="text-xs text-slate-400">{historyTask.title}</p>
              </div>
              <button
                type="button"
                onClick={() => setHistoryTask(null)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="mt-4 max-h-80 space-y-2.5 overflow-y-auto">
              {loadingHistory ? (
                <div className="flex items-center justify-center py-8 text-xs text-slate-400">
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Loading history...
                </div>
              ) : historyItems.length === 0 ? (
                <p className="py-6 text-center text-xs text-slate-500">
                  No activity events recorded for this task yet.
                </p>
              ) : (
                historyItems.map((ev) => (
                  <div
                    key={ev.id}
                    className="rounded-xl border border-slate-800 bg-[#111827]/70 p-3 text-xs"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-violet-300 capitalize">
                        {ev.event_type.replace('_', ' ')}
                      </span>
                      <span className="text-[10px] text-slate-500">
                        {new Date(ev.created_at).toLocaleString()}
                      </span>
                    </div>
                    <p className="mt-1 text-slate-300">
                      By {ev.actor_name || 'System'}
                      {ev.old_value || ev.new_value
                        ? `: ${ev.old_value || '—'} → ${ev.new_value || '—'}`
                        : ''}
                    </p>
                    {ev.note && <p className="mt-0.5 text-[11px] text-slate-400">{ev.note}</p>}
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* Task Details, Edit & Notes Modal */}
      {detailTask && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
          <div className="w-full max-w-xl rounded-2xl border border-slate-800 bg-[#0b1120] p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <div>
                <h3 className="text-base font-semibold text-white">Task Details &amp; Notes</h3>
                <p className="text-xs text-slate-400">
                  {detailTask.meeting_title || detailTask.recording_title || 'Workspace Task'}
                </p>
              </div>
              <button
                type="button"
                onClick={() => {
                  setDetailTask(null);
                  setTaskTranslation(null);
                }}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-800 bg-[#111827]/70 px-3 py-2">
              <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-slate-300">
                <Languages className="h-3.5 w-3.5 text-violet-400" />
                Translate Task (non-destructive)
              </span>
              <select
                aria-label="Translate task"
                defaultValue=""
                disabled={translatingTask}
                onChange={(e) => {
                  if (e.target.value) handleTranslateDetailTask(e.target.value);
                  e.target.value = '';
                }}
                className="rounded-lg border border-slate-700 bg-[#0b1120] px-2.5 py-1 text-[11px] text-slate-200 outline-none"
              >
                <option value="" disabled>
                  {translatingTask ? 'Translating...' : 'Select language...'}
                </option>
                {languages.map((lang) => (
                  <option key={lang.code} value={lang.code}>
                    {lang.name} ({lang.native_name})
                  </option>
                ))}
              </select>
            </div>

            {taskTranslation && (
              <div className="mt-3 rounded-xl border border-blue-500/25 bg-blue-500/5 p-3 text-xs">
                <p className="text-[10px] font-semibold text-blue-300 uppercase">
                  Translated Copy ({taskTranslation.target_language})
                </p>
                <p className="mt-1 font-semibold text-white">{taskTranslation.title}</p>
                {taskTranslation.description && (
                  <p className="mt-1 text-slate-300">{taskTranslation.description}</p>
                )}
              </div>
            )}

            <form onSubmit={handleSaveDetail} className="mt-4 space-y-3.5">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">Title</label>
                <input
                  type="text"
                  required
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none focus:border-violet-500"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">Description</label>
                <textarea
                  rows={2}
                  value={editDesc}
                  onChange={(e) => setEditDesc(e.target.value)}
                  className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none focus:border-violet-500"
                />
              </div>

              {detailTask.source_quote && (
                <div className="rounded-xl border border-slate-800 bg-[#111827]/60 p-3 text-xs text-slate-300">
                  <span className="font-semibold text-violet-300">Transcript Evidence: </span>
                  {detailTask.source_timestamp ? `[${detailTask.source_timestamp}] ` : ''}
                  &ldquo;{detailTask.source_quote}&rdquo;
                </div>
              )}

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">
                  Add Progress Note (optional)
                </label>
                <input
                  type="text"
                  value={editNote}
                  onChange={(e) => setEditNote(e.target.value)}
                  placeholder="e.g., Waiting on QA sign-off before Friday"
                  className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none focus:border-violet-500"
                />
              </div>

              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setDetailTask(null)}
                  className="rounded-xl border border-slate-700 px-4 py-2 text-xs text-slate-300 hover:bg-slate-800"
                >
                  Close
                </button>
                <button
                  type="submit"
                  disabled={savingDetail}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-60"
                >
                  {savingDetail && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Save Changes
                </button>
              </div>
            </form>

            <div className="mt-5 border-t border-slate-800 pt-4">
              <p className="mb-2 text-xs font-semibold text-slate-400 uppercase">Recent Activity</p>
              <div className="max-h-36 space-y-2 overflow-y-auto">
                {loadingHistory ? (
                  <p className="text-xs text-slate-500">Loading activity...</p>
                ) : historyItems.length === 0 ? (
                  <p className="text-xs text-slate-500">No history events yet.</p>
                ) : (
                  historyItems.map((ev) => (
                    <div
                      key={ev.id}
                      className="rounded-lg border border-slate-800 bg-[#111827]/70 px-3 py-2 text-[11px] text-slate-300"
                    >
                      <span className="font-semibold text-violet-300 capitalize">
                        {ev.event_type.replace('_', ' ')}
                      </span>{' '}
                      by {ev.actor_name || 'System'}
                      {ev.note ? ` — "${ev.note}"` : ''}
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Reminder Settings Modal */}
      {showReminderModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-[#0b1120] p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <h3 className="text-base font-semibold text-white">Smart Reminder Settings</h3>
              <button
                type="button"
                onClick={() => setShowReminderModal(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleSaveReminderPrefs} className="mt-4 space-y-4">
              <label className="flex cursor-pointer items-center justify-between rounded-xl border border-slate-800 bg-[#111827]/70 px-4 py-3">
                <div>
                  <p className="text-xs font-semibold text-white">In-App Task Reminders</p>
                  <p className="text-[11px] text-slate-400">Upcoming deadlines &amp; overdue alerts</p>
                </div>
                <input
                  type="checkbox"
                  checked={prefReminderOn}
                  onChange={(e) => setPrefReminderOn(e.target.checked)}
                  className="h-4 w-4 accent-violet-600"
                />
              </label>

              <label className="flex cursor-pointer items-center justify-between rounded-xl border border-slate-800 bg-[#111827]/70 px-4 py-3">
                <div>
                  <p className="text-xs font-semibold text-white">Email Digests (when SMTP configured)</p>
                  <p className="text-[11px] text-slate-400">Receive task reminders via email</p>
                </div>
                <input
                  type="checkbox"
                  checked={prefEmailOn}
                  onChange={(e) => setPrefEmailOn(e.target.checked)}
                  className="h-4 w-4 accent-violet-600"
                />
              </label>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-300">
                  Remind Me Before Deadline (Hours)
                </label>
                <input
                  type="number"
                  min={1}
                  max={168}
                  value={prefLeadHours}
                  onChange={(e) => setPrefLeadHours(e.target.value)}
                  className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3 py-2 text-xs text-white outline-none focus:border-violet-500"
                />
              </div>

              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowReminderModal(false)}
                  className="rounded-xl border border-slate-700 px-4 py-2 text-xs text-slate-300 hover:bg-slate-800"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={savingReminderPrefs}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-60"
                >
                  {savingReminderPrefs && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Save Settings
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
