import { useEffect, useRef, useState } from 'react';
import { MessageSquare, Send, X } from 'lucide-react';

export default function MeetingChatPanel({
  messages,
  currentUserId,
  onSendMessage,
  onClose,
  labels,
}) {
  const [draft, setDraft] = useState('');
  const [error, setError] = useState('');
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  function handleSubmit(event) {
    event.preventDefault();
    const trimmed = draft.trim();
    if (!trimmed) {
      setError('Enter a message before sending.');
      return;
    }
    if (trimmed.length > 2000) {
      setError('Message must be 2000 characters or fewer.');
      return;
    }
    setError('');
    onSendMessage(trimmed);
    setDraft('');
  }

  return (
    <div className="flex h-full flex-col border-l border-slate-800/90 bg-[#0b1120]">
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3.5">
        <div className="flex items-center gap-2">
          <MessageSquare className="h-4 w-4 text-violet-400" />
          <h3 className="text-sm font-semibold text-white">{labels.chat}</h3>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg p-1 text-slate-400 transition hover:bg-slate-800 hover:text-white"
          aria-label="Close chat panel"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="flex-1 space-y-3 overflow-y-auto p-4">
        {messages.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center text-center text-xs text-slate-500">
            <MessageSquare className="mb-2 h-6 w-6 text-slate-600" />
            <p>No messages yet.</p>
            <p className="mt-1">Messages sent here are visible to everyone in the meeting.</p>
          </div>
        ) : (
          messages.map((msg) => {
            const isMine = msg.sender_id === currentUserId;
            return (
              <div
                key={msg.id || `${msg.sender_id}_${msg.created_at}`}
                className={`flex flex-col ${isMine ? 'items-end' : 'items-start'}`}
              >
                <div className="mb-1 flex items-center gap-2 text-[11px] text-slate-400">
                  <span className="font-medium text-slate-300">
                    {isMine ? 'You' : msg.sender_name}
                  </span>
                  <span>
                    {new Date(msg.created_at).toLocaleTimeString([], {
                      hour: '2-digit',
                      minute: '2-digit',
                    })}
                  </span>
                </div>
                <div
                  className={`max-w-[85%] rounded-2xl px-3.5 py-2 text-xs leading-relaxed break-words ${
                    isMine
                      ? 'bg-gradient-to-r from-violet-600 to-blue-600 text-white'
                      : 'border border-slate-800 bg-[#111827] text-slate-200'
                  }`}
                >
                  {msg.content}
                </div>
              </div>
            );
          })
        )}
        <div ref={bottomRef} />
      </div>

      <form onSubmit={handleSubmit} className="border-t border-slate-800 p-3">
        {error && <p className="mb-1.5 text-[11px] text-rose-300">{error}</p>}
        <div className="flex items-center gap-2">
          <input
            type="text"
            value={draft}
            onChange={(e) => {
              setDraft(e.target.value);
              if (error) setError('');
            }}
            placeholder={labels.chatPlaceholder}
            className="flex-1 rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2 text-xs text-white placeholder-slate-500 outline-none focus:border-violet-500"
          />
          <button
            type="submit"
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-violet-600 text-white transition hover:bg-violet-500"
            title={labels.send}
            aria-label={labels.send}
          >
            <Send className="h-4 w-4" />
          </button>
        </div>
      </form>
    </div>
  );
}
