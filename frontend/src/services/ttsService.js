import api, { API_BASE_URL, TOKEN_STORAGE_KEY } from './api';

export async function getTtsVoices() {
  const response = await api.get('/api/tts/voices', { timeout: 30000 });
  return response.data;
}

export async function generateTtsAudio(payload) {
  const response = await api.post('/api/tts/generate', payload, { timeout: 180000 });
  return response.data;
}

export async function listTtsHistory() {
  const response = await api.get('/api/tts/history', { timeout: 30000 });
  return response.data;
}

export async function deleteTtsItem(conversionId) {
  const response = await api.delete(`/api/tts/${conversionId}`, { timeout: 30000 });
  return response.data;
}

export function getTtsStreamUrl(conversionId) {
  const token = localStorage.getItem(TOKEN_STORAGE_KEY) || '';
  return `${API_BASE_URL}/api/tts/${conversionId}/stream?token=${encodeURIComponent(token)}`;
}

export function getTtsDownloadUrl(conversionId) {
  const token = localStorage.getItem(TOKEN_STORAGE_KEY) || '';
  return `${API_BASE_URL}/api/tts/${conversionId}/download?token=${encodeURIComponent(token)}`;
}
