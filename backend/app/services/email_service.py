"""Optional configurable SMTP email notification service for Phase 7 reminders."""

from email.message import EmailMessage
import logging
import smtplib

from app.core.config import get_settings

logger = logging.getLogger("meetmind.email")


def is_smtp_configured() -> bool:
    """Return True when SMTP host and sender email are configured."""
    settings = get_settings()
    return bool(settings.SMTP_HOST.strip() and settings.SMTP_FROM_EMAIL.strip())


def send_email_notification(
    to_email: str,
    subject: str,
    body: str,
    html_body: str | None = None,
) -> bool:
    """
    Send a plain-text (and optional HTML) email via configured SMTP settings.
    Returns True if delivered, False if SMTP is unconfigured or delivery failed.
    """
    settings = get_settings()
    if not is_smtp_configured():
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.SMTP_FROM_EMAIL.strip()
    msg["To"] = to_email
    msg.set_content(body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    try:
        with smtplib.SMTP(settings.SMTP_HOST.strip(), settings.SMTP_PORT, timeout=15) as server:
            if settings.SMTP_USE_TLS:
                server.starttls()
            if settings.SMTP_USERNAME.strip():
                server.login(settings.SMTP_USERNAME.strip(), settings.SMTP_PASSWORD)
            server.send_message(msg)
        return True
    except Exception as exc:
        logger.warning("Failed to send SMTP email to %s: %s", to_email, exc)
        return False


def send_password_reset_otp_email(
    to_email: str,
    full_name: str,
    otp_code: str,
    expire_minutes: int = 5,
) -> bool:
    """Deliver a cryptographic single-use 6-digit password reset OTP email."""
    safe_name = full_name.strip() or "there"
    subject = "MeetMind AI — Your Password Reset Verification Code"
    plain = (
        f"Hello {safe_name},\n\n"
        f"Your MeetMind AI password reset verification code is: {otp_code}\n\n"
        f"This code expires in {expire_minutes} minutes and can only be used once.\n"
        "If you did not request a password reset, you can safely ignore this email.\n"
    )
    html = f"""
    <div style="font-family:Segoe UI,Arial,sans-serif;max-width:520px;margin:0 auto;padding:24px;background:#0b1120;color:#e2e8f0;border-radius:12px;">
      <h2 style="margin:0 0 12px;color:#ffffff;">MeetMind AI Password Reset</h2>
      <p style="font-size:14px;line-height:1.5;color:#cbd5e1;">Hello {safe_name},</p>
      <p style="font-size:14px;line-height:1.5;color:#cbd5e1;">Use the verification code below to reset your password. This code expires in <strong>{expire_minutes} minutes</strong>.</p>
      <div style="margin:20px 0;padding:16px;text-align:center;background:#111827;border:1px solid #334155;border-radius:10px;font-size:28px;font-weight:700;letter-spacing:8px;color:#a78bfa;">
        {otp_code}
      </div>
      <p style="font-size:12px;color:#94a3b8;">Single-use code. If you did not request this, ignore this message — your account remains secure.</p>
    </div>
    """
    return send_email_notification(to_email=to_email, subject=subject, body=plain, html_body=html)
