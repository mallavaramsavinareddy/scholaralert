import logging
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from app.adapters.registry import get_adapter_for_source
from app.db.models import (
    MonitoringLog,
    Scholarship,
    ScholarshipChangeHistory,
    ScholarshipSource,
    StudentScholarshipMatch,
    User,
)
from app.services.change_detector import detect_and_record_changes, compute_content_hash
from app.services.email import dispatch_notification, send_change_email, send_match_email
from app.services.matcher import run_matching_for_scholarship, sync_rules_from_scholarship

logger = logging.getLogger(__name__)


def _parse_date(val) -> date | None:
    if val is None or isinstance(val, date):
        return val
    if isinstance(val, str) and val.strip():
        return date.fromisoformat(val.strip()[:10])
    return None


def sync_single_source(db: Session, source: ScholarshipSource, auto_verify_test_fixtures: bool = True) -> MonitoringLog:
    """
    Execute the complete monitoring pipeline for one ScholarshipSource:
    fetch -> extract -> normalize -> validate -> dedup/change-detect -> match -> notify.
    """
    now = datetime.now(timezone.utc)
    log = MonitoringLog(source_id=source.id, started_at=now, status="RUNNING")
    db.add(log)
    db.flush()

    source.last_checked_at = now
    adapter = get_adapter_for_source(source)

    try:
        fetch_result = adapter.fetch_scholarships()
        if fetch_result.robots_txt_status:
            source.robots_txt_status = fetch_result.robots_txt_status

        if not fetch_result.ok:
            source.last_failed_sync_at = datetime.now(timezone.utc)
            source.last_error = fetch_result.error
            if fetch_result.status == "BLOCKED_ROBOTS":
                source.access_status = "BLOCKED_ROBOTS"
            elif fetch_result.status == "FAILED":
                source.access_status = "ERROR"
            log.status = fetch_result.status
            log.error_message = fetch_result.error
            log.finished_at = datetime.now(timezone.utc)
            db.commit()
            return log

        if fetch_result.status == "SKIPPED":
            log.status = "SKIPPED"
            log.error_message = fetch_result.error
            log.finished_at = datetime.now(timezone.utc)
            db.commit()
            return log

        extracted = adapter.extract_information(fetch_result.raw_items)
        normalized = adapter.normalize_data(extracted)
        valid_items = adapter.validate_data(normalized)

        new_count = 0
        updated_count = 0

        for item in valid_items:
            existing = (
                db.query(Scholarship)
                .filter(
                    Scholarship.source_id == source.id,
                    Scholarship.source_identifier == item["source_identifier"],
                )
                .first()
            )
            if existing is None:
                sch = Scholarship(
                    source_id=source.id,
                    source_identifier=item["source_identifier"],
                    scholarship_name=item["scholarship_name"],
                    provider=item.get("provider"),
                    description=item.get("description"),
                    scholarship_type=item.get("scholarship_type"),
                    eligible_courses=item.get("eligible_courses"),
                    eligible_academic_years=item.get("eligible_academic_years"),
                    minimum_cgpa=item.get("minimum_cgpa"),
                    maximum_family_income=item.get("maximum_family_income"),
                    eligible_states=item.get("eligible_states"),
                    eligible_categories=item.get("eligible_categories"),
                    other_eligibility_conditions=item.get("other_eligibility_conditions"),
                    application_start_date=_parse_date(item.get("application_start_date")),
                    application_deadline=_parse_date(item.get("application_deadline")),
                    required_documents=item.get("required_documents"),
                    official_source_url=item["official_source_url"],
                    official_application_url=item.get("official_application_url"),
                    retrieval_method=item.get("retrieval_method", source.retrieval_method),
                    verification_status=item.get("verification_status", "PENDING_REVIEW"),
                    content_hash=item.get("content_hash") or compute_content_hash(item),
                    last_verified_at=datetime.now(timezone.utc)
                    if item.get("verification_status") in ("LIVE_OFFICIAL", "VERIFIED_IMPORT", "TEST_FIXTURE")
                    else None,
                )
                db.add(sch)
                db.flush()
                new_count += 1

                is_verified_rules = auto_verify_test_fixtures and sch.verification_status == "TEST_FIXTURE"
                sync_rules_from_scholarship(db, sch, verified=is_verified_rules)

                db.add(
                    ScholarshipChangeHistory(
                        scholarship_id=sch.id,
                        change_type="NEW",
                        field_name="scholarship",
                        old_value=None,
                        new_value={"scholarship_name": sch.scholarship_name, "verification_status": sch.verification_status},
                    )
                )

                # Only match & alert for active verified (or explicitly labeled TEST_FIXTURE) records
                if sch.verification_status in ("LIVE_OFFICIAL", "VERIFIED_IMPORT", "TEST_FIXTURE"):
                    matches = run_matching_for_scholarship(db, sch)
                    for m in matches:
                        if m.status in ("ELIGIBLE", "POTENTIALLY_ELIGIBLE") and m.notified_for_hash != sch.content_hash:
                            user = db.query(User).filter(User.id == m.user_id).first()
                            if user:
                                notif = send_match_email(db, user, sch, m.status, m.rule_evaluations)
                                # Only mark notified when actually delivered (SENT); DRY_RUN must not block real alerts later.
                                if notif and notif.status == "SENT":
                                    m.notified_for_hash = sch.content_hash
            else:
                changes = detect_and_record_changes(db, existing, item)
                if changes:
                    updated_count += 1
                    is_verified_rules = auto_verify_test_fixtures and existing.verification_status == "TEST_FIXTURE"
                    if existing.verification_status in ("LIVE_OFFICIAL", "VERIFIED_IMPORT", "TEST_FIXTURE"):
                        if any(c.change_type == "ELIGIBILITY_CHANGED" for c in changes):
                            sync_rules_from_scholarship(db, existing, verified=is_verified_rules or True)
                        matches = run_matching_for_scholarship(db, existing)
                        affected_user_ids = {
                            m.user_id for m in matches if m.status in ("ELIGIBLE", "POTENTIALLY_ELIGIBLE")
                        }
                        for ch in changes:
                            sent_for_change = 0
                            for uid in affected_user_ids:
                                user = db.query(User).filter(User.id == uid).first()
                                if user:
                                    notif = send_change_email(
                                        db,
                                        user,
                                        existing,
                                        ch.id,
                                        ch.change_type,
                                        ch.field_name,
                                        ch.old_value,
                                        ch.new_value,
                                    )
                                    if notif and notif.status == "SENT":
                                        sent_for_change += 1
                            ch.notifications_dispatched = sent_for_change
                    existing.last_verified_at = datetime.now(timezone.utc)

        source.last_successful_sync_at = datetime.now(timezone.utc)
        source.last_error = None
        source.access_status = "ACTIVE"
        log.status = "SUCCESS"
        log.records_fetched = len(valid_items)
        log.records_new = new_count
        log.records_updated = updated_count
        log.finished_at = datetime.now(timezone.utc)
        db.commit()
        return log

    except Exception as exc:
        logger.exception("Sync failed for source %s", source.name)
        db.rollback()
        err_source = db.query(ScholarshipSource).filter(ScholarshipSource.id == source.id).first()
        if err_source:
            err_source.last_failed_sync_at = datetime.now(timezone.utc)
            err_source.last_error = str(exc)
            err_source.access_status = "ERROR"
        err_log = db.query(MonitoringLog).filter(MonitoringLog.id == log.id).first()
        if not err_log:
            err_log = MonitoringLog(source_id=source.id, started_at=now)
            db.add(err_log)
        err_log.status = "FAILED"
        err_log.error_message = str(exc)
        err_log.finished_at = datetime.now(timezone.utc)
        db.commit()
        return err_log


