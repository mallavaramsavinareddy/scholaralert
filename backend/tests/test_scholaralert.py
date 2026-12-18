from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from app.core.crypto import decrypt_float
from app.core.security import hash_password, hash_token, verify_password
from app.db.models import (
    AdminUser,
    EmailNotification,
    EmailVerification,
    Scholarship,
    ScholarshipChangeHistory,
    ScholarshipSource,
    StudentProfile,
    User,
)
from app.services.email import send_raw_email
from app.services.monitor import send_deadline_reminders, sync_single_source
from app.services.pdf_extractor import parse_candidate_fields_from_text


def _register_and_verify(client, db, email="ananya@student.edu", password="StrongPassword123!", name="Ananya Rao"):
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": name,
            "email": email,
            "password": password,
            "state": "Telangana",
            "district": "Hyderabad",
            "consent_profile_storage": True,
            "consent_email_notifications": True,
        },
    )
    assert resp.status_code == 201, resp.text
    token = resp.json()["access_token"]
    assert resp.json()["verification_email_status"] == "DRY_RUN"

    user = db.query(User).filter(User.email == email).first()
    assert user is not None
    assert not user.is_email_verified

    # Create deterministic test OTP directly to simulate reading verification email
    ev = db.query(EmailVerification).filter(EmailVerification.user_id == user.id).first()
    ev.otp_hash = hash_token("123456")
    db.commit()

    verify_resp = client.post(
        "/api/v1/auth/verify-email",
        json={"email": email, "otp": "123456"},
    )
    assert verify_resp.status_code == 200, verify_resp.text
    db.refresh(user)
    assert user.is_email_verified is True
    return token, user


def test_argon2id_password_hashing():
    pw = "MySecure!Pass2026"
    h = hash_password(pw)
    assert h.startswith("$argon2id$")
    assert verify_password(pw, h) is True
    assert verify_password("wrong", h) is False


def test_health_endpoint_honest_email_mode(client):
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["email_mode"] == "DRY_RUN"


def test_registration_consent_and_access_control(client, db):
    # Reject missing consent
    bad = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "No Consent",
            "email": "noconsent@example.com",
            "password": "Password123!",
            "consent_profile_storage": False,
        },
    )
    assert bad.status_code == 422

    # Register & login student
    token, user = _register_and_verify(client, db)
    headers = {"Authorization": f"Bearer {token}"}

    # Unauthenticated request denied
    assert client.get("/api/v1/profile").status_code == 401

    # Student cannot access admin endpoint
    assert client.get("/api/v1/admin/overview", headers=headers).status_code == 403

    # Update profile and verify Fernet encryption of family income in DB
    upd = client.put(
        "/api/v1/profile",
        headers=headers,
        json={
            "course": "B.Tech",
            "branch": "CSE",
            "academic_year": "3rd Year",
            "cgpa_or_percentage": 9.2,
            "score_type": "CGPA",
            "annual_family_income": 200000,
            "domicile_state": "Telangana",
            "category": "BC",
        },
    )
    assert upd.status_code == 200
    assert upd.json()["annual_family_income"] == 200000

    raw_profile = db.query(StudentProfile).filter(StudentProfile.user_id == user.id).first()
    assert raw_profile.annual_family_income_encrypted is not None
    assert "200000" not in raw_profile.annual_family_income_encrypted
    assert decrypt_float(raw_profile.annual_family_income_encrypted) == 200000.0


