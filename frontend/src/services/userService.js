import api from './api';

export async function getMyProfile() {
  const response = await api.get('/api/users/me');
  return response.data;
}

export async function updateMyProfile(payload) {
  const response = await api.put('/api/users/me', payload);
  return response.data;
}

export async function uploadMyAvatar(file) {
  const formData = new FormData();
  formData.append('file', file);
  const response = await api.post('/api/users/me/avatar', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return response.data;
}

export async function deleteMyAvatar() {
  const response = await api.delete('/api/users/me/avatar');
  return response.data;
}

export async function updateMyPreferences(payload) {
  const response = await api.put('/api/users/me/preferences', payload);
  return response.data;
}

export async function changeMyPassword(payload) {
  const response = await api.post('/api/users/me/change-password', payload);
  return response.data;
}

export async function getDashboardOverview() {
  const response = await api.get('/api/dashboard/overview');
  return response.data;
}
