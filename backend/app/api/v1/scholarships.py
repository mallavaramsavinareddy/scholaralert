from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_student_user
from app.db.models import (
    EmailNotification,
    Scholarship,
    ScholarshipChangeHistory,
    StudentScholarshipMatch,
    User,
)
from app.db.session import get_db
from app.schemas import ChangeHistoryPublic, ScholarshipPublic

router = APIRouter(prefix="/scholarships", tags=["Scholarships"])

VISIBLE_STATUSES = ("LIVE_OFFICIAL", "VERIFIED_IMPORT", "TEST_FIXTURE")


def _serialize_scholarship(sch: Scholarship, match: Optional[StudentScholarshipMatch] = None) -> ScholarshipPublic:
    return ScholarshipPublic(
        id=sch.id,
        source_id=sch.source_id,
        source_identifier=sch.source_identifier,
        scholarship_name=sch.scholarship_name,
        provider=sch.provider,
        description=sch.description,
        scholarship_type=sch.scholarship_type,
        eligible_courses=sch.eligible_courses,
        eligible_academic_years=sch.eligible_academic_years,
        minimum_cgpa=sch.minimum_cgpa,
        maximum_family_income=sch.maximum_family_income,
        eligible_states=sch.eligible_states,
        eligible_categories=sch.eligible_categories,
        other_eligibility_conditions=sch.other_eligibility_conditions,
        application_start_date=sch.application_start_date,
        application_deadline=sch.application_deadline,
        required_documents=sch.required_documents,
        official_source_url=sch.official_source_url,
        official_application_url=sch.official_application_url,
        retrieval_method=sch.retrieval_method,
        verification_status=sch.verification_status,
        content_hash=sch.content_hash,
        is_active=sch.is_active,
        last_verified_at=sch.last_verified_at,
        created_at=sch.created_at,
        updated_at=sch.updated_at,
        source_name=sch.source.name if sch.source else None,
        match_status=match.status if match else None,
        rule_evaluations=match.rule_evaluations if match else None,
        score_summary=match.score_summary if match else None,
    )


@router.get("/dashboard/summary")
def dashboard_summary(current_user: User = Depends(get_student_user), db: Session = Depends(get_db)):
    today = date.today()
    seven_days_ago = datetime.now(timezone.utc) - timedelta(days=7)

    matches = (
        db.query(StudentScholarshipMatch)
        .join(Scholarship, Scholarship.id == StudentScholarshipMatch.scholarship_id)
        .filter(
            StudentScholarshipMatch.user_id == current_user.id,
            Scholarship.is_active.is_(True),
            Scholarship.verification_status.in_(VISIBLE_STATUSES),
        )
        .all()
    )

    eligible_count = sum(1 for m in matches if m.status == "ELIGIBLE")
    potential_count = sum(1 for m in matches if m.status == "POTENTIALLY_ELIGIBLE")
    total_matching = eligible_count + potential_count

    published_at = func.coalesce(Scholarship.last_verified_at, Scholarship.created_at)
    newly_discovered = (
        db.query(Scholarship)
        .filter(
            Scholarship.is_active.is_(True),
            Scholarship.verification_status.in_(VISIBLE_STATUSES),
            published_at >= seven_days_ago,
        )
        .count()
    )

    accepting_now = (
        db.query(Scholarship)
        .filter(
            Scholarship.is_active.is_(True),
            Scholarship.verification_status.in_(VISIBLE_STATUSES),
            (Scholarship.application_deadline.is_(None)) | (Scholarship.application_deadline >= today),
        )
        .count()
    )

    upcoming_query = (
        db.query(StudentScholarshipMatch)
        .join(Scholarship, Scholarship.id == StudentScholarshipMatch.scholarship_id)
        .filter(
            StudentScholarshipMatch.user_id == current_user.id,
            StudentScholarshipMatch.status.in_(["ELIGIBLE", "POTENTIALLY_ELIGIBLE"]),
            Scholarship.is_active.is_(True),
            Scholarship.verification_status.in_(VISIBLE_STATUSES),
            Scholarship.application_deadline.isnot(None),
            Scholarship.application_deadline >= today,
            Scholarship.application_deadline <= today + timedelta(days=30),
        )
    )
    upcoming_deadlines_count = upcoming_query.count()
    upcoming_matches = (
        upcoming_query
        .order_by(Scholarship.application_deadline.asc())
        .limit(5)
        .all()
    )
    upcoming_deadlines_payload = []
    for m in upcoming_matches:
        d_item = _serialize_scholarship(m.scholarship, m).model_dump()
        d_item["days_remaining"] = (m.scholarship.application_deadline - today).days
        upcoming_deadlines_payload.append(d_item)

    recent_changes = (
        db.query(ScholarshipChangeHistory)
        .join(Scholarship, Scholarship.id == ScholarshipChangeHistory.scholarship_id)
        .filter(Scholarship.verification_status.in_(VISIBLE_STATUSES))
        .order_by(ScholarshipChangeHistory.detected_at.desc())
        .limit(8)
        .all()
    )

    notified_count = (
        db.query(EmailNotification)
        .filter(
            EmailNotification.user_id == current_user.id,
            EmailNotification.notification_type != "VERIFICATION",
        )
        .count()
    )

    return {
        "total_matching": total_matching,
        "eligible_count": eligible_count,
        "potentially_eligible_count": potential_count,
        "newly_discovered": newly_discovered,
        "accepting_applications": accepting_now,
        "upcoming_deadlines_count": upcoming_deadlines_count,
        "notified_count": notified_count,
        "upcoming_deadlines": upcoming_deadlines_payload,
        "recent_changes": [
            {
                "id": c.id,
                "scholarship_id": c.scholarship_id,
                "scholarship_name": c.scholarship.scholarship_name if c.scholarship else None,
                "change_type": c.change_type,
                "field_name": c.field_name,
                "old_value": c.old_value,
                "new_value": c.new_value,
                "detected_at": c.detected_at,
            }
            for c in recent_changes
        ],
    }