def test_end_to_end_monitoring_matching_change_detection_and_dedup(client, db):
    # 1. Register & verify two students (one eligible, one missing income)
    token1, s1 = _register_and_verify(client, db, "eligible@student.edu", name="Eligible Student")
    h1 = {"Authorization": f"Bearer {token1}"}
    client.put(
        "/api/v1/profile",
        headers=h1,
        json={
            "course": "B.Tech",
            "academic_year": "2nd Year",
            "cgpa_or_percentage": 9.2,
            "score_type": "CGPA",
            "annual_family_income": 200000,
            "domicile_state": "Telangana",
            "category": "OBC",
        },
    )

    token2, s2 = _register_and_verify(client, db, "missing@student.edu", name="Incomplete Profile")
    h2 = {"Authorization": f"Bearer {token2}"}
    client.put(
        "/api/v1/profile",
        headers=h2,
        json={
            "course": "B.Tech",
            "cgpa_or_percentage": 8.5,
            "score_type": "CGPA",
            "domicile_state": "Telangana",
        },
    )

    # 2. Add a clearly labeled TEST_FIXTURE source with one scholarship
    initial_deadline = (date.today() + timedelta(days=10)).isoformat()
    src = ScholarshipSource(
        name="Isolated Test Fixture Source",
        official_url="https://example.org/test-scholarships",
        adapter_type="test_fixture",
        retrieval_method="TEST_FIXTURE",
        access_status="ACTIVE",
        verification_status="TEST_SOURCE",
        is_enabled=True,
        config_json={
            "fixtures": [
                {
                    "source_identifier": "tf-abc-2026",
                    "scholarship_name": "ABC Merit Scholarship (Test Fixture)",
                    "provider": "Test Foundation",
                    "description": "Isolated fixture for automated verification.",
                    "minimum_cgpa": 8.0,
                    "maximum_family_income": 300000,
                    "eligible_courses": ["B.Tech"],
                    "eligible_states": ["Telangana"],
                    "application_deadline": initial_deadline,
                    "required_documents": ["Academic marksheets", "Income certificate"],
                    "official_source_url": "https://example.org/test-scholarships/abc",
                    "official_application_url": "https://example.org/test-scholarships/abc/apply",
                }
            ]
        },
    )
    db.add(src)
    db.commit()

    # 3. Run monitoring job -> detect new scholarship & match
    log1 = sync_single_source(db, src)
    assert log1.status == "SUCCESS"
    assert log1.records_new == 1
    assert log1.records_updated == 0

    # 4. Verify student dashboards reflect exact deterministic statuses
    m1 = client.get("/api/v1/scholarships/matched", headers=h1).json()
    assert len(m1) == 1
    assert m1[0]["match_status"] == "ELIGIBLE"
    assert m1[0]["verification_status"] == "TEST_FIXTURE"

    m2 = client.get("/api/v1/scholarships/matched", headers=h2).json()
    assert len(m2) == 1
    assert m2[0]["match_status"] == "POTENTIALLY_ELIGIBLE"

    # 5. Verify honest DRY_RUN notification recorded (NOT falsely marked SENT)
    notifs1 = db.query(EmailNotification).filter(
        EmailNotification.user_id == s1.id, EmailNotification.notification_type == "NEW_MATCH"
    ).all()
    assert len(notifs1) == 1
    assert notifs1[0].status == "DRY_RUN"
    assert notifs1[0].sent_at is None

    # 6. Re-run monitoring with unchanged data -> zero updates, zero duplicate emails
    log2 = sync_single_source(db, src)
    assert log2.records_new == 0
    assert log2.records_updated == 0
    assert db.query(EmailNotification).filter(
        EmailNotification.user_id == s1.id, EmailNotification.notification_type == "NEW_MATCH"
    ).count() == 1

    # 7. Modify deadline in test source -> detect DEADLINE_EXTENDED change & notify
    extended_deadline = (date.today() + timedelta(days=25)).isoformat()
    src.config_json = {
        "fixtures": [
            {
                **src.config_json["fixtures"][0],
                "application_deadline": extended_deadline,
            }
        ]
    }
    db.commit()

    log3 = sync_single_source(db, src)
    assert log3.records_new == 0
    assert log3.records_updated == 1

    changes = db.query(ScholarshipChangeHistory).filter(
        ScholarshipChangeHistory.change_type == "DEADLINE_EXTENDED"
    ).all()
    assert len(changes) == 1
    assert changes[0].old_value == initial_deadline
    assert changes[0].new_value == extended_deadline

    update_notifs = db.query(EmailNotification).filter(
        EmailNotification.user_id == s1.id,
        EmailNotification.notification_type == "DEADLINE_EXTENDED",
    ).all()
    assert len(update_notifs) == 1
    assert update_notifs[0].status == "DRY_RUN"

    # 8. Test deadline tracker buckets
    deadlines = client.get("/api/v1/deadlines", headers=h1).json()
    assert len(deadlines["closing_within_30_days"]) == 1

    # 9. Test reminder dedup: DRY_RUN honestly returns 0 delivered, creates 1 DRY_RUN row, no duplicates on re-run
    r1 = send_deadline_reminders(db)
    r2 = send_deadline_reminders(db)
    assert r1 == 0
    assert r2 == 0
    reminder_rows = db.query(EmailNotification).filter(
        EmailNotification.user_id == s1.id,
        EmailNotification.notification_type.in_(["DEADLINE_7D", "DEADLINE_30D"]),
    ).all()
    assert len(reminder_rows) == 1
    assert reminder_rows[0].status == "DRY_RUN"


