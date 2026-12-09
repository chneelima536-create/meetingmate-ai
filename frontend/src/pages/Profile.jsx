import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Camera, Check, Globe, Trash2, User } from 'lucide-react';
import Avatar from '../components/common/Avatar';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import {
  deleteMyAvatar,
  updateMyProfile,
  uploadMyAvatar,
} from '../services/userService';

export default function Profile() {
  const { user, languages, setUser } = useAuth();
  const { showToast } = useToast();
  const fileInputRef = useRef(null);

  const [fullName, setFullName] = useState(user?.full_name || '');
  const [email, setEmail] = useState(user?.email || '');
  const [jobTitle, setJobTitle] = useState(user?.job_title || '');
  const [bio, setBio] = useState(user?.bio || '');
  const [preferredLang, setPreferredLang] = useState(user?.preferred_language || 'en');
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);

  async function handleSave(event) {
    event.preventDefault();
    setSaving(true);
    try {
      const updated = await updateMyProfile({
        full_name: fullName.trim(),
        email: email.trim(),
        job_title: jobTitle.trim() || null,
        bio: bio.trim() || null,
        preferred_language: preferredLang,
      });
      setUser(updated);
      showToast('Profile saved.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Could not update profile.'), 'error');
    } finally {
      setSaving(false);
    }
  }

  async function handleAvatarChange(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      const updated = await uploadMyAvatar(file);
      setUser(updated);
      showToast('Avatar updated.', 'success');
    } catch (err) {
      showToast(extractApiError(err, 'Avatar upload failed.'), 'error');
    } finally {
      setUploading(false);
      event.target.value = '';
    }
  }

  async function handleDeleteAvatar() {
    setUploading(true);
    try {
      const updated = await deleteMyAvatar();
      setUser(updated);
      showToast('Avatar removed.', 'info');
    } catch (err) {
      showToast(extractApiError(err, 'Could not remove avatar.'), 'error');
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="flex flex-col justify-between gap-4 rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6 sm:flex-row sm:items-center">
        <div className="flex items-center gap-4">
          <Avatar user={user} size="lg" />
          <div>
            <h2 className="text-xl font-bold text-white">{user?.full_name}</h2>
            <p className="text-sm text-slate-400">{user?.email}</p>
            <div className="mt-2 flex flex-wrap gap-2">
              <input
                ref={fileInputRef}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                className="hidden"
                onChange={handleAvatarChange}
              />
              <button
                type="button"
                disabled={uploading}
                onClick={() => fileInputRef.current?.click()}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
              >
                <Camera className="h-3.5 w-3.5" />
                Change Photo
              </button>
              {user?.avatar_url && (
                <button
                  type="button"
                  disabled={uploading}
                  onClick={handleDeleteAvatar}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-300 hover:bg-rose-500/20"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Remove
                </button>
              )}
            </div>
          </div>
        </div>
        <Link
          to="/settings"
          className="rounded-xl border border-slate-700 bg-slate-900 px-4 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800"
        >
          Advanced Settings &amp; Security →
        </Link>
      </div>

      <form
        onSubmit={handleSave}
        className="space-y-4 rounded-2xl border border-slate-800/90 bg-[#0b1120] p-6"
      >
        <h3 className="flex items-center gap-2 text-base font-semibold text-white">
          <User className="h-4 w-4 text-violet-400" />
          Profile Information
        </h3>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Full Name</label>
            <input
              type="text"
              required
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Email Address</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-300">Role / Title</label>
            <input
              type="text"
              value={jobTitle}
              onChange={(e) => setJobTitle(e.target.value)}
              placeholder="e.g. Engineering Lead"
              className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
            />
          </div>
          <div>
            <label className="mb-1 flex items-center gap-1 text-xs font-medium text-slate-300">
              <Globe className="h-3.5 w-3.5 text-blue-400" />
              Preferred Language
            </label>
            <select
              value={preferredLang}
              onChange={(e) => setPreferredLang(e.target.value)}
              className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
            >
              {languages.map((lang) => (
                <option key={lang.code} value={lang.code}>
                  {lang.name} ({lang.native_name})
                </option>
              ))}
            </select>
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-slate-300">Bio</label>
          <textarea
            rows={3}
            value={bio}
            onChange={(e) => setBio(e.target.value)}
            placeholder="A short note about your role and focus..."
            className="w-full rounded-xl border border-slate-800 bg-[#070b14] px-3.5 py-2.5 text-sm text-white outline-none focus:border-violet-500"
          />
        </div>

        <button
          type="submit"
          disabled={saving}
          className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-5 py-2.5 text-sm font-semibold text-white hover:brightness-110 disabled:opacity-60"
        >
          <Check className="h-4 w-4" />
          {saving ? 'Saving...' : 'Save Profile'}
        </button>
      </form>
    </div>
  );
}
