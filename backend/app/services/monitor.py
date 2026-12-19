import html
import logging
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Iterator, Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine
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


_PRESERVABLE_ENRICHED_FIELDS = (
    "minimum_cgpa",
    "maximum_family_income",
    "eligible_courses",
    "eligible_academic_years",
    "eligible_states",
    "eligible_categories",
    "required_documents",
)


def _merge_incoming_with_existing(existing: Scholarship, incoming: dict, source: ScholarshipSource) -> dict:
    """
    Prevent periodic HTML monitor syncs (NSP / Telangana ePASS) from wiping out
    eligibility fields or `pdf_evidence` that were enriched from official PDFs or
    verified by an administrator.
    """
    if source.retrieval_method != "PERMITTED_WEB_MONITOR":
        return incoming

    merged = dict(incoming)
    for field in _PRESERVABLE_ENRICHED_FIELDS:
        if field in merged and merged[field] is None and getattr(existing, field) is not None:
            merged[field] = getattr(existing, field)

    # Do not overwrite an admin-curated/verified description with the generic monitor placeholder.
    if (
        existing.verification_status in ("LIVE_OFFICIAL", "VERIFIED_IMPORT")
        and existing.description
        and "administrator verification required" in str(merged.get("description") or "").lower()
    ):
        merged["description"] = existing.description

    # Preserve existing metadata keys (e.g. pdf_evidence, verified_notes) when merging portal meta.
    existing_meta = existing.other_eligibility_conditions
    incoming_meta = merged.get("other_eligibility_conditions")
    if isinstance(existing_meta, dict) and existing_meta:
        combined_meta = dict(existing_meta)
        if isinstance(incoming_meta, dict):
            combined_meta.update(incoming_meta)
        merged["other_eligibility_conditions"] = combined_meta

    return merged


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

                is_verified_rules = sch.verification_status in ("LIVE_OFFICIAL", "VERIFIED_IMPORT") or (
                    auto_verify_test_fixtures and sch.verification_status == "TEST_FIXTURE"
                )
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
                merged_item = _merge_incoming_with_existing(existing, item, source)
                changes = detect_and_record_changes(db, existing, merged_item)
                if changes:
                    updated_count += 1
                    is_verified_rules = existing.verification_status in ("LIVE_OFFICIAL", "VERIFIED_IMPORT") or (
                        auto_verify_test_fixtures and existing.verification_status == "TEST_FIXTURE"
                    )
                    if existing.verification_status in ("LIVE_OFFICIAL", "VERIFIED_IMPORT", "TEST_FIXTURE"):
                        if any(c.change_type == "ELIGIBILITY_CHANGED" for c in changes):
                            sync_rules_from_scholarship(db, existing, verified=is_verified_rules)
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
                    elif any(c.change_type == "ELIGIBILITY_CHANGED" for c in changes):
                        sync_rules_from_scholarship(db, existing, verified=False)

        source.last_successful_sync_at = datetime.now(timezone.utc)
        source.last_error = None
        source.access_status = "ACTIVE"
        log.status = "SUCCESS"
        log.records_fetched = len(valid_items)
        log.records_new = new_count
        log.records_updated = updated_count
        log.details = {
            "extracted_count": len(extracted),
            "normalized_count": len(normalized),
            "valid_count": len(valid_items),
            "rejected_count": max(0, len(normalized) - len(valid_items)),
        }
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


# Process-local lock preventing overlapping monitoring cycles within one Python process.
_CYCLE_THREAD_LOCK = threading.Lock()
# Stable 64-bit key for PostgreSQL session-level advisory locking across worker/CLI processes.
_PG_MONITOR_LOCK_ID = 7384920153


