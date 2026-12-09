import { NavLink } from 'react-router-dom';
import {
  Bell,
  Bot,
  CalendarClock,
  CalendarDays,
  CheckSquare,
  ClipboardList,
  FileAudio,
  FileText,
  Headphones,
  LayoutDashboard,
  LogOut,
  Mic,
  Settings,
  ShieldAlert,
  Sparkles,
  UserCircle2,
  Volume2,
  X,
} from 'lucide-react';
import { useAuth } from '../../hooks/useAuth';
import { getCopy } from '../../utils/i18n';
import Avatar from '../common/Avatar';

export default function Sidebar({ mobileOpen, onClose, onLogout }) {
  const { user } = useAuth();
  const copy = getCopy(user?.preferred_language);

  const navItems = [
    { to: '/dashboard', label: copy.nav.dashboard, icon: LayoutDashboard },
    { to: '/meetings', label: copy.nav.meetings, icon: CalendarDays },
    { to: '/schedule', label: copy.nav.schedule || 'Schedule', icon: CalendarClock },
    { to: '/recordings', label: copy.nav.recordings, icon: FileAudio },
    { to: '/summaries', label: copy.nav.summaries, icon: FileText },
    { to: '/minutes', label: copy.nav.minutes || 'Meeting Minutes', icon: ClipboardList },
    { to: '/tasks', label: copy.nav.tasks, icon: CheckSquare },
    { to: '/reminders', label: copy.nav.reminders || 'Reminders', icon: Bell },
    { to: '/chatbot', label: copy.nav.chatbot, icon: Bot },
    { to: '/transcription', label: copy.nav.transcription, icon: Mic },
    { to: '/audio-to-text', label: copy.nav.audioToText || 'Audio to Text', icon: Headphones },
    { to: '/text-to-audio', label: copy.nav.textToAudio || 'Text to Audio', icon: Volume2 },
    { to: '/issues', label: copy.nav.issues || 'Analytics & Moderation', icon: ShieldAlert },
    { to: '/settings', label: copy.nav.settings, icon: Settings },
    { to: '/profile', label: copy.nav.profile || 'Profile', icon: UserCircle2 },
  ];

  const sidebarContent = (
    <div className="flex h-full flex-col border-r border-slate-800/80 bg-[#0b1120]">
      {/* Brand Header */}
      <div className="flex h-16 items-center justify-between border-b border-slate-800/80 px-5">
        <NavLink to="/dashboard" onClick={onClose} className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-violet-600 to-blue-600 shadow-lg shadow-violet-600/20">
            <Sparkles className="h-4 w-4 text-white" />
          </div>
          <div>
            <span className="text-base font-bold tracking-tight text-white">MeetMind AI</span>
            <p className="text-[10px] font-medium tracking-wider text-slate-400 uppercase">
              Workspace
            </p>
          </div>
        </NavLink>

        <button
          type="button"
          onClick={onClose}
          className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-white lg:hidden"
          aria-label="Close navigation menu"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      {/* Navigation Links */}
      <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
        {navItems.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              onClick={onClose}
              className={({ isActive }) =>
                `group flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium transition ${
                  isActive
                    ? 'border border-violet-500/30 bg-gradient-to-r from-violet-600/20 to-blue-600/10 text-white shadow-sm'
                    : 'border border-transparent text-slate-400 hover:bg-slate-900/80 hover:text-slate-100'
                }`
              }
            >
              {({ isActive }) => (
                <>
                  <Icon
                    className={`h-4 w-4 shrink-0 transition ${
                      isActive ? 'text-violet-400' : 'text-slate-500 group-hover:text-slate-300'
                    }`}
                  />
                  <span className="truncate">{item.label}</span>
                </>
              )}
            </NavLink>
          );
        })}
      </nav>

      {/* User Footer */}
      <div className="border-t border-slate-800/80 p-3">
        <div className="flex items-center gap-3 rounded-xl border border-slate-800/80 bg-[#111827]/70 p-2.5">
          <Avatar user={user} size="sm" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-semibold text-white">{user?.full_name}</p>
            <p className="truncate text-[11px] text-slate-400">{user?.email}</p>
          </div>
          <button
            type="button"
            onClick={onLogout}
            title="Sign out"
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-rose-500/10 hover:text-rose-300"
            aria-label="Sign out"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop Fixed Sidebar */}
      <aside className="hidden w-64 shrink-0 lg:block">{sidebarContent}</aside>

      {/* Mobile & Tablet Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/70 backdrop-blur-xs"
            onClick={onClose}
            aria-hidden="true"
          />
          <aside className="relative z-50 w-72 max-w-[85vw]">{sidebarContent}</aside>
        </div>
      )}
    </>
  );
}
