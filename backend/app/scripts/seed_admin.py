"""
Safe, idempotent administrator bootstrap CLI for ScholarAlert.

Never disables authentication/authorization and never alters existing student passwords.

Usage:
    # Check existing admin accounts (read-only)
    docker compose exec backend python -m app.scripts.seed_admin --check

    # Create/promote using SEED_ADMIN_EMAIL & SEED_ADMIN_PASSWORD from environment/.env
    docker compose exec backend python -m app.scripts.seed_admin

    # Create/promote interactively or with explicit flags (password prompted if omitted)
    docker compose exec backend python -m app.scripts.seed_admin --email admin@example.com

    # Reset password for an existing administrator account (preserves ID, role, and student data)
    docker compose exec backend python -m app.scripts.seed_admin --email admin@example.com --reset-password
"""
import argparse
import getpass
import logging
from datetime import datetime, timezone

from email_validator import EmailNotValidError, validate_email
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.core.security import generate_secure_token, hash_password
from app.db.models import AdminUser, StudentProfile, User
from app.db.session import SessionLocal

logger = logging.getLogger("scholaralert.seed_admin")

MIN_ADMIN_PASSWORD_LENGTH = 8


def _validate_new_password(password: str | None) -> str:
    if not isinstance(password, str):
        raise ValueError(f"New password must be at least {MIN_ADMIN_PASSWORD_LENGTH} characters.")
    cleaned = password.strip()
    if len(cleaned) < MIN_ADMIN_PASSWORD_LENGTH:
        raise ValueError(f"New password must be at least {MIN_ADMIN_PASSWORD_LENGTH} characters.")
    return cleaned


def _warn_if_login_incompatible_email(email: str) -> None:
    """Warn if email fails EmailStr validation used by /api/v1/auth/login (e.g., .local domains)."""
    try:
        validate_email(email, check_deliverability=False)
    except EmailNotValidError as exc:
        logger.warning(
            "Email '%s' is rejected by API LoginRequest EmailStr validation (%s). "
            "Use a standard domain (e.g., admin@scholaralert.com) to log in via /api/v1/auth/login.",
            email,
            exc,
        )


def ensure_admin(
    email: str,
    password: str | None = None,
    role: str = "SUPER_ADMIN",
    db: Session | None = None,
) -> str:
    """Create a new admin user or promote an existing user without modifying their password."""
    norm_email = email.strip().lower()
    if not norm_email or "@" not in norm_email:
        raise ValueError("A valid email address is required.")
    _warn_if_login_incompatible_email(norm_email)

    owns_session = db is None
    session = db if db is not None else SessionLocal()
    try:
        user = session.query(User).filter(User.email == norm_email).first()
        if user is None:
            cleaned_password = _validate_new_password(password)
            user = User(
                email=norm_email,
                password_hash=hash_password(cleaned_password),
                is_email_verified=True,
                is_active=True,
                consent_profile_storage=True,
                consent_email_notifications=True,
                consent_timestamp=datetime.now(timezone.utc),
                unsubscribe_token=generate_secure_token(),
            )
            session.add(user)
            session.flush()
            session.add(StudentProfile(user_id=user.id, full_name="ScholarAlert Administrator"))
            session.add(AdminUser(user_id=user.id, role=role))
            session.commit()
            return f"CREATED {role}: {norm_email}"

        if user.admin_record is not None:
            return f"ALREADY_ADMIN ({user.admin_record.role}): {norm_email}"

        # Preserve existing student account data and password untouched.
        session.add(AdminUser(user_id=user.id, role=role))
        session.commit()
        return f"PROMOTED_TO_{role} (existing password preserved): {norm_email}"
    finally:
        if owns_session:
            session.close()


def reset_admin_password(
    email: str,
    new_password: str | None,
    db: Session | None = None,
) -> str:
    """
    Reset the password for an existing administrator account using Argon2id hashing.
    Preserves account ID, admin role/permissions, and all other accounts.
    Never logs or returns the password value.
    """
    norm_email = email.strip().lower()
    if not norm_email or "@" not in norm_email:
        raise ValueError("A valid email address is required.")

    cleaned_password = _validate_new_password(new_password)

    owns_session = db is None
    session = db if db is not None else SessionLocal()
    try:
        user = session.query(User).filter(User.email == norm_email).first()
        if user is None:
            raise ValueError(f"Administrator account not found: {norm_email}")
        if user.admin_record is None:
            raise ValueError(f"Refusing to reset password: account is not an administrator ({norm_email}).")

        role = user.admin_record.role
        user.password_hash = hash_password(cleaned_password)
        session.commit()
        return f"PASSWORD_RESET ({role}): {norm_email}"
    finally:
        if owns_session:
            session.close()


def list_admins(db: Session | None = None) -> list[dict]:
    owns_session = db is None
    session = db if db is not None else SessionLocal()
    try:
        rows = session.query(AdminUser).all()
        return [
            {
                "email": row.user.email if row.user else None,
                "role": row.role,
                "is_active": row.user.is_active if row.user else False,
                "is_email_verified": row.user.is_email_verified if row.user else False,
            }
            for row in rows
        ]
    finally:
        if owns_session:
            session.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="ScholarAlert safe admin account bootstrap")
    parser.add_argument("--check", action="store_true", help="List existing admin accounts (read-only).")
    parser.add_argument(
        "--reset-password",
        action="store_true",
        help="Reset password for an existing administrator account (preserves ID, role, and student data).",
    )
    parser.add_argument("--email", help="Admin email address (defaults to SEED_ADMIN_EMAIL).")
    parser.add_argument("--password", help="Admin password (defaults to SEED_ADMIN_PASSWORD or interactive prompt).")
    parser.add_argument("--role", choices=("ADMIN", "SUPER_ADMIN"), default="SUPER_ADMIN")
    args = parser.parse_args()

    setup_logging(False)

    if args.check:
        admins = list_admins()
        if not admins:
            print("No administrator accounts found in admin_users.")
            return
        print(f"Found {len(admins)} administrator account(s):")
        for a in admins:
            print(f"  - {a['email']} | role={a['role']} | active={a['is_active']} | verified={a['is_email_verified']}")
        return

    settings = get_settings()
    email = (args.email or settings.SEED_ADMIN_EMAIL or "").strip().lower()
    if not email:
        raise SystemExit("ERROR: Provide --email or set SEED_ADMIN_EMAIL in .env.")

    if args.reset_password:
        if args.password is None:
            password = getpass.getpass(
                f"Enter new password for admin {email} (min {MIN_ADMIN_PASSWORD_LENGTH} chars): "
            )
        else:
            password = args.password
        try:
            outcome = reset_admin_password(email=email, new_password=password)
        except ValueError as exc:
            raise SystemExit(f"ERROR: {exc}") from None
        print(outcome)
        return

    password = args.password if args.password is not None else settings.SEED_ADMIN_PASSWORD
    if not password:
        # Check if user already exists before prompting for password
        db = SessionLocal()
        try:
            exists = db.query(User).filter(User.email == email).first() is not None
        finally:
            db.close()
        if not exists:
            password = getpass.getpass(
                f"Enter password for new admin {email} (min {MIN_ADMIN_PASSWORD_LENGTH} chars): "
            )

    try:
        outcome = ensure_admin(email=email, password=password, role=args.role)
    except ValueError as exc:
        raise SystemExit(f"ERROR: {exc}") from None
    print(outcome)


if __name__ == "__main__":
    main()
