import api from './api';

export async function listTasks(params = {}) {
  const response = await api.get('/api/tasks', { params });
  return response.data;
}

export async function listAssignableUsers(meetingId = null) {
  const params = meetingId ? { meeting_id: meetingId } : {};
  const response = await api.get('/api/tasks/assignees', { params });
  return response.data;
}

export async function createTask(payload) {
  const response = await api.post('/api/tasks', payload);
  return response.data;
}

export async function updateTask(taskId, payload) {
  const response = await api.patch(`/api/tasks/${taskId}`, payload);
  return response.data;
}

export async function confirmTask(taskId, payload = null) {
  const response = await api.post(`/api/tasks/${taskId}/confirm`, payload || undefined);
  return response.data;
}

export async function deleteTask(taskId) {
  const response = await api.delete(`/api/tasks/${taskId}`);
  return response.data;
}

export async function getTaskStats(params = {}) {
  const response = await api.get('/api/tasks/stats', { params });
  return response.data;
}

export async function getTaskHistory(taskId) {
  const response = await api.get(`/api/tasks/${taskId}/history`);
  return response.data;
}

export async function extractTasksFromRecording(recordingId, language = null) {
  const params = language ? { language } : {};
  const response = await api.post(`/api/tasks/extract/recordings/${recordingId}`, {}, { params, timeout: 90000 });
  return response.data;
}

export async function exportTasksFile(fmt = 'csv', params = {}, lang = null) {
  const response = await api.get('/api/tasks/export', {
    params: { fmt, ...params, ...(lang ? { lang } : {}) },
    responseType: 'blob',
    timeout: 60000,
  });
  const blobUrl = URL.createObjectURL(response.data);
  const link = document.createElement('a');
  link.href = blobUrl;
  link.download = `action_items.${fmt}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(blobUrl);
}
