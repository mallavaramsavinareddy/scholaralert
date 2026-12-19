import sys

import pytest

from app.core.security import hash_password, verify_password
from app.db.models import AdminUser, StudentProfile, User
from app.scripts import seed_admin
from app.scripts.seed_admin import ensure_admin, reset_admin_password


def _seed_student(db, email="student@scholaralert.local", password="StudentPassword!1"):
    user = User(
        email=email,
        password_hash=hash_password(password),
        is_email_verified=True,
        is_active=True,
        consent_profile_storage=True,
        consent_email_notifications=True,
        unsubscribe_token=f"unsub-{email}",
    )
    db.add(user)
    db.flush()
    db.add(StudentProfile(user_id=user.id, full_name="Existing Student"))
    db.commit()
    db.refresh(user)
    return user


def test_reset_admin_password_preserves_id_role_and_student_accounts(db):
    created = ensure_admin("admin@scholaralert.local", "OldPassword123!", role="SUPER_ADMIN", db=db)
    assert created == "CREATED SUPER_ADMIN: admin@scholaralert.local"
    student = _seed_student(db)

    admin = db.query(User).filter(User.email == "admin@scholaralert.local").first()
    orig_user_id = admin.id
    orig_admin_record_id = admin.admin_record.id
    orig_role = admin.admin_record.role
    orig_student_hash = student.password_hash

    new_pw = "NewPassword123!"
    outcome = reset_admin_password("ADMIN@ScholarAlert.local", new_pw, db=db)
    assert outcome == "PASSWORD_RESET (SUPER_ADMIN): admin@scholaralert.local"
    assert new_pw not in outcome

    db.refresh(admin)
    db.refresh(student)
    assert admin.id == orig_user_id
    assert admin.admin_record.id == orig_admin_record_id
    assert admin.admin_record.role == orig_role == "SUPER_ADMIN"
    assert admin.password_hash.startswith("$argon2id$")
    assert verify_password(new_pw, admin.password_hash) is True
    assert verify_password("OldPassword123!", admin.password_hash) is False
    assert db.query(AdminUser).count() == 1
    assert student.password_hash == orig_student_hash
    assert student.admin_record is None


@pytest.mark.parametrize("bad_password", ["", "   ", "short7", "   abc  ", None])
def test_reset_admin_password_rejects_invalid_passwords(db, bad_password):
    ensure_admin("admin@scholaralert.local", "OldPassword123!", role="SUPER_ADMIN", db=db)
    admin = db.query(User).filter(User.email == "admin@scholaralert.local").first()
    orig_hash = admin.password_hash

    with pytest.raises(ValueError) as exc_info:
        reset_admin_password("admin@scholaralert.local", bad_password, db=db)

    assert "at least 8 characters" in str(exc_info.value)
    if bad_password and bad_password.strip():
        assert bad_password not in str(exc_info.value)

    db.refresh(admin)
    assert admin.password_hash == orig_hash
    assert verify_password("OldPassword123!", admin.password_hash) is True


def test_reset_admin_password_refuses_non_admin_and_missing_account(db):
    student = _seed_student(db, email="regular@scholaralert.local", password="StudentPassword!1")
    orig_student_hash = student.password_hash

    with pytest.raises(ValueError, match="not an administrator"):
        reset_admin_password("regular@scholaralert.local", "NewPassword123!", db=db)

    db.refresh(student)
    assert student.password_hash == orig_student_hash
    assert student.admin_record is None

    with pytest.raises(ValueError, match="not found"):
        reset_admin_password("missing@scholaralert.local", "NewPassword123!", db=db)

    assert db.query(User).filter(User.email == "missing@scholaralert.local").first() is None
    assert db.query(AdminUser).count() == 0


def test_cli_reset_password_check_and_default_idempotency(db, client, monkeypatch, capsys):
    # Route seed_admin CLI sessions to the isolated pytest SQLite session without closing it
    class _SessionProxy:
        def __getattr__(self, name):
            return getattr(db, name)

        def close(self):
            pass

    monkeypatch.setattr(seed_admin, "SessionLocal", lambda: _SessionProxy())
    # Use a standard non-.local domain because LoginRequest validates email via EmailStr
    cli_email = "admin@example.com"
    ensure_admin(cli_email, "OldPassword123!", role="SUPER_ADMIN", db=db)

    # Default run without --reset-password still refuses to overwrite password
    monkeypatch.setattr(
        sys,
        "argv",
        ["seed_admin", "--email", cli_email, "--password", "IgnoredPass123!"],
    )
    seed_admin.main()
    out = capsys.readouterr().out
    assert f"ALREADY_ADMIN (SUPER_ADMIN): {cli_email}" in out
    assert "IgnoredPass123!" not in out

    # Invalid password via --reset-password exits non-zero without printing password
    monkeypatch.setattr(
        sys,
        "argv",
        ["seed_admin", "--email", cli_email, "--password", "tiny", "--reset-password"],
    )
    with pytest.raises(SystemExit) as exc_info:
        seed_admin.main()
    assert "ERROR:" in str(exc_info.value)
    assert "tiny" not in str(exc_info.value)

    # Valid --reset-password succeeds and never prints password
    monkeypatch.setattr(
        sys,
        "argv",
        ["seed_admin", "--email", cli_email, "--password", "NewPassword123!", "--reset-password"],
    )
    seed_admin.main()
    out = capsys.readouterr().out
    assert f"PASSWORD_RESET (SUPER_ADMIN): {cli_email}" in out
    assert "NewPassword123!" not in out

    # --check still works read-only
    monkeypatch.setattr(sys, "argv", ["seed_admin", "--check"])
    seed_admin.main()
    check_out = capsys.readouterr().out
    assert "Found 1 administrator account(s):" in check_out
    assert cli_email in check_out
    assert "SUPER_ADMIN" in check_out

    # Old password fails login, new password succeeds with SUPER_ADMIN role
    bad_login = client.post(
        "/api/v1/auth/login",
        json={"email": cli_email, "password": "OldPassword123!"},
    )
    assert bad_login.status_code == 401

    good_login = client.post(
        "/api/v1/auth/login",
        json={"email": cli_email, "password": "NewPassword123!"},
    )
    assert good_login.status_code == 200
    body = good_login.json()
    assert body["user"]["is_admin"] is True
    assert body["user"]["admin_role"] == "SUPER_ADMIN"