@router.get("/matched", response_model=list[ScholarshipPublic])
def list_matched(
    status_filter: Optional[str] = Query(None, alias="status"),
    current_user: User = Depends(get_student_user),
    db: Session = Depends(get_db),
):
    q = (
        db.query(StudentScholarshipMatch)
        .join(Scholarship, Scholarship.id == StudentScholarshipMatch.scholarship_id)
        .filter(
            StudentScholarshipMatch.user_id == current_user.id,
            Scholarship.is_active.is_(True),
            Scholarship.verification_status.in_(VISIBLE_STATUSES),
        )
    )
    if status_filter:
        q = q.filter(StudentScholarshipMatch.status == status_filter.upper())
    rows = q.order_by(Scholarship.application_deadline.asc().nulls_last()).all()
    return [_serialize_scholarship(m.scholarship, m) for m in rows]


@router.get("/new", response_model=list[ScholarshipPublic])
def list_new_opportunities(
    days: int = Query(14, ge=1, le=90),
    current_user: User = Depends(get_student_user),
    db: Session = Depends(get_db),
):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    published_at = func.coalesce(Scholarship.last_verified_at, Scholarship.created_at)
    items = (
        db.query(Scholarship)
        .filter(
            Scholarship.is_active.is_(True),
            Scholarship.verification_status.in_(VISIBLE_STATUSES),
            published_at >= since,
        )
        .order_by(published_at.desc())
        .all()
    )
    matches = {
        m.scholarship_id: m
        for m in db.query(StudentScholarshipMatch)
        .filter(StudentScholarshipMatch.user_id == current_user.id)
        .all()
    }
    return [_serialize_scholarship(s, matches.get(s.id)) for s in items]


@router.get("", response_model=list[ScholarshipPublic])
def list_scholarships(
    search: Optional[str] = None,
    current_user: User = Depends(get_student_user),
    db: Session = Depends(get_db),
):
    q = db.query(Scholarship).filter(
        Scholarship.is_active.is_(True),
        Scholarship.verification_status.in_(VISIBLE_STATUSES),
    )
    if search:
        like = f"%{search.strip()}%"
        q = q.filter(Scholarship.scholarship_name.ilike(like) | Scholarship.provider.ilike(like))
    items = q.order_by(Scholarship.updated_at.desc()).all()
    matches = {
        m.scholarship_id: m
        for m in db.query(StudentScholarshipMatch)
        .filter(StudentScholarshipMatch.user_id == current_user.id)
        .all()
    }
    return [_serialize_scholarship(s, matches.get(s.id)) for s in items]


@router.get("/{scholarship_id}")
def get_scholarship_detail(
    scholarship_id: str,
    current_user: User = Depends(get_student_user),
    db: Session = Depends(get_db),
):
    sch = db.query(Scholarship).filter(Scholarship.id == scholarship_id).first()
    if not sch:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scholarship not found.")
    if sch.verification_status not in VISIBLE_STATUSES and not current_user.admin_record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scholarship not available.")

    match = (
        db.query(StudentScholarshipMatch)
        .filter(
            StudentScholarshipMatch.user_id == current_user.id,
            StudentScholarshipMatch.scholarship_id == sch.id,
        )
        .first()
    )
    history = (
        db.query(ScholarshipChangeHistory)
        .filter(ScholarshipChangeHistory.scholarship_id == sch.id)
        .order_by(ScholarshipChangeHistory.detected_at.desc())
        .all()
    )
    return {
        "scholarship": _serialize_scholarship(sch, match),
        "change_history": [ChangeHistoryPublic.model_validate(h) for h in history],
    }
