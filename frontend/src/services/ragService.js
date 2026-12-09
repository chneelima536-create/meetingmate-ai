import api from './api';

export async function getRagStatus() {
  const response = await api.get('/api/rag/status');
  return response.data;
}

export async function reindexRagKnowledge() {
  const response = await api.post('/api/rag/reindex', {}, { timeout: 120000 });
  return response.data;
}

export async function searchMeetingKnowledge(payload) {
  const response = await api.post('/api/rag/search', payload, { timeout: 60000 });
  return response.data;
}

export async function listChatSessions() {
  const response = await api.get('/api/rag/sessions');
  return response.data;
}

export async function createChatSession(payload = {}) {
  const response = await api.post('/api/rag/sessions', payload);
  return response.data;
}

export async function getChatSessionDetail(sessionId) {
  const response = await api.get(`/api/rag/sessions/${sessionId}`);
  return response.data;
}

export async function deleteChatSession(sessionId) {
  const response = await api.delete(`/api/rag/sessions/${sessionId}`);
  return response.data;
}

export async function sendRagChatMessage(payload) {
  const response = await api.post('/api/rag/chat', payload, { timeout: 90000 });
  return response.data;
}
