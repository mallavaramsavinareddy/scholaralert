"""
Safe one-time migration script to re-encrypt legacy student_profiles.annual_family_income_encrypted
values from the old derived key (explicitly supplied via LEGACY_FIELD_ENCRYPTION_SECRET_KEY)
to the dedicated FIELD_ENCRYPTION_KEY.

Usage:
    # Preview only (no DB writes):
    LEGACY_FIELD_ENCRYPTION_SECRET_KEY="<old SECRET_KEY>" FIELD_ENCRYPTION_KEY="<new Fernet key>" \
        python -m scripts.migrate_encryption_key --dry-run

    # Apply migration:
    LEGACY_FIELD_ENCRYPTION_SECRET_KEY="<old SECRET_KEY>" FIELD_ENCRYPTION_KEY="<new Fernet key>" \
        python -m scripts.migrate_encryption_key
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.core.crypto import decrypt_value, encrypt_value, needs_key_migration
from app.db.models import StudentProfile
from app.db.session import SessionLocal


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate legacy encrypted profile fields to dedicated FIELD_ENCRYPTION_KEY.")
    parser.add_argument("--dry-run", action="store_true", help="Report rows needing migration without modifying DB.")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.FIELD_ENCRYPTION_KEY.strip():
        raise SystemExit("ERROR: FIELD_ENCRYPTION_KEY must be explicitly set.")
    if not settings.LEGACY_FIELD_ENCRYPTION_SECRET_KEY.strip():
        raise SystemExit("ERROR: LEGACY_FIELD_ENCRYPTION_SECRET_KEY must be explicitly set.")

    db = SessionLocal()
    try:
        profiles = db.query(StudentProfile).filter(StudentProfile.annual_family_income_encrypted.isnot(None)).all()
        migrated = 0
        already_ok = 0
        unreadable = 0
        for p in profiles:
            tok = p.annual_family_income_encrypted
            if needs_key_migration(tok):
                plaintext = decrypt_value(tok)
                if plaintext is None:
                    unreadable += 1
                    continue
                if not args.dry_run:
                    p.annual_family_income_encrypted = encrypt_value(plaintext)
                migrated += 1
            elif decrypt_value(tok) is not None:
                already_ok += 1
            else:
                unreadable += 1

        if not args.dry_run and migrated > 0:
            db.commit()
        print(
            f"Migration {'(DRY RUN) ' if args.dry_run else ''}complete: "
            f"migrated={migrated}, already_primary={already_ok}, unreadable={unreadable}"
        )
        if unreadable > 0:
            raise SystemExit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
