from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core.config import get_settings
from app.core.rate_limit import otp_limiter
from app.core.security import hash_password
from app.core.url_security import UnsafeURLError, _check_connected_peer_ip
from app.db.models import (
    EmailNotification,
    Scholarship,
    ScholarshipEligibilityRule,
    ScholarshipSource,
    StudentProfile,
    StudentScholarshipMatch,
    User,
)
from app.schemas import AdminScholarshipUpdate
from app.services.email import send_match_email
from app.services.matcher import evaluate_rule, sync_rules_from_scholarship
from app.services.monitor import sync_single_source


# ============================================================
# 1. HTTP Security Headers
# ============================================================

def test_security_headers_on_api_and_docs(client):
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in resp.headers["content-security-policy"]
    assert "strict-transport-security" not in resp.headers  # dev HTTP only

    docs_resp = client.get("/docs")
    assert docs_resp.status_code == 200
    assert "cdn.jsdelivr.net" in docs_resp.headers["content-security-policy"]


def test_hsts_only_in_production_https(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "p" * 48)
    monkeypatch.setenv("FIELD_ENCRYPTION_KEY", Fernet.generate_key().decode("utf-8"))
    get_settings.cache_clear()
    try:
        from fastapi.testclient import TestClient
        from app.main import create_app

        app = create_app()
        with TestClient(app) as c:
            http_resp = c.get("/api/v1/health")
            assert "strict-transport-security" not in http_resp.headers

            https_resp = c.get("/api/v1/health", headers={"x-forwarded-proto": "https"})
            assert "max-age=31536000" in https_resp.headers.get("strict-transport-security", "")
    finally:
        monkeypatch.setenv("APP_ENV", "development")
        get_settings.cache_clear()


# ============================================================
# 2. Login & Registration Rate Limiting
# ============================================================

def test_login_rate_limiting_and_lockout(client, db):
    otp_limiter.reset_all()
    user = User(
        email="ratelimit@student.edu",
        password_hash=hash_password("RightPassword123!"),
        is_email_verified=True,
        consent_profile_storage=True,
        unsubscribe_token="tok-rl-1234567890",
    )
    db.add(user)
    db.commit()

    # 4 failed attempts return 401; 5th triggers 429 lockout
    for _ in range(4):
        r = client.post("/api/v1/auth/login", json={"email": "ratelimit@student.edu", "password": "wrong"})
        assert r.status_code == 401
    fifth = client.post("/api/v1/auth/login", json={"email": "ratelimit@student.edu", "password": "wrong"})
    assert fifth.status_code == 429
    assert "Retry-After" in fifth.headers

    # Even valid password is blocked during lockout
    blocked = client.post("/api/v1/auth/login", json={"email": "ratelimit@student.edu", "password": "RightPassword123!"})
    assert blocked.status_code == 429


def test_registration_rate_limiting_per_email(client):
    otp_limiter.reset_all()
    payload = {
        "full_name": "Spam Bot",
        "email": "spam@student.edu",
        "password": "StrongPassword123!",
        "consent_profile_storage": True,
    }
    statuses = [client.post("/api/v1/auth/register", json=payload).status_code for _ in range(4)]
    assert statuses[-1] == 429


# ============================================================
# 3. SSRF Connected Peer-IP Check
# ============================================================

def test_connected_peer_ip_blocks_private_rebinding():
    fake_resp = MagicMock()
    fake_sock = MagicMock()
    fake_sock.getpeername.return_value = ("169.254.169.254", 80)
    fake_resp.raw._connection.sock = fake_sock

    with pytest.raises(UnsafeURLError, match="rebinding"):
        _check_connected_peer_ip(fake_resp)


# ============================================================
# 4. DRY_RUN Does Not Block Future Real Brevo Notifications
# ============================================================

