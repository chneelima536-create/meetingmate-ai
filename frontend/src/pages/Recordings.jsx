import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Download,
  FileAudio,
  FileText,
  Film,
  Play,
  Trash2,
  Upload,
  Video,
  X,
} from 'lucide-react';
import ConfirmDialog from '../components/common/ConfirmDialog';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import {
  deleteRecording,
  getRecordingDownloadUrl,
  getRecordingStreamUrl,
  listRecordings,
  uploadFileInChunks,
} from '../services/recordingService';

const ALLOWED_EXTENSIONS = ['mp3', 'wav', 'm4a', 'aac', 'ogg', 'flac', 'mp4', 'mov', 'webm', 'mkv'];
const MAX_MB = 1024;

function formatBytes(bytes = 0) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function formatDuration(sec) {
  if (sec === null || sec === undefined) return '—';
  const total = Math.round(sec);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return h > 0
    ? `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
    : `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export default function Recordings() {
  const { user } = useAuth();
  const { showToast } = useToast();
  const fileInputRef = useRef(null);

  const [recordings, setRecordings] = useState([]);
  const [loading, setLoading] = useState(true);
  const [dragActive, setDragActive] = useState(false);

  // Upload state
  const [selectedFile, setSelectedFile] = useState(null);
  const [uploadTitle, setUploadTitle] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);

  // Playback modal
  const [playingRec, setPlayingRec] = useState(null);
  const [confirmDeleteRec, setConfirmDeleteRec] = useState(null);
  const [deletingRec, setDeletingRec] = useState(false);

  const refreshList = useCallback(async () => {
    try {
      const data = await listRecordings();
      setRecordings(data);
    } catch (err) {
      showToast(extractApiError(err, 'Failed to load recordings.'), 'error');
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    let active = true;
    listRecordings()
      .then((data) => {
        if (active) setRecordings(data);
      })
      .catch((err) => {
        if (active) showToast(extractApiError(err, 'Failed to load recordings.'), 'error');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [showToast]);

  function validateAndStageFile(file) {
    if (!file) return;
    const ext = file.name.split('.').pop()?.toLowerCase() || '';
    if (!ALLOWED_EXTENSIONS.includes(ext)) {
      showToast(
        `Unsupported file type '.${ext}'. Supported: ${ALLOWED_EXTENSIONS.join(', ').toUpperCase()}.`,
        'error'
      );
      return;
    }
    if (file.size > MAX_MB * 1024 * 1024) {
      showToast(`File exceeds the ${MAX_MB} MB upload limit.`, 'error');
      return;
    }
    if (file.size === 0) {
      showToast('Selected file is empty.', 'error');
      return;
    }
    setSelectedFile(file);
    setUploadTitle(file.name.replace(/\.[^/.]+$/, ''));
  }

  async function handleUpload(event) {
    event.preventDefault();
    if (!selectedFile) return;

    setUploading(true);
    setUploadProgress(0);
    try {
      await uploadFileInChunks(selectedFile, uploadTitle.trim() || selectedFile.name, (pct) => {
        setUploadProgress(pct);
      });
      showToast('Recording uploaded and ready for playback & transcription.', 'success');
      setSelectedFile(null);
      setUploadTitle('');
      setUploadProgress(0);
      await refreshList();
    } catch (err) {
      showToast(extractApiError(err, 'Upload failed. Please retry.'), 'error');
    } finally {
      setUploading(false);
    }
  }

  function handleDelete(rec) {
    setConfirmDeleteRec(rec);
  }

  async function confirmDeleteRecording() {
    if (!confirmDeleteRec) return;
    setDeletingRec(true);
    try {
      await deleteRecording(confirmDeleteRec.id);
      setRecordings((prev) => prev.filter((item) => item.id !== confirmDeleteRec.id));
      setConfirmDeleteRec(null);
      showToast('Recording deleted.', 'info');
    } catch (err) {
      showToast(extractApiError(err, 'Unable to delete recording.'), 'error');
    } finally {
      setDeletingRec(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* Drag-and-Drop Chunked Uploader */}
      <section className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6">
        <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
          <div>
            <h2 className="text-lg font-bold text-white">Upload Audio or Video Recording</h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Supports MP3, WAV, M4A, AAC, FLAC, OGG, MP4, MOV, WEBM, MKV · Chunked upload up to {MAX_MB}{' '}
              MB (supports 1-hour+ recordings)
            </p>
          </div>
        </div>

        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragActive(false);
            validateAndStageFile(e.dataTransfer.files?.[0]);
          }}
          onClick={() => !uploading && fileInputRef.current?.click()}
          className={`mt-4 flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed p-8 text-center transition ${
            dragActive
              ? 'border-violet-500 bg-violet-500/10'
              : 'border-slate-800 bg-[#111827]/60 hover:border-slate-700'
          }`}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept={ALLOWED_EXTENSIONS.map((e) => `.${e}`).join(',')}
            onChange={(e) => validateAndStageFile(e.target.files?.[0])}
            className="hidden"
          />
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-violet-500/30 bg-violet-500/10 text-violet-400">
            <Upload className="h-6 w-6" />
          </div>
          <p className="mt-3 text-sm font-semibold text-white">
            {selectedFile ? selectedFile.name : 'Drag & drop media file here, or click to browse'}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            {selectedFile
              ? `${formatBytes(selectedFile.size)} · Ready for chunked upload`
              : 'Large files are automatically streamed in 4 MB chunks with retry protection'}
          </p>
        </div>

        {selectedFile && (
          <form onSubmit={handleUpload} className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="flex-1">
              <label htmlFor="rec-title" className="mb-1.5 block text-xs font-medium text-slate-300">
                Recording Title
              </label>
              <input
                id="rec-title"
                type="text"
                required
                value={uploadTitle}
                onChange={(e) => setUploadTitle(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2 text-sm text-white outline-none focus:border-violet-500"
              />
            </div>

            <button
              type="submit"
              disabled={uploading}
              className="rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2.5 text-xs font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-60"
            >
              {uploading ? `Uploading ${uploadProgress}%...` : 'Start Upload'}
            </button>
            <button
              type="button"
              disabled={uploading}
              onClick={() => setSelectedFile(null)}
              className="rounded-xl border border-slate-700 px-4 py-2.5 text-xs font-semibold text-slate-300 hover:bg-slate-800"
            >
              Clear
            </button>
          </form>
        )}

        {uploading && (
          <div className="mt-4">
            <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
              <div
                className="h-full bg-gradient-to-r from-violet-600 to-blue-500 transition-all"
                style={{ width: `${uploadProgress}%` }}
              />
            </div>
          </div>
        )}
      </section>

      {/* Recording Library */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold tracking-wider text-slate-400 uppercase">
            Recording Library ({recordings.length})
          </h3>
        </div>

        {loading ? (
          Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className="h-24 animate-pulse rounded-2xl border border-slate-800 bg-[#0b1120]" />
          ))
        ) : recordings.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-800 bg-[#0b1120]/70 p-10 text-center">
            <FileAudio className="mx-auto h-8 w-8 text-slate-500" />
            <p className="mt-3 text-sm font-semibold text-white">No recordings yet</p>
            <p className="mt-1 text-xs text-slate-400">
              Record a meeting with participant consent or upload an audio/video file above.
            </p>
          </div>
        ) : (
          recordings.map((rec) => {
            const isOwner = rec.user_id === user?.id;
            return (
              <div
                key={rec.id}
                className="flex flex-col justify-between gap-4 rounded-2xl border border-slate-800/90 bg-[#0b1120] p-5 transition hover:border-slate-700 md:flex-row md:items-center"
              >
                <div className="flex min-w-0 items-start gap-3.5">
                  <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-slate-800 bg-[#111827] text-violet-400">
                    {rec.media_type === 'audio' ? (
                      <FileAudio className="h-5 w-5" />
                    ) : (
                      <Film className="h-5 w-5" />
                    )}
                  </div>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h4 className="truncate text-sm font-semibold text-white">{rec.title}</h4>
                      <span className="rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] font-medium text-slate-300 capitalize">
                        {rec.source_type} · {rec.media_type}
                      </span>
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-medium capitalize ${
                          rec.status === 'completed' || rec.status === 'ready'
                            ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                            : rec.status === 'failed'
                              ? 'border-rose-500/30 bg-rose-500/10 text-rose-300'
                              : 'border-blue-500/30 bg-blue-500/10 text-blue-300'
                        }`}
                      >
                        {rec.status}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-slate-400">
                      Duration: {formatDuration(rec.duration_seconds)} · Size:{' '}
                      {formatBytes(rec.file_size_bytes)}
                      {rec.meeting_code ? ` · Meeting: ${rec.meeting_code}` : ''}
                    </p>
                    {rec.error_message && (
                      <p className="mt-1 text-xs text-rose-300">{rec.error_message}</p>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {rec.file_size_bytes > 0 && (
                    <button
                      type="button"
                      onClick={() => setPlayingRec(rec)}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
                    >
                      <Play className="h-3.5 w-3.5" />
                      Play
                    </button>
                  )}

                  <Link
                    to={`/transcription/${rec.id}`}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-3.5 py-2 text-xs font-semibold text-white hover:brightness-110"
                  >
                    <FileText className="h-3.5 w-3.5" />
                    {rec.transcript_status === 'completed'
                      ? 'Open Transcript'
                      : rec.transcript_status === 'queued' || rec.transcript_status === 'processing'
                        ? `Transcribing (${rec.transcript_progress ?? 0}%)`
                        : 'Transcribe'}
                  </Link>

                  {rec.file_size_bytes > 0 && (
                    <a
                      href={getRecordingDownloadUrl(rec.id)}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Download
                    </a>
                  )}

                  {isOwner && (
                    <button
                      type="button"
                      onClick={() => handleDelete(rec)}
                      className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-2 text-rose-300 hover:bg-rose-500/20"
                      title="Delete recording"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>
            );
          })
        )}
      </section>

      {/* Media Playback Modal */}
      {playingRec && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-xs">
          <div className="w-full max-w-3xl rounded-2xl border border-slate-800 bg-[#0b1120] p-5 shadow-2xl">
            <div className="mb-4 flex items-center justify-between border-b border-slate-800 pb-3">
              <div className="flex items-center gap-2">
                <Video className="h-4 w-4 text-violet-400" />
                <h3 className="text-sm font-semibold text-white">{playingRec.title}</h3>
              </div>
              <button
                type="button"
                onClick={() => setPlayingRec(null)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {playingRec.media_type === 'audio' ? (
              <audio
                controls
                autoPlay
                src={getRecordingStreamUrl(playingRec.id)}
                className="w-full"
              />
            ) : (
              <video
                controls
                autoPlay
                src={getRecordingStreamUrl(playingRec.id)}
                className="max-h-[70vh] w-full rounded-xl bg-black"
              />
            )}
          </div>
        </div>
      )}

      <ConfirmDialog
        open={Boolean(confirmDeleteRec)}
        title="Delete Recording"
        message={`Delete "${confirmDeleteRec?.title}" and its transcript permanently?`}
        confirmLabel="Delete Recording"
        busy={deletingRec}
        onConfirm={confirmDeleteRecording}
        onCancel={() => setConfirmDeleteRec(null)}
      />
    </div>
  );
}
