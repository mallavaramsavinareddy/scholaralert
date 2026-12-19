from datetime import date, timedelta
from unittest.mock import MagicMock, patch

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password
from app.db.models import AdminUser, EmailNotification, ScholarshipSource, StudentProfile, User
from app.services.email import retry_failed_notifications, send_raw_email


def _make_user(
    db,
    email: str,
    *,
    is_admin: bool = False,
    is_verified: bool = True,
    consent_email: bool = True,
    course: str = "B.Tech",
    cgpa: float = 8.5,
) -> User:
    user = User(
        email=email,
        password_hash=hash_password("StrongPass!123"),
        is_email_verified=is_verified,
        is_active=True,
        consent_profile_storage=True,
        consent_email_notifications=consent_email,
        unsubscribe_token=f"unsub-{email}",
    )
    db.add(user)
    db.flush()
    db.add(
        StudentProfile(
            user_id=user.id,
            full_name=email.split("@")[0],
            state="Telangana",
            domicile_state="Telangana",
            course=course,
            academic_year="1st Year",
            cgpa_or_percentage=cgpa,
            score_type="CGPA",
        )
    )
    if is_admin:
        db.add(AdminUser(user_id=user.id, role="SUPER_ADMIN"))
    db.commit()
    db.refresh(user)
    return user


def _headers(user: User) -> dict[str, str]:
    token = create_access_token(
        subject=user.id,
        extra_claims={"email": user.email, "is_admin": user.admin_record is not None},
    )
    return {"Authorization": f"Bearer {token}"}


def test_dry_run_when_missing_key_or_placeholder_sender(monkeypatch):
    # Missing API key
    monkeypatch.setenv("EMAIL_PROVIDER", "brevo")
    monkeypatch.setenv("BREVO_API_KEY", "")
    monkeypatch.setenv("BREVO_SENDER_EMAIL", "alerts@scholaralert.com")
    monkeypatch.setenv("SMTP_HOST", "")
    get_settings.cache_clear()
    try:
        res = send_raw_email("s@example.com", "Student", "Subj", "<p>hi</p>", "hi")
        assert res["provider"] == "DRY_RUN"
        assert res["status"] == "DRY_RUN"

        # API key set, but placeholder .local sender must stay DRY_RUN
        monkeypatch.setenv("BREVO_API_KEY", "xkeysib-fake-test-value")
        monkeypatch.setenv("BREVO_SENDER_EMAIL", "no-reply@scholaralert.local")
        get_settings.cache_clear()
        res2 = send_raw_email("s@example.com", "Student", "Subj", "<p>hi</p>", "hi")
        assert res2["provider"] == "DRY_RUN"
        assert res2["status"] == "DRY_RUN"
    finally:
        get_settings.cache_clear()


def test_approval_emails_only_eligible_verified_subscribed_students_and_deduplicates(db, client, monkeypatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "brevo")
    monkeypatch.setenv("BREVO_API_KEY", "xkeysib-test-secret-key")
    monkeypatch.setenv("BREVO_SENDER_EMAIL", "alerts@scholaralert.com")
    monkeypatch.setenv("SMTP_HOST", "")
    get_settings.cache_clear()

    admin = _make_user(db, "mail-admin@example.com", is_admin=True)
    eligible = _make_user(db, "eligible@example.com", course="B.Tech", cgpa=8.8)
    not_eligible = _make_user(db, "noteligible@example.com", course="MBA", cgpa=6.0)
    unverified = _make_user(db, "unverified@example.com", is_verified=False, course="B.Tech", cgpa=8.8)
    unsubscribed = _make_user(db, "unsub@example.com", consent_email=False, course="B.Tech", cgpa=8.8)
    nsp = db.query(ScholarshipSource).filter(ScholarshipSource.adapter_type == "nsp").first()

    mock_resp = MagicMock()
    mock_resp.status_code = 201
    mock_resp.content = b'{"messageId":"<msg-123@brevo>"}'
    mock_resp.json.return_value = {"messageId": "<msg-123@brevo>"}

    try:
        r_create = client.post(
            "/api/v1/admin/scholarships",
            headers=_headers(admin),
            json={
                "source_id": nsp.id,
                "source_identifier": "email-test-1",
                "scholarship_name": "B.Tech Merit Scholarship",
                "provider": "AICTE",
                "eligible_courses": ["B.Tech"],
                "minimum_cgpa": 7.5,
                "application_deadline": (date.today() + timedelta(days=14)).isoformat(),
                "official_source_url": "https://scholarships.gov.in/All-Scholarships",
                "verification_status": "PENDING_REVIEW",
            },
        )
        assert r_create.status_code == 201
        sch_id = r_create.json()["id"]

        with patch("app.services.email.requests.post", return_value=mock_resp) as mock_post:
            rev = client.post(
                f"/api/v1/admin/scholarships/{sch_id}/review",
                headers=_headers(admin),
                json={"decision": "APPROVE"},
            )
            assert rev.status_code == 200
            # ONLY the eligible, verified, subscribed student receives an outbound Brevo call
            assert mock_post.call_count == 1
            sent_payload = mock_post.call_args.kwargs["json"]
            assert sent_payload["to"][0]["email"] == "eligible@example.com"
            assert mock_post.call_args.kwargs["headers"]["api-key"] == "xkeysib-test-secret-key"

            # Re-running approval/review must NOT send duplicate emails
            client.post(
                f"/api/v1/admin/scholarships/{sch_id}/review",
                headers=_headers(admin),
                json={"decision": "APPROVE"},
            )
            assert mock_post.call_count == 1

        notifs = db.query(EmailNotification).all()
        by_user = {n.user_id: n for n in notifs}
        assert by_user[eligible.id].status == "SENT"
        assert by_user[eligible.id].provider == "BREVO"
        assert by_user[eligible.id].provider_message_id == "<msg-123@brevo>"
        assert by_user[unverified.id].status == "SKIPPED_UNVERIFIED"
        assert by_user[unsubscribed.id].status == "SKIPPED_UNSUBSCRIBED"
        assert not_eligible.id not in by_user
        assert admin.id not in by_user
    finally:
        get_settings.cache_clear()