def test_dry_run_upgraded_to_sent_when_brevo_configured(db, monkeypatch):
    user = User(
        email="brevo-upgrade@student.edu",
        password_hash=hash_password("StrongPassword123!"),
        is_email_verified=True,
        consent_profile_storage=True,
        consent_email_notifications=True,
        unsubscribe_token="tok-upgrade-123456",
    )
    db.add(user)
    db.flush()
    db.add(
        StudentProfile(
            user_id=user.id,
            full_name="Upgrade Student",
            course="B.Tech",
            cgpa_or_percentage=9.0,
            score_type="CGPA",
            domicile_state="Telangana",
        )
    )
    src = ScholarshipSource(
        name="Upgrade Fixture Source",
        official_url="https://example.org/fixtures",
        adapter_type="test_fixture",
        retrieval_method="TEST_FIXTURE",
        access_status="ACTIVE",
        verification_status="TEST_SOURCE",
        is_enabled=False,
        config_json={
            "fixtures": [
                {
                    "source_identifier": "upg-001",
                    "scholarship_name": "Upgrade Test Scholarship",
                    "minimum_cgpa": 8.0,
                    "eligible_courses": ["B.Tech"],
                    "application_deadline": (date.today() + timedelta(days=15)).isoformat(),
                    "official_source_url": "https://example.org/fixtures/upg-001",
                }
            ]
        },
    )
    db.add(src)
    db.commit()

    # Phase A: DRY_RUN mode — row created as DRY_RUN, notified_for_hash MUST remain None
    monkeypatch.setenv("BREVO_API_KEY", "")
    get_settings.cache_clear()
    sync_single_source(db, src)
    match = db.query(StudentScholarshipMatch).filter(StudentScholarshipMatch.user_id == user.id).first()
    assert match is not None
    assert match.notified_for_hash is None
    notif = db.query(EmailNotification).filter(EmailNotification.user_id == user.id).first()
    assert notif.status == "DRY_RUN"

    # Re-running in DRY_RUN must NOT create duplicate DRY_RUN rows
    sch = db.query(Scholarship).filter(Scholarship.source_identifier == "upg-001").first()
    assert send_match_email(db, user, sch, match.status, match.rule_evaluations) is None

    # Phase B: Real Brevo enabled — upgrades existing DRY_RUN record to SENT
    monkeypatch.setenv("BREVO_API_KEY", "fake-live-key")
    monkeypatch.setenv("BREVO_SENDER_EMAIL", "alerts@scholaralert.org")
    get_settings.cache_clear()
    fake_brevo_resp = MagicMock()
    fake_brevo_resp.status_code = 201
    fake_brevo_resp.content = b'{"messageId": "<upgraded-1@brevo>"}'
    fake_brevo_resp.json.return_value = {"messageId": "<upgraded-1@brevo>"}
    try:
        with patch("app.services.email.requests.post", return_value=fake_brevo_resp) as mock_post:
            upgraded = send_match_email(db, user, sch, match.status, match.rule_evaluations)
            assert upgraded is not None
            assert upgraded.status == "SENT"
            assert upgraded.attempts == 2
            mock_post.assert_called_once()

            # Once SENT, subsequent calls MUST be strictly deduplicated
            dup = send_match_email(db, user, sch, match.status, match.rule_evaluations)
            assert dup is None
            assert mock_post.call_count == 1
    finally:
        monkeypatch.setenv("BREVO_API_KEY", "")
        get_settings.cache_clear()


# ============================================================
# 5. Eligibility Rule Synchronization Preserves Custom Admin Rules
# ============================================================

