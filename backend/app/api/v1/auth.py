import hmac
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.rate_limit import otp_limiter
from app.core.security import (
    create_access_token,
    generate_otp_code,
    generate_secure_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.db.models import EmailVerification, StudentProfile, User
from app.db.session import get_db
from app.schemas import (
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UpdateSettingsRequest,
    UserPublic,
    VerifyEmailRequest,
)
from app.services.email import send_verification_email

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _to_user_public(user: User) -> UserPublic:
    return UserPublic(
        id=user.id,
        email=user.email,
        is_email_verified=user.is_email_verified,
        is_admin=user.admin_record is not None,
        admin_role=user.admin_record.role if user.admin_record else None,
        consent_profile_storage=user.consent_profile_storage,
        consent_email_notifications=user.consent_email_notifications,
        notification_preferences=user.notification_preferences or {},
        created_at=user.created_at,
    )


def _issue_verification(db: Session, user: User) -> tuple[str, str, str]:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    # Invalidate previously unused verification codes so only the newest OTP is active.
    db.query(EmailVerification).filter(
        EmailVerification.user_id == user.id,
        EmailVerification.purpose == "VERIFY_EMAIL",
        EmailVerification.used_at.is_(None),
    ).update({"used_at": now}, synchronize_session=False)

    raw_token = generate_secure_token(24)
    otp = generate_otp_code()
    ev = EmailVerification(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        otp_hash=hash_token(otp),
        purpose="VERIFY_EMAIL",
        expires_at=now + timedelta(hours=24),
        failed_attempts=0,
        locked_until=None,
    )
    db.add(ev)
    db.flush()
    verify_link = f"{settings.FRONTEND_URL.rstrip('/')}/verify-email?token={raw_token}"
    notif = send_verification_email(db, user, verify_link, otp)
    delivery_status = notif.status if notif else "DRY_RUN"
    return raw_token, otp, delivery_status


def _client_ip(request: Request) -> str:
    return (request.client.host if request.client else "unknown").strip()


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    ip = _client_ip(request)
    email = payload.email.lower().strip()

    # Rate limit automated account creation by IP and normalized email
    allowed_ip, retry_ip = otp_limiter.check_and_hit(
        f"register:ip:{ip}",
        max_requests=settings.REGISTER_RATE_LIMIT_MAX_PER_IP,
        window_seconds=settings.REGISTER_RATE_LIMIT_WINDOW_SECONDS,
    )
    if not allowed_ip:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many registration attempts. Please try again later.",
            headers={"Retry-After": str(retry_ip)},
        )

    allowed_email, retry_email = otp_limiter.check_and_hit(
        f"register:email:{email}",
        max_requests=settings.REGISTER_RATE_LIMIT_MAX_PER_EMAIL,
        window_seconds=settings.REGISTER_RATE_LIMIT_WINDOW_SECONDS,
    )
    if not allowed_email:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many registration attempts. Please try again later.",
            headers={"Retry-After": str(retry_email)},
        )

    existing = db.query(User).filter(User.email == email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        is_email_verified=False,
        is_active=True,
        consent_profile_storage=payload.consent_profile_storage,
        consent_email_notifications=payload.consent_email_notifications,
        consent_timestamp=datetime.now(timezone.utc),
        unsubscribe_token=generate_secure_token(32),
    )
    db.add(user)
    db.flush()

    profile = StudentProfile(
        user_id=user.id,
        full_name=payload.full_name.strip(),
        state=payload.state,
        district=payload.district,
        domicile_state=payload.state,
    )
    db.add(profile)
    db.flush()

    _, _, email_status = _issue_verification(db, user)
    db.commit()
    db.refresh(user)

    token = create_access_token(
        subject=user.id,
        extra_claims={"email": user.email, "is_admin": False},
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": _to_user_public(user),
        "verification_email_status": email_status,
        "message": (
            "Registration successful. Please verify your email address."
            if email_status == "SENT"
            else "Registration successful. Email provider is in DRY_RUN mode — check backend logs for verification OTP/link."
        ),
    }


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    ip = _client_ip(request)
    email = payload.email.lower().strip()
    lockout_seconds = settings.LOGIN_LOCKOUT_MINUTES * 60
    fail_key = f"login_fail:email:{email}"

    # Per-IP rate limit (uses request.client.host so spoofed X-Forwarded-For cannot bypass)
    allowed_ip, retry_ip = otp_limiter.check_and_hit(
        f"login:ip:{ip}",
        max_requests=settings.LOGIN_RATE_LIMIT_MAX_PER_IP,
        window_seconds=settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
    )
    if not allowed_ip:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
            headers={"Retry-After": str(retry_ip)},
        )

    is_locked, lock_retry = otp_limiter.is_locked(fail_key)
    if is_locked:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Account login temporarily locked due to repeated failed attempts.",
            headers={"Retry-After": str(lock_retry)},
        )

    allowed_email, retry_email = otp_limiter.check_and_hit(
        f"login:email:{email}",
        max_requests=settings.LOGIN_RATE_LIMIT_MAX_PER_EMAIL,
        window_seconds=settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
    )
    if not allowed_email:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
            headers={"Retry-After": str(retry_email)},
        )

    user = db.query(User).filter(User.email == email, User.is_active.is_(True)).first()
    if not user or not verify_password(payload.password, user.password_hash):
        now_locked, retry_s = otp_limiter.record_failure(
            fail_key, settings.LOGIN_RATE_LIMIT_MAX_PER_EMAIL, lockout_seconds
        )
        if now_locked:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Account login temporarily locked due to repeated failed attempts.",
                headers={"Retry-After": str(retry_s)},
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email address or password.",
        )

    otp_limiter.clear_failures(fail_key)
    token = create_access_token(
        subject=user.id,
        extra_claims={"email": user.email, "is_admin": user.admin_record is not None},
    )
    return TokenResponse(access_token=token, user=_to_user_public(user))


