import api from './api';

export async function listReminders(params = {}) {
  const response = await api.get('/api/reminders', { params });
  return response.data;
}

export async function createReminder(payload) {
  const response = await api.post('/api/reminders', payload);
  return response.data;
}

export async function updateReminder(reminderId, payload) {
  const response = await api.patch(`/api/reminders/${reminderId}`, payload);
  return response.data;
}

export async function deleteReminder(reminderId) {
  const response = await api.delete(`/api/reminders/${reminderId}`);
  return response.data;
}

export async function scanReminders() {
  const response = await api.post('/api/reminders/scan');
  return response.data;
}
