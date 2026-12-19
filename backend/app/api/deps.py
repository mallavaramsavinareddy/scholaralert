from datetime import datetime, timezone

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decode_access_token, generate_secure_token, hash_password
from app.db.models import StudentProfile, User
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False)


def _get_or_create_mvp_user(db: Session) -> User:
    """Return the local MVP student profile user when MVP_NO_AUTH_MODE=true (non-production only)."""
    settings = get_settings()
    email = settings.MVP_STUDENT_EMAIL.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user:
        user = User(
            email=email,
            password_hash=hash_password(generate_secure_token()),
            is_email_verified=False,
            is_active=True,
            consent_profile_storage=True,
            consent_email_notifications=True,
            consent_timestamp=datetime.now(timezone.utc),
            unsubscribe_token=generate_secure_token(),
        )
        db.add(user)
        db.flush()
        db.add(StudentProfile(user_id=user.id, full_name="Student"))
        db.commit()
        db.refresh(user)
    elif not user.profile:
        db.add(StudentProfile(user_id=user.id, full_name="Student"))
        db.commit()
        db.refresh(user)
    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials missing.",
        )
    payload = decode_access_token(credentials.credentials)
    if not payload or not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
        )
    user = db.query(User).filter(User.id == payload["sub"], User.is_active.is_(True)).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive.",
        )
    return user


def get_student_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Resolve authenticated student user, or local MVP profile user when MVP_NO_AUTH_MODE=true."""
    if credentials and credentials.credentials:
        return get_current_user(credentials=credentials, db=db)
    settings = get_settings()
    if settings.MVP_NO_AUTH_MODE and not settings.is_production:
        return _get_or_create_mvp_user(db)
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication credentials missing.",
    )


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.admin_record:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required.",
        )
    return current_user
