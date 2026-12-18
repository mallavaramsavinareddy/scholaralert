import logging
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Optional

import requests
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import EmailNotification, Scholarship, User

logger = logging.getLogger(__name__)

BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"


def send_raw_email(to_email: str, to_name: str, subject: str, html_body: str, text_body: str) -> dict:
    """
    Deliver transactional email using Brevo API (preferred), optional SMTP dev relay,
    or honest DRY_RUN mode. Returns dict with keys: provider, status, message_id, error.
    """
    settings = get_settings()

    if settings.brevo_configured:
        payload = {
            "sender": {
                "name": settings.BREVO_SENDER_NAME,
                "email": settings.BREVO_SENDER_EMAIL,
            },
            "to": [{"email": to_email, "name": to_name or to_email}],
            "subject": subject,
            "htmlContent": html_body,
            "textContent": text_body,
        }
        headers = {
            "accept": "application/json",
            "content-type": "application/json",
            "api-key": settings.BREVO_API_KEY,
        }
        try:
            resp = requests.post(BREVO_API_URL, json=payload, headers=headers, timeout=settings.HTTP_TIMEOUT_SECONDS)
            if resp.status_code in (200, 201, 202):
                data = resp.json() if resp.content else {}
                return {
                    "provider": "BREVO",
                    "status": "SENT",
                    "message_id": data.get("messageId"),
                    "error": None,
                }
            return {
                "provider": "BREVO",
                "status": "FAILED",
                "message_id": None,
                "error": f"Brevo HTTP {resp.status_code}: {resp.text[:300]}",
            }
        except requests.RequestException as exc:
            return {
                "provider": "BREVO",
                "status": "FAILED",
                "message_id": None,
                "error": str(exc),
            }

    if settings.smtp_configured:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = f"{settings.BREVO_SENDER_NAME} <{settings.BREVO_SENDER_EMAIL}>"
        msg["To"] = to_email
        msg.set_content(text_body)
        msg.add_alternative(html_body, subtype="html")
        try:
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=settings.HTTP_TIMEOUT_SECONDS) as smtp:
                if settings.SMTP_USE_TLS:
                    smtp.starttls()
                if settings.SMTP_USERNAME:
                    smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                smtp.send_message(msg)
            return {"provider": "SMTP", "status": "SENT", "message_id": None, "error": None}
        except Exception as exc:
            return {"provider": "SMTP", "status": "FAILED", "message_id": None, "error": str(exc)}

    # Honest DRY_RUN mode: NEVER pretend the email was delivered.
    logger.info(
        "[EMAIL DRY_RUN — NOT DELIVERED] To=%s | Subject=%s\n%s",
        to_email,
        subject,
        text_body[:500],
    )
    return {
        "provider": "DRY_RUN",
        "status": "DRY_RUN",
        "message_id": None,
        "error": "No BREVO_API_KEY or SMTP_HOST configured; recorded in dry-run mode (not delivered).",
    }


def _unsubscribe_url(user: User) -> str:
    settings = get_settings()
    return f"{settings.FRONTEND_URL.rstrip('/')}/unsubscribe?token={user.unsubscribe_token}"