def test_sync_rules_preserves_custom_admin_rules(db):
    src = db.query(ScholarshipSource).first()
    sch = Scholarship(
        source_id=src.id,
        source_identifier="custom-rule-001",
        scholarship_name="Custom Rule Scholarship",
        minimum_cgpa=7.5,
        eligible_courses=["B.Tech"],
        official_source_url="https://scholarships.gov.in/",
        retrieval_method="MANUAL_IMPORT",
        verification_status="VERIFIED_IMPORT",
        content_hash="abc123",
    )
    db.add(sch)
    db.flush()

    # Initial auto-sync creates auto-generated rules
    sync_rules_from_scholarship(db, sch, verified=True)
    # Add a custom admin rule for an extra field AND a custom override on minimum_cgpa
    custom_extra = ScholarshipEligibilityRule(
        scholarship_id=sch.id,
        field_name="first_gen_student",
        operator="EQ",
        expected_value="true",
        label="First-generation college student",
        is_mandatory=True,
        is_verified=True,
        is_auto_generated=False,
    )
    custom_override = ScholarshipEligibilityRule(
        scholarship_id=sch.id,
        field_name="minimum_cgpa",
        operator="GTE",
        expected_value=8.2,
        label="Admin verified minimum CGPA >= 8.2",
        is_mandatory=True,
        is_verified=True,
        is_auto_generated=False,
    )
    db.add_all([custom_extra, custom_override])
    db.commit()

    # Re-sync after structured field update
    sch.eligible_courses = ["B.Tech", "M.Tech"]
    sync_rules_from_scholarship(db, sch, verified=True)
    db.commit()

    rules = db.query(ScholarshipEligibilityRule).filter(ScholarshipEligibilityRule.scholarship_id == sch.id).all()
    custom_kept = [r for r in rules if not r.is_auto_generated]
    assert {r.field_name for r in custom_kept} == {"first_gen_student", "minimum_cgpa"}

    # Auto-sync must NOT create a conflicting second rule for minimum_cgpa
    cgpa_rules = [r for r in rules if r.field_name == "minimum_cgpa"]
    assert len(cgpa_rules) == 1
    assert cgpa_rules[0].expected_value == 8.2

    # Course auto-rule updated cleanly
    course_rules = [r for r in rules if r.field_name == "course"]
    assert len(course_rules) == 1
    assert course_rules[0].expected_value == ["B.Tech", "M.Tech"]
    assert course_rules[0].is_auto_generated is True


# ============================================================
# 6. CGPA Conversion Transparency
# ============================================================

def test_percentage_to_cgpa_transparency():
    rule = ScholarshipEligibilityRule(
        field_name="minimum_cgpa",
        operator="GTE",
        expected_value=8.0,
        label="Minimum CGPA >= 8.0",
        is_mandatory=True,
        is_verified=True,
    )

    # No explicit conversion factor -> NEEDS_VERIFICATION with clear disclosure
    p_pct = StudentProfile(
        user_id="u1",
        full_name="Pct Student",
        cgpa_or_percentage=85.0,
        score_type="PERCENTAGE",
    )
    res_no_factor = evaluate_rule(rule, p_pct, None)
    assert res_no_factor["status"] == "NEEDS_VERIFICATION"
    assert "9.5" in res_no_factor["reason"]
    assert "not universal" in res_no_factor["reason"]

    # Explicit student-provided conversion factor -> deterministic check with disclosure
    p_with_factor = StudentProfile(
        user_id="u2",
        full_name="Factor Student",
        cgpa_or_percentage=85.0,
        score_type="PERCENTAGE",
        other_eligibility_details={"cgpa_conversion_factor": 10.0},
    )
    res_factor = evaluate_rule(rule, p_with_factor, None)
    assert res_factor["status"] == "PASSED"
    assert "10.0" in res_factor["reason"]

    # Unknown grading scale -> NEEDS_VERIFICATION
    p_unknown = StudentProfile(
        user_id="u3",
        full_name="Unknown Scale",
        cgpa_or_percentage=3.7,
        score_type="GPA_4",
    )
    res_unknown = evaluate_rule(rule, p_unknown, None)
    assert res_unknown["status"] == "NEEDS_VERIFICATION"
    assert "GPA_4" in res_unknown["reason"]


# ============================================================
# 7. AdminScholarshipUpdate.verification_status Validation
# ============================================================

def test_admin_update_verification_status_validation():
    for valid in ("VERIFIED_IMPORT", "PENDING_REVIEW", "LIVE_OFFICIAL", "TEST_FIXTURE", "REJECTED", None):
        model = AdminScholarshipUpdate(verification_status=valid)
        assert model.verification_status == valid

    for bad in ("OFFICIAL", "APPROVED", "INVALID_STATUS", ""):
        with pytest.raises(ValidationError):
            AdminScholarshipUpdate(verification_status=bad)