def test_brevo_api_integration_mocked_sent(monkeypatch):
    monkeypatch.setenv("BREVO_API_KEY", "test-brevo-key")
    monkeypatch.setenv("BREVO_SENDER_EMAIL", "alerts@scholaralert.org")
    from app.core.config import get_settings
    get_settings.cache_clear()

    fake_resp = MagicMock()
    fake_resp.status_code = 201
    fake_resp.content = b'{"messageId": "<msg-123@brevo>"}'
    fake_resp.json.return_value = {"messageId": "<msg-123@brevo>"}

    with patch("app.services.email.requests.post", return_value=fake_resp) as mock_post:
        res = send_raw_email("s@example.com", "Student", "Hi", "<p>Hi</p>", "Hi")
        assert res["provider"] == "BREVO"
        assert res["status"] == "SENT"
        assert res["message_id"] == "<msg-123@brevo>"
        mock_post.assert_called_once()

    monkeypatch.delenv("BREVO_API_KEY", raising=False)
    get_settings.cache_clear()


def test_pdf_candidate_extraction_and_admin_review_and_account_delete(client, db):
    text = (
        "National Merit Fellowship for B.Tech students. "
        "Minimum CGPA: 8.5. Annual family income limit: Rs. 2,50,000. "
        "Last date: 31-03-2027. Required: income certificate, marksheet."
    )
    parsed = parse_candidate_fields_from_text(text)
    assert parsed["minimum_cgpa"] == 8.5
    assert parsed["maximum_family_income"] == 250000.0
    assert parsed["application_deadline"] == "2027-03-31"
    assert "B.Tech" in parsed["eligible_courses"]

    token, user = _register_and_verify(client, db, "admin@scholaralert.org", name="Admin")
    db.add(AdminUser(user_id=user.id, role="SUPER_ADMIN"))
    db.commit()
    headers = {"Authorization": f"Bearer {token}"}

    # Manual create pending record
    src = db.query(ScholarshipSource).filter(ScholarshipSource.adapter_type == "manual").first()
    create_resp = client.post(
        "/api/v1/admin/scholarships",
        headers=headers,
        json={
            "source_id": src.id,
            "source_identifier": "manual-001",
            "scholarship_name": "Manual Verified Grant",
            "official_source_url": "https://scholarships.gov.in/",
            "verification_status": "PENDING_REVIEW",
            "minimum_cgpa": 7.5,
        },
    )
    assert create_resp.status_code == 201
    sid = create_resp.json()["id"]

    # Approve it
    appr = client.post(
        f"/api/v1/admin/scholarships/{sid}/review",
        headers=headers,
        json={"decision": "APPROVE"},
    )
    assert appr.status_code == 200
    assert appr.json()["verification_status"] == "VERIFIED_IMPORT"

    # Student account deletion
    s_token, s_user = _register_and_verify(client, db, "delete@student.edu", name="Temp")
    del_resp = client.delete("/api/v1/auth/account", headers={"Authorization": f"Bearer {s_token}"})
    assert del_resp.status_code == 200
    assert db.query(User).filter(User.id == s_user.id).first() is None
