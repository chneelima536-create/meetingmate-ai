import api from './api';

export async function listMyAuditLogs(params = {}) {
  const response = await api.get('/api/audit-logs', { params });
  return response.data;
}
