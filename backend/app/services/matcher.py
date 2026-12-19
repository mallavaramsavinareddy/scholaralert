from datetime import datetime, timezone
from typing import Any, List, Optional

from sqlalchemy.orm import Session

from app.core.crypto import decrypt_float
from app.db.models import (
    AdminUser,
    Scholarship,
    ScholarshipEligibilityRule,
    StudentProfile,
    StudentScholarshipMatch,
    User,
)


def _normalize_str(val: Optional[str]) -> str:
    return (val or "").strip().lower()


def _normalize_course(val: Optional[str]) -> str:
    return "".join(ch for ch in _normalize_str(val) if ch.isalnum())


def sync_rules_from_scholarship(db: Session, scholarship: Scholarship, verified: bool = False) -> None:
    """
    Create/refresh automatically synchronized ScholarshipEligibilityRule rows from the
    normalized Scholarship columns WITHOUT deleting custom admin-created rules
    (`is_auto_generated = False`).
    """
    existing_rules = (
        db.query(ScholarshipEligibilityRule)
        .filter(ScholarshipEligibilityRule.scholarship_id == scholarship.id)
        .all()
    )
    custom_field_names: set[str] = set()
    for r in existing_rules:
        if r.is_auto_generated:
            db.delete(r)
        else:
            custom_field_names.add(r.field_name)
    db.flush()

    def add_rule(field_name: str, operator: str, expected: Any, label: str) -> None:
        # Never overwrite or duplicate a field governed by a custom admin rule.
        if field_name in custom_field_names:
            return
        db.add(
            ScholarshipEligibilityRule(
                scholarship_id=scholarship.id,
                field_name=field_name,
                operator=operator,
                expected_value=expected,
                label=label,
                is_mandatory=True,
                is_verified=verified,
                is_auto_generated=True,
            )
        )

    if scholarship.minimum_cgpa is not None:
        add_rule("minimum_cgpa", "GTE", scholarship.minimum_cgpa, f"Minimum CGPA >= {scholarship.minimum_cgpa}")
    if scholarship.maximum_family_income is not None:
        add_rule(
            "maximum_family_income",
            "LTE",
            scholarship.maximum_family_income,
            f"Annual family income <= Rs. {scholarship.maximum_family_income:,.0f}",
        )
    if scholarship.eligible_courses:
        add_rule("course", "IN", scholarship.eligible_courses, f"Eligible courses: {', '.join(scholarship.eligible_courses)}")
    if scholarship.eligible_academic_years:
        add_rule(
            "academic_year",
            "IN",
            scholarship.eligible_academic_years,
            f"Eligible years: {', '.join(scholarship.eligible_academic_years)}",
        )
    if scholarship.eligible_states:
        add_rule("state", "IN", scholarship.eligible_states, f"Eligible states: {', '.join(scholarship.eligible_states)}")
    if scholarship.eligible_categories:
        add_rule(
            "category",
            "IN",
            scholarship.eligible_categories,
            f"Eligible categories: {', '.join(scholarship.eligible_categories)}",
        )
    db.flush()


