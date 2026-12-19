from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db

router = APIRouter(tags=["Health"])


@router.get("/health")
def health_check(db: Session = Depends(get_db)):
    settings = get_settings()
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "app": settings.APP_NAME,
        "env": settings.APP_ENV,
        "database_connected": db_ok,
        "email_mode": "BREVO" if settings.brevo_configured else ("SMTP" if settings.smtp_configured else "DRY_RUN"),
        "gemini_configured": settings.gemini_configured,
        "gemini_model": settings.GEMINI_MODEL if settings.gemini_configured else None,
        "mvp_no_auth_mode": settings.MVP_NO_AUTH_MODE and not settings.is_production,
    }
