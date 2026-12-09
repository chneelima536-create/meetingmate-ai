import {
  Check,
  Crown,
  Lock,
  Mic,
  MicOff,
  Shield,
  Unlock,
  UserMinus,
  Users,
  Video,
  VideoOff,
  X,
} from 'lucide-react';
import Avatar from '../common/Avatar';

export default function ParticipantsPanel({
  peers,
  waitingParticipants,
  currentUserId,
  isHost,
  isLocked,
  waitingRoomEnabled,
  onAdmit,
  onReject,
  onMuteParticipant,
  onRemoveParticipant,
  onToggleLock,
  onToggleWaitingRoom,
  onClose,
  labels,
}) {
  return (
    <div className="flex h-full flex-col border-l border-slate-800/90 bg-[#0b1120]">
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3.5">
        <div className="flex items-center gap-2">
          <Users className="h-4 w-4 text-blue-400" />
          <h3 className="text-sm font-semibold text-white">
            {labels.participants} ({peers.length})
          </h3>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg p-1 text-slate-400 transition hover:bg-slate-800 hover:text-white"
          aria-label="Close participants panel"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="flex-1 space-y-5 overflow-y-auto p-4">
        {/* Host Room Controls */}
        {isHost && (
          <div className="space-y-2.5 rounded-xl border border-violet-500/25 bg-violet-500/5 p-3.5">
            <div className="flex items-center gap-2 text-xs font-semibold text-violet-300">
              <Shield className="h-3.5 w-3.5" />
              {labels.hostControls}
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => onToggleLock(!isLocked)}
                className={`inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                  isLocked
                    ? 'border-amber-500/40 bg-amber-500/15 text-amber-200'
                    : 'border-slate-700 bg-[#111827] text-slate-300 hover:border-slate-600'
                }`}
              >
                {isLocked ? <Lock className="h-3.5 w-3.5" /> : <Unlock className="h-3.5 w-3.5" />}
                {isLocked ? labels.unlockMeeting : labels.lockMeeting}
              </button>

              <button
                type="button"
                onClick={() => onToggleWaitingRoom(!waitingRoomEnabled)}
                className={`inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                  waitingRoomEnabled
                    ? 'border-blue-500/40 bg-blue-500/15 text-blue-200'
                    : 'border-slate-700 bg-[#111827] text-slate-400'
                }`}
              >
                Waiting Room: {waitingRoomEnabled ? 'ON' : 'OFF'}
              </button>
            </div>
          </div>
        )}

        {/* Waiting Room Queue (Host Only) */}
        {isHost && waitingParticipants.length > 0 && (
          <div>
            <p className="mb-2 text-xs font-semibold tracking-wider text-amber-300 uppercase">
              {labels.waitingRoomTitle} ({waitingParticipants.length})
            </p>
            <div className="space-y-2">
              {waitingParticipants.map((wp) => (
                <div
                  key={wp.user_id}
                  className="flex items-center justify-between gap-2 rounded-xl border border-amber-500/30 bg-amber-500/5 p-2.5"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <Avatar user={{ full_name: wp.full_name, avatar_url: wp.avatar_url }} size="sm" />
                    <span className="truncate text-xs font-medium text-white">{wp.full_name}</span>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => onAdmit(wp.user_id)}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2 py-1 text-[11px] font-semibold text-white transition hover:bg-emerald-500"
                    >
                      <Check className="h-3 w-3" />
                      {labels.admit}
                    </button>
                    <button
                      type="button"
                      onClick={() => onReject(wp.user_id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/10 px-2 py-1 text-[11px] font-semibold text-rose-200 transition hover:bg-rose-500/20"
                    >
                      {labels.reject}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Admitted Participants */}
        <div>
          <p className="mb-2 text-xs font-semibold tracking-wider text-slate-400 uppercase">
            In Meeting ({peers.length})
          </p>
          <div className="space-y-2">
            {peers.map((peer) => {
              const isMe = peer.user_id === currentUserId;
              return (
                <div
                  key={peer.user_id}
                  className="flex items-center justify-between gap-2 rounded-xl border border-slate-800 bg-[#111827]/70 p-2.5"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <Avatar
                      user={{ full_name: peer.full_name, avatar_url: peer.avatar_url }}
                      size="sm"
                    />
                    <div className="min-w-0">
                      <p className="flex items-center gap-1.5 truncate text-xs font-medium text-white">
                        {peer.full_name} {isMe ? '(You)' : ''}
                        {peer.role === 'host' && <Crown className="h-3 w-3 shrink-0 text-amber-400" />}
                      </p>
                      <p className="text-[10px] text-slate-400 capitalize">{peer.role}</p>
                    </div>
                  </div>

                  <div className="flex shrink-0 items-center gap-1.5">
                    <span
                      className={`rounded-lg p-1 ${
                        peer.mic_enabled ? 'text-slate-300' : 'text-rose-400'
                      }`}
                    >
                      {peer.mic_enabled ? (
                        <Mic className="h-3.5 w-3.5" />
                      ) : (
                        <MicOff className="h-3.5 w-3.5" />
                      )}
                    </span>
                    <span
                      className={`rounded-lg p-1 ${
                        peer.camera_enabled ? 'text-slate-300' : 'text-slate-500'
                      }`}
                    >
                      {peer.camera_enabled ? (
                        <Video className="h-3.5 w-3.5" />
                      ) : (
                        <VideoOff className="h-3.5 w-3.5" />
                      )}
                    </span>

                    {isHost && !isMe && (
                      <>
                        <button
                          type="button"
                          onClick={() => onMuteParticipant(peer.user_id)}
                          title={labels.mute}
                          className="rounded-lg border border-slate-700 px-2 py-1 text-[10px] font-medium text-slate-300 transition hover:border-amber-500/40 hover:text-amber-200"
                        >
                          {labels.mute}
                        </button>
                        <button
                          type="button"
                          onClick={() => onRemoveParticipant(peer.user_id)}
                          title={labels.remove}
                          className="rounded-lg border border-rose-500/30 p-1 text-rose-300 transition hover:bg-rose-500/20"
                        >
                          <UserMinus className="h-3.5 w-3.5" />
                        </button>
                      </>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
