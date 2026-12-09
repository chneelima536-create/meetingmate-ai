import { useEffect, useRef } from 'react';
import { Crown, Mic, MicOff, MonitorUp, VideoOff } from 'lucide-react';
import Avatar from '../common/Avatar';

export default function VideoTile({
  stream,
  name,
  avatarUrl,
  isLocal = false,
  isHost = false,
  micEnabled = true,
  cameraEnabled = true,
  screenSharing = false,
  isSpeaking = false,
  connectionState = 'connected',
  spotlight = false,
}) {
  const videoRef = useRef(null);

  useEffect(() => {
    const videoEl = videoRef.current;
    if (!videoEl) return;
    if (stream) {
      videoEl.srcObject = stream;
    } else {
      videoEl.srcObject = null;
    }
  }, [stream, cameraEnabled, screenSharing]);

  const showVideo = Boolean(stream) && (cameraEnabled || screenSharing) && stream.getVideoTracks().length > 0;

  return (
    <div
      className={`group relative flex items-center justify-center overflow-hidden rounded-2xl border bg-[#0b1120] transition-all ${
        spotlight ? 'min-h-[340px] sm:min-h-[440px]' : 'min-h-[210px] sm:min-h-[240px]'
      } ${
        isSpeaking
          ? 'border-blue-500 ring-2 ring-blue-500/35'
          : 'border-slate-800/90 hover:border-slate-700'
      }`}
    >
      {/* Live Video Stream */}
      <video
        ref={videoRef}
        autoPlay
        playsInline
        muted={isLocal}
        className={`h-full w-full ${
          screenSharing ? 'object-contain bg-black' : 'object-cover'
        } ${isLocal && !screenSharing ? '-scale-x-100' : ''} ${showVideo ? 'block' : 'hidden'}`}
      />

      {/* Camera-off Avatar Fallback */}
      {!showVideo && (
        <div className="flex flex-col items-center justify-center gap-3 p-6">
          <Avatar user={{ full_name: name, avatar_url: avatarUrl }} size="xl" />
          <div className="flex items-center gap-1.5 text-xs text-slate-400">
            <VideoOff className="h-3.5 w-3.5" />
            <span>Camera off</span>
          </div>
        </div>
      )}

      {/* Top Left Badges */}
      <div className="absolute top-3 left-3 flex flex-wrap items-center gap-1.5">
        {screenSharing && (
          <span className="inline-flex items-center gap-1 rounded-full border border-blue-500/40 bg-blue-600/80 px-2.5 py-0.5 text-[11px] font-medium text-white backdrop-blur">
            <MonitorUp className="h-3 w-3" />
            Presenting
          </span>
        )}
        {!isLocal && connectionState && connectionState !== 'connected' && (
          <span className="rounded-full border border-amber-500/40 bg-amber-500/20 px-2.5 py-0.5 text-[10px] font-medium text-amber-200 backdrop-blur">
            {connectionState}
          </span>
        )}
      </div>

      {/* Bottom Name & Mic Indicator Bar */}
      <div className="absolute inset-x-0 bottom-0 flex items-center justify-between bg-gradient-to-t from-black/80 via-black/40 to-transparent px-3.5 pt-8 pb-3">
        <div className="flex min-w-0 items-center gap-2">
          {isHost && <Crown className="h-3.5 w-3.5 shrink-0 text-amber-400" />}
          <span className="truncate text-xs font-semibold text-white">
            {name} {isLocal ? '(You)' : ''}
          </span>
        </div>

        <div
          className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border ${
            micEnabled
              ? isSpeaking
                ? 'border-blue-400/60 bg-blue-500/30 text-blue-200'
                : 'border-slate-700/80 bg-slate-900/80 text-slate-200'
              : 'border-rose-500/40 bg-rose-500/25 text-rose-200'
          }`}
          title={micEnabled ? 'Microphone on' : 'Microphone muted'}
        >
          {micEnabled ? <Mic className="h-3.5 w-3.5" /> : <MicOff className="h-3.5 w-3.5" />}
        </div>
      </div>
    </div>
  );
}
