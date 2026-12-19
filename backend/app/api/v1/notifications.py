from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_student_user
from app.db.models import EmailNotification, User
from app.db.session import get_db
from app.schemas import NotificationPublic

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("", response_model=list[NotificationPublic])
def list_my_notifications(current_user: User = Depends(get_student_user), db: Session = Depends(get_db)):
    rows = (
        db.query(EmailNotification)
        .filter(EmailNotification.user_id == current_user.id)
        .order_by(EmailNotification.created_at.desc())
        .limit(100)
        .all()
    )
    return [
        NotificationPublic(
            id=n.id,
            scholarship_id=n.scholarship_id,
            scholarship_name=n.scholarship.scholarship_name if n.scholarship else None,
            notification_type=n.notification_type,
            subject=n.subject,
            body_preview=n.body_preview,
            provider=n.provider,
            status=n.status,
            attempts=n.attempts,
            last_error=n.last_error,
            sent_at=n.sent_at,
            created_at=n.created_at,
        )
        for n in rows
    ]
