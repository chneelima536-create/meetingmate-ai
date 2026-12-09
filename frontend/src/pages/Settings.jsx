import { useEffect, useRef, useState } from 'react';
import {
  Camera,
  Check,
  Globe,
  KeyRound,
  Monitor,
  Shield,
  Trash2,
  User,
} from 'lucide-react';
import Avatar from '../components/common/Avatar';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import { getActiveSessions, revokeSession } from '../services/authService';
import {
  changeMyPassword,
  deleteMyAvatar,
  updateMyPreferences,
  updateMyProfile,
  uploadMyAvatar,
} from '../services/userService';

export default function Settings() {
  const { user, languages, refreshUser, setUser } = useAuth();
  const { showToast } = useToast();
  const fileInputRef = useRef(null);

  const [activeTab, setActiveTab] = useState('profile'); // 'profile' | 'preferences' | 'security'

  // Profile form
  const [fullName, setFullName] = useState(user?.full_name || '');
  const [email, setEmail] = useState(user?.email || '');
  const [jobTitle, setJobTitle] = useState(user?.job_title || '');
  const [bio, setBio] = useState(user?.bio || '');
  const [savingProfile, setSavingProfile] = useState(false);
  const [uploadingAvatar, setUploadingAvatar] = useState(false);

  // Preferences form
  const [interfaceLanguage, setInterfaceLanguage] = useState(
    user?.preferences?.interface_language || user?.preferred_language || 'en'
  );
  const [speechLanguage, setSpeechLanguage] = useState(
    user?.preferences?.meeting_speech_language || user?.preferred_language || 'en'
  );
  const [summaryOutputLanguage, setSummaryOutputLanguage] = useState(
    user?.preferences?.summary_output_language || 'auto'
  );
  const [translationSourceLanguage, setTranslationSourceLanguage] = useState(
    user?.preferences?.translation_source_language || 'auto'
  );
  const [translationTargetLanguage, setTranslationTargetLanguage] = useState(
    user?.preferences?.translation_target_language || 'en'
  );
  const [autoDetectLanguage, setAutoDetectLanguage] = useState(
    user?.preferences?.auto_detect_language ?? true
  );
  const [summaryFormat, setSummaryFormat] = useState(user?.preferences?.summary_format || 'medium');
  const [timezone, setTimezone] = useState(user?.preferences?.timezone || 'UTC');
  const [emailNotifications, setEmailNotifications] = useState(
    user?.preferences?.email_notifications ?? true
  );
  const [reminderNotifications, setReminderNotifications] = useState(
    user?.preferences?.reminder_notifications ?? true
  );
  const [reminderLeadHours, setReminderLeadHours] = useState(
    user?.preferences?.reminder_lead_hours ?? 24
  );
  const [issueSensitivity, setIssueSensitivity] = useState(
    user?.preferences?.issue_sensitivity || 'medium'
  );
  const [customFlaggedTerms, setCustomFlaggedTerms] = useState(
    user?.preferences?.custom_flagged_terms || ''
  );
  const [savingPrefs, setSavingPrefs] = useState(false);

  // Security & Sessions
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmNewPassword, setConfirmNewPassword] = useState('');
  const [savingPassword, setSavingPassword] = useState(false);
  const [sessions, setSessions] = useState([]);
  const [loadingSessions, setLoadingSessions] = useState(false);

  useEffect(() => {
    if (activeTab !== 'security') return;
    let active = true;
    getActiveSessions()
      .then((list) => {
        if (active) setSessions(list);
      })
      .catch((err) => {
        if (active) showToast(extractApiError(err, 'Failed to load sessions.'), 'error');
      })
      .finally(() => {
        if (active) setLoadingSessions(false);
      });
    return () => {
      active = false;
    };
  }, [activeTab, showToast]);

  async function handleSaveProfile(event) {
    event.preventDefault();
    setSavingProfile(true);
    try {
      const updated = await updateMyProfile({
        full_name: fullName.trim(),
        email: email.trim(),
        job_title: jobTitle.trim() || null,
        bio: bio.trim() || null,
      });
      setUser(updated);
      showToast('Profile details updated.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Unable to update profile.'), 'error');
    } finally {
      setSavingProfile(false);
    }
  }

  async function handleAvatarChange(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    setUploadingAvatar(true);
    try {
      const updated = await uploadMyAvatar(file);
      setUser(updated);
      showToast('Profile picture updated.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to upload profile picture.'), 'error');
    } finally {
      setUploadingAvatar(false);
      event.target.value = '';
    }
  }

  async function handleRemoveAvatar() {
    setUploadingAvatar(true);
    try {
      const updated = await deleteMyAvatar();
      setUser(updated);
      showToast('Profile picture removed.', 'info');
    } catch (err) {
      showToast(extractApiError(err, 'Failed to remove profile picture.'), 'error');
    } finally {
      setUploadingAvatar(false);
    }
  }

  async function handleSavePreferences(event) {
    event.preventDefault();
    setSavingPrefs(true);
    try {
      await updateMyPreferences({
        interface_language: interfaceLanguage,
        meeting_speech_language: speechLanguage,
        summary_output_language: summaryOutputLanguage,
        translation_source_language: translationSourceLanguage,
        translation_target_language: translationTargetLanguage,
        auto_detect_language: autoDetectLanguage,
        summary_format: summaryFormat,
        timezone: timezone.trim() || 'UTC',
        email_notifications: emailNotifications,
        reminder_notifications: reminderNotifications,
        reminder_lead_hours: Number(reminderLeadHours) || 24,
        issue_sensitivity: issueSensitivity,
        custom_flagged_terms: customFlaggedTerms.trim() || null,
      });
      await refreshUser();
      showToast('Language and AI preferences saved.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Unable to save preferences.'), 'error');
    } finally {
      setSavingPrefs(false);
    }
  }

  async function handleChangePassword(event) {
    event.preventDefault();
    if (newPassword !== confirmNewPassword) {
      showToast('New passwords do not match.', 'error');
      return;
    }
    setSavingPassword(true);
    try {
      const res = await changeMyPassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword('');
      setNewPassword('');
      setConfirmNewPassword('');
      showToast(res.message, 'success');
      const list = await getActiveSessions();
      setSessions(list);
    } catch (err) {
      showToast(extractApiError(err, 'Failed to update password.'), 'error');
    } finally {
      setSavingPassword(false);
    }
  }

  async function handleRevokeSession(sessionId) {
    try {
      await revokeSession(sessionId);
      setSessions((prev) =>
        prev.map((item) => (item.id === sessionId ? { ...item, is_revoked: true } : item))
      );
      showToast('Session revoked.', 'info');
    } catch (err) {
      showToast(extractApiError(err, 'Could not revoke session.'), 'error');
    }
  }

  const tabs = [
    { id: 'profile', label: 'Profile', icon: User },
    { id: 'preferences', label: 'Language & AI', icon: Globe },
    { id: 'security', label: 'Security & Sessions', icon: Shield },
  ];

  return (
    <div className="space-y-6">
      {/* Tab Selector */}
      <div className="flex flex-wrap gap-2 border-b border-slate-800/80 pb-4">
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => {
                if (tab.id === 'security') setLoadingSessions(true);
                setActiveTab(tab.id);
              }}
              className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-medium transition ${
                isActive
                  ? 'border border-violet-500/40 bg-violet-600/20 text-white'
                  : 'border border-slate-800 bg-[#0b1120] text-slate-400 hover:border-slate-700 hover:text-slate-200'
              }`}
            >
              <Icon className="h-4 w-4" />
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* PROFILE TAB */}
      {activeTab === 'profile' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          {/* Avatar Card */}
          <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-6">
            <h2 className="text-base font-semibold text-white">Profile Picture</h2>
            <p className="mt-1 text-xs text-slate-400">PNG, JPG, WEBP, or GIF up to 2 MB.</p>

            <div className="mt-6 flex flex-col items-center gap-4">
              <Avatar user={user} size="xl" />
              <input
                ref={fileInputRef}
                type="file"
                accept="image/png,image/jpeg,image/webp,image/gif"
                onChange={handleAvatarChange}
                className="hidden"
              />
              <div className="flex flex-wrap justify-center gap-2.5">
                <button
                  type="button"
                  disabled={uploadingAvatar}
                  onClick={() => fileInputRef.current?.click()}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-violet-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-violet-500 disabled:opacity-60"
                >
                  <Camera className="h-3.5 w-3.5" />
                  {uploadingAvatar ? 'Uploading...' : 'Upload Photo'}
                </button>
                {user?.avatar_url && (
                  <button
                    type="button"
                    disabled={uploadingAvatar}
                    onClick={handleRemoveAvatar}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-300 transition hover:border-rose-500/40 hover:text-rose-300 disabled:opacity-60"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Remove
                  </button>
                )}
              </div>
            </div>
          </div>

          {/* Profile Info Form */}
          <form
            onSubmit={handleSaveProfile}
            className="space-y-4 rounded-2xl border border-slate-800/80 bg-[#0b1120] p-6 lg:col-span-2"
          >
            <h2 className="text-base font-semibold text-white">Account Information</h2>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="profile-name" className="mb-1.5 block text-xs font-medium text-slate-300">
                  Full Name
                </label>
                <input
                  id="profile-name"
                  type="text"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
                />
              </div>

              <div>
                <label htmlFor="profile-email" className="mb-1.5 block text-xs font-medium text-slate-300">
                  Email Address
                </label>
                <input
                  id="profile-email"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
                />
              </div>
            </div>

            <div>
              <label htmlFor="profile-title" className="mb-1.5 block text-xs font-medium text-slate-300">
                Role / Job Title
              </label>
              <input
                id="profile-title"
                type="text"
                value={jobTitle}
                onChange={(e) => setJobTitle(e.target.value)}
                placeholder="e.g. Product Engineer, AI Researcher"
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white placeholder-slate-500 outline-none focus:border-violet-500"
              />
            </div>

            <div>
              <label htmlFor="profile-bio" className="mb-1.5 block text-xs font-medium text-slate-300">
                Bio
              </label>
              <textarea
                id="profile-bio"
                rows={3}
                value={bio}
                onChange={(e) => setBio(e.target.value)}
                placeholder="Short summary about your role or team..."
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white placeholder-slate-500 outline-none focus:border-violet-500"
              />
            </div>

            <div className="flex justify-end pt-2">
              <button
                type="submit"
                disabled={savingProfile}
                className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2.5 text-sm font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-60"
              >
                <Check className="h-4 w-4" />
                {savingProfile ? 'Saving...' : 'Save Profile'}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* LANGUAGE & AI PREFERENCES TAB */}
      {activeTab === 'preferences' && (
        <form
          onSubmit={handleSavePreferences}
          className="max-w-3xl space-y-5 rounded-2xl border border-slate-800/80 bg-[#0b1120] p-6"
        >
          <div>
            <h2 className="text-base font-semibold text-white">Language &amp; AI Settings</h2>
            <p className="mt-1 text-xs text-slate-400">
              Interface language and meeting speech recognition language are managed separately.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="pref-ui-lang" className="mb-1.5 block text-xs font-medium text-slate-300">
                Interface Language
              </label>
              <select
                id="pref-ui-lang"
                value={interfaceLanguage}
                onChange={(e) => setInterfaceLanguage(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              >
                {languages.map((lang) => (
                  <option key={lang.code} value={lang.code}>
                    {lang.name} ({lang.native_name})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="pref-speech-lang" className="mb-1.5 block text-xs font-medium text-slate-300">
                Meeting Transcription Language
              </label>
              <select
                id="pref-speech-lang"
                value={speechLanguage}
                onChange={(e) => setSpeechLanguage(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              >
                <option value="auto">Auto-Detect Spoken Language</option>
                {languages.map((lang) => (
                  <option key={lang.code} value={lang.code}>
                    {lang.name} ({lang.native_name})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="pref-summary-lang" className="mb-1.5 block text-xs font-medium text-slate-300">
                Summary Output Language
              </label>
              <select
                id="pref-summary-lang"
                value={summaryOutputLanguage}
                onChange={(e) => setSummaryOutputLanguage(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              >
                <option value="auto">Auto (Match Transcript / Preferred)</option>
                {languages.map((lang) => (
                  <option key={lang.code} value={lang.code}>
                    {lang.name} ({lang.native_name})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="pref-tr-src" className="mb-1.5 block text-xs font-medium text-slate-300">
                Translation Source Language
              </label>
              <select
                id="pref-tr-src"
                value={translationSourceLanguage}
                onChange={(e) => setTranslationSourceLanguage(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              >
                <option value="auto">Auto-Detect Source</option>
                {languages.map((lang) => (
                  <option key={lang.code} value={lang.code}>
                    {lang.name} ({lang.native_name})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="pref-tr-tgt" className="mb-1.5 block text-xs font-medium text-slate-300">
                Translation Target Language
              </label>
              <select
                id="pref-tr-tgt"
                value={translationTargetLanguage}
                onChange={(e) => setTranslationTargetLanguage(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              >
                {languages.map((lang) => (
                  <option key={lang.code} value={lang.code}>
                    {lang.name} ({lang.native_name})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="pref-summary" className="mb-1.5 block text-xs font-medium text-slate-300">
                Default AI Summary Format
              </label>
              <select
                id="pref-summary"
                value={summaryFormat}
                onChange={(e) => setSummaryFormat(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              >
                <option value="short">Short (Quick bullet highlights)</option>
                <option value="medium">Medium (Balanced executive view)</option>
                <option value="detailed">Detailed (Full topic breakdown)</option>
              </select>
            </div>

            <div>
              <label htmlFor="pref-tz" className="mb-1.5 block text-xs font-medium text-slate-300">
                Timezone
              </label>
              <input
                id="pref-tz"
                type="text"
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                placeholder="Asia/Kolkata or UTC"
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              />
            </div>
            <div>
              <label htmlFor="pref-lead-hours" className="mb-1.5 block text-xs font-medium text-slate-300">
                Reminder Lead Time (Hours Before Deadline)
              </label>
              <input
                id="pref-lead-hours"
                type="number"
                min={1}
                max={168}
                value={reminderLeadHours}
                onChange={(e) => setReminderLeadHours(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              />
            </div>

            <div>
              <label htmlFor="pref-issue-sens" className="mb-1.5 block text-xs font-medium text-slate-300">
                Issue Detection Sensitivity
              </label>
              <select
                id="pref-issue-sens"
                value={issueSensitivity}
                onChange={(e) => setIssueSensitivity(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              >
                <option value="low">Low (Critical &amp; high-confidence only)</option>
                <option value="medium">Medium (Balanced detection)</option>
                <option value="high">High (Strict quality &amp; safety monitoring)</option>
              </select>
            </div>

            <div className="sm:col-span-2">
              <label htmlFor="pref-flagged-terms" className="mb-1.5 block text-xs font-medium text-slate-300">
                Custom Flagged Content Rules (comma-separated, optional)
              </label>
              <input
                id="pref-flagged-terms"
                type="text"
                value={customFlaggedTerms}
                onChange={(e) => setCustomFlaggedTerms(e.target.value)}
                placeholder="e.g., confidential leak, off-record, secret key"
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              />
            </div>
          </div>

          <div className="space-y-3 border-t border-slate-800 pt-4">
            <label className="flex cursor-pointer items-center justify-between rounded-xl border border-slate-800 bg-[#111827]/70 px-4 py-3">
              <div>
                <p className="text-sm font-medium text-white">Automatic Language Detection</p>
                <p className="text-xs text-slate-400">
                  Automatically detect spoken meeting languages when transcribing recordings
                </p>
              </div>
              <input
                type="checkbox"
                checked={autoDetectLanguage}
                onChange={(e) => setAutoDetectLanguage(e.target.checked)}
                className="h-4 w-4 accent-violet-600"
              />
            </label>

            <label className="flex cursor-pointer items-center justify-between rounded-xl border border-slate-800 bg-[#111827]/70 px-4 py-3">
              <div>
                <p className="text-sm font-medium text-white">Email Notifications</p>
                <p className="text-xs text-slate-400">Receive summary and reminder digests via email</p>
              </div>
              <input
                type="checkbox"
                checked={emailNotifications}
                onChange={(e) => setEmailNotifications(e.target.checked)}
                className="h-4 w-4 accent-violet-600"
              />
            </label>

            <label className="flex cursor-pointer items-center justify-between rounded-xl border border-slate-800 bg-[#111827]/70 px-4 py-3">
              <div>
                <p className="text-sm font-medium text-white">Task &amp; Deadline Reminders</p>
                <p className="text-xs text-slate-400">In-app alerts for upcoming and overdue action items</p>
              </div>
              <input
                type="checkbox"
                checked={reminderNotifications}
                onChange={(e) => setReminderNotifications(e.target.checked)}
                className="h-4 w-4 accent-violet-600"
              />
            </label>
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={savingPrefs}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2.5 text-sm font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-60"
            >
              <Check className="h-4 w-4" />
              {savingPrefs ? 'Saving...' : 'Save Preferences'}
            </button>
          </div>
        </form>
      )}

      {/* SECURITY & SESSIONS TAB */}
      {activeTab === 'security' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <form
            onSubmit={handleChangePassword}
            className="space-y-4 rounded-2xl border border-slate-800/80 bg-[#0b1120] p-6"
          >
            <h2 className="flex items-center gap-2 text-base font-semibold text-white">
              <KeyRound className="h-4 w-4 text-violet-400" />
              Change Password
            </h2>

            <div>
              <label htmlFor="sec-curr-pw" className="mb-1.5 block text-xs font-medium text-slate-300">
                Current Password
              </label>
              <input
                id="sec-curr-pw"
                type="password"
                required
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              />
            </div>

            <div>
              <label htmlFor="sec-new-pw" className="mb-1.5 block text-xs font-medium text-slate-300">
                New Password
              </label>
              <input
                id="sec-new-pw"
                type="password"
                required
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="Min. 8 chars with letter & number"
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white placeholder-slate-500 outline-none focus:border-violet-500"
              />
            </div>

            <div>
              <label htmlFor="sec-confirm-pw" className="mb-1.5 block text-xs font-medium text-slate-300">
                Confirm New Password
              </label>
              <input
                id="sec-confirm-pw"
                type="password"
                required
                value={confirmNewPassword}
                onChange={(e) => setConfirmNewPassword(e.target.value)}
                className="w-full rounded-xl border border-slate-800 bg-[#111827] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
              />
            </div>

            <button
              type="submit"
              disabled={savingPassword}
              className="rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2.5 text-sm font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-60"
            >
              {savingPassword ? 'Updating...' : 'Update Password'}
            </button>
          </form>

          <div className="rounded-2xl border border-slate-800/80 bg-[#0b1120] p-6">
            <h2 className="flex items-center gap-2 text-base font-semibold text-white">
              <Monitor className="h-4 w-4 text-blue-400" />
              Active &amp; Recent Sessions
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              Manage JWT sessions authorized for your MeetMind AI account.
            </p>

            <div className="mt-4 space-y-3">
              {loadingSessions ? (
                <div className="h-24 animate-pulse rounded-xl bg-[#111827]" />
              ) : sessions.length === 0 ? (
                <p className="text-xs text-slate-500">No session history found.</p>
              ) : (
                sessions.map((sess) => (
                  <div
                    key={sess.id}
                    className="flex items-center justify-between gap-3 rounded-xl border border-slate-800 bg-[#111827]/70 p-3.5"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="truncate text-xs font-semibold text-white">
                          {sess.user_agent ? sess.user_agent.slice(0, 42) : 'Web Browser Session'}
                        </span>
                        {sess.is_current && (
                          <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                            Current
                          </span>
                        )}
                        {sess.is_revoked && (
                          <span className="rounded-full border border-slate-700 bg-slate-800 px-2 py-0.5 text-[10px] text-slate-400">
                            Revoked
                          </span>
                        )}
                      </div>
                      <p className="mt-1 text-[11px] text-slate-400">
                        IP: {sess.ip_address || 'Local'} · Created{' '}
                        {new Date(sess.created_at).toLocaleString()}
                      </p>
                    </div>

                    {!sess.is_revoked && !sess.is_current && (
                      <button
                        type="button"
                        onClick={() => handleRevokeSession(sess.id)}
                        className="shrink-0 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-300 transition hover:bg-rose-500/20"
                      >
                        Revoke
                      </button>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