def test_failed_brevo_delivery_redacts_secret_and_retries_safely(db, client, monkeypatch):
    secret = "xkeysib-super-secret-value-999"
    monkeypatch.setenv("EMAIL_PROVIDER", "brevo")
    monkeypatch.setenv("BREVO_API_KEY", secret)
    monkeypatch.setenv("BREVO_SENDER_EMAIL", "alerts@scholaralert.com")
    monkeypatch.setenv("SMTP_HOST", "")
    get_settings.cache_clear()

    admin = _make_user(db, "retry-admin@example.com", is_admin=True)
    student = _make_user(db, "retry-student@example.com", course="B.Tech", cgpa=9.0)
    nsp = db.query(ScholarshipSource).filter(ScholarshipSource.adapter_type == "nsp").first()

    fail_resp = MagicMock()
    fail_resp.status_code = 500
    fail_resp.text = f"Internal error echoing {secret}"

    ok_resp = MagicMock()
    ok_resp.status_code = 201
    ok_resp.content = b'{"messageId":"<retry-ok@brevo>"}'
    ok_resp.json.return_value = {"messageId": "<retry-ok@brevo>"}

    try:
        r_create = client.post(
            "/api/v1/admin/scholarships",
            headers=_headers(admin),
            json={
                "source_id": nsp.id,
                "source_identifier": "retry-test-1",
                "scholarship_name": "Retryable Merit Scheme",
                "provider": "AICTE",
                "eligible_courses": ["B.Tech"],
                "minimum_cgpa": 7.0,
                "official_source_url": "https://scholarships.gov.in/All-Scholarships",
                "verification_status": "PENDING_REVIEW",
            },
        )
        sch_id = r_create.json()["id"]

        with patch("app.services.email.requests.post", return_value=fail_resp):
            client.post(
                f"/api/v1/admin/scholarships/{sch_id}/review",
                headers=_headers(admin),
                json={"decision": "APPROVE"},
            )

        rec = db.query(EmailNotification).filter(EmailNotification.user_id == student.id).first()
        assert rec is not None
        assert rec.status == "FAILED"
        assert rec.attempts == 1
        assert secret not in (rec.last_error or "")
        assert "[REDACTED]" in (rec.last_error or "")

        # Safe retry succeeds and upgrades existing record in place
        with patch("app.services.email.requests.post", return_value=ok_resp):
            summary = retry_failed_notifications(db)
        assert summary["sent"] == 1
        assert summary["failed"] == 0

        db.refresh(rec)
        assert rec.status == "SENT"
        assert rec.attempts == 2
        assert rec.provider_message_id == "<retry-ok@brevo>"
        assert rec.last_error is None

        # Running retry again must NOT resend already SENT record
        with patch("app.services.email.requests.post", return_value=ok_resp) as mock_post:
            summary2 = retry_failed_notifications(db)
        assert summary2["retried"] == 0
        assert mock_post.call_count == 0
    finally:
        get_settings.cache_clear()
