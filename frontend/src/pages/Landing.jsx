import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  Bot,
  CheckCircle2,
  FileAudio,
  Globe,
  ShieldCheck,
  Sparkles,
  Video,
} from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { fetchHealthStatus } from '../services/api';

const CAPABILITIES = [
  {
    icon: Video,
    title: 'HD Video Meetings & Recording',
    description:
      'WebRTC peer video rooms with host controls, screen sharing, and explicit participant consent recording.',
  },
  {
    icon: FileAudio,
    title: 'Multilingual Speech-to-Text',
    description:
      'Convert meetings and uploaded recordings into timestamped, searchable transcripts across English, Telugu, Hindi, Tamil, and more.',
  },
  {
    icon: Sparkles,
    title: 'Grounded AI Summaries & Tasks',
    description:
      'Extract decisions, discussion topics, action items, and deadline reminders strictly grounded in meeting transcripts.',
  },
  {
    icon: Bot,
    title: 'MeetMind AI RAG Assistant',
    description:
      'Query past and current meetings with semantic vector search, source citations, and privacy-scoped retrieval.',
  },
];

export default function Landing() {
  const { isAuthenticated } = useAuth();
  const [apiOnline, setApiOnline] = useState(null);

  useEffect(() => {
    let active = true;
    fetchHealthStatus()
      .then(() => {
        if (active) setApiOnline(true);
      })
      .catch(() => {
        if (active) setApiOnline(false);
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="min-h-screen bg-[#070b14] text-slate-100">
      {/* Subtle Ambient Glow */}
      <div className="pointer-events-none fixed inset-x-0 top-0 -z-0 h-[420px] bg-gradient-to-b from-violet-600/12 via-blue-600/5 to-transparent blur-3xl" />

      <header className="relative z-10 border-b border-slate-800/80 bg-[#070b14]/85 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-4">
          <Link to="/" className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-violet-600 to-blue-600 shadow-lg shadow-violet-600/25">
              <Sparkles className="h-5 w-5 text-white" />
            </div>
            <div>
              <span className="text-lg font-semibold tracking-tight text-white">MeetMind AI</span>
              <p className="hidden text-[11px] text-slate-400 sm:block">
                Intelligent Meetings. Meaningful Insights.
              </p>
            </div>
          </Link>

          <div className="flex items-center gap-3">
            {apiOnline !== null && (
              <span
                className={`hidden items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium sm:inline-flex ${
                  apiOnline
                    ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                    : 'border-rose-500/30 bg-rose-500/10 text-rose-300'
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    apiOnline ? 'bg-emerald-400' : 'bg-rose-400'
                  }`}
                />
                {apiOnline ? 'API Connected' : 'API Offline'}
              </span>
            )}

            {isAuthenticated ? (
              <Link
                to="/dashboard"
                className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-sm font-medium text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110"
              >
                Open Dashboard
                <ArrowRight className="h-4 w-4" />
              </Link>
            ) : (
              <>
                <Link
                  to="/login"
                  className="rounded-xl border border-slate-800 bg-slate-900/70 px-4 py-2 text-sm font-medium text-slate-200 transition hover:border-slate-700 hover:bg-slate-800"
                >
                  Sign In
                </Link>
                <Link
                  to="/register"
                  className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-sm font-medium text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110"
                >
                  Get Started
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </>
            )}
          </div>
        </div>
      </header>

      <main className="relative z-10 mx-auto max-w-6xl px-6 py-16 sm:py-20">
        <div className="mx-auto max-w-3xl text-center">
          <div className="inline-flex items-center gap-2 rounded-full border border-violet-500/30 bg-violet-500/10 px-3.5 py-1.5 text-xs font-medium text-violet-300">
            <Globe className="h-3.5 w-3.5" />
            Multilingual Generative AI Meeting Workspace
          </div>
          <h1 className="mt-6 text-4xl font-bold tracking-tight text-white sm:text-5xl">
            Intelligent Meetings.{' '}
            <span className="bg-gradient-to-r from-violet-400 to-blue-400 bg-clip-text text-transparent">
              Meaningful Insights.
            </span>{' '}
            Automated Actions.
          </h1>
          <p className="mt-5 text-base leading-relaxed text-slate-400 sm:text-lg">
            Conduct consent-based video meetings, transcribe conversations in multiple languages,
            generate structured AI summaries, extract action items, and query every meeting with RAG.
          </p>

          <div className="mt-8 flex flex-wrap items-center justify-center gap-4">
            <Link
              to={isAuthenticated ? '/dashboard' : '/register'}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-6 py-3 text-sm font-semibold text-white shadow-xl shadow-violet-600/25 transition hover:brightness-110"
            >
              {isAuthenticated ? 'Go to Dashboard' : 'Create Free Account'}
              <ArrowRight className="h-4 w-4" />
            </Link>
            <Link
              to="/login"
              className="inline-flex items-center gap-2 rounded-xl border border-slate-800 bg-[#0b1120] px-6 py-3 text-sm font-semibold text-slate-200 transition hover:border-slate-700 hover:bg-slate-900"
            >
              Sign In to Workspace
            </Link>
          </div>

          <div className="mt-8 flex flex-wrap items-center justify-center gap-6 text-xs text-slate-400">
            <span className="inline-flex items-center gap-1.5">
              <ShieldCheck className="h-4 w-4 text-emerald-400" />
              JWT Session Security &amp; bcrypt
            </span>
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="h-4 w-4 text-blue-400" />
              English · తెలుగు · हिन्दी · தமிழ்
            </span>
          </div>
        </div>

        <section className="mt-16 grid gap-5 sm:grid-cols-2">
          {CAPABILITIES.map((item) => {
            const Icon = item.icon;
            return (
              <div
                key={item.title}
                className="group rounded-2xl border border-slate-800/80 bg-[#0b1120]/90 p-6 transition hover:border-violet-500/40 hover:bg-[#0f172a]"
              >
                <div className="flex h-11 w-11 items-center justify-center rounded-xl border border-slate-800 bg-[#111827] text-violet-400 transition group-hover:border-violet-500/30 group-hover:text-blue-400">
                  <Icon className="h-5 w-5" />
                </div>
                <h2 className="mt-4 text-base font-semibold text-white">{item.title}</h2>
                <p className="mt-2 text-sm leading-relaxed text-slate-400">{item.description}</p>
              </div>
            );
          })}
        </section>
      </main>
    </div>
  );
}
