import api, { API_BASE_URL, TOKEN_STORAGE_KEY } from './api';

// --- Consent-Based Meeting Recording ---

export async function getMeetingRecordingConsents(meetingCode) {
  const response = await api.get(`/api/recordings/meeting/${encodeURIComponent(meetingCode)}/consent`);
  return response.data;
}

export async function requestRecordingConsent(meetingCode) {
  const response = await api.post(
    `/api/recordings/meeting/${encodeURIComponent(meetingCode)}/request-consent`
  );
  return response.data;
}

export async function submitRecordingConsent(meetingCode, decision) {
  const response = await api.post(
    `/api/recordings/meeting/${encodeURIComponent(meetingCode)}/consent`,
    { decision }
  );
  return response.data;
}

export async function startMeetingRecording(meetingCode, payload = { media_type: 'video' }) {
  const response = await api.post(
    `/api/recordings/meeting/${encodeURIComponent(meetingCode)}/start`,
    payload
  );
  return response.data;
}

export async function pauseRecording(recordingId) {
  const response = await api.post(`/api/recordings/${recordingId}/pause`);
  return response.data;
}

export async function resumeRecording(recordingId) {
  const response = await api.post(`/api/recordings/${recordingId}/resume`);
  return response.data;
}

export async function stopRecording(recordingId, durationSeconds = null) {
  const response = await api.post(
    `/api/recordings/${recordingId}/stop`,
    durationSeconds !== null ? { duration_seconds: durationSeconds } : {}
  );
  return response.data;
}

// --- Chunked & Direct Media Upload ---

export async function initChunkedUpload(payload) {
  const response = await api.post('/api/recordings/upload/init', payload, { timeout: 30000 });
  return response.data;
}

export async function appendRecordingChunk(recordingId, blob, filename = 'chunk.webm') {
  const formData = new FormData();
  formData.append('chunk', blob, filename);
  const response = await api.post(`/api/recordings/${recordingId}/chunks`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 120000,
  });
  return response.data;
}

export async function finalizeChunkedUpload(recordingId, durationSeconds = null) {
  const response = await api.post(
    `/api/recordings/${recordingId}/finalize`,
    durationSeconds !== null ? { duration_seconds: durationSeconds } : {},
    { timeout: 120000 }
  );
  return response.data;
}

export async function getUploadLimits() {
  const response = await api.get('/api/recordings/limits');
  return response.data;
}

/**
 * Upload a large local audio/video file in 4 MB chunks with progress callback and retry/backoff.
 */
export async function uploadFileInChunks(file, title, onProgress, options = {}) {
  const CHUNK_SIZE = 4 * 1024 * 1024; // 4 MB chunks
  const ext = file.name.split('.').pop()?.toLowerCase() || '';
  const audioExts = ['mp3', 'wav', 'm4a', 'aac', 'ogg', 'flac'];
  const isAudioMime = Boolean(file.type && file.type.toLowerCase().startsWith('audio/'));
  const mediaType = audioExts.includes(ext) || isAudioMime ? 'audio' : 'video';

  const initRec = await initChunkedUpload({
    title: title || file.name,
    filename: file.name,
    mime_type: file.type || (mediaType === 'audio' ? 'audio/mpeg' : 'video/mp4'),
    media_type: mediaType,
    source_type: options.sourceType || 'upload',
    total_size_bytes: file.size,
  });

  const totalChunks = Math.max(1, Math.ceil(file.size / CHUNK_SIZE));
  let uploadedBytes = 0;

  for (let idx = 0; idx < totalChunks; idx += 1) {
    const start = idx * CHUNK_SIZE;
    const end = Math.min(file.size, start + CHUNK_SIZE);
    const slice = file.slice(start, end);

    let lastErr = null;
    for (let attempt = 0; attempt < 3; attempt += 1) {
      try {
        await appendRecordingChunk(initRec.id, slice, `${file.name}.part${idx}`);
        lastErr = null;
        break;
      } catch (err) {
        lastErr = err;
        if (attempt < 2) {
          await new Promise((resolve) => window.setTimeout(resolve, 750 * (attempt + 1)));
        }
      }
    }
    if (lastErr) {
      throw lastErr;
    }

    uploadedBytes = end;
    if (onProgress) {
      onProgress(Math.round((uploadedBytes / Math.max(1, file.size)) * 100));
    }
  }

  return finalizeChunkedUpload(initRec.id, options.durationSeconds ?? null);
}

// --- Library, Playback, Download, Delete ---

export async function listRecordings(params = {}) {
  const response = await api.get('/api/recordings', { params });
  return response.data;
}

export async function getRecording(recordingId) {
  const response = await api.get(`/api/recordings/${recordingId}`);
  return response.data;
}

export async function deleteRecording(recordingId) {
  const response = await api.delete(`/api/recordings/${recordingId}`);
  return response.data;
}

export function getRecordingStreamUrl(recordingId) {
  const token = localStorage.getItem(TOKEN_STORAGE_KEY) || '';
  return `${API_BASE_URL}/api/recordings/${recordingId}/stream?token=${encodeURIComponent(token)}`;
}

export function getRecordingDownloadUrl(recordingId) {
  const token = localStorage.getItem(TOKEN_STORAGE_KEY) || '';
  return `${API_BASE_URL}/api/recordings/${recordingId}/download?token=${encodeURIComponent(token)}`;
}

// --- Transcription & Transcript Editor ---

export async function startTranscription(recordingId, payload = { language: 'auto' }) {
  const response = await api.post(
    `/api/transcriptions/recordings/${recordingId}/start`,
    payload,
    { timeout: 30000 }
  );
  return response.data;
}

export async function getTranscript(recordingId) {
  const response = await api.get(`/api/transcriptions/recordings/${recordingId}`, { timeout: 30000 });
  return response.data;
}

export async function getTranscriptionJob(jobRef) {
  const response = await api.get(`/api/transcriptions/jobs/${encodeURIComponent(jobRef)}`, {
    timeout: 30000,
  });
  return response.data;
}

export async function listRecordingJobs(recordingId) {
  const response = await api.get(`/api/transcriptions/recordings/${recordingId}/jobs`, {
    timeout: 30000,
  });
  return response.data;
}

export async function translateTranscript(
  recordingId,
  targetLanguage,
  { sourceLanguage = null, force = false } = {}
) {
  const response = await api.post(
    `/api/transcriptions/recordings/${recordingId}/translate`,
    {
      target_language: targetLanguage,
      ...(sourceLanguage ? { source_language: sourceLanguage } : {}),
      force,
    },
    { timeout: 120000 }
  );
  return response.data;
}

export async function editTranscriptSegment(segmentId, payload) {
  const response = await api.patch(`/api/transcriptions/segments/${segmentId}`, payload);
  return response.data;
}

export async function renameSpeakerBulk(recordingId, oldLabel, newLabel) {
  const response = await api.post(
    `/api/transcriptions/recordings/${recordingId}/rename-speaker`,
    { old_label: oldLabel, new_label: newLabel }
  );
  return response.data;
}

export async function downloadTranscriptFile(
  recordingId,
  fmt = 'txt',
  version = 'original',
  lang = null
) {
  const response = await api.get(`/api/transcriptions/recordings/${recordingId}/download`, {
    params: { fmt, version, ...(lang ? { lang } : {}) },
    responseType: 'blob',
    timeout: 120000,
  });
  const blobUrl = URL.createObjectURL(response.data);
  const link = document.createElement('a');
  link.href = blobUrl;
  const suffix = lang ? `_${lang}` : '';
  link.download = `transcript_${recordingId}_${version}${suffix}.${fmt}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(blobUrl);
}
