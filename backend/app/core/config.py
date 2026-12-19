from functools import lru_cache
from typing import List

from cryptography.fernet import Fernet
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_DEFAULT_SECRET_KEY = "dev-only-change-me-in-production-64-bytes-minimum-secret-key"
PLACEHOLDER_MARKERS = ("replace-with-", "changeme", "change-me", "dev-only", "your-secret")


def _looks_placeholder(value: str) -> bool:
    low = value.strip().lower()
    return any(marker in low for marker in PLACEHOLDER_MARKERS)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    APP_NAME: str = "ScholarAlert"
    APP_ENV: str = "development"
    APP_DEBUG: bool = False
    # Opt-in MVP mode (non-production ONLY) allowing profile/dashboard access without JWT login.
    MVP_NO_AUTH_MODE: bool = False
    MVP_STUDENT_EMAIL: str = "student@scholaralert.local"
    SECRET_KEY: str = DEV_DEFAULT_SECRET_KEY
    # Independent Fernet key (base64url-encoded 32 bytes) for encrypting sensitive DB fields.
    # NEVER derived from SECRET_KEY. Required in production.
    FIELD_ENCRYPTION_KEY: str = ""
    # Explicit opt-in ONLY for migrating legacy ciphertexts previously encrypted using
    # SHA256(SECRET_KEY). Leave empty for normal operation.
    LEGACY_FIELD_ENCRYPTION_SECRET_KEY: str = ""
    DEV_ENCRYPTION_KEY_FILE: str = ".dev_field_encryption_key"

    FRONTEND_URL: str = "http://localhost:5173"
    BACKEND_CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # OTP brute-force & rate-limit settings
    OTP_MAX_ATTEMPTS: int = 5
    OTP_LOCKOUT_MINUTES: int = 15
    OTP_RATE_LIMIT_WINDOW_SECONDS: int = 900
    OTP_RATE_LIMIT_MAX_REQUESTS: int = 10
    OTP_RESEND_COOLDOWN_SECONDS: int = 60

    # Login & Registration rate-limit settings (in-process, no Redis required)
    LOGIN_RATE_LIMIT_WINDOW_SECONDS: int = 300
    LOGIN_RATE_LIMIT_MAX_PER_IP: int = 15
    LOGIN_RATE_LIMIT_MAX_PER_EMAIL: int = 5
    LOGIN_LOCKOUT_MINUTES: int = 15
    REGISTER_RATE_LIMIT_WINDOW_SECONDS: int = 900
    REGISTER_RATE_LIMIT_MAX_PER_IP: int = 10
    REGISTER_RATE_LIMIT_MAX_PER_EMAIL: int = 3

    # Safe outbound fetch limits (SSRF / DoS protection)
    SAFE_FETCH_MAX_BYTES: int = 5 * 1024 * 1024  # 5 MB
    SAFE_FETCH_MAX_REDIRECTS: int = 3

    DATABASE_URL: str = "postgresql+psycopg://scholaralert:scholaralert_dev_pw@localhost:5432/scholaralert_db"

    MONITOR_INTERVAL_MINUTES: int = 30
    WORKER_ENABLED: bool = True
    WORKER_RUN_ON_STARTUP: bool = True
    WORKER_MISFIRE_GRACE_SECONDS: int = 3600
    WORKER_MAX_CYCLE_SECONDS: int = 1200
    HTTP_USER_AGENT: str = "ScholarAlertBot/1.0 (respectful-public-monitor)"
    HTTP_TIMEOUT_SECONDS: int = 15

    # Official Open Data API (optional)
    DATA_GOV_IN_API_KEY: str = ""
    DATA_GOV_IN_SCHOLARSHIP_RESOURCE_ID: str = ""

    # Brevo transactional email (preferred)
    EMAIL_PROVIDER: str = "brevo"
    BREVO_API_KEY: str = ""
    BREVO_SENDER_EMAIL: str = "no-reply@scholaralert.local"
    BREVO_SENDER_NAME: str = "ScholarAlert"

    # Optional dev SMTP fallback (e.g., Mailpit)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 1025
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_USE_TLS: bool = False

    # Google Gemini API (backend-only; NEVER expose to frontend)
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_TIMEOUT_SECONDS: int = 30
    GEMINI_RATE_LIMIT_MAX_REQUESTS: int = 20
    GEMINI_RATE_LIMIT_WINDOW_SECONDS: int = 60

    # Optional admin seed
    SEED_ADMIN_EMAIL: str = ""
    SEED_ADMIN_PASSWORD: str = ""

    # Uploads
    UPLOAD_DIR: str = "uploads"

    @property
    def is_production(self) -> bool:
        return self.APP_ENV.strip().lower() == "production"

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.BACKEND_CORS_ORIGINS.split(",") if o.strip()]

    @property
    def _brevo_sender_is_valid(self) -> bool:
        sender = self.BREVO_SENDER_EMAIL.strip().lower()
        if not sender or "@" not in sender:
            return False
        if _looks_placeholder(sender):
            return False
        domain = sender.rsplit("@", 1)[-1]
        if domain.endswith(".local") or domain.endswith(".example"):
            return False
        return True

    @property
    def brevo_configured(self) -> bool:
        return bool(self.BREVO_API_KEY.strip()) and self._brevo_sender_is_valid

    @property
    def smtp_configured(self) -> bool:
        return bool(self.SMTP_HOST.strip())

    @property
    def gemini_configured(self) -> bool:
        key = self.GEMINI_API_KEY.strip()
        return bool(key) and not _looks_placeholder(key)

    def validate_security_settings(self) -> None:
        """
        Fail fast on insecure secret configuration when APP_ENV=production.
        Never silently accept default/placeholder secrets or missing encryption keys in production.
        """
        errors: list[str] = []

        # Validate FIELD_ENCRYPTION_KEY format whenever explicitly provided (all environments)
        enc_key = self.FIELD_ENCRYPTION_KEY.strip()
        if enc_key:
            if _looks_placeholder(enc_key):
                errors.append("FIELD_ENCRYPTION_KEY contains a placeholder value; generate a real Fernet key.")
            else:
                try:
                    Fernet(enc_key.encode("utf-8"))
                except Exception as exc:
                    errors.append(
                        f"FIELD_ENCRYPTION_KEY is not a valid Fernet key ({exc}). "
                        'Generate one with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
                    )

        if self.is_production:
            sk = self.SECRET_KEY.strip()
            if not sk or sk == DEV_DEFAULT_SECRET_KEY or _looks_placeholder(sk):
                errors.append(
                    "SECRET_KEY must be set to a strong, unique secret when APP_ENV=production "
                    "(default/placeholder values are rejected)."
                )
            elif len(sk) < 32:
                errors.append("SECRET_KEY must be at least 32 characters long when APP_ENV=production.")

            if not enc_key:
                errors.append(
                    "FIELD_ENCRYPTION_KEY must be explicitly set to a dedicated, valid Fernet key "
                    "when APP_ENV=production (it is never derived from SECRET_KEY)."
                )

            if enc_key and sk and enc_key == sk:
                errors.append("FIELD_ENCRYPTION_KEY must be independent from SECRET_KEY.")

            if self.MVP_NO_AUTH_MODE:
                errors.append("MVP_NO_AUTH_MODE must be false when APP_ENV=production.")

        if errors:
            raise ValueError("Invalid ScholarAlert security configuration:\n- " + "\n- ".join(errors))


@lru_cache()
def get_settings() -> Settings:
    return Settings()
