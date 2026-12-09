import { Link } from 'react-router-dom';
import { ArrowLeft, Layers } from 'lucide-react';

export default function ModulePreview({ title, phase, description, capabilities = [] }) {
  return (
    <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-6 sm:p-8">
      <div className="inline-flex items-center gap-2 rounded-full border border-violet-500/30 bg-violet-500/10 px-3 py-1 text-xs font-medium text-violet-300">
        <Layers className="h-3.5 w-3.5" />
        Scheduled in {phase}
      </div>

      <h2 className="mt-4 text-2xl font-bold text-white">{title}</h2>
      <p className="mt-2 max-w-2xl text-sm leading-relaxed text-slate-400">{description}</p>

      {capabilities.length > 0 && (
        <div className="mt-6 grid gap-3 sm:grid-cols-2">
          {capabilities.map((cap) => (
            <div
              key={cap}
              className="rounded-xl border border-slate-800 bg-[#111827]/70 px-4 py-3 text-xs font-medium text-slate-300"
            >
              {cap}
            </div>
          ))}
        </div>
      )}

      <div className="mt-8">
        <Link
          to="/dashboard"
          className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-900 px-4 py-2 text-xs font-semibold text-slate-200 transition hover:bg-slate-800"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Dashboard
        </Link>
      </div>
    </div>
  );
}