@router.post("/verify-email")
def verify_email(payload: VerifyEmailRequest, request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    now = datetime.now(timezone.utc)
    ip = _client_ip(request)
    lockout_seconds = settings.OTP_LOCKOUT_MINUTES * 60

    # Global per-IP rate limiting on verification attempts
    allowed_ip, retry_ip = otp_limiter.check_and_hit(
        f"verify:ip:{ip}",
        max_requests=settings.OTP_RATE_LIMIT_MAX_REQUESTS,
        window_seconds=settings.OTP_RATE_LIMIT_WINDOW_SECONDS,
    )
    if not allowed_ip:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many verification attempts. Please try again later.",
            headers={"Retry-After": str(retry_ip)},
        )

    record: EmailVerification | None = None
    generic_error = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Invalid verification token or OTP.",
    )

    if payload.token:
        record = (
            db.query(EmailVerification)
            .filter(
                EmailVerification.token_hash == hash_token(payload.token.strip()),
                EmailVerification.purpose == "VERIFY_EMAIL",
                EmailVerification.used_at.is_(None),
            )
            .order_by(EmailVerification.created_at.desc())
            .first()
        )
        if not record:
            raise generic_error
    elif payload.email and payload.otp:
        email = payload.email.lower().strip()
        email_fail_key = f"otp_fail:email:{email}"

        # Per-email rate limiting & cross-OTP lockout (prevents bypass via resend)
        allowed_email, retry_email = otp_limiter.check_and_hit(
            f"verify:email:{email}",
            max_requests=settings.OTP_RATE_LIMIT_MAX_REQUESTS,
            window_seconds=settings.OTP_RATE_LIMIT_WINDOW_SECONDS,
        )
        if not allowed_email:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many verification attempts. Please try again later.",
                headers={"Retry-After": str(retry_email)},
            )

        is_locked, lock_retry = otp_limiter.is_locked(email_fail_key)
        if is_locked:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Verification temporarily locked due to repeated failed attempts.",
                headers={"Retry-After": str(lock_retry)},
            )

        submitted_otp_hash = hash_token(payload.otp.strip())
        user = db.query(User).filter(User.email == email).first()
        if user:
            latest = (
                db.query(EmailVerification)
                .filter(
                    EmailVerification.user_id == user.id,
                    EmailVerification.purpose == "VERIFY_EMAIL",
                    EmailVerification.used_at.is_(None),
                )
                .order_by(EmailVerification.created_at.desc())
                .first()
            )
            if latest and latest.locked_until:
                locked_until = latest.locked_until
                if locked_until.tzinfo is None:
                    locked_until = locked_until.replace(tzinfo=timezone.utc)
                if locked_until > now:
                    retry_s = max(1, int((locked_until - now).total_seconds()))
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail="Verification temporarily locked due to repeated failed attempts.",
                        headers={"Retry-After": str(retry_s)},
                    )

            # Constant-time comparison
            expected_hash = latest.otp_hash if (latest and latest.otp_hash) else hash_token("")
            otp_ok = latest is not None and latest.otp_hash is not None and hmac.compare_digest(expected_hash, submitted_otp_hash)
            if otp_ok:
                record = latest
            else:
                if latest is not None:
                    latest.failed_attempts = (latest.failed_attempts or 0) + 1
                    if latest.failed_attempts >= settings.OTP_MAX_ATTEMPTS:
                        latest.locked_until = now + timedelta(seconds=lockout_seconds)
                    db.commit()
                now_locked, retry_s = otp_limiter.record_failure(
                    email_fail_key, settings.OTP_MAX_ATTEMPTS, lockout_seconds
                )
                if now_locked:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail="Verification temporarily locked due to repeated failed attempts.",
                        headers={"Retry-After": str(retry_s)},
                    )
                raise generic_error
        else:
            # Do NOT disclose whether the email is registered; apply same failure lockout & constant-time work
            hmac.compare_digest(hash_token(""), submitted_otp_hash)
            now_locked, retry_s = otp_limiter.record_failure(
                email_fail_key, settings.OTP_MAX_ATTEMPTS, lockout_seconds
            )
            if now_locked:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Verification temporarily locked due to repeated failed attempts.",
                    headers={"Retry-After": str(retry_s)},
                )
            raise generic_error
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either verification token or email + OTP code.",
        )

    expires = record.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < now:
        raise generic_error

    user = db.query(User).filter(User.id == record.user_id).first()
    if not user:
        raise generic_error

    user.is_email_verified = True
    record.used_at = now
    # Invalidate any other unused verification tokens for this user
    db.query(EmailVerification).filter(
        EmailVerification.user_id == user.id,
        EmailVerification.purpose == "VERIFY_EMAIL",
        EmailVerification.used_at.is_(None),
        EmailVerification.id != record.id,
    ).update({"used_at": now}, synchronize_session=False)
    otp_limiter.clear_failures(f"otp_fail:email:{user.email.lower().strip()}")
    db.commit()
    return {"message": "Email verified successfully. You will now receive scholarship alerts."}