def dispatch_notification(
    db: Session,
    user: User,
    notification_type: str,
    subject: str,
    text_body: str,
    html_body: str,
    dedup_key: str,
    scholarship: Optional[Scholarship] = None,
    change_history_id: Optional[str] = None,
    require_verified: bool = True,
    preference_key: Optional[str] = None,
) -> Optional[EmailNotification]:
    """
    Create and dispatch an idempotent email notification.
    Enforces dedup_key uniqueness, email verification, consent, and preferences.
    """
    existing = db.query(EmailNotification).filter(EmailNotification.dedup_key == dedup_key).first()
    if existing:
        if existing.status == "SENT":
            return None
        settings = get_settings()
        real_transport_ready = settings.brevo_configured or settings.smtp_configured
        # Do not spam duplicate DRY_RUN entries while still in dry-run mode.
        # When real email delivery (Brevo/SMTP) is enabled, upgrade DRY_RUN records in place.
        if existing.status == "DRY_RUN" and not real_transport_ready:
            return None
        if existing.status in ("SKIPPED_UNSUBSCRIBED", "SKIPPED_UNVERIFIED"):
            return None

    # Check verification & consent for non-verification notifications
    if require_verified and not user.is_email_verified:
        rec = EmailNotification(
            user_id=user.id,
            scholarship_id=scholarship.id if scholarship else None,
            change_history_id=change_history_id,
            notification_type=notification_type,
            subject=subject,
            body_preview=text_body[:1000],
            dedup_key=dedup_key,
            provider="NONE",
            status="SKIPPED_UNVERIFIED",
            attempts=0,
            last_error="Email address is not verified.",
        )
        db.add(rec)
        db.flush()
        return rec

    if preference_key:
        prefs = user.notification_preferences or {}
        if not user.consent_email_notifications or not prefs.get(preference_key, True):
            rec = EmailNotification(
                user_id=user.id,
                scholarship_id=scholarship.id if scholarship else None,
                change_history_id=change_history_id,
                notification_type=notification_type,
                subject=subject,
                body_preview=text_body[:1000],
                dedup_key=dedup_key,
                provider="NONE",
                status="SKIPPED_UNSUBSCRIBED",
                attempts=0,
                last_error="User disabled this notification preference or unsubscribed.",
            )
            db.add(rec)
            db.flush()
            return rec

    name = user.profile.full_name if user.profile else user.email
    unsub = _unsubscribe_url(user)
    footer_text = f"\n\n---\nManage preferences or unsubscribe: {unsub}\nPlease verify final eligibility conditions on the official portal."
    footer_html = (
        f'<hr style="margin:24px 0;border:none;border-top:1px solid #e2e8f0" />'
        f'<p style="font-size:12px;color:#64748b">Please verify final eligibility conditions on the official portal.<br/>'
        f'<a href="{unsub}" style="color:#2563eb">Unsubscribe / manage email preferences</a></p>'
    )

    result = send_raw_email(
        to_email=user.email,
        to_name=name,
        subject=subject,
        html_body=html_body + footer_html,
        text_body=text_body + footer_text,
    )

    if existing and existing.status in ("DRY_RUN", "FAILED"):
        existing.subject = subject
        existing.body_preview = text_body[:1000]
        existing.provider = result["provider"]
        existing.status = result["status"]
        existing.provider_message_id = result["message_id"]
        existing.attempts = (existing.attempts or 0) + 1
        existing.last_error = result["error"]
        existing.sent_at = datetime.now(timezone.utc) if result["status"] == "SENT" else None
        db.flush()
        return existing

    rec = EmailNotification(
        user_id=user.id,
        scholarship_id=scholarship.id if scholarship else None,
        change_history_id=change_history_id,
        notification_type=notification_type,
        subject=subject,
        body_preview=text_body[:1000],
        dedup_key=dedup_key,
        provider=result["provider"],
        status=result["status"],
        provider_message_id=result["message_id"],
        attempts=1,
        last_error=result["error"],
        sent_at=datetime.now(timezone.utc) if result["status"] == "SENT" else None,
    )
    db.add(rec)
    db.flush()
    return rec


def send_verification_email(db: Session, user: User, verify_link: str, otp_code: str) -> Optional[EmailNotification]:
    name = user.profile.full_name if user.profile else "Student"
    subject = "Verify your ScholarAlert email address"
    text_body = (
        f"Hello {name},\n\n"
        f"Welcome to ScholarAlert! Please verify your email address to activate scholarship alerts.\n\n"
        f"Verification OTP: {otp_code}\n"
        f"Verification Link: {verify_link}\n\n"
        f"This code and link expire in 24 hours.\n\nRegards,\nScholarAlert Team"
    )
    html_body = (
        f"<div style='font-family:Arial,sans-serif;max-width:560px;color:#0f172a'>"
        f"<h2 style='color:#1d4ed8'>Verify your ScholarAlert email</h2>"
        f"<p>Hello {name},</p>"
        f"<p>Welcome to <strong>ScholarAlert</strong>. Verify your email address to receive proactive scholarship alerts.</p>"
        f"<p style='font-size:20px;font-weight:bold;letter-spacing:4px;background:#eff6ff;padding:12px 16px;border-radius:8px;display:inline-block'>{otp_code}</p>"
        f"<p><a href='{verify_link}' style='background:#2563eb;color:#fff;padding:10px 18px;border-radius:6px;text-decoration:none;display:inline-block'>Verify Email</a></p>"
        f"<p style='color:#64748b;font-size:13px'>Expires in 24 hours.</p></div>"
    )
    dedup_key = f"verify:{user.id}:{otp_code}:{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    return dispatch_notification(
        db=db,
        user=user,
        notification_type="VERIFICATION",
        subject=subject,
        text_body=text_body,
        html_body=html_body,
        dedup_key=dedup_key,
        require_verified=False,
        preference_key=None,
    )


