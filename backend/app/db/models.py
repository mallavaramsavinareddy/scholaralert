from datetime import datetime, date, timezone
from typing import Any, List, Optional
import uuid

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    consent_profile_storage: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    consent_email_notifications: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    consent_timestamp: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    unsubscribe_token: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    notification_preferences: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        default=lambda: {
            "new_matches": True,
            "eligibility_changes": True,
            "deadline_extensions": True,
            "deadline_reminder_30d": True,
            "deadline_reminder_7d": True,
        },
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    profile: Mapped[Optional["StudentProfile"]] = relationship(
        "StudentProfile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    admin_record: Mapped[Optional["AdminUser"]] = relationship(
        "AdminUser", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    verifications: Mapped[List["EmailVerification"]] = relationship(
        "EmailVerification", back_populates="user", cascade="all, delete-orphan"
    )
    matches: Mapped[List["StudentScholarshipMatch"]] = relationship(
        "StudentScholarshipMatch", back_populates="user", cascade="all, delete-orphan"
    )
    notifications: Mapped[List["EmailNotification"]] = relationship(
        "EmailNotification", back_populates="user", cascade="all, delete-orphan"
    )


class AdminUser(Base):
    __tablename__ = "admin_users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="ADMIN", nullable=False)  # ADMIN | SUPER_ADMIN
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user: Mapped["User"] = relationship("User", back_populates="admin_record")


class StudentProfile(Base):
    __tablename__ = "student_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )

    # Personal (NO Aadhaar, bank details, or portal passwords)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    state: Mapped[Optional[str]] = mapped_column(String(120), index=True, nullable=True)
    district: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)

    # Academic
    education_level: Mapped[Optional[str]] = mapped_column(String(100), index=True, nullable=True)
    course: Mapped[Optional[str]] = mapped_column(String(150), index=True, nullable=True)
    branch: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    academic_year: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    college_university: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    cgpa_or_percentage: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    score_type: Mapped[str] = mapped_column(String(20), default="CGPA", nullable=False)  # CGPA | PERCENTAGE
    previous_academic_performance: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # Eligibility (income stored encrypted using Fernet)
    annual_family_income_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    domicile_state: Mapped[Optional[str]] = mapped_column(String(120), index=True, nullable=True)
    category: Mapped[Optional[str]] = mapped_column(String(80), index=True, nullable=True)
    gender: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    other_eligibility_details: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, default=dict, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    user: Mapped["User"] = relationship("User", back_populates="profile")


class ScholarshipSource(Base):
    __tablename__ = "scholarship_sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    official_url: Mapped[str] = mapped_column(String(500), nullable=False)
    adapter_type: Mapped[str] = mapped_column(String(64), nullable=False)  # nsp, telangana_epass, datagovin, rss, pdf, manual, test_fixture
    retrieval_method: Mapped[str] = mapped_column(String(64), nullable=False)  # OFFICIAL_API | PERMITTED_WEB_MONITOR | RSS_FEED | PDF_ANNOUNCEMENT | MANUAL_IMPORT | TEST_FIXTURE
    access_status: Mapped[str] = mapped_column(String(64), default="UNKNOWN", nullable=False)  # ACTIVE | RESTRICTED | MANUAL_ONLY | ERROR | BLOCKED_ROBOTS
    verification_status: Mapped[str] = mapped_column(String(64), default="UNVERIFIED", nullable=False)  # VERIFIED_OFFICIAL | UNVERIFIED | TEST_SOURCE
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    check_interval_minutes: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    config_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, default=dict, nullable=True)
    robots_txt_status: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_successful_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_failed_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    scholarships: Mapped[List["Scholarship"]] = relationship("Scholarship", back_populates="source")
    monitoring_logs: Mapped[List["MonitoringLog"]] = relationship(
        "MonitoringLog", back_populates="source", cascade="all, delete-orphan"
    )


class Scholarship(Base):
    __tablename__ = "scholarships"
    __table_args__ = (
        UniqueConstraint("source_id", "source_identifier", name="uq_scholarship_source_identifier"),
        Index("ix_scholarships_deadline", "application_deadline"),
        Index("ix_scholarships_status", "verification_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    source_id: Mapped[str] = mapped_column(String(36), ForeignKey("scholarship_sources.id", ondelete="RESTRICT"), index=True, nullable=False)
    source_identifier: Mapped[str] = mapped_column(String(255), nullable=False)

    scholarship_name: Mapped[str] = mapped_column(String(300), index=True, nullable=False)
    provider: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    scholarship_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)  # Merit | Means | Welfare | Overseas | Fellowship

    # Eligibility fields — NULL allowed, never invented
    eligible_courses: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    eligible_academic_years: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    minimum_cgpa: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    maximum_family_income: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    eligible_states: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    eligible_categories: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    other_eligibility_conditions: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    # Dates & Documents
    application_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    application_deadline: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    required_documents: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)

    # Provenance
    official_source_url: Mapped[str] = mapped_column(String(500), nullable=False)
    official_application_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    retrieval_method: Mapped[str] = mapped_column(String(64), nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(64), default="PENDING_REVIEW", nullable=False
    )  # LIVE_OFFICIAL | VERIFIED_IMPORT | PENDING_REVIEW | TEST_FIXTURE | REJECTED
    content_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    last_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    source: Mapped["ScholarshipSource"] = relationship("ScholarshipSource", back_populates="scholarships")
    eligibility_rules: Mapped[List["ScholarshipEligibilityRule"]] = relationship(
        "ScholarshipEligibilityRule", back_populates="scholarship", cascade="all, delete-orphan"
    )
    change_history: Mapped[List["ScholarshipChangeHistory"]] = relationship(
        "ScholarshipChangeHistory", back_populates="scholarship", cascade="all, delete-orphan"
    )
    matches: Mapped[List["StudentScholarshipMatch"]] = relationship(
        "StudentScholarshipMatch", back_populates="scholarship", cascade="all, delete-orphan"
    )
    notifications: Mapped[List["EmailNotification"]] = relationship(
        "EmailNotification", back_populates="scholarship", cascade="all, delete-orphan"
    )


