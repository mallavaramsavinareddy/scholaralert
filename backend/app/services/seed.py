import logging
from datetime import datetime, timezone

from email_validator import EmailNotValidError, validate_email
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import generate_secure_token, hash_password
from app.db.models import AdminUser, ScholarshipSource, StudentProfile, User

logger = logging.getLogger(__name__)

OFFICIAL_SOURCES = [
    {
        "name": "National Scholarship Portal (NSP)",
        "official_url": "https://scholarships.gov.in/All-Scholarships",
        "adapter_type": "nsp",
        "retrieval_method": "PERMITTED_WEB_MONITOR",
        "access_status": "RESTRICTED",
        "verification_status": "VERIFIED_OFFICIAL",
        "is_enabled": True,
        "check_interval_minutes": 60,
        "robots_txt_status": "PENDING_CHECK",
    },
    {
        "name": "Telangana ePASS",
        "official_url": "https://telanganaepass.cgg.gov.in/",
        "adapter_type": "telangana_epass",
        "retrieval_method": "PERMITTED_WEB_MONITOR",
        "access_status": "RESTRICTED",
        "verification_status": "VERIFIED_OFFICIAL",
        "is_enabled": True,
        "check_interval_minutes": 60,
        "robots_txt_status": "PENDING_CHECK",
    },
    {
        "name": "Open Government Data India (data.gov.in)",
        "official_url": "https://data.gov.in/",
        "adapter_type": "datagovin",
        "retrieval_method": "OFFICIAL_API",
        "access_status": "UNKNOWN",
        "verification_status": "VERIFIED_OFFICIAL",
        "is_enabled": False,  # Enabled once DATA_GOV_IN_API_KEY & resource_id are configured
        "check_interval_minutes": 360,
        "robots_txt_status": "API_KEY_REQUIRED",
    },
    {
        "name": "AICTE / UGC Official PDF Circulars",
        "official_url": "https://www.aicte-india.org/bulletins/annoucement",
        "adapter_type": "pdf",
        "retrieval_method": "PDF_ANNOUNCEMENT",
        "access_status": "MANUAL_ONLY",
        "verification_status": "VERIFIED_OFFICIAL",
        "is_enabled": False,
        "check_interval_minutes": 1440,
        "robots_txt_status": "ADMIN_UPLOAD_ONLY",
    },
    {
        "name": "Administrator Manual Import Queue",
        "official_url": "https://scholarships.gov.in/",
        "adapter_type": "manual",
        "retrieval_method": "MANUAL_IMPORT",
        "access_status": "MANUAL_ONLY",
        "verification_status": "VERIFIED_OFFICIAL",
        "is_enabled": False,
        "check_interval_minutes": 1440,
        "robots_txt_status": "MANUAL_ONLY",
    },
]


def seed_initial_sources(db: Session) -> None:
    """Seed the official source registry WITHOUT inventing fake live scholarships.
    Also upgrades legacy bare NSP homepage URLs to the official All-Scholarships catalog URL.
    """
    for src in OFFICIAL_SOURCES:
        existing = db.query(ScholarshipSource).filter(ScholarshipSource.name == src["name"]).first()
        if not existing:
            db.add(ScholarshipSource(**src))
        elif (
            src["adapter_type"] == "nsp"
            and (existing.official_url or "").rstrip("/").lower() == "https://scholarships.gov.in"
        ):
            existing.official_url = src["official_url"]
            logger.info("Upgraded NSP source official_url to %s", src["official_url"])
    db.commit()


def seed_admin_from_env(db: Session) -> None:
    settings = get_settings()
    email = settings.SEED_ADMIN_EMAIL.strip().lower()
    password = settings.SEED_ADMIN_PASSWORD.strip()
    if not email or not password:
        return
    try:
        validate_email(email, check_deliverability=False)
    except EmailNotValidError as exc:
        logger.warning(
            "SEED_ADMIN_EMAIL '%s' is rejected by API LoginRequest EmailStr validation (%s). "
            "Use a standard domain (e.g., admin@scholaralert.com) to log in via /api/v1/auth/login.",
            email,
            exc,
        )

    user = db.query(User).filter(User.email == email).first()
    if not user:
        user = User(
            email=email,
            password_hash=hash_password(password),
            is_email_verified=True,
            is_active=True,
            consent_profile_storage=True,
            consent_email_notifications=True,
            consent_timestamp=datetime.now(timezone.utc),
            unsubscribe_token=generate_secure_token(),
        )
        db.add(user)
        db.flush()
        db.add(StudentProfile(user_id=user.id, full_name="ScholarAlert Administrator"))
        db.add(AdminUser(user_id=user.id, role="SUPER_ADMIN"))
        db.commit()
        logger.info("Seeded SUPER_ADMIN user: %s", email)
    elif not user.admin_record:
        db.add(AdminUser(user_id=user.id, role="SUPER_ADMIN"))
        db.commit()
