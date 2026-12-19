from datetime import date, datetime
from typing import Any, List, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.url_security import validate_public_http_url


# ---------- Auth & User ----------
class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=200)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    state: Optional[str] = Field(None, max_length=120)
    district: Optional[str] = Field(None, max_length=120)
    consent_profile_storage: bool = True
    consent_email_notifications: bool = True

    @field_validator("consent_profile_storage")
    @classmethod
    def must_consent_storage(cls, v: bool) -> bool:
        if not v:
            raise ValueError("Consent for profile storage is required to register.")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: "UserPublic"


class VerifyEmailRequest(BaseModel):
    token: Optional[str] = None
    email: Optional[EmailStr] = None
    otp: Optional[str] = None


class NotificationPreferences(BaseModel):
    new_matches: bool = True
    eligibility_changes: bool = True
    deadline_extensions: bool = True
    deadline_reminder_30d: bool = True
    deadline_reminder_7d: bool = True


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    email: str
    is_email_verified: bool
    is_admin: bool = False
    admin_role: Optional[str] = None
    consent_profile_storage: bool
    consent_email_notifications: bool
    notification_preferences: dict[str, Any]
    created_at: datetime


class UpdateSettingsRequest(BaseModel):
    consent_email_notifications: Optional[bool] = None
    notification_preferences: Optional[NotificationPreferences] = None


# ---------- Student Profile ----------
class StudentProfileUpdate(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=200)
    state: Optional[str] = Field(None, max_length=120)
    district: Optional[str] = Field(None, max_length=120)
    education_level: Optional[str] = Field(None, max_length=100)
    course: Optional[str] = Field(None, max_length=150)
    branch: Optional[str] = Field(None, max_length=150)
    academic_year: Optional[str] = Field(None, max_length=50)
    college_university: Optional[str] = Field(None, max_length=255)
    cgpa_or_percentage: Optional[float] = Field(None, ge=0, le=100)
    score_type: Optional[str] = Field("CGPA", pattern="^(CGPA|PERCENTAGE)$")
    previous_academic_performance: Optional[str] = Field(None, max_length=255)
    annual_family_income: Optional[float] = Field(None, ge=0)
    domicile_state: Optional[str] = Field(None, max_length=120)
    category: Optional[str] = Field(None, max_length=80)
    gender: Optional[str] = Field(None, max_length=40)
    other_eligibility_details: Optional[dict[str, Any]] = None


class StudentProfilePublic(BaseModel):
    id: str
    user_id: str
    full_name: str
    state: Optional[str] = None
    district: Optional[str] = None
    education_level: Optional[str] = None
    course: Optional[str] = None
    branch: Optional[str] = None
    academic_year: Optional[str] = None
    college_university: Optional[str] = None
    cgpa_or_percentage: Optional[float] = None
    score_type: str = "CGPA"
    previous_academic_performance: Optional[str] = None
    annual_family_income: Optional[float] = None
    domicile_state: Optional[str] = None
    category: Optional[str] = None
    gender: Optional[str] = None
    other_eligibility_details: Optional[dict[str, Any]] = None
    updated_at: datetime


# ---------- Scholarship & Rules ----------
class EligibilityRuleSchema(BaseModel):
    id: Optional[str] = None
    field_name: str
    operator: str
    expected_value: Any
    label: Optional[str] = None
    is_mandatory: bool = True
    is_verified: bool = False