def send_match_email(
    db: Session,
    user: User,
    scholarship: Scholarship,
    match_status: str,
    evaluations: list[dict],
) -> Optional[EmailNotification]:
    name = user.profile.full_name if user.profile else "Student"
    subject = f"New Scholarship Opportunity ({match_status.replace('_', ' ')}): {scholarship.scholarship_name}"

    eval_lines_txt = "\n".join(f"- {e['label']}: {e['status']}" for e in evaluations)
    eval_lines_html = "".join(f"<li><strong>{e['label']}</strong>: {e['status']}</li>" for e in evaluations)
    docs = scholarship.required_documents or ["Check official portal for required documents."]
    docs_txt = "\n".join(f"- {d}" for d in docs)
    docs_html = "".join(f"<li>{d}</li>" for d in docs)
    deadline_str = scholarship.application_deadline.isoformat() if scholarship.application_deadline else "Not specified — verify officially"
    link = scholarship.official_application_url or scholarship.official_source_url
    provenance_note = (
        "NOTE: This record is a TEST FIXTURE for demonstration."
        if scholarship.verification_status == "TEST_FIXTURE"
        else f"Source type: {scholarship.retrieval_method} ({scholarship.verification_status})"
    )

    text_body = (
        f"Hello {name},\n\n"
        f"We found a scholarship that matches your profile ({match_status}).\n\n"
        f"Scholarship: {scholarship.scholarship_name}\n"
        f"Provider: {scholarship.provider or 'See official source'}\n"
        f"Application Deadline: {deadline_str}\n"
        f"{provenance_note}\n\n"
        f"Condition Check:\n{eval_lines_txt}\n\n"
        f"Required Documents:\n{docs_txt}\n\n"
        f"Official Link: {link}\n\nRegards,\nScholarAlert Team"
    )
    html_body = (
        f"<div style='font-family:Arial,sans-serif;max-width:600px;color:#0f172a'>"
        f"<h2 style='color:#1d4ed8'>New Scholarship Match</h2>"
        f"<p>Hello {name},</p>"
        f"<p><strong>{scholarship.scholarship_name}</strong> ({match_status.replace('_', ' ')})</p>"
        f"<p style='font-size:12px;color:#475569;background:#f1f5f9;padding:8px 12px;border-radius:6px'>{provenance_note}</p>"
        f"<p><strong>Deadline:</strong> {deadline_str}</p>"
        f"<h3>Eligibility Breakdown</h3><ul>{eval_lines_html}</ul>"
        f"<h3>Required Documents</h3><ul>{docs_html}</ul>"
        f"<p><a href='{link}' style='background:#059669;color:#fff;padding:10px 18px;border-radius:6px;text-decoration:none;display:inline-block'>View Official Scholarship</a></p>"
        f"</div>"
    )
    dedup_key = f"match:{user.id}:{scholarship.id}:{scholarship.content_hash}"
    return dispatch_notification(
        db=db,
        user=user,
        notification_type="NEW_MATCH",
        subject=subject,
        text_body=text_body,
        html_body=html_body,
        dedup_key=dedup_key,
        scholarship=scholarship,
        preference_key="new_matches",
    )


def send_change_email(
    db: Session,
    user: User,
    scholarship: Scholarship,
    change_id: str,
    change_type: str,
    field_name: str,
    old_val,
    new_val,
) -> Optional[EmailNotification]:
    name = user.profile.full_name if user.profile else "Student"
    pref_key = "deadline_extensions" if "DEADLINE" in change_type or change_type == "REOPENED" else "eligibility_changes"
    label = change_type.replace("_", " ").title()
    subject = f"Scholarship Update ({label}): {scholarship.scholarship_name}"
    link = scholarship.official_application_url or scholarship.official_source_url

    text_body = (
        f"Hello {name},\n\n"
        f"An update was detected for a scholarship matching your profile:\n\n"
        f"Scholarship: {scholarship.scholarship_name}\n"
        f"Change Type: {label}\n"
        f"Field Updated: {field_name}\n"
        f"Previous Value: {old_val}\n"
        f"New Value: {new_val}\n\n"
        f"Official Link: {link}\n\nRegards,\nScholarAlert Team"
    )
    html_body = (
        f"<div style='font-family:Arial,sans-serif;max-width:600px;color:#0f172a'>"
        f"<h2 style='color:#1d4ed8'>Scholarship Updated: {label}</h2>"
        f"<p>Hello {name},</p>"
        f"<p><strong>{scholarship.scholarship_name}</strong> has been updated:</p>"
        f"<table style='width:100%;border-collapse:collapse;margin:12px 0'>"
        f"<tr><td style='padding:8px;border:1px solid #cbd5e1'><strong>Field</strong></td><td style='padding:8px;border:1px solid #cbd5e1'>{field_name}</td></tr>"
        f"<tr><td style='padding:8px;border:1px solid #cbd5e1'><strong>Previous</strong></td><td style='padding:8px;border:1px solid #cbd5e1'>{old_val}</td></tr>"
        f"<tr><td style='padding:8px;border:1px solid #cbd5e1'><strong>Updated</strong></td><td style='padding:8px;border:1px solid #cbd5e1;color:#059669;font-weight:bold'>{new_val}</td></tr>"
        f"</table>"
        f"<p><a href='{link}' style='background:#2563eb;color:#fff;padding:10px 18px;border-radius:6px;text-decoration:none;display:inline-block'>Review Official Announcement</a></p>"
        f"</div>"
    )
    dedup_key = f"change:{user.id}:{change_id}"
    return dispatch_notification(
        db=db,
        user=user,
        notification_type=change_type if change_type in ("DEADLINE_EXTENDED", "REOPENED", "ELIGIBILITY_CHANGE") else "UPDATE_ALERT",
        subject=subject,
        text_body=text_body,
        html_body=html_body,
        dedup_key=dedup_key,
        scholarship=scholarship,
        change_history_id=change_id,
        preference_key=pref_key,
    )
