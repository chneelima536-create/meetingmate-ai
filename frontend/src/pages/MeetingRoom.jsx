import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  AlertTriangle,
  Clock,
  Copy,
  Loader2,
  Lock,
  Maximize2,
  MessageSquare,
  Mic,
  MicOff,
  Minimize2,
  MonitorOff,
  MonitorUp,
  Pause,
  PhoneOff,
  Play,
  Radio,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Square,
  SwitchCamera,
  Users,
  Video,
  VideoOff,
  X,
} from 'lucide-react';
import MeetingChatPanel from '../components/meeting/MeetingChatPanel';
import ParticipantsPanel from '../components/meeting/ParticipantsPanel';
import VideoTile from '../components/meeting/VideoTile';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import {
  endMeeting,
  getMeetingWebSocketUrl,
  joinMeeting,
  leaveMeeting,
  performHostParticipantAction,
  reportConnectionQuality,
  toggleMeetingLock,
  toggleWaitingRoom,
} from '../services/meetingService';
import {
  pauseRecording,
  requestRecordingConsent,
  resumeRecording,
  startMeetingRecording,
  stopRecording,
  submitRecordingConsent,
} from '../services/recordingService';
import { getCopy } from '../utils/i18n';
import { MultiParticipantRecorder } from '../utils/meetingRecorder';

function formatDuration(totalSeconds) {
  const hrs = Math.floor(totalSeconds / 3600);
  const mins = Math.floor((totalSeconds % 3600) / 60);
  const secs = totalSeconds % 60;
  const pad = (n) => String(n).padStart(2, '0');
  return hrs > 0 ? `${pad(hrs)}:${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`;
}

