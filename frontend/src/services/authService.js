import api from './api';

export async function getSupportedLanguages() {
  const response = await api.get('/api/auth/languages');
  return response.data.languages;
}

export async function registerUser(payload) {
  const response = await api.post('/api/auth/register', payload);
  return response.data;
}

export async function loginUser(payload) {
  const response = await api.post('/api/auth/login', payload);
  return response.data;
}

export async function logoutUser() {
  const response = await api.post('/api/auth/logout');
  return response.data;
}

export async function forgotPassword(email) {
  const response = await api.post('/api/auth/forgot-password', { email });
  return response.data;
}

export async function verifyResetOtp(payload) {
  const response = await api.post('/api/auth/verify-otp', payload);
  return response.data;
}

export async function resetPassword(payload) {
  const response = await api.post('/api/auth/reset-password', payload);
  return response.data;
}

export async function getActiveSessions() {
  const response = await api.get('/api/auth/sessions');
  return response.data;
}

export async function revokeSession(sessionId) {
  const response = await api.delete(`/api/auth/sessions/${sessionId}`);
  return response.data;
}
