from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_student_user
from app.api.v1.scholarships import VISIBLE_STATUSES
from app.core.config import get_settings
from app.core.rate_limit import otp_limiter
from app.db.models import Scholarship, StudentProfile, StudentScholarshipMatch, User
from app.db.session import get_db
from app.services.gemini_service import (
    MAX_QUESTION_CHARS,
    GeminiNotConfiguredError,
    GeminiServiceError,
    explain_scholarship_eligibility,
)

router = APIRouter(prefix="/ai", tags=["AI Scholarship Assistant"])


class AIAskRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=MAX_QUESTION_CHARS)
    scholarship_id: Optional[str] = Field(None, max_length=64)


def _build_minimal_student_context(profile: Optional[StudentProfile]) -> dict[str, Any]:
    """
    Build a privacy-minimized student context for Gemini.
    Intentionally excludes PII (full_name, email, district, raw encrypted/decrypted income amount).
    """
    if not profile:
        return {"profile_saved": False}
    return {
        "profile_saved": True,
        "state": profile.domicile_state or profile.state,
        "education_level": profile.education_level,
        "course": profile.course,
        "academic_year": profile.academic_year,
        "cgpa_or_percentage": profile.cgpa_or_percentage,
        "score_type": profile.score_type,
        "category": profile.category,
        "has_family_income_saved": bool(profile.annual_family_income_encrypted),
    }


def _serialize_scholarship_context(
    sch: Scholarship,
    match: Optional[StudentScholarshipMatch],
) -> dict[str, Any]:
    meta = sch.other_eligibility_conditions or {}
    return {
        "id": sch.id,
        "scholarship_name": sch.scholarship_name,
        "provider": sch.provider,
        "description": (sch.description or "")[:600] or None,
        "scholarship_type": sch.scholarship_type,
        "eligible_courses": sch.eligible_courses,
        "eligible_academic_years": sch.eligible_academic_years,
        "minimum_cgpa": sch.minimum_cgpa,
        "maximum_family_income_inr": sch.maximum_family_income,
        "eligible_states": sch.eligible_states,
        "eligible_categories": sch.eligible_categories,
        "application_start_date": sch.application_start_date.isoformat() if sch.application_start_date else None,
        "application_deadline": sch.application_deadline.isoformat() if sch.application_deadline else None,
        "required_documents": sch.required_documents,
        "official_application_url": sch.official_application_url or sch.official_source_url,
        "verification_status": sch.verification_status,
        "nsp_window_status": meta.get("nsp_window_status"),
        "match_status": match.status if match else None,
        "match_summary": match.score_summary if match else None,
        "rule_evaluations": [
            {
                "label": e.get("label"),
                "status": e.get("status"),
                "reason": e.get("reason"),
            }
            for e in (match.rule_evaluations or [])
        ]
        if match
        else [],
    }


@router.get("/status")
def ai_status(current_user: User = Depends(get_student_user)):
    settings = get_settings()
    return {
        "configured": settings.gemini_configured,
        "model": settings.GEMINI_MODEL if settings.gemini_configured else None,
    }


@router.post("/ask")
def ask_ai_assistant(
    payload: AIAskRequest,
    current_user: User = Depends(get_student_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()

    question = payload.question.strip()
    if len(question) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter a meaningful scholarship question.",
        )

    matches_by_sch: dict[str, StudentScholarshipMatch] = {
        m.scholarship_id: m
        for m in db.query(StudentScholarshipMatch)
        .filter(StudentScholarshipMatch.user_id == current_user.id)
        .all()
    }

    scholarships: list[Scholarship] = []
    if payload.scholarship_id:
        target = (
            db.query(Scholarship)
            .filter(
                Scholarship.id == payload.scholarship_id.strip(),
                Scholarship.is_active.is_(True),
                Scholarship.verification_status.in_(VISIBLE_STATUSES),
            )
            .first()
        )
        if not target:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Requested scholarship was not found or is not yet verified.",
            )
        scholarships = [target]
    else:
        scholarships = (
            db.query(Scholarship)
            .filter(
                Scholarship.is_active.is_(True),
                Scholarship.verification_status.in_(VISIBLE_STATUSES),
            )
            .order_by(Scholarship.application_deadline.asc().nulls_last(), Scholarship.updated_at.desc())
            .limit(20)
            .all()
        )

    if not settings.gemini_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google Gemini API is not configured. Set GEMINI_API_KEY in the backend environment.",
        )

    allowed, retry_after = otp_limiter.check_and_hit(
        f"ai:user:{current_user.id}",
        max_requests=settings.GEMINI_RATE_LIMIT_MAX_REQUESTS,
        window_seconds=settings.GEMINI_RATE_LIMIT_WINDOW_SECONDS,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many AI assistant requests. Please wait before asking again.",
            headers={"Retry-After": str(retry_after)},
        )

    student_ctx = _build_minimal_student_context(current_user.profile)
    scholarships_ctx = [_serialize_scholarship_context(s, matches_by_sch.get(s.id)) for s in scholarships]

    # Deterministic counts computed directly by ScholarAlert (never by Gemini)
    eligible_count = sum(1 for c in scholarships_ctx if c["match_status"] == "ELIGIBLE")
    potential_count = sum(1 for c in scholarships_ctx if c["match_status"] == "POTENTIALLY_ELIGIBLE")
    not_eligible_count = sum(1 for c in scholarships_ctx if c["match_status"] == "NOT_ELIGIBLE")

    try:
        result = explain_scholarship_eligibility(
            question,
            student_summary=student_ctx,
            scholarships_context=scholarships_ctx,
        )
    except GeminiNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except GeminiServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return {
        "answer": result["text"],
        "model": result["model"],
        "grounded_scholarships": [
            {
                "id": c["id"],
                "scholarship_name": c["scholarship_name"],
                "provider": c["provider"],
                "match_status": c["match_status"],
                "application_deadline": c["application_deadline"],
                "official_application_url": c["official_application_url"],
            }
            for c in scholarships_ctx
        ],
        "match_summary": {
            "total_records_considered": len(scholarships_ctx),
            "eligible": eligible_count,
            "potentially_eligible": potential_count,
            "not_eligible": not_eligible_count,
        },
        "disclaimer": (
            "AI explanations are grounded in ScholarAlert's verified records. "
            "Final eligibility is determined by the deterministic matching engine and the official scholarship portal."
        ),
    }
