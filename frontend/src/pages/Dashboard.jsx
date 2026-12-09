import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  ArrowUpRight,
  Bell,
  Bot,
  Calendar,
  CheckCircle2,
  Clock,
  FileAudio,
  FileText,
  Globe,
  ListTodo,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Upload,
  Users,
  Video,
} from 'lucide-react';
import Avatar from '../components/common/Avatar';
import { useAuth } from '../hooks/useAuth';
import { extractApiError } from '../services/api';
import { getDashboardOverview } from '../services/userService';
import { getCopy, getLanguageLabel } from '../utils/i18n';

export default function Dashboard() {
  const { user, languages } = useAuth();
  const [overview, setOverview] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadOverview = useCallback(() => {
    setLoading(true);
    setError('');
    getDashboardOverview()
      .then((data) => {
        setOverview(data);
      })
      .catch((err) => {
        setError(extractApiError(err, 'Unable to load dashboard metrics.'));
      })
      .finally(() => {
        setLoading(false);
      });
  }, []);

  useEffect(() => {
    let active = true;
    getDashboardOverview()
      .then((data) => {
        if (active) setOverview(data);
      })
      .catch((err) => {
        if (active) setError(extractApiError(err, 'Unable to load dashboard metrics.'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const copy = getCopy(user?.preferred_language);
  const stats = overview?.stats || {};

  const metricCards = [
    {
      label: copy.totalMeetings,
      value: stats.total_meetings ?? 0,
      icon: Calendar,
      accent: 'text-violet-400 bg-violet-500/10 border-violet-500/20',
    },
    {
      label: copy.upcomingMeetings,
      value: stats.upcoming_meetings ?? 0,
      icon: Clock,
      accent: 'text-blue-400 bg-blue-500/10 border-blue-500/20',
    },
    {
      label: copy.completedMeetings,
      value: stats.completed_meetings ?? 0,
      icon: CheckCircle2,
      accent: 'text-emerald-400 bg-emerald-500/10 border-emerald-500/20',
    },
    {
      label: copy.pendingTasks,
      value: stats.pending_tasks ?? 0,
      icon: ListTodo,
      accent: 'text-amber-400 bg-amber-500/10 border-amber-500/20',
    },
    {
      label: copy.completedTasks,
      value: stats.completed_tasks ?? 0,
      icon: Sparkles,
      accent: 'text-cyan-400 bg-cyan-500/10 border-cyan-500/20',
    },
    {
      label: copy.upcomingReminders,
      value: stats.upcoming_reminders ?? 0,
      icon: Bell,
      accent: 'text-rose-400 bg-rose-500/10 border-rose-500/20',
    },
  ];

  const quickActions = [
    {
      label: copy.meeting?.startNow || 'Start New Meeting',
      desc: 'Create an instant room',
      to: '/meetings/create',
      icon: Video,
      primary: true,
    },
    {
      label: copy.meeting?.joinMeeting || 'Join Meeting',
      desc: 'Enter with meeting ID',
      to: '/meetings/join',
      icon: Users,
    },
    {
      label: copy.uploadRecording || 'Upload Recording',
      desc: 'Transcribe audio or video',
      to: '/recordings',
      icon: Upload,
    },
    {
      label: copy.viewMeetings || 'View Meetings',
      desc: 'Schedule & history',
      to: '/meetings',
      icon: Calendar,
    },
    {
      label: copy.viewTasks || 'View Tasks',
      desc: 'Action items & deadlines',
      to: '/tasks',
      icon: ListTodo,
    },
    {
      label: copy.openAssistant || 'Open AI Assistant',
      desc: 'Ask about your meetings',
      to: '/chatbot',
      icon: Bot,
    },
  ];

  return (
    <div className="space-y-6">
      {/* Welcome Banner */}
      <section className="relative overflow-hidden rounded-2xl border border-slate-800/90 bg-gradient-to-br from-[#0f172a] via-[#0b1120] to-[#111827] p-6 sm:p-7">
        <div className="pointer-events-none absolute -top-20 -right-20 h-60 w-60 rounded-full bg-violet-600/15 blur-3xl" />
        <div className="relative flex flex-col justify-between gap-6 md:flex-row md:items-center">
          <div className="flex items-start gap-4 sm:items-center">
            <Avatar user={user} size="lg" />
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-violet-500/30 bg-violet-500/10 px-2.5 py-0.5 text-[11px] font-medium text-violet-300">
                  <Globe className="h-3 w-3" />
                  {getLanguageLabel(user?.preferred_language, languages)}
                </span>
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                  <ShieldCheck className="h-3 w-3" />
                  {stats.active_sessions ?? 1} Active Session
                </span>
              </div>
              <h2 className="mt-2 text-2xl font-bold tracking-tight text-white">
                {copy.welcomeBack}, {user?.full_name}
              </h2>
              <p className="mt-1 text-sm text-slate-400">
                {user?.job_title ? `${user.job_title} · ` : ''}
                {copy.dashboardSubtitle}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Link
              to="/settings"
              className="rounded-xl border border-slate-700/80 bg-slate-900/70 px-4 py-2 text-xs font-semibold text-slate-200 transition hover:border-slate-600 hover:bg-slate-800"
            >
              {copy.editLanguage || 'Edit Profile & Language'}
            </Link>
            <button
              type="button"
              onClick={loadOverview}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
              {copy.refresh || 'Refresh'}
            </button>
          </div>
        </div>
      </section>

      {error && (
        <div className="flex items-center justify-between rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
          <span>{error}</span>
          <button
            type="button"
            onClick={loadOverview}
            className="rounded-lg border border-rose-400/30 px-3 py-1 text-xs font-medium hover:bg-rose-500/20"
          >
            Retry
          </button>
        </div>
      )}

      {/* Metrics Grid */}
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {loading
          ? Array.from({ length: 6 }).map((_, idx) => (
              <div
                key={idx}
                className="h-28 animate-pulse rounded-2xl border border-slate-800/80 bg-[#0b1120] p-5"
              />
            ))
          : metricCards.map((card) => {
              const Icon = card.icon;
              return (
                <div
                  key={card.label}
                  className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-5 transition hover:border-slate-700"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-medium text-slate-400">{card.label}</span>
                    <div
                      className={`flex h-9 w-9 items-center justify-center rounded-xl border ${card.accent}`}
                    >
                      <Icon className="h-4 w-4" />
                    </div>
                  </div>
                  <p className="mt-3 text-3xl font-bold tracking-tight text-white">{card.value}</p>
                </div>
              );
            })}
      </section>

      {/* Quick Actions */}
      <section>
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-sm font-semibold tracking-wider text-slate-400 uppercase">
            {copy.quickActions}
          </h3>
        </div>
        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
          {quickActions.map((action) => {
            const Icon = action.icon;
            return (
              <Link
                key={action.label}
                to={action.to}
                className={`group flex items-center justify-between rounded-2xl border p-4 transition ${
                  action.primary
                    ? 'border-violet-500/40 bg-gradient-to-r from-violet-600/20 to-blue-600/15 hover:border-violet-400/60'
                    : 'border-slate-800/80 bg-[#0b1120] hover:border-slate-700 hover:bg-[#0f172a]'
                }`}
              >
                <div className="flex items-center gap-3.5">
                  <div
                    className={`flex h-10 w-10 items-center justify-center rounded-xl border ${
                      action.primary
                        ? 'border-violet-500/40 bg-violet-600/30 text-white'
                        : 'border-slate-800 bg-[#111827] text-violet-400'
                    }`}
                  >
                    <Icon className="h-4 w-4" />
                  </div>
                  <div>
                    <p className="text-sm font-semibold text-white">{action.label}</p>
                    <p className="text-xs text-slate-400">{action.desc}</p>
                  </div>
                </div>
                <ArrowUpRight className="h-4 w-4 text-slate-500 transition group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-white" />
              </Link>
            );
          })}
        </div>
      </section>

      {/* Activity Analytics & Recent Lists */}
      <section className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        {/* Recent Meetings & Activity Card */}
        <div className="space-y-5 lg:col-span-2">
          <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-6">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="flex items-center gap-2 text-base font-semibold text-white">
                  <Activity className="h-4 w-4 text-violet-400" />
                  Meeting Activity Analytics
                </h3>
                <p className="mt-0.5 text-xs text-slate-400">
                  Live 7-day meeting activity from SQLite
                </p>
              </div>
              <span className="rounded-lg border border-slate-800 bg-[#111827] px-2.5 py-1 text-[11px] font-medium text-slate-300">
                Last 7 days
              </span>
            </div>

            <div className="mt-6 grid grid-cols-7 gap-2 rounded-xl border border-slate-800/70 bg-[#111827]/50 p-4">
              {(overview?.activity_series || []).map((day) => (
                <div key={day.date} className="flex flex-col items-center gap-2">
                  <div className="flex h-24 w-full items-end justify-center">
                    <div
                      className="w-4 rounded-t-md bg-gradient-to-t from-violet-600/80 to-blue-500/80 transition-all"
                      style={{ height: `${Math.max(8, (day.meetings || 0) * 18)}px` }}
                      title={`${day.date}: ${day.meetings} meetings, ${day.tasks_completed || 0} tasks completed`}
                    />
                  </div>
                  <span className="text-[11px] font-medium text-slate-400">{day.label}</span>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-6">
            <div className="flex items-center justify-between">
              <h3 className="flex items-center gap-2 text-base font-semibold text-white">
                <Video className="h-4 w-4 text-blue-400" />
                {copy.recentMeetings || 'Recent Meetings'}
              </h3>
              <Link to="/meetings" className="text-xs font-medium text-violet-400 hover:text-violet-300">
                View all
              </Link>
            </div>
            {(overview?.recent_meetings || []).length === 0 ? (
              <p className="mt-4 text-xs text-slate-500">
                No meetings created yet. Start or schedule one from the Meetings page.
              </p>
            ) : (
              <div className="mt-4 space-y-2.5">
                {overview.recent_meetings.map((m) => (
                  <div
                    key={m.id}
                    className="flex items-center justify-between gap-3 rounded-xl border border-slate-800 bg-[#111827]/70 px-4 py-3"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium text-white">{m.title}</p>
                      <p className="font-mono text-[11px] text-slate-400">
                        {m.meeting_code} · <span className="capitalize">{m.status}</span>
                      </p>
                    </div>
                    {m.status !== 'completed' && (
                      <Link
                        to={`/meeting/${m.meeting_code}`}
                        className="shrink-0 rounded-lg bg-violet-600/20 px-3 py-1.5 text-xs font-semibold text-violet-300 transition hover:bg-violet-600/30"
                      >
                        Join
                      </Link>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Recent Summaries & Reminders */}
        <div className="space-y-5">
          <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-5">
            <div className="flex items-center justify-between">
              <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
                <FileText className="h-4 w-4 text-blue-400" />
                Recent AI Summaries
              </h3>
              <Link to="/summaries" className="text-xs font-medium text-violet-400 hover:text-violet-300">
                View all
              </Link>
            </div>
            {(overview?.recent_summaries || []).length === 0 ? (
              <div className="mt-4 rounded-xl border border-dashed border-slate-800 bg-[#111827]/40 p-4 text-center">
                <FileAudio className="mx-auto h-6 w-6 text-slate-500" />
                <p className="mt-2 text-xs font-medium text-slate-300">No summaries generated yet</p>
                <p className="mt-1 text-[11px] text-slate-500">
                  Summaries appear here after a meeting or uploaded recording is processed.
                </p>
              </div>
            ) : (
              <div className="mt-4 space-y-2.5">
                {overview.recent_summaries.map((s) => (
                  <Link
                    key={s.id}
                    to={`/summaries/${s.recording_id}`}
                    className="block rounded-xl border border-slate-800 bg-[#111827]/70 p-3 transition hover:border-violet-500/40"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <p className="truncate text-xs font-semibold text-white">{s.title}</p>
                      <span className="shrink-0 rounded-full border border-violet-500/30 bg-violet-500/10 px-2 py-0.5 text-[10px] text-violet-300 capitalize">
                        {s.summary_format}
                      </span>
                    </div>
                    <p className="mt-1 line-clamp-2 text-[11px] text-slate-400">
                      {s.executive_summary}
                    </p>
                    <p className="mt-1.5 text-[10px] text-slate-500">
                      {s.action_items_count} action item{s.action_items_count === 1 ? '' : 's'}
                    </p>
                  </Link>
                ))}
              </div>
            )}
          </div>

          <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-5">
            <div className="flex items-center justify-between">
              <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
                <Bell className="h-4 w-4 text-violet-400" />
                Upcoming Deadlines
                {(stats.overdue_tasks ?? 0) > 0 && (
                  <span className="rounded-full border border-rose-500/40 bg-rose-500/15 px-2 py-0.5 text-[10px] font-medium text-rose-300">
                    {stats.overdue_tasks} overdue
                  </span>
                )}
              </h3>
              <div className="flex items-center gap-3">
                <Link to="/tasks?scope=mine" className="text-xs font-medium text-blue-400 hover:text-blue-300">
                  My Tasks
                </Link>
                <Link to="/tasks" className="text-xs font-medium text-violet-400 hover:text-violet-300">
                  View all
                </Link>
              </div>
            </div>
            {(overview?.upcoming_reminders || []).length === 0 ? (
              <div className="mt-4 rounded-xl border border-dashed border-slate-800 bg-[#111827]/40 p-4 text-center">
                <Clock className="mx-auto h-6 w-6 text-slate-500" />
                <p className="mt-2 text-xs font-medium text-slate-300">No active deadlines</p>
                <p className="mt-1 text-[11px] text-slate-500">
                  Action-item deadlines and follow-up alerts will appear here.
                </p>
              </div>
            ) : (
              <div className="mt-4 space-y-2.5">
                {overview.upcoming_reminders.map((rem) => (
                  <Link
                    key={rem.id}
                    to="/tasks"
                    className={`block rounded-xl border p-3 transition hover:border-violet-500/40 ${
                      rem.is_overdue
                        ? 'border-rose-500/30 bg-rose-500/5'
                        : 'border-slate-800 bg-[#111827]/70'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <p className="truncate text-xs font-semibold text-white">{rem.title}</p>
                      {rem.is_overdue && (
                        <span className="shrink-0 rounded-full border border-rose-500/40 bg-rose-500/15 px-1.5 py-0.5 text-[10px] font-medium text-rose-300">
                          Overdue
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-[11px] text-slate-400">
                      {rem.assignee_name ? `${rem.assignee_name} · ` : ''}
                      Due {rem.due_date ? new Date(rem.due_date).toLocaleDateString() : 'TBD'}
                    </p>
                  </Link>
                ))}
              </div>
            )}
          </div>

          <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-5">
            <div className="flex items-center justify-between">
              <h3 className="flex items-center gap-2 text-sm font-semibold text-white">
                <ShieldAlert className="h-4 w-4 text-amber-400" />
                Meeting Issue Alerts
                {(stats.open_issues ?? 0) > 0 && (
                  <span className="rounded-full border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-[10px] font-medium text-amber-300">
                    {stats.open_issues} open
                  </span>
                )}
              </h3>
              <Link to="/issues" className="text-xs font-medium text-violet-400 hover:text-violet-300">
                Open Monitor
              </Link>
            </div>
            {(overview?.issue_alerts || []).length === 0 ? (
              <div className="mt-4 rounded-xl border border-dashed border-slate-800 bg-[#111827]/40 p-4 text-center">
                <ShieldCheck className="mx-auto h-6 w-6 text-emerald-400" />
                <p className="mt-2 text-xs font-medium text-slate-300">No open issue alerts</p>
                <p className="mt-1 text-[11px] text-slate-500">
                  Content safety, transcription, and recording alerts appear here.
                </p>
              </div>
            ) : (
              <div className="mt-4 space-y-2.5">
                {overview.issue_alerts.map((alert) => (
                  <Link
                    key={alert.id}
                    to={alert.recording_id ? `/issues/${alert.recording_id}` : '/issues'}
                    className={`block rounded-xl border p-3 transition hover:border-violet-500/40 ${
                      alert.severity === 'critical' || alert.severity === 'high'
                        ? 'border-rose-500/35 bg-rose-500/5'
                        : 'border-slate-800 bg-[#111827]/70'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <p className="truncate text-xs font-semibold text-white">{alert.title}</p>
                      <span className="shrink-0 rounded-full border border-rose-500/30 bg-rose-500/10 px-1.5 py-0.5 text-[10px] font-medium text-rose-300 uppercase">
                        {alert.severity}
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-slate-400">
                      [{alert.timestamp}] {alert.meeting_title || alert.recording_title || alert.category}
                    </p>
                  </Link>
                ))}
              </div>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
