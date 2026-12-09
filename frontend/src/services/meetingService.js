import api, { API_BASE_URL, TOKEN_STORAGE_KEY } from './api';

export async function listMeetings(params = {}) {
  const response = await api.get('/api/meetings', { params });
  return response.data;
}

export async function createMeeting(payload) {
  const response = await api.post('/api/meetings', payload);
  return response.data;
}

export async function getMeetingDetail(meetingCode) {
  const response = await api.get(`/api/meetings/${encodeURIComponent(meetingCode)}`);
  return response.data;
}

export async function joinMeeting(meetingCode, inviteToken = null) {
  const response = await api.post(
    `/api/meetings/${encodeURIComponent(meetingCode)}/join`,
    inviteToken ? { invite_token: inviteToken } : {}
  );
  return response.data;
}

export async function startMeeting(meetingCode) {
  const response = await api.post(`/api/meetings/${encodeURIComponent(meetingCode)}/start`);
  return response.data;
}

export async function endMeeting(meetingCode) {
  const response = await api.post(`/api/meetings/${encodeURIComponent(meetingCode)}/end`);
  return response.data;
}

export async function leaveMeeting(meetingCode) {
  const response = await api.post(`/api/meetings/${encodeURIComponent(meetingCode)}/leave`);
  return response.data;
}

export async function toggleMeetingLock(meetingCode, isLocked) {
  const response = await api.post(`/api/meetings/${encodeURIComponent(meetingCode)}/lock`, {
    is_locked: isLocked,
  });
  return response.data;
}

export async function toggleWaitingRoom(meetingCode, waitingRoomEnabled) {
  const response = await api.post(
    `/api/meetings/${encodeURIComponent(meetingCode)}/waiting-room`,
    { waiting_room_enabled: waitingRoomEnabled }
  );
  return response.data;
}

export async function performHostParticipantAction(meetingCode, userId, action) {
  const response = await api.post(
    `/api/meetings/${encodeURIComponent(meetingCode)}/participants/action`,
    { user_id: userId, action }
  );
  return response.data;
}

export async function createMeetingInvitation(meetingCode, payload = {}) {
  const response = await api.post(
    `/api/meetings/${encodeURIComponent(meetingCode)}/invitations`,
    payload
  );
  return response.data;
}

export async function updateMeetingLanguage(meetingCode, language) {
  const response = await api.patch(
    `/api/meetings/${encodeURIComponent(meetingCode)}/language`,
    { language }
  );
  return response.data;
}

export async function getMeetingAnalytics(meetingCode) {
  const response = await api.get(
    `/api/meetings/${encodeURIComponent(meetingCode)}/analytics`
  );
  return response.data;
}

export async function reportConnectionQuality(meetingCode, payload) {
  const response = await api.post(
    `/api/meetings/${encodeURIComponent(meetingCode)}/connection-quality`,
    payload
  );
  return response.data;
}

export function getMeetingWebSocketUrl(meetingCode) {
  const token = localStorage.getItem(TOKEN_STORAGE_KEY) || '';
  const wsBase = API_BASE_URL.replace(/^http:/i, 'ws:').replace(/^https:/i, 'wss:');
  return `${wsBase}/ws/meetings/${encodeURIComponent(meetingCode)}?token=${encodeURIComponent(token)}`;
}

/**
 * Parse either a meeting code ("mm-abcd-1234") or an invitation URL
 * ("https://.../meetings/join/mm-abcd-1234?invite=...") into { meetingCode, inviteToken }.
 */
export function parseMeetingInput(rawInput) {
  const trimmed = (rawInput || '').trim();
  if (!trimmed) return { meetingCode: '', inviteToken: null };

  const codeMatch = trimmed.toLowerCase().match(/mm-[a-z0-9]{4}-[a-z0-9]{4}/);
  let inviteToken = null;
  try {
    if (trimmed.includes('://') || trimmed.includes('?')) {
      const url = new URL(trimmed, window.location.origin);
      inviteToken = url.searchParams.get('invite');
    }
  } catch {
    inviteToken = null;
  }

  return {
    meetingCode: codeMatch ? codeMatch[0] : trimmed.toLowerCase(),
    inviteToken,
  };
}
