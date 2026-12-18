import base64
import hashlib
import logging
import os
from pathlib import Path
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def _load_or_create_dev_key(key_file: str) -> bytes:
    """
    Development-only independent key storage (gitignored).
    NEVER used in production and NEVER derived from SECRET_KEY.
    Persisted on disk so encryption/decryption stay consistent across restarts
    without automatically rotating keys.
    """
    path = Path(key_file)
    if path.exists():
        raw = path.read_text(encoding="utf-8").strip().encode("utf-8")
        # Validate existing dev key; never silently overwrite it if corrupted.
        Fernet(raw)
        return raw

    new_key = Fernet.generate_key()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Create file with restrictive permissions where supported.
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, new_key)
    finally:
        os.close(fd)
    logger.warning(
        "FIELD_ENCRYPTION_KEY is not set in non-production environment; created dedicated dev key file at %s. "
        "Do NOT delete it while encrypted dev records exist, and always set FIELD_ENCRYPTION_KEY in production.",
        path.resolve(),
    )
    return new_key


def _get_primary_fernet() -> Fernet:
    """
    Return the dedicated Fernet instance backed by FIELD_ENCRYPTION_KEY.
    NEVER derives a key from SECRET_KEY.
    """
    settings = get_settings()
    key = settings.FIELD_ENCRYPTION_KEY.strip()
    if key:
        try:
            return Fernet(key.encode("utf-8"))
        except Exception as exc:
            raise RuntimeError(
                f"Configured FIELD_ENCRYPTION_KEY is invalid ({exc}). "
                "Encryption aborted to prevent unreadable data."
            ) from exc

    if settings.is_production:
        raise RuntimeError(
            "FIELD_ENCRYPTION_KEY is required when APP_ENV=production. "
            "It is never derived from SECRET_KEY."
        )

    dev_key = _load_or_create_dev_key(settings.DEV_ENCRYPTION_KEY_FILE)
    return Fernet(dev_key)


def _get_legacy_derived_fernet() -> Optional[Fernet]:
    """
    Explicit opt-in ONLY for decrypting legacy records that were encrypted using the
    old SHA256(SECRET_KEY) derivation scheme. Requires the operator to set
    LEGACY_FIELD_ENCRYPTION_SECRET_KEY explicitly; never falls back to SECRET_KEY.
    """
    settings = get_settings()
    legacy_secret = settings.LEGACY_FIELD_ENCRYPTION_SECRET_KEY.strip()
    if not legacy_secret:
        return None
    derived = base64.urlsafe_b64encode(hashlib.sha256(legacy_secret.encode("utf-8")).digest())
    return Fernet(derived)


def encrypt_value(value: Optional[str]) -> Optional[str]:
    if value is None or value == "":
        return None
    return _get_primary_fernet().encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_value(token: Optional[str]) -> Optional[str]:
    if token is None or token == "":
        return None
    token_bytes = token.encode("utf-8")
    try:
        return _get_primary_fernet().decrypt(token_bytes).decode("utf-8")
    except InvalidToken:
        legacy = _get_legacy_derived_fernet()
        if legacy is not None:
            try:
                return legacy.decrypt(token_bytes).decode("utf-8")
            except InvalidToken:
                return None
        return None


def needs_key_migration(token: Optional[str]) -> bool:
    """Return True if token fails decryption under primary key but succeeds under explicit legacy key."""
    if not token:
        return False
    token_bytes = token.encode("utf-8")
    try:
        _get_primary_fernet().decrypt(token_bytes)
        return False
    except InvalidToken:
        legacy = _get_legacy_derived_fernet()
        if legacy is None:
            return False
        try:
            legacy.decrypt(token_bytes)
            return True
        except InvalidToken:
            return False


def encrypt_float(value: Optional[float]) -> Optional[str]:
    if value is None:
        return None
    return encrypt_value(f"{value:.2f}")


def decrypt_float(token: Optional[str]) -> Optional[float]:
    raw = decrypt_value(token)
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return None
