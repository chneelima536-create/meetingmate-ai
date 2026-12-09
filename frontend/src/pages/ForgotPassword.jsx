import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ArrowLeft,
  CheckCircle2,
  KeyRound,
  Lock,
  Mail,
  RefreshCw,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { useToast } from '../hooks/useToast';
import { extractApiError } from '../services/api';
import { forgotPassword, resetPassword, verifyResetOtp } from '../services/authService';

export default function ForgotPassword() {
  const { showToast } = useToast();
  const navigate = useNavigate();

  const [step, setStep] = useState('request'); // 'request' | 'verify' | 'reset'
  const [email, setEmail] = useState('');
  const [otp, setOtp] = useState('');
  const [verificationToken, setVerificationToken] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');

  const [cooldownSec, setCooldownSec] = useState(0);
  const [expirySec, setExpirySec] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (cooldownSec <= 0 && expirySec <= 0) return undefined;
    const timer = window.setInterval(() => {
      setCooldownSec((prev) => (prev > 0 ? prev - 1 : 0));
      setExpirySec((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [cooldownSec, expirySec]);

  function formatCountdown(totalSec) {
    const mins = Math.floor(totalSec / 60);
    const secs = totalSec % 60;
    return `${mins}:${String(secs).padStart(2, '0')}`;
  }

  async function handleRequestOtp(event) {
    event?.preventDefault();
    setError('');
    setMessage('');

    if (!email.trim()) {
      setError('Please enter your registered email address.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await forgotPassword(email.trim());
      setMessage(res.message);
      setCooldownSec(res.resend_cooldown_seconds ?? 60);
      setExpirySec((res.expires_in_minutes ?? 5) * 60);
      setOtp('');
      setVerificationToken('');
      setStep('verify');
      showToast('Check your email inbox for the 6-digit verification code.', 'info');
    } catch (err) {
      setError(extractApiError(err, 'Could not process verification code request.'));
    } finally {
      setSubmitting(false);
    }
  }

  async function handleVerifyOtp(event) {
    event.preventDefault();
    setError('');

    const cleanedOtp = otp.replace(/\D/g, '');
    if (cleanedOtp.length !== 6) {
      setError('Please enter the 6-digit verification code sent to your email.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await verifyResetOtp({ email: email.trim(), otp: cleanedOtp });
      setVerificationToken(res.verification_token);
      setMessage(res.message);
      setStep('reset');
      showToast('OTP verified. Set your new password.', 'success');
    } catch (err) {
      setError(extractApiError(err, 'Invalid or expired verification code.'));
    } finally {
      setSubmitting(false);
    }
  }

  async function handleResetPassword(event) {
    event.preventDefault();
    setError('');

    if (newPassword.length < 8 || !/[a-zA-Z]/.test(newPassword) || !/\d/.test(newPassword)) {
      setError('New password must be at least 8 characters and include a letter and a number.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await resetPassword({
        email: email.trim(),
        verification_token: verificationToken,
        new_password: newPassword,
      });
      showToast(res.message, 'success');
      navigate('/login', { replace: true });
    } catch (err) {
      setError(extractApiError(err, 'Unable to reset password. Please verify a fresh OTP.'));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col justify-center bg-[#070b14] px-4 py-12 text-slate-100">
      <div className="mx-auto w-full max-w-md">
        <Link to="/" className="mb-8 flex items-center justify-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-violet-600 to-blue-600 shadow-lg shadow-violet-600/25">
            <Sparkles className="h-5 w-5 text-white" />
          </div>
          <span className="text-xl font-bold tracking-tight text-white">MeetMind AI</span>
        </Link>

        <div className="rounded-2xl border border-slate-800/90 bg-[#0b1120] p-7 shadow-2xl">
          {/* Step Progress Pills */}
          <div className="mb-5 flex items-center gap-2 text-[11px] font-semibold">
            {[
              { key: 'request', label: '1. Email' },
              { key: 'verify', label: '2. Verify OTP' },
              { key: 'reset', label: '3. New Password' },
            ].map((item) => (
              <span
                key={item.key}
                className={`flex-1 rounded-lg border px-2 py-1 text-center transition ${
                  step === item.key
                    ? 'border-violet-500/40 bg-violet-500/15 text-violet-200'
                    : 'border-slate-800 bg-[#111827] text-slate-500'
                }`}
              >
                {item.label}
              </span>
            ))}
          </div>

          <div className="mb-6">
            <h1 className="text-2xl font-bold text-white">Reset Password</h1>
            <p className="mt-1 text-sm text-slate-400">
              {step === 'request'
                ? 'Enter your registered email to receive a 6-digit verification OTP.'
                : step === 'verify'
                  ? `Enter the 6-digit code emailed to ${email}.`
                  : 'Create a strong new password for your account.'}
            </p>
          </div>

          {error && (
            <div className="mb-4 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
              {error}
            </div>
          )}

          {message && (
            <div className="mb-4 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200">
              <div className="flex items-start gap-2">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{message}</span>
              </div>
              {step === 'verify' && expirySec > 0 && (
                <p className="mt-1.5 pl-6 text-xs text-emerald-300/80">
                  OTP expires in <span className="font-mono font-semibold">{formatCountdown(expirySec)}</span>
                </p>
              )}
            </div>
          )}

          {step === 'request' && (
            <form onSubmit={handleRequestOtp} className="space-y-4">
              <div>
                <label htmlFor="forgot-email" className="mb-1.5 block text-xs font-medium text-slate-300">
                  Registered Email
                </label>
                <div className="relative">
                  <Mail className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-slate-500" />
                  <input
                    id="forgot-email"
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@example.com"
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] py-2.5 pr-4 pl-10 text-sm text-white placeholder-slate-500 outline-none focus:border-violet-500 focus:ring-2 focus:ring-violet-500/20"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="w-full rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-60"
              >
                {submitting ? 'Sending OTP...' : 'Send 6-Digit OTP'}
              </button>
            </form>
          )}

          {step === 'verify' && (
            <form onSubmit={handleVerifyOtp} className="space-y-4">
              <div>
                <label htmlFor="reset-otp" className="mb-1.5 block text-xs font-medium text-slate-300">
                  6-Digit Verification OTP
                </label>
                <div className="relative">
                  <KeyRound className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-slate-500" />
                  <input
                    id="reset-otp"
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    required
                    value={otp}
                    onChange={(e) => setOtp(e.target.value.replace(/\D/g, '').slice(0, 6))}
                    placeholder="000000"
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] py-2.5 pr-4 pl-10 font-mono text-lg tracking-[0.45em] text-white placeholder-slate-600 outline-none focus:border-violet-500 focus:ring-2 focus:ring-violet-500/20"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-60"
              >
                <ShieldCheck className="h-4 w-4" />
                {submitting ? 'Verifying OTP...' : 'Verify OTP'}
              </button>

              <div className="flex items-center justify-between pt-1 text-xs">
                <button
                  type="button"
                  disabled={submitting || cooldownSec > 0}
                  onClick={handleRequestOtp}
                  className="inline-flex items-center gap-1 font-medium text-violet-400 transition hover:text-violet-300 disabled:text-slate-500"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  {cooldownSec > 0 ? `Resend OTP in ${cooldownSec}s` : 'Resend OTP'}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setStep('request');
                    setError('');
                    setMessage('');
                  }}
                  className="text-slate-400 transition hover:text-white"
                >
                  Change email
                </button>
              </div>
            </form>
          )}

          {step === 'reset' && (
            <form onSubmit={handleResetPassword} className="space-y-4">
              <div>
                <label htmlFor="reset-new-pw" className="mb-1.5 block text-xs font-medium text-slate-300">
                  New Password
                </label>
                <div className="relative">
                  <Lock className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-slate-500" />
                  <input
                    id="reset-new-pw"
                    type="password"
                    required
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="Min. 8 chars with letter & number"
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] py-2.5 pr-4 pl-10 text-sm text-white placeholder-slate-500 outline-none focus:border-violet-500 focus:ring-2 focus:ring-violet-500/20"
                  />
                </div>
              </div>

              <div>
                <label htmlFor="reset-confirm-pw" className="mb-1.5 block text-xs font-medium text-slate-300">
                  Confirm New Password
                </label>
                <div className="relative">
                  <Lock className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-slate-500" />
                  <input
                    id="reset-confirm-pw"
                    type="password"
                    required
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="Re-enter new password"
                    className="w-full rounded-xl border border-slate-800 bg-[#111827] py-2.5 pr-4 pl-10 text-sm text-white placeholder-slate-500 outline-none focus:border-violet-500 focus:ring-2 focus:ring-violet-500/20"
                  />
                </div>
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="w-full rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-lg shadow-violet-600/20 transition hover:brightness-110 disabled:opacity-60"
              >
                {submitting ? 'Updating password...' : 'Reset Password'}
              </button>
            </form>
          )}

          <div className="mt-6 border-t border-slate-800 pt-4 text-center">
            <Link
              to="/login"
              className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-400 transition hover:text-white"
            >
              <ArrowLeft className="h-4 w-4" />
              Back to Sign In
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
