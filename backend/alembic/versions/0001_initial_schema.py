"""Initial schema for all 11 ScholarAlert relational tables.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-18
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("is_email_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("consent_profile_storage", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("consent_email_notifications", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("consent_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unsubscribe_token", sa.String(128), nullable=False, unique=True),
        sa.Column("notification_preferences", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_unsubscribe_token", "users", ["unsubscribe_token"], unique=True)

    op.create_table(
        "admin_users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "student_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("state", sa.String(120), nullable=True),
        sa.Column("district", sa.String(120), nullable=True),
        sa.Column("education_level", sa.String(100), nullable=True),
        sa.Column("course", sa.String(150), nullable=True),
        sa.Column("branch", sa.String(150), nullable=True),
        sa.Column("academic_year", sa.String(50), nullable=True),
        sa.Column("college_university", sa.String(255), nullable=True),
        sa.Column("cgpa_or_percentage", sa.Float(), nullable=True),
        sa.Column("score_type", sa.String(20), nullable=False, server_default="CGPA"),
        sa.Column("previous_academic_performance", sa.String(255), nullable=True),
        sa.Column("annual_family_income_encrypted", sa.Text(), nullable=True),
        sa.Column("domicile_state", sa.String(120), nullable=True),
        sa.Column("category", sa.String(80), nullable=True),
        sa.Column("gender", sa.String(40), nullable=True),
        sa.Column("other_eligibility_details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_student_profiles_user_id", "student_profiles", ["user_id"], unique=True)
    op.create_index("ix_student_profiles_state", "student_profiles", ["state"])
    op.create_index("ix_student_profiles_course", "student_profiles", ["course"])
    op.create_index("ix_student_profiles_domicile_state", "student_profiles", ["domicile_state"])
    op.create_index("ix_student_profiles_category", "student_profiles", ["category"])
    op.create_index("ix_student_profiles_education_level", "student_profiles", ["education_level"])

    op.create_table(
        "scholarship_sources",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False, unique=True),
        sa.Column("official_url", sa.String(500), nullable=False),
        sa.Column("adapter_type", sa.String(64), nullable=False),
        sa.Column("retrieval_method", sa.String(64), nullable=False),
        sa.Column("access_status", sa.String(64), nullable=False),
        sa.Column("verification_status", sa.String(64), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("check_interval_minutes", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("config_json", sa.JSON(), nullable=True),
        sa.Column("robots_txt_status", sa.String(120), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_successful_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_failed_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "scholarships",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("scholarship_sources.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_identifier", sa.String(255), nullable=False),
        sa.Column("scholarship_name", sa.String(300), nullable=False),
        sa.Column("provider", sa.String(255), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("scholarship_type", sa.String(100), nullable=True),
        sa.Column("eligible_courses", sa.JSON(), nullable=True),
        sa.Column("eligible_academic_years", sa.JSON(), nullable=True),
        sa.Column("minimum_cgpa", sa.Float(), nullable=True),
        sa.Column("maximum_family_income", sa.Float(), nullable=True),
        sa.Column("eligible_states", sa.JSON(), nullable=True),
        sa.Column("eligible_categories", sa.JSON(), nullable=True),
        sa.Column("other_eligibility_conditions", sa.JSON(), nullable=True),
        sa.Column("application_start_date", sa.Date(), nullable=True),
        sa.Column("application_deadline", sa.Date(), nullable=True),
        sa.Column("required_documents", sa.JSON(), nullable=True),
        sa.Column("official_source_url", sa.String(500), nullable=False),
        sa.Column("official_application_url", sa.String(500), nullable=True),
        sa.Column("retrieval_method", sa.String(64), nullable=False),
        sa.Column("verification_status", sa.String(64), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_id", "source_identifier", name="uq_scholarship_source_identifier"),
    )
    op.create_index("ix_scholarships_source_id", "scholarships", ["source_id"])
    op.create_index("ix_scholarships_name", "scholarships", ["scholarship_name"])
    op.create_index("ix_scholarships_deadline", "scholarships", ["application_deadline"])
    op.create_index("ix_scholarships_status", "scholarships", ["verification_status"])
    op.create_index("ix_scholarships_content_hash", "scholarships", ["content_hash"])

    op.create_table(
        "scholarship_eligibility_rules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("scholarship_id", sa.String(36), sa.ForeignKey("scholarships.id", ondelete="CASCADE"), nullable=False),
        sa.Column("field_name", sa.String(100), nullable=False),
        sa.Column("operator", sa.String(32), nullable=False),
        sa.Column("expected_value", sa.JSON(), nullable=False),
        sa.Column("label", sa.String(255), nullable=True),
        sa.Column("is_mandatory", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_eligibility_rules_scholarship_id", "scholarship_eligibility_rules", ["scholarship_id"])

    op.create_table(
        "scholarship_change_history",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("scholarship_id", sa.String(36), sa.ForeignKey("scholarships.id", ondelete="CASCADE"), nullable=False),
        sa.Column("change_type", sa.String(64), nullable=False),
        sa.Column("field_name", sa.String(100), nullable=False),
        sa.Column("old_value", sa.JSON(), nullable=True),
        sa.Column("new_value", sa.JSON(), nullable=True),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notifications_dispatched", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_change_history_scholarship_id", "scholarship_change_history", ["scholarship_id"])
    op.create_index("ix_change_history_change_type", "scholarship_change_history", ["change_type"])
    op.create_index("ix_change_history_detected_at", "scholarship_change_history", ["detected_at"])

    op.create_table(
        "student_scholarship_matches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scholarship_id", sa.String(36), sa.ForeignKey("scholarships.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("rule_evaluations", sa.JSON(), nullable=False),
        sa.Column("score_summary", sa.String(255), nullable=False, server_default=""),
        sa.Column("notified_for_hash", sa.String(64), nullable=True),
        sa.Column("last_matched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "scholarship_id", name="uq_student_scholarship_match"),
    )
    op.create_index("ix_matches_user_status", "student_scholarship_matches", ["user_id", "status"])

    op.create_table(
        "email_notifications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scholarship_id", sa.String(36), sa.ForeignKey("scholarships.id", ondelete="SET NULL"), nullable=True),
        sa.Column("change_history_id", sa.String(36), sa.ForeignKey("scholarship_change_history.id", ondelete="SET NULL"), nullable=True),
        sa.Column("notification_type", sa.String(48), nullable=False),
        sa.Column("subject", sa.String(300), nullable=False),
        sa.Column("body_preview", sa.Text(), nullable=False),
        sa.Column("dedup_key", sa.String(255), nullable=False, unique=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("provider_message_id", sa.String(255), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_email_notifications_user_id", "email_notifications", ["user_id"])
    op.create_index("ix_email_notifications_dedup_key", "email_notifications", ["dedup_key"], unique=True)
    op.create_index("ix_email_notifications_status", "email_notifications", ["status"])

    op.create_table(
        "email_verifications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(128), nullable=False),
        sa.Column("otp_hash", sa.String(128), nullable=True),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_email_verifications_user_id", "email_verifications", ["user_id"])
    op.create_index("ix_email_verifications_token_hash", "email_verifications", ["token_hash"])

    op.create_table(
        "monitoring_logs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("scholarship_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("records_fetched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("records_new", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("records_updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
    )
    op.create_index("ix_monitoring_logs_source_id", "monitoring_logs", ["source_id"])
    op.create_index("ix_monitoring_logs_started_at", "monitoring_logs", ["started_at"])


def downgrade() -> None:
    op.drop_table("monitoring_logs")
    op.drop_table("email_verifications")
    op.drop_table("email_notifications")
    op.drop_table("student_scholarship_matches")
    op.drop_table("scholarship_change_history")
    op.drop_table("scholarship_eligibility_rules")
    op.drop_table("scholarships")
    op.drop_table("scholarship_sources")
    op.drop_table("student_profiles")
    op.drop_table("admin_users")
    op.drop_table("users")