export default function MeetingRoom() {
  const { meetingCode } = useParams();
  const [searchParams] = useSearchParams();
  const inviteToken = searchParams.get('invite');
  const navigate = useNavigate();

  const { user } = useAuth();
  const { showToast } = useToast();
  const copy = getCopy(user?.preferred_language);
  const mLabels = copy.meeting;

  const roomContainerRef = useRef(null);
  const wsRef = useRef(null);
  const pcsRef = useRef(new Map()); // userId -> RTCPeerConnection
  const pendingIceRef = useRef(new Map()); // userId -> RTCIceCandidateInit[]
  const iceServersRef = useRef([{ urls: ['stun:stun.l.google.com:19302'] }]);
  const localStreamRef = useRef(null);
  const screenStreamRef = useRef(null);
  const audioAnalysersRef = useRef(new Map()); // userId -> { analyser, dataArray, source }
  const audioCtxRef = useRef(null);
  const recorderRef = useRef(null);

  const [roomState, setRoomState] = useState('joining'); // 'joining' | 'waiting' | 'admitted' | 'error' | 'ended'
  const [errorMsg, setErrorMsg] = useState('');
  const [meetingInfo, setMeetingInfo] = useState(null);
  const [wsStatus, setWsStatus] = useState('connecting'); // 'connecting' | 'connected' | 'disconnected'

  const [localStream, setLocalStream] = useState(null);
  const [screenStream, setScreenStream] = useState(null);
  const [micEnabled, setMicEnabled] = useState(true);
  const [cameraEnabled, setCameraEnabled] = useState(true);
  const [screenSharing, setScreenSharing] = useState(false);
  const [mediaWarning, setMediaWarning] = useState('');
  const [videoDevices, setVideoDevices] = useState([]);
  const [activeDeviceIdx, setActiveDeviceIdx] = useState(0);

  const [peers, setPeers] = useState([]); // [{ user_id, full_name, avatar_url, role, mic_enabled, camera_enabled, screen_sharing }]
  const [remoteStreams, setRemoteStreams] = useState({}); // userId -> MediaStream
  const [peerConnStates, setPeerConnStates] = useState({}); // userId -> connectionState
  const [waitingParticipants, setWaitingParticipants] = useState([]);
  const [messages, setMessages] = useState([]);
  const [activeSpeakers, setActiveSpeakers] = useState({}); // userId -> bool

  const [sidePanel, setSidePanel] = useState(null); // null | 'chat' | 'participants'
  const [unreadCount, setUnreadCount] = useState(0);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);

  // Consent-based recording state
  const [recStatus, setRecStatus] = useState('idle'); // 'idle' | 'recording' | 'paused'
  const [activeRecordingId, setActiveRecordingId] = useState(null);
  const [recMediaType, setRecMediaType] = useState('video');
  const [recSeconds, setRecSeconds] = useState(0);
  const [consents, setConsents] = useState([]);
  const [consentPromptOpen, setConsentPromptOpen] = useState(false);
  const [consentRequestedBy, setConsentRequestedBy] = useState('');
  const [recPanelOpen, setRecPanelOpen] = useState(false);
  const [recBusy, setRecBusy] = useState(false);
  const [lastSavedRecId, setLastSavedRecId] = useState(null);

  const sidePanelRef = useRef(sidePanel);
  useEffect(() => {
    sidePanelRef.current = sidePanel;
  }, [sidePanel]);

  const attachAudioAnalyser = useCallback((peerId, stream) => {
    if (!stream || stream.getAudioTracks().length === 0) return;
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      if (!audioCtxRef.current) {
        audioCtxRef.current = new AudioCtx();
      }
      const ctx = audioCtxRef.current;
      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);
      const dataArray = new Uint8Array(analyser.frequencyBinCount);
      audioAnalysersRef.current.set(peerId, { analyser, dataArray, source });
    } catch {
      // Ignore audio analyser failures on restricted devices
    }
  }, []);

  const closePeerConnection = useCallback((targetUserId) => {
    const pc = pcsRef.current.get(targetUserId);
    if (pc) {
      pc.onicecandidate = null;
      pc.ontrack = null;
      pc.onconnectionstatechange = null;
      pc.close();
      pcsRef.current.delete(targetUserId);
    }
    pendingIceRef.current.delete(targetUserId);
    audioAnalysersRef.current.delete(targetUserId);
    setRemoteStreams((prev) => {
      if (!prev[targetUserId]) return prev;
      const next = { ...prev };
      delete next[targetUserId];
      return next;
    });
    setPeerConnStates((prev) => {
      if (!prev[targetUserId]) return prev;
      const next = { ...prev };
      delete next[targetUserId];
      return next;
    });
  }, []);

  const createPeerConnection = useCallback(
    (targetUserId) => {
      if (pcsRef.current.has(targetUserId)) {
        return pcsRef.current.get(targetUserId);
      }
      const pc = new RTCPeerConnection({ iceServers: iceServersRef.current });

      // Add active local audio and video (or screen) tracks
      const activeStream = localStreamRef.current;
      const screenTrack = screenStreamRef.current?.getVideoTracks?.()[0];
      if (activeStream) {
        activeStream.getAudioTracks().forEach((track) => pc.addTrack(track, activeStream));
        if (screenTrack) {
          pc.addTrack(screenTrack, screenStreamRef.current);
        } else {
          activeStream.getVideoTracks().forEach((track) => pc.addTrack(track, activeStream));
        }
      }

      pc.onicecandidate = (event) => {
        if (event.candidate && wsRef.current?.readyState === WebSocket.OPEN) {
          wsRef.current.send(
            JSON.stringify({
              type: 'webrtc_ice_candidate',
              target_user_id: targetUserId,
              candidate: event.candidate,
            })
          );
        }
      };

      pc.ontrack = (event) => {
        const [stream] = event.streams;
        if (stream) {
          setRemoteStreams((prev) => ({ ...prev, [targetUserId]: stream }));
          attachAudioAnalyser(targetUserId, stream);
        }
      };

      pc.onconnectionstatechange = () => {
        setPeerConnStates((prev) => ({ ...prev, [targetUserId]: pc.connectionState }));
        if (pc.connectionState === 'failed' || pc.connectionState === 'disconnected') {
          reportConnectionQuality(meetingCode, {
            peer_user_id: targetUserId,
            connection_state: pc.connectionState,
          }).catch(() => {});
          if (pc.connectionState === 'failed') {
            showToast('Peer media connection failed. Check network or TURN settings.', 'error');
          }
        }
      };

      pcsRef.current.set(targetUserId, pc);
      return pc;
    },
    [attachAudioAnalyser, meetingCode, showToast]
  );

  const sendOfferToPeer = useCallback(
    async (targetUserId) => {
      const pc = createPeerConnection(targetUserId);
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({
            type: 'webrtc_offer',
            target_user_id: targetUserId,
            sdp: pc.localDescription,
          })
        );
      }
    },
    [createPeerConnection]
  );

  const cleanupMediaAndSockets = useCallback(() => {
    if (recorderRef.current) {
      recorderRef.current.stop().catch(() => {});
      recorderRef.current = null;
    }
    if (wsRef.current) {
      wsRef.current.onclose = null;
      wsRef.current.close();
      wsRef.current = null;
    }
    Array.from(pcsRef.current.keys()).forEach((id) => closePeerConnection(id));
    localStreamRef.current?.getTracks().forEach((t) => t.stop());
    screenStreamRef.current?.getTracks().forEach((t) => t.stop());
    localStreamRef.current = null;
    screenStreamRef.current = null;
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => {});
      audioCtxRef.current = null;
    }
  }, [closePeerConnection]);

  // Acquire local camera/mic + join meeting + open WebSocket signaling
  useEffect(() => {
    let cancelled = false;

    async function initRoom() {
      try {
        // 1. Request media gracefully
        let stream = null;
        try {
          stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: true });
        } catch {
          try {
            stream = await navigator.mediaDevices.getUserMedia({ audio: true });
            if (!cancelled) {
              setCameraEnabled(false);
              setMediaWarning('Camera unavailable or denied. Joined with audio only.');
            }
          } catch {
            if (!cancelled) {
              setMicEnabled(false);
              setCameraEnabled(false);
              setMediaWarning('Microphone and camera unavailable. Joined in listen-only mode.');
            }
          }
        }

        if (cancelled) {
          stream?.getTracks().forEach((t) => t.stop());
          return;
        }

        if (stream) {
          localStreamRef.current = stream;
          setLocalStream(stream);
          if (user?.id) attachAudioAnalyser(user.id, stream);
        }

        if (navigator.mediaDevices?.enumerateDevices) {
          const devices = await navigator.mediaDevices.enumerateDevices();
          if (!cancelled) {
            setVideoDevices(devices.filter((d) => d.kind === 'videoinput'));
          }
        }

        // 2. Call REST /join to register participant / waiting state & get ICE servers
        const joinRes = await joinMeeting(meetingCode, inviteToken);
        if (cancelled) return;

        setMeetingInfo(joinRes.meeting);
        if (Array.isArray(joinRes.ice_servers) && joinRes.ice_servers.length > 0) {
          iceServersRef.current = joinRes.ice_servers;
        }

        setRoomState(joinRes.participant_status === 'admitted' ? 'admitted' : 'waiting');

        // 3. Connect WebSocket signaling
        const ws = new WebSocket(getMeetingWebSocketUrl(meetingCode));
        wsRef.current = ws;

        ws.onopen = () => {
          if (!cancelled) setWsStatus('connected');
        };

        ws.onclose = (ev) => {
          if (cancelled) return;
          setWsStatus('disconnected');
          if (ev.code === 4003) {
            setRoomState('error');
            setErrorMsg(ev.reason || 'You were removed or declined from this meeting.');
          }
        };

        ws.onmessage = async (event) => {
          if (cancelled) return;
          const payload = JSON.parse(event.data);

          switch (payload.type) {
            case 'waiting_room':
              setRoomState('waiting');
              break;

            case 'admitted':
              setRoomState('admitted');
              showToast('You have been admitted to the meeting.', 'success');
              break;

            case 'rejected':
            case 'removed':
              setRoomState('error');
              setErrorMsg(payload.message || 'Access to this meeting was revoked.');
              cleanupMediaAndSockets();
              break;

            case 'meeting_ended':
              setRoomState('ended');
              setErrorMsg(payload.message || 'The host ended the meeting.');
              cleanupMediaAndSockets();
              break;

            case 'room_state': {
              setMeetingInfo((prev) => ({ ...(prev || {}), ...payload.meeting }));
              setPeers(payload.peers || []);
              setWaitingParticipants(payload.waiting_participants || []);
              setMessages(payload.chat_history || []);
              if (payload.recording_state) {
                setRecStatus(payload.recording_state.status || 'idle');
                setActiveRecordingId(payload.recording_state.recording_id || null);
                setRecMediaType(payload.recording_state.media_type || 'video');
                setConsents(payload.recording_state.consents || []);
              }
              setRoomState('admitted');

              // Initiate WebRTC offers to all existing peers
              for (const peer of payload.peers || []) {
                if (peer.user_id !== user?.id) {
                  sendOfferToPeer(peer.user_id).catch(() => {});
                }
              }
              break;
            }

            case 'peer_joined':
              setPeers((prev) => {
                if (prev.some((p) => p.user_id === payload.peer.user_id)) return prev;
                return [...prev, payload.peer];
              });
              // Remove from waiting list if host had them queued
              setWaitingParticipants((prev) =>
                prev.filter((w) => w.user_id !== payload.peer.user_id)
              );
              break;

            case 'peer_left':
              setPeers((prev) => prev.filter((p) => p.user_id !== payload.user_id));
              closePeerConnection(payload.user_id);
              break;

            case 'waiting_participant_joined':
              setWaitingParticipants((prev) => {
                if (prev.some((w) => w.user_id === payload.participant.user_id)) return prev;
                return [...prev, payload.participant];
              });
              showToast(`${payload.participant.full_name} is in the waiting room.`, 'info');
              break;

            case 'peer_media_state':
              setPeers((prev) =>
                prev.map((p) =>
                  p.user_id === payload.user_id
                    ? {
                        ...p,
                        mic_enabled: payload.mic_enabled,
                        camera_enabled: payload.camera_enabled,
                        screen_sharing: payload.screen_sharing,
                      }
                    : p
                )
              );
              break;

            case 'host_muted_you': {
              localStreamRef.current?.getAudioTracks().forEach((t) => {
                t.enabled = false;
              });
              setMicEnabled(false);
              showToast(payload.message || 'The host muted your microphone.', 'info');
              break;
            }

            case 'meeting_lock_changed':
              setMeetingInfo((prev) => (prev ? { ...prev, is_locked: payload.is_locked } : prev));
              showToast(
                payload.is_locked ? 'Meeting locked by host.' : 'Meeting unlocked by host.',
                'info'
              );
              break;

            case 'chat_message':
              setMessages((prev) => [...prev, payload.message]);
              if (sidePanelRef.current !== 'chat' && payload.message.sender_id !== user?.id) {
                setUnreadCount((c) => c + 1);
              }
              break;

            case 'recording_consent_requested':
              setConsents(payload.consents || []);
              if (payload.requested_by_id !== user?.id) {
                setConsentRequestedBy(payload.requested_by || 'Host');
                setConsentPromptOpen(true);
              }
              break;

            case 'recording_consent_updated':
              setConsents(payload.consents || []);
              if (payload.status === 'declined' && payload.user_id !== user?.id) {
                showToast(`${payload.full_name} declined recording consent.`, 'info');
              }
              break;

            case 'recording_started':
              setRecStatus('recording');
              setActiveRecordingId(payload.recording_id);
              setRecMediaType(payload.media_type || 'video');
              setRecSeconds(0);
              setConsentPromptOpen(false);
              showToast(payload.message || 'Meeting recording started.', 'info');
              break;

            case 'recording_paused':
              setRecStatus('paused');
              showToast('Meeting recording paused.', 'info');
              break;

            case 'recording_resumed':
              setRecStatus('recording');
              showToast('Meeting recording resumed.', 'info');
              break;

            case 'recording_stopped':
              if (recorderRef.current) {
                const stoppedId = payload.recording_id;
                recorderRef.current
                  .stop()
                  .then((dur) => {
                    if (stoppedId) {
                      return stopRecording(stoppedId, dur).catch(() => {});
                    }
                    return null;
                  })
                  .finally(() => {
                    recorderRef.current = null;
                  });
              }
              setRecStatus('idle');
              setActiveRecordingId(null);
              setConsentPromptOpen(false);
              if (payload.recording_id) setLastSavedRecId(payload.recording_id);
              showToast(payload.message || 'Meeting recording stopped.', 'info');
              break;

            case 'webrtc_offer': {
              const pc = createPeerConnection(payload.from_user_id);
              await pc.setRemoteDescription(new RTCSessionDescription(payload.sdp));
              const queued = pendingIceRef.current.get(payload.from_user_id) || [];
              for (const cand of queued) {
                await pc.addIceCandidate(new RTCIceCandidate(cand));
              }
              pendingIceRef.current.delete(payload.from_user_id);
              const answer = await pc.createAnswer();
              await pc.setLocalDescription(answer);
              ws.send(
                JSON.stringify({
                  type: 'webrtc_answer',
                  target_user_id: payload.from_user_id,
                  sdp: pc.localDescription,
                })
              );
              break;
            }

            case 'webrtc_answer': {
              const pc = pcsRef.current.get(payload.from_user_id);
              if (pc) {
                await pc.setRemoteDescription(new RTCSessionDescription(payload.sdp));
                const queued = pendingIceRef.current.get(payload.from_user_id) || [];
                for (const cand of queued) {
                  await pc.addIceCandidate(new RTCIceCandidate(cand));
                }
                pendingIceRef.current.delete(payload.from_user_id);
              }
              break;
            }

            case 'webrtc_ice_candidate': {
              const pc = pcsRef.current.get(payload.from_user_id);
              if (pc && pc.remoteDescription) {
                await pc.addIceCandidate(new RTCIceCandidate(payload.candidate));
              } else {
                const list = pendingIceRef.current.get(payload.from_user_id) || [];
                list.push(payload.candidate);
                pendingIceRef.current.set(payload.from_user_id, list);
              }
              break;
            }

            case 'issue_alert': {
              const first = (payload.alerts || [])[0];
              if (first) {
                showToast(`Live Alert [${first.severity?.toUpperCase()}]: ${first.title}`, 'error');
              }
              break;
            }

            case 'error':
              showToast(payload.message || 'Meeting error', 'error');
              break;

            default:
              break;
          }
        };
      } catch (err) {
        if (!cancelled) {
          setRoomState('error');
          setErrorMsg(extractApiError(err, 'Unable to join meeting.'));
        }
      }
    }

    initRoom();

    return () => {
      cancelled = true;
      cleanupMediaAndSockets();
    };
  }, [
    meetingCode,
    inviteToken,
    user?.id,
    attachAudioAnalyser,
    cleanupMediaAndSockets,
    closePeerConnection,
    createPeerConnection,
    sendOfferToPeer,
    showToast,
  ]);

  // Active speaker polling & meeting/recording duration timers
  useEffect(() => {
    if (roomState !== 'admitted') return;

    const timer = setInterval(() => {
      setElapsedSeconds((s) => s + 1);
      if (recStatus === 'recording') {
        setRecSeconds((s) => s + 1);
      }

      const speakingMap = {};
      audioAnalysersRef.current.forEach((entry, id) => {
        entry.analyser.getByteFrequencyData(entry.dataArray);
        const avg =
          entry.dataArray.reduce((sum, val) => sum + val, 0) / entry.dataArray.length;
        speakingMap[id] = avg > 18;
      });
      setActiveSpeakers(speakingMap);
    }, 1000);

    return () => clearInterval(timer);
  }, [roomState, recStatus]);

  // Keep MultiParticipantRecorder synchronized with consented peer streams
  useEffect(() => {
    if (!recorderRef.current) return;
    const consentMap = new Map(consents.map((c) => [c.user_id, c.status === 'accepted']));
    const entries = [
      {
        id: user?.id,
        name: user?.full_name || 'Host',
        stream: screenSharing ? screenStream : localStream,
        consented: true,
      },
      ...peers
        .filter((p) => p.user_id !== user?.id)
        .map((p) => ({
          id: p.user_id,
          name: p.full_name,
          stream: remoteStreams[p.user_id] || null,
          consented: Boolean(consentMap.get(p.user_id)),
        })),
    ];
    recorderRef.current.syncStreams(entries);
  }, [consents, localStream, peers, remoteStreams, screenSharing, screenStream, user?.full_name, user?.id]);

  // Track fullscreen changes
  useEffect(() => {
    function onFsChange() {
      setIsFullscreen(Boolean(document.fullscreenElement));
    }
    document.addEventListener('fullscreenchange', onFsChange);
    return () => document.removeEventListener('fullscreenchange', onFsChange);
  }, []);

  const broadcastMediaState = useCallback((nextMic, nextCam, nextScreen) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({
          type: 'media_state',
          mic_enabled: nextMic,
          camera_enabled: nextCam,
          screen_sharing: nextScreen,
        })
      );
    }
  }, []);

  function handleToggleMic() {
    const audioTracks = localStreamRef.current?.getAudioTracks() || [];
    if (audioTracks.length === 0) {
      showToast('No microphone device detected.', 'error');
      return;
    }
    const next = !micEnabled;
    audioTracks.forEach((t) => {
      t.enabled = next;
    });
    setMicEnabled(next);
    broadcastMediaState(next, cameraEnabled, screenSharing);
  }

  function handleToggleCamera() {
    const videoTracks = localStreamRef.current?.getVideoTracks() || [];
    if (videoTracks.length === 0) {
      showToast('No camera device detected.', 'error');
      return;
    }
    const next = !cameraEnabled;
    videoTracks.forEach((t) => {
      t.enabled = next;
    });
    setCameraEnabled(next);
    broadcastMediaState(micEnabled, next, screenSharing);
  }

  async function replaceVideoTrackAcrossPeers(newTrack) {
    for (const pc of pcsRef.current.values()) {
      const sender = pc.getSenders().find((s) => s.track?.kind === 'video');
      if (sender) {
        await sender.replaceTrack(newTrack);
      } else if (newTrack && localStreamRef.current) {
        pc.addTrack(newTrack, localStreamRef.current);
      }
    }
  }

  async function handleSwitchCamera() {
    if (videoDevices.length < 2) return;
    const nextIdx = (activeDeviceIdx + 1) % videoDevices.length;
    const nextDevice = videoDevices[nextIdx];
    try {
      const newCamStream = await navigator.mediaDevices.getUserMedia({
        video: { deviceId: { exact: nextDevice.deviceId } },
      });
      const newTrack = newCamStream.getVideoTracks()[0];
      if (!newTrack) return;

      const oldTracks = localStreamRef.current?.getVideoTracks() || [];
      oldTracks.forEach((t) => {
        t.stop();
        localStreamRef.current?.removeTrack(t);
      });
      localStreamRef.current?.addTrack(newTrack);
      newTrack.enabled = cameraEnabled;

      if (!screenSharing) {
        await replaceVideoTrackAcrossPeers(newTrack);
      }
      setLocalStream(new MediaStream(localStreamRef.current.getTracks()));
      setActiveDeviceIdx(nextIdx);
      showToast(`Switched camera to ${nextDevice.label || `Camera ${nextIdx + 1}`}.`, 'info');
    } catch (err) {
      showToast(err?.message || 'Unable to switch camera.', 'error');
    }
  }

  const stopScreenShare = useCallback(async () => {
    screenStreamRef.current?.getTracks().forEach((t) => t.stop());
    screenStreamRef.current = null;
    setScreenStream(null);
    const camTrack = localStreamRef.current?.getVideoTracks()?.[0] || null;
    await replaceVideoTrackAcrossPeers(camTrack);
    setScreenSharing(false);
    broadcastMediaState(micEnabled, cameraEnabled, false);
  }, [broadcastMediaState, cameraEnabled, micEnabled]);

  async function handleToggleScreenShare() {
    if (screenSharing) {
      await stopScreenShare();
      return;
    }
    try {
      const displayStream = await navigator.mediaDevices.getDisplayMedia({
        video: true,
        audio: false,
      });
      const screenTrack = displayStream.getVideoTracks()[0];
      if (!screenTrack) return;

      screenStreamRef.current = displayStream;
      setScreenStream(displayStream);
      screenTrack.onended = () => {
        stopScreenShare();
      };
      await replaceVideoTrackAcrossPeers(screenTrack);
      setScreenSharing(true);
      broadcastMediaState(micEnabled, cameraEnabled, true);
    } catch (err) {
      if (err?.name !== 'AbortError' && err?.name !== 'NotAllowedError') {
        showToast('Could not start screen sharing.', 'error');
      }
    }
  }

  function handleToggleFullscreen() {
    if (!document.fullscreenElement) {
      roomContainerRef.current?.requestFullscreen?.().catch(() => {});
    } else {
      document.exitFullscreen?.().catch(() => {});
    }
  }

  function handleSendChat(content) {
    if (wsRef.current?.readyState !== WebSocket.OPEN) {
      showToast('Chat disconnected. Reconnecting...', 'error');
      return;
    }
    wsRef.current.send(JSON.stringify({ type: 'chat_message', content }));
  }

  async function handleLeave() {
    try {
      await leaveMeeting(meetingCode);
    } catch {
      // Ignore network errors while exiting
    }
    cleanupMediaAndSockets();
    navigate('/meetings');
  }

  async function handleEndForAll() {
    try {
      await endMeeting(meetingCode);
      cleanupMediaAndSockets();
      navigate('/meetings');
    } catch (err) {
      showToast(extractApiError(err, 'Unable to end meeting.'), 'error');
    }
  }

  async function handleHostAction(targetUserId, action) {
    try {
      await performHostParticipantAction(meetingCode, targetUserId, action);
      if (action === 'admit' || action === 'reject') {
        setWaitingParticipants((prev) => prev.filter((w) => w.user_id !== targetUserId));
      }
    } catch (err) {
      showToast(extractApiError(err, 'Host action failed.'), 'error');
    }
  }

  async function handleToggleLock(locked) {
    try {
      const updated = await toggleMeetingLock(meetingCode, locked);
      setMeetingInfo((prev) => (prev ? { ...prev, is_locked: updated.is_locked } : prev));
    } catch (err) {
      showToast(extractApiError(err, 'Unable to change meeting lock.'), 'error');
    }
  }

  async function handleToggleWaiting(enabled) {
    try {
      const updated = await toggleWaitingRoom(meetingCode, enabled);
      setMeetingInfo((prev) =>
        prev ? { ...prev, waiting_room_enabled: updated.waiting_room_enabled } : prev
      );
      showToast(`Waiting room ${enabled ? 'enabled' : 'disabled'}.`, 'info');
    } catch (err) {
      showToast(extractApiError(err, 'Unable to toggle waiting room.'), 'error');
    }
  }

  function handleCopyMeetingId() {
    navigator.clipboard?.writeText(window.location.href);
    showToast('Meeting link copied.', 'success');
  }

  async function handleRequestConsent() {
    setRecBusy(true);
    try {
      const res = await requestRecordingConsent(meetingCode);
      setConsents(res.consents || []);
      showToast('Recording consent requested from all participants.', 'info');
    } catch (err) {
      showToast(extractApiError(err, 'Unable to request recording consent.'), 'error');
    } finally {
      setRecBusy(false);
    }
  }

  async function handleConsentDecision(decision) {
    setRecBusy(true);
    try {
      const res = await submitRecordingConsent(meetingCode, decision);
      setConsents(res.consents || []);
      setConsentPromptOpen(false);
      if (decision === 'accept') {
        showToast('You accepted recording consent.', 'success');
      } else {
        showToast('Recording consent declined/withdrawn.', 'info');
      }
    } catch (err) {
      showToast(extractApiError(err, 'Could not submit consent response.'), 'error');
    } finally {
      setRecBusy(false);
    }
  }

  async function handleStartRecording() {
    setRecBusy(true);
    try {
      const started = await startMeetingRecording(meetingCode, { media_type: recMediaType });
      const recorder = new MultiParticipantRecorder({
        recordingId: started.id,
        mediaType: recMediaType,
        onError: () => showToast('Chunk upload issue during recording.', 'error'),
      });
      const consentMap = new Map(consents.map((c) => [c.user_id, c.status === 'accepted']));
      const entries = [
        {
          id: user?.id,
          name: user?.full_name || 'Host',
          stream: screenSharing ? screenStream : localStream,
          consented: true,
        },
        ...peers
          .filter((p) => p.user_id !== user?.id)
          .map((p) => ({
            id: p.user_id,
            name: p.full_name,
            stream: remoteStreams[p.user_id] || null,
            consented: Boolean(consentMap.get(p.user_id)),
          })),
      ];
      recorder.start(entries);
      recorderRef.current = recorder;
      setActiveRecordingId(started.id);
      setRecStatus('recording');
      setRecSeconds(0);
      setRecPanelOpen(false);
    } catch (err) {
      showToast(extractApiError(err, 'Cannot start recording without participant consent.'), 'error');
    } finally {
      setRecBusy(false);
    }
  }

  async function handlePauseResumeRecording() {
    if (!activeRecordingId) return;
    setRecBusy(true);
    try {
      if (recStatus === 'recording') {
        await pauseRecording(activeRecordingId);
        recorderRef.current?.pause();
        setRecStatus('paused');
      } else if (recStatus === 'paused') {
        await resumeRecording(activeRecordingId);
        recorderRef.current?.resume();
        setRecStatus('recording');
      }
    } catch (err) {
      showToast(extractApiError(err, 'Unable to update recording state.'), 'error');
    } finally {
      setRecBusy(false);
    }
  }

  async function handleStopRecording() {
    if (!activeRecordingId) return;
    setRecBusy(true);
    try {
      let duration = recSeconds;
      if (recorderRef.current) {
        duration = await recorderRef.current.stop();
        recorderRef.current = null;
      }
      const stopped = await stopRecording(activeRecordingId, duration);
      setRecStatus('idle');
      setActiveRecordingId(null);
      setLastSavedRecId(stopped.id);
      showToast('Recording saved and ready for playback & transcription.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to stop recording.'), 'error');
    } finally {
      setRecBusy(false);
    }
  }

  const isHost = meetingInfo?.host_id === user?.id;
  const remotePeers = useMemo(
    () => peers.filter((p) => p.user_id !== user?.id),
    [peers, user?.id]
  );

  // Determine dynamic grid columns by participant count
  const totalTiles = 1 + remotePeers.length;
  const gridColsClass =
    totalTiles === 1
      ? 'grid-cols-1 max-w-3xl mx-auto'
      : totalTiles === 2
        ? 'grid-cols-1 md:grid-cols-2'
        : totalTiles <= 4
          ? 'grid-cols-1 sm:grid-cols-2'
          : 'grid-cols-1 sm:grid-cols-2 xl:grid-cols-3';

  const presentingPeer = remotePeers.find((p) => p.screen_sharing);

  // Error / Ended state
  if (roomState === 'error' || roomState === 'ended') {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#070b14] p-6 text-slate-100">
        <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-[#0b1120] p-8 text-center shadow-2xl">
          <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl border border-rose-500/30 bg-rose-500/10 text-rose-400">
            <ShieldAlert className="h-7 w-7" />
          </div>
          <h1 className="mt-4 text-xl font-bold text-white">
            {roomState === 'ended' ? 'Meeting Ended' : 'Unable to Enter Meeting'}
          </h1>
          <p className="mt-2 text-sm text-slate-400">{errorMsg}</p>
          <button
            type="button"
            onClick={() => navigate('/meetings')}
            className="mt-6 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-6 py-2.5 text-sm font-semibold text-white hover:brightness-110"
          >
            Back to Meetings
          </button>
        </div>
      </div>
    );
  }

  // Joining / Waiting Room Screen
  if (roomState === 'joining' || roomState === 'waiting') {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center bg-[#070b14] p-6 text-slate-100">
        <div className="w-full max-w-2xl rounded-2xl border border-slate-800 bg-[#0b1120] p-6 shadow-2xl sm:p-8">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-violet-600 to-blue-600">
                <Sparkles className="h-4 w-4 text-white" />
              </div>
              <div>
                <h1 className="text-base font-bold text-white">
                  {meetingInfo?.title || `Meeting ${meetingCode}`}
                </h1>
                <p className="font-mono text-xs text-slate-400">{meetingCode}</p>
              </div>
            </div>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-blue-500/30 bg-blue-500/10 px-3 py-1 text-xs font-medium text-blue-300">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              {roomState === 'joining' ? mLabels.connecting : mLabels.waitingRoomTitle}
            </span>
          </div>

          <div className="mt-6">
            <VideoTile
              stream={localStream}
              name={user?.full_name || 'You'}
              avatarUrl={user?.avatar_url}
              isLocal
              micEnabled={micEnabled}
              cameraEnabled={cameraEnabled}
            />
          </div>

          <div className="mt-5 flex flex-col items-center justify-between gap-4 sm:flex-row">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleToggleMic}
                className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-semibold transition ${
                  micEnabled
                    ? 'border-slate-700 bg-slate-900 text-white'
                    : 'border-rose-500/40 bg-rose-500/15 text-rose-200'
                }`}
              >
                {micEnabled ? <Mic className="h-4 w-4" /> : <MicOff className="h-4 w-4" />}
                {micEnabled ? mLabels.micOn : mLabels.micOff}
              </button>
              <button
                type="button"
                onClick={handleToggleCamera}
                className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2 text-xs font-semibold transition ${
                  cameraEnabled
                    ? 'border-slate-700 bg-slate-900 text-white'
                    : 'border-rose-500/40 bg-rose-500/15 text-rose-200'
                }`}
              >
                {cameraEnabled ? <Video className="h-4 w-4" /> : <VideoOff className="h-4 w-4" />}
                {cameraEnabled ? mLabels.camOn : mLabels.camOff}
              </button>
            </div>

            <button
              type="button"
              onClick={handleLeave}
              className="rounded-xl border border-slate-700 px-4 py-2 text-xs font-semibold text-slate-300 hover:bg-slate-800"
            >
              Cancel &amp; Leave
            </button>
          </div>

          <p className="mt-5 rounded-xl border border-slate-800 bg-[#111827] px-4 py-3 text-center text-xs text-slate-300">
            {roomState === 'waiting'
              ? mLabels.waitingRoomMessage
              : 'Preparing secure WebRTC room connection...'}
          </p>
        </div>
      </div>
    );
  }

  return (
    <div
      ref={roomContainerRef}
      className="flex h-screen flex-col overflow-hidden bg-[#070b14] text-slate-100"
    >
      {/* Top Room Header */}
      <header className="flex h-14 shrink-0 items-center justify-between border-b border-slate-800/80 bg-[#0b1120] px-4 sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-violet-600 to-blue-600">
            <Sparkles className="h-4 w-4 text-white" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="truncate text-sm font-semibold text-white">
                {meetingInfo?.title || meetingCode}
              </h1>
              {meetingInfo?.is_locked && (
                <Lock className="h-3.5 w-3.5 shrink-0 text-amber-400" title="Meeting locked" />
              )}
            </div>
            <p className="font-mono text-[11px] text-slate-400">{meetingCode}</p>
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          {(recStatus === 'recording' || recStatus === 'paused') && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-500/50 bg-rose-500/15 px-3 py-1 font-mono text-xs font-semibold text-rose-200">
              <span
                className={`h-2 w-2 rounded-full bg-rose-500 ${
                  recStatus === 'recording' ? 'animate-pulse' : ''
                }`}
              />
              {mLabels.recordingActive} · {formatDuration(recSeconds)}
              {recStatus === 'paused' ? ' (Paused)' : ''}
            </span>
          )}

          <span className="hidden items-center gap-1.5 rounded-lg border border-slate-800 bg-[#111827] px-2.5 py-1 font-mono text-xs text-slate-300 sm:inline-flex">
            <Clock className="h-3.5 w-3.5 text-violet-400" />
            {formatDuration(elapsedSeconds)}
          </span>

          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium ${
              wsStatus === 'connected'
                ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                : 'border-amber-500/30 bg-amber-500/10 text-amber-300'
            }`}
          >
            {wsStatus === 'connected' ? (
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
            ) : (
              <RefreshCw className="h-3 w-3 animate-spin" />
            )}
            {wsStatus === 'connected' ? mLabels.connected : mLabels.reconnecting}
          </span>

          <button
            type="button"
            onClick={handleCopyMeetingId}
            className="hidden items-center gap-1.5 rounded-lg border border-slate-800 bg-[#111827] px-2.5 py-1 text-xs font-medium text-slate-300 hover:border-slate-700 hover:text-white md:inline-flex"
          >
            <Copy className="h-3.5 w-3.5" />
            Copy Link
          </button>
        </div>
      </header>

      {mediaWarning && (
        <div className="flex items-center justify-center gap-2 border-b border-amber-500/30 bg-amber-500/10 px-4 py-1.5 text-xs text-amber-200">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          <span>{mediaWarning}</span>
        </div>
      )}

      {lastSavedRecId && recStatus === 'idle' && (
        <div className="flex items-center justify-center gap-3 border-b border-emerald-500/30 bg-emerald-500/10 px-4 py-1.5 text-xs text-emerald-200">
          <span>Recording #{lastSavedRecId} saved.</span>
          <button
            type="button"
            onClick={() => navigate(`/transcription/${lastSavedRecId}`)}
            className="underline hover:text-white"
          >
            Transcribe Now
          </button>
          <button
            type="button"
            onClick={() => setLastSavedRecId(null)}
            className="text-emerald-300/70 hover:text-white"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Main Video Stage + Optional Side Panel */}
      <div className="flex min-h-0 flex-1">
        <div className="flex-1 overflow-y-auto p-4 sm:p-6">
          {presentingPeer && (
            <div className="mb-4">
              <VideoTile
                stream={remoteStreams[presentingPeer.user_id]}
                name={presentingPeer.full_name}
                avatarUrl={presentingPeer.avatar_url}
                isHost={presentingPeer.role === 'host'}
                micEnabled={presentingPeer.mic_enabled}
                cameraEnabled={presentingPeer.camera_enabled}
                screenSharing
                isSpeaking={Boolean(activeSpeakers[presentingPeer.user_id])}
                connectionState={peerConnStates[presentingPeer.user_id] || 'connected'}
                spotlight
              />
            </div>
          )}

          <div className={`grid gap-4 ${gridColsClass}`}>
            {/* Local User Tile */}
            <VideoTile
              stream={screenSharing ? screenStream : localStream}
              name={user?.full_name || 'You'}
              avatarUrl={user?.avatar_url}
              isLocal
              isHost={isHost}
              micEnabled={micEnabled}
              cameraEnabled={cameraEnabled}
              screenSharing={screenSharing}
              isSpeaking={Boolean(activeSpeakers[user?.id]) && micEnabled}
              spotlight={screenSharing}
            />

            {/* Remote Participants */}
            {remotePeers.map((peer) => (
              <VideoTile
                key={peer.user_id}
                stream={remoteStreams[peer.user_id]}
                name={peer.full_name}
                avatarUrl={peer.avatar_url}
                isHost={peer.role === 'host'}
                micEnabled={peer.mic_enabled}
                cameraEnabled={peer.camera_enabled}
                screenSharing={peer.screen_sharing}
                isSpeaking={Boolean(activeSpeakers[peer.user_id]) && peer.mic_enabled}
                connectionState={peerConnStates[peer.user_id] || 'connecting'}
              />
            ))}
          </div>
        </div>

        {/* Collapsible Side Drawer (Chat / Participants & Host Controls) */}
        {sidePanel && (
          <div className="w-full shrink-0 sm:w-80 lg:w-96">
            {sidePanel === 'chat' ? (
              <MeetingChatPanel
                messages={messages}
                currentUserId={user?.id}
                onSendMessage={handleSendChat}
                onClose={() => setSidePanel(null)}
                labels={mLabels}
              />
            ) : (
              <ParticipantsPanel
                peers={peers}
                waitingParticipants={waitingParticipants}
                currentUserId={user?.id}
                isHost={isHost}
                isLocked={Boolean(meetingInfo?.is_locked)}
                waitingRoomEnabled={Boolean(meetingInfo?.waiting_room_enabled)}
                onAdmit={(id) => handleHostAction(id, 'admit')}
                onReject={(id) => handleHostAction(id, 'reject')}
                onMuteParticipant={(id) => handleHostAction(id, 'mute')}
                onRemoveParticipant={(id) => handleHostAction(id, 'remove')}
                onToggleLock={handleToggleLock}
                onToggleWaitingRoom={handleToggleWaiting}
                onClose={() => setSidePanel(null)}
                labels={mLabels}
              />
            )}
          </div>
        )}
      </div>

      {/* Bottom Meeting Toolbar */}
      <footer className="flex shrink-0 flex-wrap items-center justify-center gap-2 border-t border-slate-800/80 bg-[#0b1120] px-4 py-3 sm:gap-3">
        <button
          type="button"
          onClick={handleToggleMic}
          className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs font-semibold transition ${
            micEnabled
              ? 'border-slate-700 bg-[#111827] text-white hover:bg-slate-800'
              : 'border-rose-500/40 bg-rose-500/20 text-rose-200 hover:bg-rose-500/30'
          }`}
        >
          {micEnabled ? <Mic className="h-4 w-4" /> : <MicOff className="h-4 w-4" />}
          <span className="hidden sm:inline">{micEnabled ? mLabels.micOn : mLabels.micOff}</span>
        </button>

        <button
          type="button"
          onClick={handleToggleCamera}
          className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs font-semibold transition ${
            cameraEnabled
              ? 'border-slate-700 bg-[#111827] text-white hover:bg-slate-800'
              : 'border-rose-500/40 bg-rose-500/20 text-rose-200 hover:bg-rose-500/30'
          }`}
        >
          {cameraEnabled ? <Video className="h-4 w-4" /> : <VideoOff className="h-4 w-4" />}
          <span className="hidden sm:inline">{cameraEnabled ? mLabels.camOn : mLabels.camOff}</span>
        </button>

        {videoDevices.length > 1 && (
          <button
            type="button"
            onClick={handleSwitchCamera}
            title={mLabels.switchCamera}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-[#111827] px-3 py-2.5 text-xs font-semibold text-slate-200 transition hover:bg-slate-800"
          >
            <SwitchCamera className="h-4 w-4" />
            <span className="hidden md:inline">{mLabels.switchCamera}</span>
          </button>
        )}

        <button
          type="button"
          onClick={handleToggleScreenShare}
          className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs font-semibold transition ${
            screenSharing
              ? 'border-blue-500/50 bg-blue-600/25 text-blue-200'
              : 'border-slate-700 bg-[#111827] text-white hover:bg-slate-800'
          }`}
        >
          {screenSharing ? <MonitorOff className="h-4 w-4" /> : <MonitorUp className="h-4 w-4" />}
          <span className="hidden sm:inline">
            {screenSharing ? mLabels.stopShare : mLabels.shareScreen}
          </span>
        </button>

        {/* Consent-Based Recording Controls */}
        {isHost && recStatus === 'idle' && (
          <button
            type="button"
            onClick={() => setRecPanelOpen(true)}
            className="inline-flex items-center gap-2 rounded-xl border border-rose-500/40 bg-rose-500/15 px-3.5 py-2.5 text-xs font-semibold text-rose-200 transition hover:bg-rose-500/25"
          >
            <Radio className="h-4 w-4" />
            <span className="hidden sm:inline">{mLabels.record}</span>
          </button>
        )}

        {isHost && recStatus !== 'idle' && (
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={recBusy}
              onClick={handlePauseResumeRecording}
              className="inline-flex items-center gap-1.5 rounded-xl border border-amber-500/40 bg-amber-500/15 px-3 py-2.5 text-xs font-semibold text-amber-200 transition hover:bg-amber-500/25"
            >
              {recStatus === 'recording' ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
              <span className="hidden sm:inline">
                {recStatus === 'recording' ? mLabels.pauseRec : mLabels.resumeRec}
              </span>
            </button>
            <button
              type="button"
              disabled={recBusy}
              onClick={handleStopRecording}
              className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-3 py-2.5 text-xs font-semibold text-white transition hover:bg-rose-500"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              <span className="hidden sm:inline">{mLabels.stopRec}</span>
            </button>
          </div>
        )}

        {!isHost && recStatus !== 'idle' && (
          <button
            type="button"
            disabled={recBusy}
            onClick={() => handleConsentDecision('withdraw')}
            className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/40 bg-rose-500/15 px-3 py-2.5 text-xs font-semibold text-rose-200 transition hover:bg-rose-500/25"
          >
            <ShieldAlert className="h-4 w-4" />
            <span className="hidden sm:inline">{mLabels.withdrawConsent}</span>
          </button>
        )}

        <button
          type="button"
          onClick={() => setSidePanel((prev) => (prev === 'participants' ? null : 'participants'))}
          className={`relative inline-flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs font-semibold transition ${
            sidePanel === 'participants'
              ? 'border-violet-500/50 bg-violet-600/25 text-white'
              : 'border-slate-700 bg-[#111827] text-slate-200 hover:bg-slate-800'
          }`}
        >
          <Users className="h-4 w-4" />
          <span className="hidden sm:inline">{peers.length}</span>
          {isHost && waitingParticipants.length > 0 && (
            <span className="flex h-4 min-w-4 items-center justify-center rounded-full bg-amber-500 px-1 text-[10px] font-bold text-black">
              {waitingParticipants.length}
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => {
            setUnreadCount(0);
            setSidePanel((prev) => (prev === 'chat' ? null : 'chat'));
          }}
          className={`relative inline-flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs font-semibold transition ${
            sidePanel === 'chat'
              ? 'border-violet-500/50 bg-violet-600/25 text-white'
              : 'border-slate-700 bg-[#111827] text-slate-200 hover:bg-slate-800'
          }`}
        >
          <MessageSquare className="h-4 w-4" />
          <span className="hidden sm:inline">{mLabels.chat}</span>
          {unreadCount > 0 && (
            <span className="flex h-4 min-w-4 items-center justify-center rounded-full bg-violet-500 px-1 text-[10px] font-bold text-white">
              {unreadCount}
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={handleToggleFullscreen}
          title={mLabels.fullscreen}
          className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-[#111827] px-3 py-2.5 text-xs font-semibold text-slate-200 transition hover:bg-slate-800"
        >
          {isFullscreen ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
        </button>

        <button
          type="button"
          onClick={handleLeave}
          className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-rose-500"
        >
          <PhoneOff className="h-4 w-4" />
          <span>{mLabels.leaveMeeting}</span>
        </button>

        {isHost && (
          <button
            type="button"
            onClick={handleEndForAll}
            className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/40 bg-rose-500/15 px-3.5 py-2.5 text-xs font-semibold text-rose-200 transition hover:bg-rose-500/25"
          >
            {mLabels.endForAll}
          </button>
        )}
      </footer>

      {/* Participant Explicit Consent Prompt Modal */}
      {consentPromptOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-[#0b1120] p-6 shadow-2xl">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-rose-500/30 bg-rose-500/15 text-rose-300">
                <Radio className="h-5 w-5" />
              </div>
              <div>
                <h2 className="text-base font-bold text-white">{mLabels.consentTitle}</h2>
                <p className="text-xs text-slate-400">Requested by {consentRequestedBy}</p>
              </div>
            </div>
            <p className="mt-4 text-sm leading-relaxed text-slate-300">{mLabels.consentPrompt}</p>
            <p className="mt-2 text-xs text-slate-400">
              Recording will not start if you decline. You can also withdraw consent anytime while
              recording is active.
            </p>
            <div className="mt-6 flex justify-end gap-3">
              <button
                type="button"
                disabled={recBusy}
                onClick={() => handleConsentDecision('decline')}
                className="rounded-xl border border-slate-700 bg-slate-900 px-4 py-2 text-xs font-semibold text-slate-300 hover:bg-slate-800"
              >
                {mLabels.declineConsent}
              </button>
              <button
                type="button"
                disabled={recBusy}
                onClick={() => handleConsentDecision('accept')}
                className="rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2 text-xs font-semibold text-white hover:brightness-110"
              >
                {mLabels.acceptConsent}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Host Recording Consent & Launch Modal */}
      {isHost && recPanelOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
          <div className="w-full max-w-lg rounded-2xl border border-slate-800 bg-[#0b1120] p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-5 w-5 text-violet-400" />
                <h2 className="text-base font-bold text-white">Consent-Based Meeting Recording</h2>
              </div>
              <button
                type="button"
                onClick={() => setRecPanelOpen(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 space-y-4">
              <div className="flex gap-2">
                {['video', 'audio'].map((mode) => (
                  <button
                    key={mode}
                    type="button"
                    onClick={() => setRecMediaType(mode)}
                    className={`flex-1 rounded-xl border px-3 py-2 text-xs font-semibold capitalize transition ${
                      recMediaType === mode
                        ? 'border-violet-500/50 bg-violet-600/20 text-white'
                        : 'border-slate-800 bg-[#111827] text-slate-400'
                    }`}
                  >
                    {mode === 'video' ? 'Video + Audio (Composite)' : 'Audio Only (Mixed)'}
                  </button>
                ))}
              </div>

              <div className="rounded-xl border border-slate-800 bg-[#111827]/70 p-3.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-300">
                    Participant Consent Status
                  </span>
                  <button
                    type="button"
                    disabled={recBusy}
                    onClick={handleRequestConsent}
                    className="rounded-lg border border-blue-500/40 bg-blue-500/15 px-3 py-1 text-[11px] font-semibold text-blue-200 hover:bg-blue-500/25"
                  >
                    {mLabels.requestConsent}
                  </button>
                </div>

                <div className="mt-3 space-y-2">
                  {peers.map((p) => {
                    const c = consents.find((item) => item.user_id === p.user_id);
                    const status = p.user_id === user?.id ? 'accepted' : c?.status || 'not requested';
                    const badgeColor =
                      status === 'accepted'
                        ? 'text-emerald-300 bg-emerald-500/15 border-emerald-500/30'
                        : status === 'declined' || status === 'withdrawn'
                          ? 'text-rose-300 bg-rose-500/15 border-rose-500/30'
                          : 'text-amber-300 bg-amber-500/15 border-amber-500/30';
                    return (
                      <div
                        key={p.user_id}
                        className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-[#0b1120] px-3 py-2 text-xs"
                      >
                        <span className="text-slate-200">{p.full_name}</span>
                        <span className={`rounded-full border px-2 py-0.5 text-[10px] capitalize ${badgeColor}`}>
                          {status}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>

              <p className="text-[11px] text-slate-400">
                Note: Recording mixes all consented participants&apos; WebRTC audio/video in the
                host browser and streams 5-second chunks to the backend. Every participant must
                accept before recording starts.
              </p>

              <div className="flex justify-end gap-3 pt-1">
                <button
                  type="button"
                  onClick={() => setRecPanelOpen(false)}
                  className="rounded-xl border border-slate-700 px-4 py-2 text-xs font-semibold text-slate-300 hover:bg-slate-800"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={recBusy}
                  onClick={handleStartRecording}
                  className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-rose-500 disabled:opacity-60"
                >
                  <Radio className="h-3.5 w-3.5" />
                  Start Recording
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
