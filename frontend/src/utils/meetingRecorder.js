import { appendRecordingChunk } from '../services/recordingService';

/**
 * Multi-participant consent-aware browser recorder.
 * Mixes audio from all consented participants via Web Audio API and optionally
 * composites participant video tiles onto an offscreen canvas for MediaRecorder.
 */
export class MultiParticipantRecorder {
  constructor({ recordingId, mediaType = 'video', onError }) {
    this.recordingId = recordingId;
    this.mediaType = mediaType;
    this.onError = onError;

    this.audioCtx = null;
    this.audioDest = null;
    this.connectedAudioIds = new Set();

    this.canvas = null;
    this.ctx = null;
    this.drawInterval = null;
    this.videoElements = new Map(); // key -> { videoEl, label }

    this.mediaRecorder = null;
    this.uploadChain = Promise.resolve();
    this.startedAtMs = Date.now();
    this.pausedAccumMs = 0;
    this.pauseStartedMs = null;
    this.isStopping = false;
  }

  _ensureAudioMixer() {
    if (!this.audioCtx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      this.audioCtx = new AudioCtx();
      this.audioDest = this.audioCtx.createMediaStreamDestination();
    }
    if (this.audioCtx.state === 'suspended') {
      this.audioCtx.resume().catch(() => {});
    }
  }

  syncStreams(streamEntries) {
    /**
     * streamEntries: Array<{ id: string|number, name: string, stream: MediaStream|null, consented: boolean }>
     * Only connects audio & video for participants who explicitly consented.
     */
    this._ensureAudioMixer();

    const activeIds = new Set();
    for (const entry of streamEntries) {
      if (!entry.consented || !entry.stream) continue;
      const key = String(entry.id);
      activeIds.add(key);

      if (!this.connectedAudioIds.has(key) && entry.stream.getAudioTracks().length > 0) {
        try {
          const src = this.audioCtx.createMediaStreamSource(entry.stream);
          src.connect(this.audioDest);
          this.connectedAudioIds.add(key);
        } catch {
          // Ignore incompatible stream tracks
        }
      }

      if (this.mediaType === 'video') {
        let holder = this.videoElements.get(key);
        if (!holder) {
          const videoEl = document.createElement('video');
          videoEl.muted = true;
          videoEl.playsInline = true;
          videoEl.autoplay = true;
          holder = { videoEl, label: entry.name };
          this.videoElements.set(key, holder);
        }
        holder.label = entry.name;
        if (holder.videoEl.srcObject !== entry.stream) {
          holder.videoEl.srcObject = entry.stream;
          holder.videoEl.play().catch(() => {});
        }
      }
    }

    // Remove participants who left or withdrew consent
    for (const key of Array.from(this.videoElements.keys())) {
      if (!activeIds.has(key)) {
        const holder = this.videoElements.get(key);
        if (holder?.videoEl) {
          holder.videoEl.srcObject = null;
        }
        this.videoElements.delete(key);
      }
    }
  }

  _startCanvasLoop() {
    this.canvas = document.createElement('canvas');
    this.canvas.width = 1280;
    this.canvas.height = 720;
    this.ctx = this.canvas.getContext('2d');

    const drawFrame = () => {
      if (!this.ctx) return;
      const w = this.canvas.width;
      const h = this.canvas.height;

      this.ctx.fillStyle = '#070b14';
      this.ctx.fillRect(0, 0, w, h);

      const entries = Array.from(this.videoElements.values());
      if (entries.length === 0) {
        this.ctx.fillStyle = '#94a3b8';
        this.ctx.font = '600 28px sans-serif';
        this.ctx.textAlign = 'center';
        this.ctx.fillText('MeetMind AI — Audio Recording Active', w / 2, h / 2);
        return;
      }

      const cols = entries.length === 1 ? 1 : entries.length <= 4 ? 2 : 3;
      const rows = Math.ceil(entries.length / cols);
      const cellW = w / cols;
      const cellH = h / rows;

      entries.forEach((holder, idx) => {
        const col = idx % cols;
        const row = Math.floor(idx / cols);
        const x = col * cellW + 8;
        const y = row * cellH + 8;
        const cw = cellW - 16;
        const ch = cellH - 16;

        this.ctx.fillStyle = '#0f172a';
        this.ctx.fillRect(x, y, cw, ch);

        const vid = holder.videoEl;
        if (vid && vid.readyState >= 2 && vid.videoWidth > 0) {
          this.ctx.drawImage(vid, x, y, cw, ch);
        } else {
          this.ctx.fillStyle = '#e2e8f0';
          this.ctx.font = '600 22px sans-serif';
          this.ctx.textAlign = 'center';
          this.ctx.fillText(holder.label || 'Participant', x + cw / 2, y + ch / 2);
        }

        // Participant name tag
        this.ctx.fillStyle = 'rgba(7, 11, 20, 0.72)';
        this.ctx.fillRect(x + 10, y + ch - 38, Math.min(cw - 20, 220), 28);
        this.ctx.fillStyle = '#f8fafc';
        this.ctx.font = '500 14px sans-serif';
        this.ctx.textAlign = 'left';
        this.ctx.fillText((holder.label || 'Participant').slice(0, 24), x + 18, y + ch - 19);
      });
    };

    drawFrame();
    this.drawInterval = setInterval(drawFrame, 66); // ~15 fps
  }

