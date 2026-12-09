import { Suspense, lazy } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import ProtectedRoute from './components/common/ProtectedRoute';
import PublicOnlyRoute from './components/common/PublicOnlyRoute';
import DashboardLayout from './components/layout/DashboardLayout';
import { AuthProvider } from './context/AuthContext';
import { ThemeProvider } from './context/ThemeContext';
import { ToastProvider } from './context/ToastContext';

const AudioToText = lazy(() => import('./pages/AudioToText'));
const Chatbot = lazy(() => import('./pages/Chatbot'));
const CreateMeeting = lazy(() => import('./pages/CreateMeeting'));
const Dashboard = lazy(() => import('./pages/Dashboard'));
const ForgotPassword = lazy(() => import('./pages/ForgotPassword'));
const Issues = lazy(() => import('./pages/Issues'));
const JoinMeeting = lazy(() => import('./pages/JoinMeeting'));
const Landing = lazy(() => import('./pages/Landing'));
const Login = lazy(() => import('./pages/Login'));
const MeetingMinutes = lazy(() => import('./pages/MeetingMinutes'));
const MeetingRoom = lazy(() => import('./pages/MeetingRoom'));
const Meetings = lazy(() => import('./pages/Meetings'));
const Profile = lazy(() => import('./pages/Profile'));
const Recordings = lazy(() => import('./pages/Recordings'));
const Register = lazy(() => import('./pages/Register'));
const Reminders = lazy(() => import('./pages/Reminders'));
const Schedule = lazy(() => import('./pages/Schedule'));
const Settings = lazy(() => import('./pages/Settings'));
const Summaries = lazy(() => import('./pages/Summaries'));
const Tasks = lazy(() => import('./pages/Tasks'));
const TextToAudio = lazy(() => import('./pages/TextToAudio'));
const Transcription = lazy(() => import('./pages/Transcription'));

function PageLoader() {
  return (
    <div className="flex min-h-[40vh] items-center justify-center text-xs text-slate-400">
      Loading workspace...
    </div>
  );
}

function ProtectedPage({ title, children }) {
  return (
    <ProtectedRoute>
      <DashboardLayout title={title}>{children}</DashboardLayout>
    </ProtectedRoute>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <Suspense fallback={<PageLoader />}>
              <Routes>
                <Route path="/" element={<Landing />} />

                <Route
                  path="/login"
                  element={
                    <PublicOnlyRoute>
                      <Login />
                    </PublicOnlyRoute>
                  }
                />
                <Route
                  path="/register"
                  element={
                    <PublicOnlyRoute>
                      <Register />
                    </PublicOnlyRoute>
                  }
                />
                <Route path="/forgot-password" element={<ForgotPassword />} />

                <Route
                  path="/dashboard"
                  element={
                    <ProtectedPage title="Dashboard">
                      <Dashboard />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/meetings"
                  element={
                    <ProtectedPage title="Meetings">
                      <Meetings />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/schedule"
                  element={
                    <ProtectedPage title="Schedule">
                      <Schedule />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/meetings/create"
                  element={
                    <ProtectedPage title="Create Meeting">
                      <CreateMeeting />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/meetings/join"
                  element={
                    <ProtectedPage title="Join Meeting">
                      <JoinMeeting />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/meeting/:meetingCode"
                  element={
                    <ProtectedRoute>
                      <MeetingRoom />
                    </ProtectedRoute>
                  }
                />

                <Route
                  path="/meetings/join/:meetingCode"
                  element={
                    <ProtectedRoute>
                      <MeetingRoom />
                    </ProtectedRoute>
                  }
                />

                <Route
                  path="/recordings"
                  element={
                    <ProtectedPage title="Recordings">
                      <Recordings />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/summaries"
                  element={
                    <ProtectedPage title="AI Summaries">
                      <Summaries />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/summaries/:recordingId"
                  element={
                    <ProtectedPage title="AI Summaries">
                      <Summaries />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/minutes"
                  element={
                    <ProtectedPage title="Meeting Minutes">
                      <MeetingMinutes />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/minutes/:recordingId"
                  element={
                    <ProtectedPage title="Meeting Minutes">
                      <MeetingMinutes />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/tasks"
                  element={
                    <ProtectedPage title="Tasks">
                      <Tasks />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/reminders"
                  element={
                    <ProtectedPage title="Reminders">
                      <Reminders />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/chatbot"
                  element={
                    <ProtectedPage title="MeetMind AI Assistant">
                      <Chatbot />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/transcription"
                  element={
                    <ProtectedPage title="Transcription">
                      <Transcription />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/transcription/:recordingId"
                  element={
                    <ProtectedPage title="Transcription">
                      <Transcription />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/audio-to-text"
                  element={
                    <ProtectedPage title="Audio to Text Converter">
                      <AudioToText />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/audio-to-text/:recordingId"
                  element={
                    <ProtectedPage title="Audio to Text Converter">
                      <AudioToText />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/text-to-audio"
                  element={
                    <ProtectedPage title="Text to Audio Converter">
                      <TextToAudio />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/issues"
                  element={
                    <ProtectedPage title="Issue Detection & Alerts">
                      <Issues />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/issues/:recordingId"
                  element={
                    <ProtectedPage title="Issue Detection & Alerts">
                      <Issues />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/settings"
                  element={
                    <ProtectedPage title="Settings">
                      <Settings />
                    </ProtectedPage>
                  }
                />

                <Route
                  path="/profile"
                  element={
                    <ProtectedPage title="User Profile">
                      <Profile />
                    </ProtectedPage>
                  }
                />

                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Suspense>
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>
    </BrowserRouter>
  );
}
