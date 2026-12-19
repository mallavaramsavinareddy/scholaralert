from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_student_user
from app.api.v1.scholarships import VISIBLE_STATUSES, _serialize_scholarship
from app.db.models import Scholarship, StudentScholarshipMatch, User
from app.db.session import get_db

router = APIRouter(prefix="/deadlines", tags=["Deadline Tracker"])


@router.get("")
def get_deadlines(
    only_matching: bool = Query(True),
    current_user: User = Depends(get_student_user),
    db: Session = Depends(get_db),
):
    today = date.today()
    in_7 = today + timedelta(days=7)
    in_30 = today + timedelta(days=30)

    matches = {
        m.scholarship_id: m
        for m in db.query(StudentScholarshipMatch)
        .filter(StudentScholarshipMatch.user_id == current_user.id)
        .all()
    }

    q = (
        db.query(Scholarship)
        .filter(
            Scholarship.is_active.is_(True),
            Scholarship.verification_status.in_(VISIBLE_STATUSES),
            Scholarship.application_deadline.isnot(None),
        )
    )
    if only_matching:
        matching_ids = [
            sid for sid, m in matches.items() if m.status in ("ELIGIBLE", "POTENTIALLY_ELIGIBLE")
        ]
        if not matching_ids:
            return {
                "closing_within_7_days": [],
                "closing_within_30_days": [],
                "upcoming_later": [],
                "expired": [],
            }
        q = q.filter(Scholarship.id.in_(matching_ids))

    items = q.order_by(Scholarship.application_deadline.asc()).all()

    closing_7d = []
    closing_30d = []
    later = []
    expired = []

    for s in items:
        d = s.application_deadline
        serialized = _serialize_scholarship(s, matches.get(s.id)).model_dump()
        serialized["days_remaining"] = (d - today).days
        if d < today:
            expired.append(serialized)
        elif d <= in_7:
            closing_7d.append(serialized)
        elif d <= in_30:
            closing_30d.append(serialized)
        else:
            later.append(serialized)

    return {
        "closing_within_7_days": closing_7d,
        "closing_within_30_days": closing_30d,
        "upcoming_later": later,
        "expired": expired,
    }