def evaluate_rule(rule: ScholarshipEligibilityRule, profile: StudentProfile, income: Optional[float]) -> dict[str, Any]:
    """Deterministically evaluate a single eligibility rule against a student profile."""
    field = rule.field_name
    op = rule.operator
    expected = rule.expected_value
    label = rule.label or f"{field} {op} {expected}"

    if not rule.is_verified:
        return {
            "field_name": field,
            "label": label,
            "status": "NEEDS_VERIFICATION",
            "reason": "Rule has not been verified yet.",
            "is_mandatory": rule.is_mandatory,
        }

    student_val: Any = None
    if field == "minimum_cgpa":
        if profile.cgpa_or_percentage is None:
            return {
                "field_name": field,
                "label": label,
                "status": "NEEDS_VERIFICATION",
                "reason": "Student CGPA/percentage is missing in profile.",
                "is_mandatory": rule.is_mandatory,
            }

        score_type = (profile.score_type or "").strip().upper()
        required_cgpa = float(expected)

        if score_type == "CGPA":
            student_cgpa = float(profile.cgpa_or_percentage)
            passed = student_cgpa >= required_cgpa
            return {
                "field_name": field,
                "label": label,
                "status": "PASSED" if passed else "FAILED",
                "reason": f"Student CGPA {student_cgpa} vs required >= {required_cgpa}.",
                "is_mandatory": rule.is_mandatory,
            }

        if score_type == "PERCENTAGE":
            pct = float(profile.cgpa_or_percentage)
            details = profile.other_eligibility_details or {}
            factor = details.get("cgpa_conversion_factor")
            if factor is not None:
                try:
                    factor_val = float(factor)
                    if factor_val > 0:
                        converted = round(pct / factor_val, 2)
                        passed = converted >= required_cgpa
                        return {
                            "field_name": field,
                            "label": label,
                            "status": "PASSED" if passed else "FAILED",
                            "reason": (
                                f"Percentage {pct}% converted to CGPA {converted} using student-provided "
                                f"university conversion factor ({factor_val}) vs required >= {required_cgpa}. "
                                "Verify official university transcript conversion."
                            ),
                            "is_mandatory": rule.is_mandatory,
                        }
                except (TypeError, ValueError):
                    pass

            indicative_cbse = round(pct / 9.5, 2)
            return {
                "field_name": field,
                "label": label,
                "status": "NEEDS_VERIFICATION",
                "reason": (
                    f"Profile stores percentage ({pct}%), while requirement is CGPA >= {required_cgpa}. "
                    "University percentage-to-CGPA scales vary; no automatic conversion was applied "
                    f"(for reference only, dividing by 9.5 gives ~{indicative_cbse}, which is not universal). "
                    "Provide your CGPA or official conversion factor to verify."
                ),
                "is_mandatory": rule.is_mandatory,
            }

        return {
            "field_name": field,
            "label": label,
            "status": "NEEDS_VERIFICATION",
            "reason": (
                f"Grading scale '{profile.score_type or 'unknown'}' is unrecognized; "
                f"cannot reliably compare {profile.cgpa_or_percentage} against required CGPA >= {required_cgpa}."
            ),
            "is_mandatory": rule.is_mandatory,
        }

    if field == "maximum_family_income":
        student_val = income
        if student_val is None:
            return {
                "field_name": field,
                "label": label,
                "status": "NEEDS_VERIFICATION",
                "reason": "Annual family income is missing in profile.",
                "is_mandatory": rule.is_mandatory,
            }
        passed = float(student_val) <= float(expected)
        return {
            "field_name": field,
            "label": label,
            "status": "PASSED" if passed else "FAILED",
            "reason": f"Student income Rs. {student_val:,.0f} vs limit Rs. {float(expected):,.0f}.",
            "is_mandatory": rule.is_mandatory,
        }

    if field == "course":
        student_val = _normalize_str(profile.course)
    elif field == "academic_year":
        student_val = _normalize_str(profile.academic_year)
    elif field == "state":
        student_val = _normalize_str(profile.domicile_state or profile.state)
    elif field == "category":
        student_val = _normalize_str(profile.category)
    elif field == "gender":
        student_val = _normalize_str(profile.gender)
    elif field == "education_level":
        student_val = _normalize_str(profile.education_level)
    elif field == "college_university":
        student_val = _normalize_str(profile.college_university)
    else:
        details = profile.other_eligibility_details or {}
        raw = details.get(field)
        student_val = _normalize_str(str(raw)) if raw is not None else ""

    if not student_val:
        return {
            "field_name": field,
            "label": label,
            "status": "NEEDS_VERIFICATION",
            "reason": f"Profile field '{field}' is missing.",
            "is_mandatory": rule.is_mandatory,
        }

    if op == "IN":
        allowed = [_normalize_str(str(x)) for x in (expected if isinstance(expected, list) else [expected])]
        if "all" in allowed or "any" in allowed:
            passed = True
        elif field == "course":
            student_course_key = _normalize_course(student_val)
            passed = any(_normalize_course(a) == student_course_key for a in allowed)
        else:
            passed = student_val in allowed
    elif op == "EQ":
        if field == "course":
            passed = _normalize_course(student_val) == _normalize_course(str(expected))
        else:
            passed = student_val == _normalize_str(str(expected))
    elif op == "CONTAINS":
        passed = _normalize_str(str(expected)) in student_val
    else:
        return {
            "field_name": field,
            "label": label,
            "status": "NEEDS_VERIFICATION",
            "reason": f"Unsupported operator '{op}'.",
            "is_mandatory": rule.is_mandatory,
        }

    return {
        "field_name": field,
        "label": label,
        "status": "PASSED" if passed else "FAILED",
        "reason": f"Profile value '{student_val}' {'matches' if passed else 'does not match'} requirement.",
        "is_mandatory": rule.is_mandatory,
    }


