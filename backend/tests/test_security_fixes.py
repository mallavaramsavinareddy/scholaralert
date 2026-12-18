import base64
import hashlib
import io
import socket
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from cryptography.fernet import Fernet

from app.adapters.nsp import NSPAdapter
from app.adapters.rss import RSSAdapter
from app.adapters.telangana_epass import TelanganaEPASSAdapter
from app.core.config import DEV_DEFAULT_SECRET_KEY, Settings, get_settings
from app.core.crypto import decrypt_value, encrypt_value, needs_key_migration
from app.core.rate_limit import otp_limiter
from app.core.security import hash_token
from app.core.url_security import (
    ResponseTooLargeError,
    UnsafeURLError,
    assert_safe_fetch_target,
    safe_http_get,
    validate_public_http_url,
)
from app.db.models import AdminUser, EmailVerification, ScholarshipSource, User


# ============================================================
# TASK 1: Production Secret Validation
# ============================================================

def test_production_rejects_default_secret_key():
    s = Settings(
        APP_ENV="production",
        SECRET_KEY=DEV_DEFAULT_SECRET_KEY,
        FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode("utf-8"),
    )
    with pytest.raises(ValueError, match="SECRET_KEY"):
        s.validate_security_settings()


def test_production_rejects_placeholder_and_short_secret_key():
    fk = Fernet.generate_key().decode("utf-8")
    for bad in ("replace-with-a-64-char-random-hex-secret", "too-short-secret"):
        s = Settings(APP_ENV="production", SECRET_KEY=bad, FIELD_ENCRYPTION_KEY=fk)
        with pytest.raises(ValueError, match="SECRET_KEY"):
            s.validate_security_settings()


def test_production_rejects_missing_or_invalid_encryption_key():
    sk = "a" * 48
    for bad in ("", "not-a-fernet-key", "replace-with-a-valid-fernet-base64-key"):
        s = Settings(APP_ENV="production", SECRET_KEY=sk, FIELD_ENCRYPTION_KEY=bad)
        with pytest.raises(ValueError, match="FIELD_ENCRYPTION_KEY"):
            s.validate_security_settings()


def test_production_rejects_same_secret_and_encryption_key():
    fk = Fernet.generate_key().decode("utf-8")
    s = Settings(APP_ENV="production", SECRET_KEY=fk, FIELD_ENCRYPTION_KEY=fk)
    with pytest.raises(ValueError, match="independent"):
        s.validate_security_settings()


def test_production_accepts_valid_independent_keys_and_dev_stays_working():
    prod = Settings(
        APP_ENV="production",
        SECRET_KEY="s" * 48,
        FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode("utf-8"),
    )
    prod.validate_security_settings()

    dev = Settings(APP_ENV="development", SECRET_KEY=DEV_DEFAULT_SECRET_KEY, FIELD_ENCRYPTION_KEY="")
    dev.validate_security_settings()


# ============================================================
# TASK 2: Encryption Key Separation & Legacy Migration Support
# ============================================================

def test_encryption_independent_of_secret_key(monkeypatch):
    dedicated = Fernet.generate_key().decode("utf-8")
    monkeypatch.setenv("FIELD_ENCRYPTION_KEY", dedicated)
    monkeypatch.setenv("SECRET_KEY", "first-jwt-secret-" + "x" * 32)
    monkeypatch.setenv("LEGACY_FIELD_ENCRYPTION_SECRET_KEY", "")
    get_settings.cache_clear()

    token = encrypt_value("250000.00")
    assert token is not None
    assert "250000" not in token
    assert decrypt_value(token) == "250000.00"

    # Rotating SECRET_KEY must NOT break decrypting values encrypted with dedicated key
    monkeypatch.setenv("SECRET_KEY", "rotated-jwt-secret-" + "y" * 32)
    get_settings.cache_clear()
    assert decrypt_value(token) == "250000.00"
    assert needs_key_migration(token) is False


