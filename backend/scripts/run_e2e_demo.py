"""
Standalone end-to-end demonstration script for ScholarAlert.

Demonstrates all 12 steps using a clearly labeled TEST_FIXTURE source and
the configured email backend (BREVO if BREVO_API_KEY is set, otherwise honest DRY_RUN).

Usage:
    cd backend
    python -m scripts.run_e2e_demo
"""
from datetime import date, timedelta
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.crypto import encrypt_float
from app.core.security import generate_secure_token, hash_password
from app.db.base import Base
from app.db.models import EmailNotification, ScholarshipChangeHistory, ScholarshipSource, StudentProfile, User
from app.db.session import SessionLocal, engine
from app.services.monitor import sync_single_source
from app.services.seed import seed_initial_sources


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_initial_sources(db)

        email = "demo.student@scholaralert.local"
        user = db.query(User).filter(User.email == email).first()
        if not user:
            user = User(
                email=email,
                password_hash=hash_password("DemoPass!2026"),
                is_email_verified=True,
                consent_profile_storage=True,
                consent_email_notifications=True,
                unsubscribe_token=generate_secure_token(),
            )
            db.add(user)
            db.flush()
            db.add(
                StudentProfile(
                    user_id=user.id,
                    full_name="Demo Student",
                    state="Telangana",
                    district="Hyderabad",
                    education_level="Undergraduate",
                    course="B.Tech",
                    branch="CSE",
                    academic_year="3rd Year",
                    cgpa_or_percentage=9.1,
                    score_type="CGPA",
                    annual_family_income_encrypted=encrypt_float(200000),
                    domicile_state="Telangana",
                    category="OBC",
                )
            )
            db.commit()
        print(f"[1-2] Sample verified student ready: {email}")

        src_name = "E2E Demo Test Fixture Source"
        src = db.query(ScholarshipSource).filter(ScholarshipSource.name == src_name).first()
        d1 = (date.today() + timedelta(days=14)).isoformat()
        d2 = (date.today() + timedelta(days=28)).isoformat()
        fixture = {
            "source_identifier": "demo-fixture-001",
            "scholarship_name": "ABC Engineering Merit Scholarship (TEST FIXTURE)",
            "provider": "Demo Test Foundation",
            "description": "TEST_FIXTURE record solely for demonstrating change detection and matching.",
            "minimum_cgpa": 8.0,
            "maximum_family_income": 300000,
            "eligible_courses": ["B.Tech"],
            "eligible_states": ["Telangana"],
            "application_deadline": d1,
            "required_documents": ["Academic marksheets", "Income certificate"],
            "official_source_url": "https://example.org/demo-fixture/001",
            "official_application_url": "https://example.org/demo-fixture/001/apply",
        }
        if not src:
            src = ScholarshipSource(
                name=src_name,
                official_url="https://example.org/demo-fixture",
                adapter_type="test_fixture",
                retrieval_method="TEST_FIXTURE",
                access_status="ACTIVE",
                verification_status="TEST_SOURCE",
                is_enabled=False,
                config_json={"fixtures": [fixture]},
            )
            db.add(src)
            db.commit()
        else:
            src.config_json = {"fixtures": [fixture]}
            db.commit()

        log1 = sync_single_source(db, src)
        print(f"[3-7] Initial sync: status={log1.status} fetched={log1.records_fetched} new={log1.records_new}")

        # Extend deadline
        fixture["application_deadline"] = d2
        src.config_json = {"fixtures": [fixture]}
        db.commit()
        log2 = sync_single_source(db, src)
        print(f"[8-12] Extended-deadline sync: status={log2.status} updated={log2.records_updated}")

        changes = db.query(ScholarshipChangeHistory).order_by(ScholarshipChangeHistory.detected_at.desc()).limit(5).all()
        for c in changes:
            print(f"   Change: {c.change_type} | {c.field_name}: {c.old_value} -> {c.new_value}")

        notifs = db.query(EmailNotification).filter(EmailNotification.user_id == user.id).all()
        for n in notifs:
            print(f"   Notification: {n.notification_type} | provider={n.provider} | status={n.status} | subject={n.subject}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