def evaluate_scholarship_for_student(
    scholarship: Scholarship,
    rules: List[ScholarshipEligibilityRule],
    profile: StudentProfile,
) -> tuple[str, list[dict[str, Any]], str]:
    """
    Returns (overall_status, rule_evaluations, summary).
    Never assumes missing conditions are satisfied.
    """
    if not rules:
        return (
            "POTENTIALLY_ELIGIBLE",
            [
                {
                    "field_name": "eligibility_rules",
                    "label": "Eligibility criteria",
                    "status": "NEEDS_VERIFICATION",
                    "reason": "Structured eligibility rules have not been verified yet; check official portal.",
                    "is_mandatory": True,
                }
            ],
            "Needs verification (no verified rules yet)",
        )

    income = decrypt_float(profile.annual_family_income_encrypted)
    evaluations = [evaluate_rule(rule, profile, income) for rule in rules]

    mandatory_evals = [e for e in evaluations if e.get("is_mandatory", True)]
    failed = sum(1 for e in mandatory_evals if e["status"] == "FAILED")
    needs_verif = sum(1 for e in mandatory_evals if e["status"] == "NEEDS_VERIFICATION")
    passed = sum(1 for e in mandatory_evals if e["status"] == "PASSED")

    if failed > 0:
        status = "NOT_ELIGIBLE"
    elif needs_verif > 0:
        status = "POTENTIALLY_ELIGIBLE"
    else:
        status = "ELIGIBLE"

    summary = f"{passed} passed, {needs_verif} needs verification, {failed} failed"
    return status, evaluations, summary


def run_matching_for_scholarship(db: Session, scholarship: Scholarship) -> list[StudentScholarshipMatch]:
    """Evaluate a single active, non-rejected scholarship against all active student profiles."""
    if not scholarship.is_active or scholarship.verification_status in ("REJECTED", "PENDING_REVIEW"):
        return []

    rules = (
        db.query(ScholarshipEligibilityRule)
        .filter(ScholarshipEligibilityRule.scholarship_id == scholarship.id)
        .all()
    )
    users = (
        db.query(User)
        .join(StudentProfile, StudentProfile.user_id == User.id)
        .outerjoin(AdminUser, AdminUser.user_id == User.id)
        .filter(User.is_active.is_(True), AdminUser.id.is_(None))
        .all()
    )

    updated_matches: list[StudentScholarshipMatch] = []
    now = datetime.now(timezone.utc)
    for user in users:
        if not user.profile:
            continue
        status, evals, summary = evaluate_scholarship_for_student(scholarship, rules, user.profile)
        existing = (
            db.query(StudentScholarshipMatch)
            .filter(
                StudentScholarshipMatch.user_id == user.id,
                StudentScholarshipMatch.scholarship_id == scholarship.id,
            )
            .first()
        )
        if existing:
            existing.status = status
            existing.rule_evaluations = evals
            existing.score_summary = summary
            existing.last_matched_at = now
            match = existing
        else:
            match = StudentScholarshipMatch(
                user_id=user.id,
                scholarship_id=scholarship.id,
                status=status,
                rule_evaluations=evals,
                score_summary=summary,
                last_matched_at=now,
            )
            db.add(match)
        updated_matches.append(match)
    db.flush()
    return updated_matches


def run_matching_for_student(db: Session, user: User) -> list[StudentScholarshipMatch]:
    """Re-evaluate all eligible-for-display scholarships for one student (e.g., after profile update)."""
    if not user.profile:
        return []
    scholarships = (
        db.query(Scholarship)
        .filter(
            Scholarship.is_active.is_(True),
            Scholarship.verification_status.in_(["LIVE_OFFICIAL", "VERIFIED_IMPORT", "TEST_FIXTURE"]),
        )
        .all()
    )
    now = datetime.now(timezone.utc)
    results: list[StudentScholarshipMatch] = []
    for sch in scholarships:
        rules = (
            db.query(ScholarshipEligibilityRule)
            .filter(ScholarshipEligibilityRule.scholarship_id == sch.id)
            .all()
        )
        status, evals, summary = evaluate_scholarship_for_student(sch, rules, user.profile)
        existing = (
            db.query(StudentScholarshipMatch)
            .filter(
                StudentScholarshipMatch.user_id == user.id,
                StudentScholarshipMatch.scholarship_id == sch.id,
            )
            .first()
        )
        if existing:
            existing.status = status
            existing.rule_evaluations = evals
            existing.score_summary = summary
            existing.last_matched_at = now
            results.append(existing)
        else:
            match = StudentScholarshipMatch(
                user_id=user.id,
                scholarship_id=sch.id,
                status=status,
                rule_evaluations=evals,
                score_summary=summary,
                last_matched_at=now,
            )
            db.add(match)
            results.append(match)
    db.flush()
    return results
