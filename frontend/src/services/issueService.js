import api from './api';

export async function listIssues(params = {}) {
  const response = await api.get('/api/issues', { params });
  return response.data;
}

export async function getIssueAlertsSummary() {
  const response = await api.get('/api/issues/summary');
  return response.data;
}

export async function getRecordingIssueReport(recordingId) {
  const response = await api.get(`/api/issues/recordings/${recordingId}/report`);
  return response.data;
}

export async function analyzeRecordingIssues(recordingId, payload = {}) {
  const response = await api.post(`/api/issues/recordings/${recordingId}/analyze`, payload, {
    timeout: 90000,
  });
  return response.data;
}

export async function updateIssueStatus(issueId, payload) {
  const response = await api.patch(`/api/issues/${issueId}`, payload);
  return response.data;
}

export async function deleteIssue(issueId) {
  const response = await api.delete(`/api/issues/${issueId}`);
  return response.data;
}

export async function exportIssueReportFile(recordingId, fmt = 'md', lang = null) {
  const response = await api.get(`/api/issues/recordings/${recordingId}/export`, {
    params: { fmt, ...(lang ? { lang } : {}) },
    responseType: 'blob',
  });
  const blobUrl = URL.createObjectURL(response.data);
  const link = document.createElement('a');
  link.href = blobUrl;
  const suffix = lang ? `_${lang}` : '';
  link.download = `meeting_issues_${recordingId}${suffix}.${fmt}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(blobUrl);
}