def sync_all_enabled_sources(db: Session) -> list[MonitoringLog]:
    sources = db.query(ScholarshipSource).filter(ScholarshipSource.is_enabled.is_(True)).all()
    logs: list[MonitoringLog] = []
    for src in sources:
        logs.append(sync_single_source(db, src))
    return logs


def send_deadline_reminders(db: Session) -> int:
    """Send 7-day and 30-day approaching deadline reminders for matched verified/test scholarships."""
    today = date.today()
    dispatched = 0
    matches = (
        db.query(StudentScholarshipMatch)
        .join(Scholarship, Scholarship.id == StudentScholarshipMatch.scholarship_id)
        .filter(
            StudentScholarshipMatch.status.in_(["ELIGIBLE", "POTENTIALLY_ELIGIBLE"]),
            Scholarship.is_active.is_(True),
            Scholarship.application_deadline.isnot(None),
            Scholarship.verification_status.in_(["LIVE_OFFICIAL", "VERIFIED_IMPORT", "TEST_FIXTURE"]),
        )
        .all()
    )
    for m in matches:
        sch = m.scholarship
        if not sch.application_deadline:
            continue
        days_left = (sch.application_deadline - today).days
        if days_left < 0:
            continue

        reminder_type = None
        pref_key = None
        if days_left <= 7:
            reminder_type = "DEADLINE_7D"
            pref_key = "deadline_reminder_7d"
        elif days_left <= 30:
            reminder_type = "DEADLINE_30D"
            pref_key = "deadline_reminder_30d"

        if not reminder_type:
            continue

        user = db.query(User).filter(User.id == m.user_id).first()
        if not user:
            continue

        dedup_key = f"deadline:{user.id}:{sch.id}:{sch.application_deadline.isoformat()}:{reminder_type}"
        subject = f"Deadline Reminder ({days_left} days left): {sch.scholarship_name}"
        link = sch.official_application_url or sch.official_source_url
        text_body = (
            f"Hello {user.profile.full_name if user.profile else 'Student'},\n\n"
            f"Reminder: The application deadline for {sch.scholarship_name} is {sch.application_deadline.isoformat()} "
            f"({days_left} days remaining).\n\nOfficial Link: {link}\n\nRegards,\nScholarAlert Team"
        )
        html_body = (
            f"<div style='font-family:Arial,sans-serif;max-width:560px'>"
            f"<h2 style='color:#d97706'>Deadline Approaching: {days_left} days left</h2>"
            f"<p><strong>{sch.scholarship_name}</strong> closes on <strong>{sch.application_deadline.isoformat()}</strong>.</p>"
            f"<p><a href='{link}' style='background:#2563eb;color:#fff;padding:10px 16px;border-radius:6px;text-decoration:none'>Apply on Official Portal</a></p></div>"
        )
        rec = dispatch_notification(
            db=db,
            user=user,
            notification_type=reminder_type,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            dedup_key=dedup_key,
            scholarship=sch,
            preference_key=pref_key,
        )
        if rec and rec.status == "SENT":
            dispatched += 1
    db.commit()
    return dispatched