class ScholarshipBase(BaseModel):
    source_id: str
    source_identifier: str
    scholarship_name: str = Field(..., min_length=2, max_length=300)
    provider: Optional[str] = None
    description: Optional[str] = None
    scholarship_type: Optional[str] = None
    eligible_courses: Optional[List[str]] = None
    eligible_academic_years: Optional[List[str]] = None
    minimum_cgpa: Optional[float] = None
    maximum_family_income: Optional[float] = None
    eligible_states: Optional[List[str]] = None
    eligible_categories: Optional[List[str]] = None
    other_eligibility_conditions: Optional[dict[str, Any]] = None
    application_start_date: Optional[date] = None
    application_deadline: Optional[date] = None
    required_documents: Optional[List[str]] = None
    official_source_url: str
    official_application_url: Optional[str] = None
    retrieval_method: str = "MANUAL_IMPORT"
    verification_status: str = "PENDING_REVIEW"

    @field_validator("official_source_url")
    @classmethod
    def check_source_url(cls, v: str) -> str:
        return validate_public_http_url(v)

    @field_validator("official_application_url")
    @classmethod
    def check_application_url(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        return validate_public_http_url(v)


class ScholarshipPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    source_id: str
    source_identifier: str
    scholarship_name: str
    provider: Optional[str] = None
    description: Optional[str] = None
    scholarship_type: Optional[str] = None
    eligible_courses: Optional[List[str]] = None
    eligible_academic_years: Optional[List[str]] = None
    minimum_cgpa: Optional[float] = None
    maximum_family_income: Optional[float] = None
    eligible_states: Optional[List[str]] = None
    eligible_categories: Optional[List[str]] = None
    other_eligibility_conditions: Optional[dict[str, Any]] = None
    application_start_date: Optional[date] = None
    application_deadline: Optional[date] = None
    required_documents: Optional[List[str]] = None
    official_source_url: str
    official_application_url: Optional[str] = None
    retrieval_method: str
    verification_status: str
    content_hash: str
    is_active: bool
    last_verified_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    source_name: Optional[str] = None
    match_status: Optional[str] = None
    rule_evaluations: Optional[list[dict[str, Any]]] = None
    score_summary: Optional[str] = None


class ChangeHistoryPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    scholarship_id: str
    change_type: str
    field_name: str
    old_value: Any
    new_value: Any
    detected_at: datetime
    notifications_dispatched: int


class SourcePublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    official_url: str
    adapter_type: str
    retrieval_method: str
    access_status: str
    verification_status: str
    is_enabled: bool
    check_interval_minutes: int
    robots_txt_status: Optional[str] = None
    last_checked_at: Optional[datetime] = None
    last_successful_sync_at: Optional[datetime] = None
    last_failed_sync_at: Optional[datetime] = None
    last_error: Optional[str] = None


class MonitoringLogPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    source_id: str
    source_name: Optional[str] = None
    started_at: datetime
    finished_at: Optional[datetime] = None
    status: str
    records_fetched: int
    records_new: int
    records_updated: int
    error_message: Optional[str] = None


class NotificationPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    scholarship_id: Optional[str] = None
    scholarship_name: Optional[str] = None
    notification_type: str
    subject: str
    body_preview: str
    provider: str
    status: str
    attempts: int
    last_error: Optional[str] = None
    sent_at: Optional[datetime] = None
    created_at: datetime


# ---------- Admin ----------
class AdminScholarshipCreate(BaseModel):
    source_id: str
    source_identifier: str = Field(..., min_length=2, max_length=255)
    scholarship_name: str = Field(..., min_length=2, max_length=300)
    provider: Optional[str] = None
    description: Optional[str] = None
    scholarship_type: Optional[str] = None
    eligible_courses: Optional[List[str]] = None
    eligible_academic_years: Optional[List[str]] = None
    minimum_cgpa: Optional[float] = Field(None, ge=0, le=100)
    maximum_family_income: Optional[float] = Field(None, ge=0)
    eligible_states: Optional[List[str]] = None
    eligible_categories: Optional[List[str]] = None
    other_eligibility_conditions: Optional[dict[str, Any]] = None
    application_start_date: Optional[date] = None
    application_deadline: Optional[date] = None
    required_documents: Optional[List[str]] = None
    official_source_url: str
    official_application_url: Optional[str] = None
    verification_status: str = Field(
        "VERIFIED_IMPORT",
        pattern="^(VERIFIED_IMPORT|PENDING_REVIEW|LIVE_OFFICIAL|TEST_FIXTURE|REJECTED)$",
    )

    @field_validator("official_source_url")
    @classmethod
    def check_create_source_url(cls, v: str) -> str:
        return validate_public_http_url(v)

    @field_validator("official_application_url")
    @classmethod
    def check_create_application_url(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        return validate_public_http_url(v)


class AdminScholarshipUpdate(BaseModel):
    scholarship_name: Optional[str] = None
    provider: Optional[str] = None
    description: Optional[str] = None
    scholarship_type: Optional[str] = None
    eligible_courses: Optional[List[str]] = None
    eligible_academic_years: Optional[List[str]] = None
    minimum_cgpa: Optional[float] = None
    maximum_family_income: Optional[float] = None
    eligible_states: Optional[List[str]] = None
    eligible_categories: Optional[List[str]] = None
    other_eligibility_conditions: Optional[dict[str, Any]] = None
    application_start_date: Optional[date] = None
    application_deadline: Optional[date] = None
    required_documents: Optional[List[str]] = None
    official_source_url: Optional[str] = None
    official_application_url: Optional[str] = None
    verification_status: Optional[str] = Field(
        None,
        pattern="^(VERIFIED_IMPORT|PENDING_REVIEW|LIVE_OFFICIAL|TEST_FIXTURE|REJECTED)$",
    )
    is_active: Optional[bool] = None
    rules: Optional[List[EligibilityRuleSchema]] = None

    @field_validator("official_source_url", "official_application_url")
    @classmethod
    def check_update_urls(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        return validate_public_http_url(v)


class AdminApproveRequest(BaseModel):
    decision: str = Field(..., pattern="^(APPROVE|REJECT)$")
    verification_status: Optional[str] = Field(
        None,
        pattern="^(VERIFIED_IMPORT|LIVE_OFFICIAL|TEST_FIXTURE)$",
    )


class AdminBulkReviewRequest(BaseModel):
    scholarship_ids: List[str] = Field(..., min_length=1, max_length=100)
    decision: str = Field(..., pattern="^(APPROVE|REJECT)$")
    verification_status: Optional[str] = Field(
        None,
        pattern="^(VERIFIED_IMPORT|LIVE_OFFICIAL|TEST_FIXTURE)$",
    )