def test_legacy_derived_ciphertext_requires_explicit_opt_in(monkeypatch):
    old_secret = "legacy-secret-key-before-separation"
    legacy_fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(old_secret.encode("utf-8")).digest()))
    legacy_token = legacy_fernet.encrypt(b"175000.00").decode("utf-8")

    monkeypatch.setenv("FIELD_ENCRYPTION_KEY", Fernet.generate_key().decode("utf-8"))
    monkeypatch.setenv("SECRET_KEY", old_secret)
    monkeypatch.setenv("LEGACY_FIELD_ENCRYPTION_SECRET_KEY", "")
    get_settings.cache_clear()

    # Must NOT silently fall back to SECRET_KEY
    assert decrypt_value(legacy_token) is None
    assert needs_key_migration(legacy_token) is False

    # With explicit LEGACY_FIELD_ENCRYPTION_SECRET_KEY, migration reads & re-encrypts cleanly
    monkeypatch.setenv("LEGACY_FIELD_ENCRYPTION_SECRET_KEY", old_secret)
    get_settings.cache_clear()
    assert needs_key_migration(legacy_token) is True
    plaintext = decrypt_value(legacy_token)
    assert plaintext == "175000.00"
    migrated = encrypt_value(plaintext)
    assert needs_key_migration(migrated) is False


# ============================================================
# TASK 3: OTP Brute-Force & Lockout Protection
# ============================================================

def test_otp_lockout_and_no_resend_bypass_and_no_enumeration(client, db):
    # Register a user
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "OTP Student",
            "email": "otp@student.edu",
            "password": "StrongPassword123!",
            "consent_profile_storage": True,
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    user = db.query(User).filter(User.email == "otp@student.edu").first()
    ev = db.query(EmailVerification).filter(EmailVerification.user_id == user.id).first()
    ev.otp_hash = hash_token("654321")
    db.commit()

    # Unregistered email produces identical 400 error (no user enumeration)
    unreg = client.post("/api/v1/auth/verify-email", json={"email": "nobody@student.edu", "otp": "000000"})
    wrong1 = client.post("/api/v1/auth/verify-email", json={"email": "otp@student.edu", "otp": "000000"})
    assert unreg.status_code == 400
    assert wrong1.status_code == 400
    assert unreg.json()["detail"] == wrong1.json()["detail"]

    # Repeated failures trigger 429 lockout with Retry-After
    for _ in range(3):
        r = client.post("/api/v1/auth/verify-email", json={"email": "otp@student.edu", "otp": "111111"})
        assert r.status_code == 400
    locked = client.post("/api/v1/auth/verify-email", json={"email": "otp@student.edu", "otp": "222222"})
    assert locked.status_code == 429
    assert "Retry-After" in locked.headers

    # Resend CANNOT bypass lockout
    resend = client.post("/api/v1/auth/resend-verification", headers={"Authorization": f"Bearer {token}"})
    assert resend.status_code == 429

    # Even submitting the right OTP while locked is rejected
    during_lock = client.post("/api/v1/auth/verify-email", json={"email": "otp@student.edu", "otp": "654321"})
    assert during_lock.status_code == 429


def test_otp_success_clears_failures_and_verifies(client, db):
    client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Valid OTP User",
            "email": "validotp@student.edu",
            "password": "StrongPassword123!",
            "consent_profile_storage": True,
        },
    )
    user = db.query(User).filter(User.email == "validotp@student.edu").first()
    ev = db.query(EmailVerification).filter(EmailVerification.user_id == user.id).first()
    ev.otp_hash = hash_token("246810")
    db.commit()

    # Two wrong attempts, then correct OTP succeeds
    assert client.post("/api/v1/auth/verify-email", json={"email": "validotp@student.edu", "otp": "000001"}).status_code == 400
    assert client.post("/api/v1/auth/verify-email", json={"email": "validotp@student.edu", "otp": "000002"}).status_code == 400
    ok = client.post("/api/v1/auth/verify-email", json={"email": "validotp@student.edu", "otp": "246810"})
    assert ok.status_code == 200
    db.refresh(user)
    assert user.is_email_verified is True