@router.post("/resend-verification")
def resend_verification(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    if current_user.is_email_verified:
        return {"message": "Email is already verified.", "verification_email_status": "SKIPPED"}

    email_key = current_user.email.lower().strip()
    is_locked, lock_retry = otp_limiter.is_locked(f"otp_fail:email:{email_key}")
    if is_locked:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Verification temporarily locked due to repeated failed attempts.",
            headers={"Retry-After": str(lock_retry)},
        )

    allowed, retry_s = otp_limiter.check_and_hit(
        f"resend:user:{current_user.id}",
        max_requests=1,
        window_seconds=settings.OTP_RESEND_COOLDOWN_SECONDS,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Please wait before requesting another verification code.",
            headers={"Retry-After": str(retry_s)},
        )

    _, _, status_str = _issue_verification(db, current_user)
    db.commit()
    return {
        "message": (
            "Verification email sent."
            if status_str == "SENT"
            else "Email provider is in DRY_RUN mode — check backend logs for verification OTP/link."
        ),
        "verification_email_status": status_str,
    }


@router.get("/me", response_model=UserPublic)
def get_me(current_user: User = Depends(get_current_user)):
    return _to_user_public(current_user)


@router.put("/settings", response_model=UserPublic)
def update_settings(
    payload: UpdateSettingsRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.consent_email_notifications is not None:
        current_user.consent_email_notifications = payload.consent_email_notifications
    if payload.notification_preferences is not None:
        current_user.notification_preferences = payload.notification_preferences.model_dump()
    db.commit()
    db.refresh(current_user)
    return _to_user_public(current_user)


@router.post("/unsubscribe")
def unsubscribe(token: str = Query(..., min_length=10), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.unsubscribe_token == token.strip()).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid unsubscribe token.")
    user.consent_email_notifications = False
    db.commit()
    return {"message": "You have been unsubscribed from automated ScholarAlert email notifications."}


@router.delete("/account", status_code=status.HTTP_200_OK)
def delete_account(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.delete(current_user)
    db.commit()
    return {"message": "Your account and all associated profile data have been permanently deleted."}
