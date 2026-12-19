from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_student_user
from app.core.crypto import decrypt_float, encrypt_float
from app.db.models import StudentProfile, User
from app.db.session import get_db
from app.schemas import StudentProfilePublic, StudentProfileUpdate
from app.services.matcher import run_matching_for_student

router = APIRouter(prefix="/profile", tags=["Student Profile"])


def _to_profile_public(p: StudentProfile) -> StudentProfilePublic:
    return StudentProfilePublic(
        id=p.id,
        user_id=p.user_id,
        full_name=p.full_name,
        state=p.state,
        district=p.district,
        education_level=p.education_level,
        course=p.course,
        branch=p.branch,
        academic_year=p.academic_year,
        college_university=p.college_university,
        cgpa_or_percentage=p.cgpa_or_percentage,
        score_type=p.score_type,
        previous_academic_performance=p.previous_academic_performance,
        annual_family_income=decrypt_float(p.annual_family_income_encrypted),
        domicile_state=p.domicile_state,
        category=p.category,
        gender=p.gender,
        other_eligibility_details=p.other_eligibility_details or {},
        updated_at=p.updated_at,
    )


@router.get("", response_model=StudentProfilePublic)
def get_my_profile(current_user: User = Depends(get_student_user), db: Session = Depends(get_db)):
    profile = db.query(StudentProfile).filter(StudentProfile.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student profile not found.")
    return _to_profile_public(profile)


@router.put("", response_model=StudentProfilePublic)
def update_my_profile(
    payload: StudentProfileUpdate,
    current_user: User = Depends(get_student_user),
    db: Session = Depends(get_db),
):
    profile = db.query(StudentProfile).filter(StudentProfile.user_id == current_user.id).first()
    if not profile:
        profile = StudentProfile(user_id=current_user.id, full_name=payload.full_name or current_user.email)
        db.add(profile)
        db.flush()

    data = payload.model_dump(exclude_unset=True)
    if "annual_family_income" in data:
        profile.annual_family_income_encrypted = encrypt_float(data.pop("annual_family_income"))

    for key, val in data.items():
        setattr(profile, key, val)

    db.flush()
    db.refresh(current_user, attribute_names=["profile"])
    # Re-run deterministic eligibility matching whenever student profile updates
    run_matching_for_student(db, current_user)
    db.commit()
    db.refresh(profile)
    return _to_profile_public(profile)