# ============================================================
# TASK 4: URL Validation & SSRF Protection
# ============================================================

@pytest.mark.parametrize(
    "bad_url",
    [
        "javascript:alert(1)",
        "JAVASCRIPT:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "file:///etc/passwd",
        "ftp://example.com/file",
        "https://user:pass@example.com/",
        "not-a-url",
        "",
    ],
)
def test_url_validator_rejects_dangerous_schemes(bad_url):
    with pytest.raises(UnsafeURLError):
        validate_public_http_url(bad_url)


@pytest.mark.parametrize(
    "ssrf_url",
    [
        "http://localhost:8000/admin",
        "http://127.0.0.1/secret",
        "http://[::1]/secret",
        "http://[::ffff:127.0.0.1]/secret",
        "http://10.0.0.1/internal",
        "http://192.168.1.10/router",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
    ],
)
def test_ssrf_guard_blocks_internal_and_metadata_targets(ssrf_url):
    with pytest.raises(UnsafeURLError):
        assert_safe_fetch_target(ssrf_url)


def test_ssrf_guard_blocks_dns_resolving_to_private_ip():
    fake_dns = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", 443))]
    with patch("app.core.url_security.socket.getaddrinfo", return_value=fake_dns):
        with pytest.raises(UnsafeURLError, match="disallowed IP"):
            assert_safe_fetch_target("https://evil.example.org/feed.xml")


def test_safe_http_get_blocks_redirect_to_metadata_and_oversized_response():
    public_dns = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    redirect_resp = MagicMock()
    redirect_resp.status_code = 302
    redirect_resp.headers = {"Location": "http://169.254.169.254/latest/meta-data/"}
    redirect_resp.__enter__.return_value = redirect_resp
    redirect_resp.__exit__.return_value = False

    with patch("app.core.url_security.socket.getaddrinfo", return_value=public_dns):
        with patch("app.core.url_security.requests.get", return_value=redirect_resp):
            with pytest.raises(UnsafeURLError):
                safe_http_get("https://public.example.org/start")

    big_resp = MagicMock()
    big_resp.status_code = 200
    big_resp.headers = {"Content-Length": "99999999"}
    big_resp.__enter__.return_value = big_resp
    big_resp.__exit__.return_value = False

    with patch("app.core.url_security.socket.getaddrinfo", return_value=public_dns):
        with patch("app.core.url_security.requests.get", return_value=big_resp):
            with pytest.raises(ResponseTooLargeError):
                safe_http_get("https://public.example.org/huge", max_bytes=1024)


def test_adapters_filter_dangerous_scraped_and_rss_links():
    html = '<a href="javascript:alert(1)">Scholarship Fake Notice</a><a href="https://scholarships.gov.in/valid">Central Scholarship Scheme</a>'
    nsp_items = NSPAdapter("NSP", "https://scholarships.gov.in/All-Scholarships").extract_information([html])
    assert len(nsp_items) == 1
    assert nsp_items[0]["url"].startswith("https://")

    epass_items = TelanganaEPASSAdapter("ePASS", "https://telanganaepass.cgg.gov.in/").extract_information([html])
    assert all(i["url"].startswith("https://") for i in epass_items)

    rss_entries = [
        {"title": "Bad", "link": "javascript:alert(1)", "summary": "x"},
        {"title": "Good", "link": "https://example.org/sch", "summary": "ok"},
    ]
    rss_items = RSSAdapter("Feed", "https://example.org/feed.xml").extract_information(rss_entries)
    assert len(rss_items) == 1
    assert rss_items[0]["link"] == "https://example.org/sch"