class ScholarshipEligibilityRule(Base):
    __tablename__ = "scholarship_eligibility_rules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    scholarship_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("scholarships.id", ondelete="CASCADE"), index=True, nullable=False
    )
    field_name: Mapped[str] = mapped_column(String(100), nullable=False)  # minimum_cgpa, maximum_family_income, course, state, category, academic_year
    operator: Mapped[str] = mapped_column(String(32), nullable=False)  # GTE | LTE | IN | EQ | CONTAINS
    expected_value: Mapped[Any] = mapped_column(JSON, nullable=False)
    label: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Distinguishes automatically synchronized rules from custom admin-created rules.
    is_auto_generated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    scholarship: Mapped["Scholarship"] = relationship("Scholarship", back_populates="eligibility_rules")


class ScholarshipChangeHistory(Base):
    __tablename__ = "scholarship_change_history"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    scholarship_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("scholarships.id", ondelete="CASCADE"), index=True, nullable=False
    )
    change_type: Mapped[str] = mapped_column(
        String(64), index=True, nullable=False
    )  # NEW | DEADLINE_EXTENDED | DEADLINE_CHANGED | REOPENED | ELIGIBILITY_CHANGED | DOCUMENTS_CHANGED | LINK_CHANGED | INFO_UPDATED
    field_name: Mapped[str] = mapped_column(String(100), nullable=False)
    old_value: Mapped[Any] = mapped_column(JSON, nullable=True)
    new_value: Mapped[Any] = mapped_column(JSON, nullable=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True, nullable=False)
    notifications_dispatched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    scholarship: Mapped["Scholarship"] = relationship("Scholarship", back_populates="change_history")


class StudentScholarshipMatch(Base):
    __tablename__ = "student_scholarship_matches"
    __table_args__ = (
        UniqueConstraint("user_id", "scholarship_id", name="uq_student_scholarship_match"),
        Index("ix_matches_user_status", "user_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    scholarship_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("scholarships.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # ELIGIBLE | POTENTIALLY_ELIGIBLE | NOT_ELIGIBLE
    rule_evaluations: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    score_summary: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    notified_for_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    last_matched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user: Mapped["User"] = relationship("User", back_populates="matches")
    scholarship: Mapped["Scholarship"] = relationship("Scholarship", back_populates="matches")


class EmailNotification(Base):
    __tablename__ = "email_notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    scholarship_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("scholarships.id", ondelete="SET NULL"), index=True, nullable=True
    )
    change_history_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("scholarship_change_history.id", ondelete="SET NULL"), nullable=True
    )
    notification_type: Mapped[str] = mapped_column(
        String(48), index=True, nullable=False
    )  # VERIFICATION | NEW_MATCH | ELIGIBILITY_CHANGE | DEADLINE_EXTENDED | REOPENED | DEADLINE_7D | DEADLINE_30D | UPDATE_ALERT
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    body_preview: Mapped[str] = mapped_column(Text, nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), default="DRY_RUN", nullable=False)  # BREVO | SMTP | DRY_RUN
    # Honest status: NEVER mark DRY_RUN as SENT!
    status: Mapped[str] = mapped_column(
        String(32), default="PENDING", index=True, nullable=False
    )  # PENDING | SENT | DRY_RUN | FAILED | SKIPPED_UNSUBSCRIBED | SKIPPED_UNVERIFIED
    provider_message_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user: Mapped["User"] = relationship("User", back_populates="notifications")
    scholarship: Mapped[Optional["Scholarship"]] = relationship("Scholarship", back_populates="notifications")


class EmailVerification(Base):
    __tablename__ = "email_verifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    otp_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    purpose: Mapped[str] = mapped_column(String(32), default="VERIFY_EMAIL", nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user: Mapped["User"] = relationship("User", back_populates="verifications")


class MonitoringLog(Base):
    __tablename__ = "monitoring_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("scholarship_sources.id", ondelete="CASCADE"), index=True, nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True, nullable=False)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="RUNNING", nullable=False)  # RUNNING | SUCCESS | PARTIAL | FAILED | BLOCKED_ROBOTS | SKIPPED
    records_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    records_new: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    records_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    details: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)

    source: Mapped["ScholarshipSource"] = relationship("ScholarshipSource", back_populates="monitoring_logs")