  start(streamEntries) {
    this.syncStreams(streamEntries);

    const tracks = [];
    if (this.audioDest?.stream) {
      tracks.push(...this.audioDest.stream.getAudioTracks());
    }
    if (this.mediaType === 'video') {
      this._startCanvasLoop();
      const canvasStream = this.canvas.captureStream(15);
      tracks.push(...canvasStream.getVideoTracks());
    }

    const combined = new MediaStream(tracks);
    const preferredTypes =
      this.mediaType === 'audio'
        ? ['audio/webm;codecs=opus', 'audio/webm']
        : ['video/webm;codecs=vp8,opus', 'video/webm;codecs=vp9,opus', 'video/webm'];

    const mimeType = preferredTypes.find((t) => MediaRecorder.isTypeSupported(t)) || '';
    this.mediaRecorder = mimeType
      ? new MediaRecorder(combined, { mimeType })
      : new MediaRecorder(combined);

    this.mediaRecorder.ondataavailable = (event) => {
      if (event.data && event.data.size > 0) {
        const blob = event.data;
        this.uploadChain = this.uploadChain
          .then(() => appendRecordingChunk(this.recordingId, blob, `chunk_${Date.now()}.webm`))
          .catch((err) => {
            if (this.onError) this.onError(err);
          });
      }
    };

    this.startedAtMs = Date.now();
    this.mediaRecorder.start(5000); // Stream chunk every 5 seconds for resilience
  }

  pause() {
    if (this.mediaRecorder?.state === 'recording') {
      this.mediaRecorder.pause();
      this.pauseStartedMs = Date.now();
    }
  }

  resume() {
    if (this.mediaRecorder?.state === 'paused') {
      this.mediaRecorder.resume();
      if (this.pauseStartedMs) {
        this.pausedAccumMs += Date.now() - this.pauseStartedMs;
        this.pauseStartedMs = null;
      }
    }
  }

  async stop() {
    if (this.isStopping) return 0;
    this.isStopping = true;

    if (this.pauseStartedMs) {
      this.pausedAccumMs += Date.now() - this.pauseStartedMs;
      this.pauseStartedMs = null;
    }

    if (this.mediaRecorder && this.mediaRecorder.state !== 'inactive') {
      await new Promise((resolve) => {
        const prevOnStop = this.mediaRecorder.onstop;
        this.mediaRecorder.onstop = () => {
          if (prevOnStop) prevOnStop();
          resolve();
        };
        this.mediaRecorder.stop();
      });
    }

    // Wait for all pending chunk uploads to complete
    await this.uploadChain;

    if (this.drawInterval) {
      clearInterval(this.drawInterval);
      this.drawInterval = null;
    }
    this.videoElements.forEach((holder) => {
      if (holder.videoEl) holder.videoEl.srcObject = null;
    });
    this.videoElements.clear();
    if (this.audioCtx) {
      this.audioCtx.close().catch(() => {});
      this.audioCtx = null;
    }

    const totalMs = Math.max(0, Date.now() - this.startedAtMs - this.pausedAccumMs);
    return Math.round((totalMs / 1000) * 100) / 100;
  }
}
