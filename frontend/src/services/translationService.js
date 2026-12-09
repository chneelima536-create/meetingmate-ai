import api from './api';

function saveBlobDownload(blobData, filename) {
  const blobUrl = URL.createObjectURL(blobData);
  const link = document.createElement('a');
  link.href = blobUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(blobUrl);
}

export async function getLanguageCapabilities() {
  const response = await api.get('/api/translations/languages');
  return response.data;
}

export async function translateText(payload) {
  const response = await api.post('/api/translations/text', payload, { timeout: 90000 });
  return response.data;
}

export async function translateSegment(segmentId, targetLanguage, sourceLanguage = null, force = false) {
  const response = await api.post(
    `/api/translations/segments/${segmentId}`,
    {
      target_language: targetLanguage,
      source_language: sourceLanguage,
      force,
    },
    { timeout: 60000 }
  );
  return response.data;
}

export async function listRecordingTranslations(recordingId) {
  const response = await api.get(`/api/translations/recordings/${recordingId}`);
  return response.data;
}

export async function translateSummarySideBySide(summaryId, targetLanguage, force = false) {
  const response = await api.post(
    `/api/translations/summaries/${summaryId}`,
    { target_language: targetLanguage, force },
    { timeout: 120000 }
  );
  return response.data;
}

export async function getSummarySideBySide(summaryId, targetLanguage) {
  const response = await api.get(`/api/translations/summaries/${summaryId}/side-by-side`, {
    params: { target_language: targetLanguage },
    timeout: 120000,
  });
  return response.data;
}

export async function translateTaskItem(taskId, targetLanguage, force = false) {
  const response = await api.post(
    `/api/translations/tasks/${taskId}`,
    {
      target_language: targetLanguage,
      force,
    },
    { timeout: 60000 }
  );
  return response.data;
}

export async function translateRecordingIssues(recordingId, targetLanguage, force = false) {
  const response = await api.post(
    `/api/translations/issues/recordings/${recordingId}`,
    {
      target_language: targetLanguage,
      force,
    },
    { timeout: 90000 }
  );
  return response.data;
}

export async function translateChatMessage(messageId, targetLanguage, force = false) {
  const response = await api.post(
    `/api/translations/chat-messages/${messageId}`,
    {
      target_language: targetLanguage,
      force,
    },
    { timeout: 60000 }
  );
  return response.data;
}

export async function exportCompleteMeetingReport(
  recordingId,
  fmt = 'pdf',
  lang = null,
  includeTranscript = true
) {
  const response = await api.get(`/api/translations/reports/recordings/${recordingId}/export`, {
    params: {
      fmt,
      ...(lang ? { lang } : {}),
      include_transcript: includeTranscript,
    },
    responseType: 'blob',
    timeout: 120000,
  });
  const suffix = lang ? `_${lang}` : '';
  saveBlobDownload(response.data, `meeting_report_${recordingId}${suffix}.${fmt}`);
}