@contextmanager
def acquire_monitoring_lock(engine: Engine) -> Iterator[bool]:
    """
    Non-blocking lock preventing overlapping monitoring cycles.
    Uses an in-process threading.Lock plus a PostgreSQL advisory lock when running on PostgreSQL.
    Yields True if acquired, False if another cycle is already active.
    """
    if not _CYCLE_THREAD_LOCK.acquire(blocking=False):
        yield False
        return

    pg_conn = None
    pg_locked = False
    try:
        if engine.dialect.name == "postgresql":
            try:
                pg_conn = engine.connect()
                # Ensure session-level lock commands run cleanly outside any aborted transaction.
                res = pg_conn.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": _PG_MONITOR_LOCK_ID})
                pg_locked = bool(res.scalar())
                pg_conn.commit()
            except Exception:
                logger.exception("Failed to acquire PostgreSQL advisory lock for monitoring cycle.")
                if pg_conn is not None:
                    try:
                        pg_conn.close()
                    except Exception:
                        pass
                pg_conn = None
                yield False
                return
            if not pg_locked:
                pg_conn.close()
                pg_conn = None
                yield False
                return

        yield True
    finally:
        if pg_conn is not None:
            try:
                if pg_locked:
                    pg_conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": _PG_MONITOR_LOCK_ID})
                    pg_conn.commit()
            except Exception:
                logger.warning("Failed to release PostgreSQL advisory lock cleanly.", exc_info=True)
            finally:
                try:
                    pg_conn.close()
                except Exception:
                    pass
        _CYCLE_THREAD_LOCK.release()


def recover_stale_running_logs(db: Session, max_age_seconds: int = 3600) -> int:
    """Mark MonitoringLog rows stuck in RUNNING past max_age_seconds (e.g., after crash/SIGKILL) as FAILED."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=max(60, max_age_seconds))
    stale_logs = (
        db.query(MonitoringLog)
        .filter(MonitoringLog.status == "RUNNING", MonitoringLog.started_at < cutoff)
        .all()
    )
    if not stale_logs:
        return 0
    now = datetime.now(timezone.utc)
    for row in stale_logs:
        row.status = "FAILED"
        row.finished_at = now
        row.error_message = (
            row.error_message
            or f"Marked FAILED during recovery: remained RUNNING for more than {max_age_seconds}s."
        )
    db.commit()
    logger.warning("Recovered %d stale RUNNING monitoring log(s) older than %ds.", len(stale_logs), max_age_seconds)
    return len(stale_logs)


def sync_all_enabled_sources(db: Session, max_duration_seconds: Optional[float] = None) -> list[MonitoringLog]:
    """
    Synchronize all enabled scholarship sources sequentially.
    If max_duration_seconds is provided, stops starting new sources once the budget is reached
    so a slow/unresponsive portal does not stall the scheduler indefinitely.
    """
    sources = (
        db.query(ScholarshipSource)
        .filter(ScholarshipSource.is_enabled.is_(True))
        .order_by(ScholarshipSource.last_checked_at.asc().nulls_first())
        .all()
    )
    logs: list[MonitoringLog] = []
    started = time.monotonic()
    for idx, src in enumerate(sources):
        if max_duration_seconds is not None and idx > 0:
            elapsed = time.monotonic() - started
            if elapsed >= max_duration_seconds:
                remaining = [s.name for s in sources[idx:]]
                logger.warning(
                    "Monitoring cycle reached max execution budget (%.1fs >= %.1fs). "
                    "Deferring %d remaining source(s) to next cycle: %s",
                    elapsed,
                    max_duration_seconds,
                    len(remaining),
                    ", ".join(remaining),
                )
                break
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
        provider_label = sch.provider or "See official source"
        match_label = m.status.replace("_", " ")
        student_name = user.profile.full_name if user.profile else "Student"
        text_body = (
            f"Hello {student_name},\n\n"
            f"Reminder: The application deadline for {sch.scholarship_name} ({provider_label}) is "
            f"{sch.application_deadline.isoformat()} ({days_left} days remaining).\n"
            f"Your match status: {match_label}\n\n"
            f"Official Link: {link}\n\nRegards,\nScholarAlert Team"
        )
        safe_name = html.escape(sch.scholarship_name)
        safe_provider = html.escape(provider_label)
        safe_link = html.escape(link, quote=True)
        html_body = (
            f"<div style='font-family:Arial,sans-serif;max-width:560px'>"
            f"<h2 style='color:#d97706'>Deadline Approaching: {days_left} days left</h2>"
            f"<p><strong>{safe_name}</strong> ({safe_provider}) closes on "
            f"<strong>{sch.application_deadline.isoformat()}</strong>.</p>"
            f"<p><strong>Match status:</strong> {html.escape(match_label)}</p>"
            f"<p><a href='{safe_link}' style='background:#2563eb;color:#fff;padding:10px 16px;border-radius:6px;text-decoration:none'>Apply on Official Portal</a></p></div>"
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
