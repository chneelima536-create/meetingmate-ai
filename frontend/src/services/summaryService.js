import api from './api';

export async function listSummaries() {
  const response = await api.get('/api/summaries');
  return response.data;
}

export async function getSummaryByRecording(recordingId) {
  const response = await api.get(`/api/summaries/recording/${recordingId}`);
  return response.data;
}

export async function getSummaryDetail(summaryId) {
  const response = await api.get(`/api/summaries/${summaryId}`);
  return response.data;
}

export async function generateSummary(recordingId, payload = {}) {
  const response = await api.post(
    `/api/summaries/recordings/${recordingId}/generate`,
    payload,
    { timeout: 120000 }
  );
  return response.data;
}

export async function updateSummary(summaryId, payload) {
  const response = await api.patch(`/api/summaries/${summaryId}`, payload);
  return response.data;
}

export async function translateSummary(summaryId, targetLanguage) {
  const response = await api.post(
    `/api/summaries/${summaryId}/translate`,
    { target_language: targetLanguage },
    { timeout: 120000 }
  );
  return response.data;
}

export async function deleteSummary(summaryId) {
  const response = await api.delete(`/api/summaries/${summaryId}`);
  return response.data;
}

export async function exportSummaryFile(summaryId, fmt = 'md', lang = null) {
  const response = await api.get(`/api/summaries/${summaryId}/export`, {
    params: { fmt, ...(lang ? { lang } : {}) },
    responseType: 'blob',
    timeout: 90000,
  });
  const blobUrl = URL.createObjectURL(response.data);
  const link = document.createElement('a');
  link.href = blobUrl;
  const suffix = lang ? `_${lang}` : '';
  link.download = `meeting_summary_${summaryId}${suffix}.${fmt}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(blobUrl);
}