def test_admin_create_rejects_javascript_url(client, db):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Sec Admin",
            "email": "secadmin@scholaralert.org",
            "password": "StrongPassword123!",
            "consent_profile_storage": True,
        },
    )
    user = db.query(User).filter(User.email == "secadmin@scholaralert.org").first()
    db.add(AdminUser(user_id=user.id, role="SUPER_ADMIN"))
    db.commit()
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    src = db.query(ScholarshipSource).first()

    bad = client.post(
        "/api/v1/admin/scholarships",
        headers=headers,
        json={
            "source_id": src.id,
            "source_identifier": "xss-001",
            "scholarship_name": "Bad URL Test",
            "official_source_url": "javascript:alert(1)",
            "verification_status": "PENDING_REVIEW",
        },
    )
    assert bad.status_code == 422


# ============================================================
# TASK 5: PDF Magic-Byte, Structure & Size Validation
# ============================================================

def _admin_headers_and_source(client, db):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "PDF Admin",
            "email": "pdfadmin@scholaralert.org",
            "password": "StrongPassword123!",
            "consent_profile_storage": True,
        },
    )
    user = db.query(User).filter(User.email == "pdfadmin@scholaralert.org").first()
    db.add(AdminUser(user_id=user.id, role="SUPER_ADMIN"))
    db.commit()
    src = db.query(ScholarshipSource).first()
    return {"Authorization": f"Bearer {reg.json()['access_token']}"}, src


def _make_valid_pdf_bytes() -> bytes:
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Minimum CGPA: 8.0\nAnnual family income limit: Rs. 2,50,000\nLast date: 31-03-2027")
    data = doc.tobytes()
    doc.close()
    return data


def test_pdf_upload_accepts_valid_pdf(client, db):
    headers, src = _admin_headers_and_source(client, db)
    pdf_bytes = _make_valid_pdf_bytes()
    resp = client.post(
        "/api/v1/admin/scholarships/upload-pdf",
        headers=headers,
        data={
            "source_id": src.id,
            "scholarship_name": "Valid PDF Circular",
            "official_source_url": "https://scholarships.gov.in/circular.pdf",
        },
        files={"file": ("../evil/circular.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["verification_status"] == "PENDING_REVIEW"


def test_pdf_upload_rejects_renamed_non_pdf_and_malformed_and_oversized(client, db):
    headers, src = _admin_headers_and_source(client, db)
    base_data = {
        "source_id": src.id,
        "scholarship_name": "Test PDF Validation",
        "official_source_url": "https://scholarships.gov.in/circular.pdf",
    }

    # Renamed HTML disguised as .pdf with application/pdf MIME
    fake = client.post(
        "/api/v1/admin/scholarships/upload-pdf",
        headers=headers,
        data=base_data,
        files={"file": ("fake.pdf", io.BytesIO(b"<html><script>alert(1)</script></html>"), "application/pdf")},
    )
    assert fake.status_code == 400
    assert "%PDF-" in fake.json()["detail"]

    # Header present but malformed (no %%EOF)
    malformed = client.post(
        "/api/v1/admin/scholarships/upload-pdf",
        headers=headers,
        data=base_data,
        files={"file": ("broken.pdf", io.BytesIO(b"%PDF-1.7\ngarbage-without-eof"), "application/pdf")},
    )
    assert malformed.status_code == 400

    # Oversized (> 15 MB)
    oversized_bytes = b"%PDF-1.4\n" + (b"0" * (15 * 1024 * 1024 + 10)) + b"\n%%EOF"
    big = client.post(
        "/api/v1/admin/scholarships/upload-pdf",
        headers=headers,
        data=base_data,
        files={"file": ("huge.pdf", io.BytesIO(oversized_bytes), "application/pdf")},
    )
    assert big.status_code == 400
    assert "15 MB" in big.json()["detail"]

    # Dangerous official_source_url rejected
    bad_url = client.post(
        "/api/v1/admin/scholarships/upload-pdf",
        headers=headers,
        data={**base_data, "official_source_url": "javascript:alert(1)"},
        files={"file": ("ok.pdf", io.BytesIO(_make_valid_pdf_bytes()), "application/pdf")},
    )
    assert bad_url.status_code == 400
