import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Bell, Check, CheckCheck, Globe, Menu, Moon, RefreshCw, Sun } from 'lucide-react';
import { useAuth } from '../../hooks/useAuth';
import { useTheme } from '../../hooks/useTheme';
import { useToast } from '../../hooks/useToast';
import { extractApiError } from '../../services/api';
import {
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  runReminderCheck,
} from '../../services/notificationService';
import { updateMyPreferences } from '../../services/userService';
import Avatar from '../common/Avatar';

export default function TopBar({ title, onOpenMenu }) {
  const { user, languages, refreshUser } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const { showToast } = useToast();
  const navigate = useNavigate();
  const dropdownRef = useRef(null);

  const [updatingLang, setUpdatingLang] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [notifications, setNotifications] = useState([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [checkingReminders, setCheckingReminders] = useState(false);

  const fetchNotifications = useCallback(() => {
    listNotifications({ limit: 25 })
      .then((data) => {
        setNotifications(data.notifications || []);
        setUnreadCount(data.unread_count || 0);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    fetchNotifications();
    const timer = setInterval(fetchNotifications, 45000);
    return () => clearInterval(timer);
  }, [fetchNotifications]);

  useEffect(() => {
    function handleOutsideClick(e) {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target)) {
        setNotifOpen(false);
      }
    }
    document.addEventListener('mousedown', handleOutsideClick);
    return () => document.removeEventListener('mousedown', handleOutsideClick);
  }, []);

  async function handleQuickLanguageChange(event) {
    const newCode = event.target.value;
    if (!newCode || newCode === user?.preferred_language) return;

    setUpdatingLang(true);
    try {
      await updateMyPreferences({ interface_language: newCode });
      await refreshUser();
      showToast('Preferred interface language updated.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to update language.'), 'error');
    } finally {
      setUpdatingLang(false);
    }
  }

  async function handleCheckReminders() {
    setCheckingReminders(true);
    try {
      const res = await runReminderCheck();
      fetchNotifications();
      const totalNew = (res.upcoming_sent || 0) + (res.overdue_sent || 0);
      showToast(
        totalNew > 0
          ? `Dispatched ${totalNew} new task reminder${totalNew === 1 ? '' : 's'}.`
          : 'No new deadline reminders due right now.',
        totalNew > 0 ? 'info' : 'success'
      );
    } catch (err) {
      showToast(extractApiError(err, 'Could not run reminder check.'), 'error');
    } finally {
      setCheckingReminders(false);
    }
  }

  async function handleMarkRead(notif) {
    try {
      if (!notif.is_read) {
        await markNotificationRead(notif.id);
        setNotifications((prev) =>
          prev.map((n) => (n.id === notif.id ? { ...n, is_read: true } : n))
        );
        setUnreadCount((c) => Math.max(0, c - 1));
      }
      if (notif.link_url) {
        setNotifOpen(false);
        navigate(notif.link_url);
      }
    } catch {
      // ignore
    }
  }

  async function handleMarkAllRead() {
    try {
      await markAllNotificationsRead();
      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })));
      setUnreadCount(0);
    } catch (err) {
      showToast(extractApiError(err, 'Failed to clear notifications.'), 'error');
    }
  }

  return (
    <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center justify-between border-b border-slate-800/80 bg-[#070b14]/90 px-4 backdrop-blur sm:px-6">
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={onOpenMenu}
          className="rounded-xl border border-slate-800 bg-[#0b1120] p-2 text-slate-300 transition hover:bg-slate-800 hover:text-white lg:hidden"
          aria-label="Open navigation menu"
        >
          <Menu className="h-5 w-5" />
        </button>
        <h1 className="text-base font-semibold text-white sm:text-lg">{title}</h1>
      </div>

      <div className="flex items-center gap-3">
        {/* Light / Dark Mode Toggle */}
        <button
          type="button"
          onClick={toggleTheme}
          title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          className="flex h-9 w-9 items-center justify-center rounded-xl border border-slate-800 bg-[#0b1120] text-slate-300 transition hover:border-slate-700 hover:text-white"
        >
          {theme === 'dark' ? <Sun className="h-4 w-4 text-amber-300" /> : <Moon className="h-4 w-4 text-violet-600" />}
        </button>

        {/* In-App Notification Center */}
        <div className="relative" ref={dropdownRef}>
          <button
            type="button"
            onClick={() => {
              const next = !notifOpen;
              setNotifOpen(next);
              if (next) fetchNotifications();
            }}
            aria-label="Notifications"
            className="relative flex h-9 w-9 items-center justify-center rounded-xl border border-slate-800 bg-[#0b1120] text-slate-300 transition hover:border-slate-700 hover:text-white"
          >
            <Bell className="h-4 w-4" />
            {unreadCount > 0 && (
              <span className="absolute -top-1 -right-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-500 px-1 text-[10px] font-bold text-white">
                {unreadCount > 9 ? '9+' : unreadCount}
              </span>
            )}
          </button>

          {notifOpen && (
            <div className="absolute right-0 mt-2 w-80 overflow-hidden rounded-2xl border border-slate-800 bg-[#0b1120] shadow-2xl sm:w-96">
              <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
                <div>
                  <p className="text-xs font-semibold text-white">Notification Center</p>
                  <p className="text-[11px] text-slate-400">{unreadCount} unread</p>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={handleCheckReminders}
                    disabled={checkingReminders}
                    title="Scan task deadlines now"
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-300 hover:text-white disabled:opacity-50"
                  >
                    <RefreshCw className={`h-3 w-3 ${checkingReminders ? 'animate-spin' : ''}`} />
                    Check
                  </button>
                  {unreadCount > 0 && (
                    <button
                      type="button"
                      onClick={handleMarkAllRead}
                      className="inline-flex items-center gap-1 rounded-lg border border-violet-500/30 bg-violet-500/10 px-2 py-1 text-[11px] font-medium text-violet-300 hover:bg-violet-500/20"
                    >
                      <CheckCheck className="h-3 w-3" />
                      Read all
                    </button>
                  )}
                </div>
              </div>

              <div className="max-h-80 divide-y divide-slate-800/80 overflow-y-auto">
                {notifications.length === 0 ? (
                  <p className="px-4 py-8 text-center text-xs text-slate-500">
                    No notifications yet. Smart task reminders and meeting alerts appear here.
                  </p>
                ) : (
                  notifications.map((n) => (
                    <button
                      key={n.id}
                      type="button"
                      onClick={() => handleMarkRead(n)}
                      className={`flex w-full items-start gap-3 px-4 py-3 text-left transition hover:bg-slate-900/70 ${
                        !n.is_read ? 'bg-violet-500/5' : ''
                      }`}
                    >
                      <span
                        className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
                          n.severity === 'critical'
                            ? 'bg-rose-400'
                            : n.severity === 'warning'
                              ? 'bg-amber-400'
                              : n.is_read
                                ? 'bg-slate-600'
                                : 'bg-violet-400'
                        }`}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2">
                          <p className="truncate text-xs font-semibold text-white">{n.title}</p>
                          {!n.is_read && <Check className="h-3 w-3 shrink-0 text-violet-400" />}
                        </div>
                        <p className="mt-0.5 line-clamp-2 text-[11px] text-slate-400">{n.message}</p>
                        <p className="mt-1 text-[10px] text-slate-500">
                          {new Date(n.created_at).toLocaleString()}
                        </p>
                      </div>
                    </button>
                  ))
                )}
              </div>
            </div>
          )}
        </div>

        {/* Quick Interface Language Switcher */}
        <div className="relative hidden items-center sm:flex">
          <Globe className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-slate-400" />
          <select
            aria-label="Interface language"
            value={user?.preferred_language || 'en'}
            disabled={updatingLang}
            onChange={handleQuickLanguageChange}
            className="rounded-xl border border-slate-800 bg-[#0b1120] py-1.5 pr-3 pl-8 text-xs font-medium text-slate-200 transition outline-none hover:border-slate-700 focus:border-violet-500 disabled:opacity-60"
          >
            {languages.map((lang) => (
              <option key={lang.code} value={lang.code}>
                {lang.name} ({lang.native_name})
              </option>
            ))}
          </select>
        </div>

        <Link
          to="/settings"
          className="flex items-center gap-2.5 rounded-xl border border-slate-800/80 bg-[#0b1120] py-1 pr-3 pl-1.5 transition hover:border-slate-700"
        >
          <Avatar user={user} size="sm" />
          <div className="hidden text-left md:block">
            <p className="text-xs font-medium text-white">{user?.full_name}</p>
            <p className="text-[10px] text-slate-400">{user?.job_title || 'Member'}</p>
          </div>
        </Link>
      </div>
    </header>
  );
}
