"""
Standalone APScheduler monitoring worker.
Run as its own persistent process: `python -m app.worker`
Trigger a single manual cycle:     `python -m app.worker --run-once`
"""
import argparse
import logging
import signal
import threading
import time
from datetime import datetime, timezone

from apscheduler.events import (
    EVENT_JOB_ERROR,
    EVENT_JOB_EXECUTED,
    EVENT_JOB_MAX_INSTANCES,
    EVENT_JOB_MISSED,
)
from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.session import SessionLocal, engine
from app.services.monitor import (
    acquire_monitoring_lock,
    recover_stale_running_logs,
    send_deadline_reminders,
    sync_all_enabled_sources,
)
from app.services.seed import seed_initial_sources

logger = logging.getLogger("scholaralert.worker")


def _on_scheduler_event(event) -> None:
    """Explicitly log missed, failed, overlap-skipped, and completed scheduler events."""
    job_id = getattr(event, "job_id", "unknown")
    scheduled = getattr(event, "scheduled_run_time", None)

    if event.code == EVENT_JOB_MISSED:
        delay_info = ""
        if scheduled is not None:
            now_utc = datetime.now(timezone.utc)
            sched_utc = scheduled.astimezone(timezone.utc) if scheduled.tzinfo else scheduled.replace(tzinfo=timezone.utc)
            delay_seconds = (now_utc - sched_utc).total_seconds()
            delay_info = f" (delayed by {delay_seconds:.1f}s)"
        logger.warning(
            "Scheduler missed job '%s' scheduled for %s%s. Check host sleep/pause, CPU load, or misfire_grace_time.",
            job_id,
            scheduled,
            delay_info,
        )
    elif event.code == EVENT_JOB_MAX_INSTANCES:
        logger.warning(
            "Scheduler skipped overlapping execution of job '%s' scheduled for %s (max_instances reached; previous cycle still running).",
            job_id,
            scheduled,
        )
    elif event.code == EVENT_JOB_ERROR:
        tb_text = getattr(event, "traceback", None) or ""
        logger.error(
            "Scheduler job '%s' failed with unhandled exception: %s%s",
            job_id,
            getattr(event, "exception", None),
            f"\n{tb_text}" if tb_text else "",
        )
    elif event.code == EVENT_JOB_EXECUTED:
        logger.debug("Scheduler job '%s' finished cleanly (scheduled=%s).", job_id, scheduled)


def run_monitoring_cycle() -> dict:
    settings = get_settings()
    max_cycle_seconds = max(60, int(settings.WORKER_MAX_CYCLE_SECONDS))
    interval_seconds = max(5, int(settings.MONITOR_INTERVAL_MINUTES)) * 60

    with acquire_monitoring_lock(engine) as acquired:
        if not acquired:
            logger.warning(
                "Skipping monitoring cycle: another cycle is already running (lock held). "
                "Preventing overlapping executions and duplicate records."
            )
            return {"skipped": True, "reason": "lock_held"}

        started = time.monotonic()
        logger.info(
            "Starting scholarship monitoring cycle (max_duration=%ds)...",
            max_cycle_seconds,
        )
        db = SessionLocal()
        try:
            recovered = recover_stale_running_logs(db, max_age_seconds=max(max_cycle_seconds * 2, interval_seconds))
            logs = sync_all_enabled_sources(db, max_duration_seconds=max_cycle_seconds)

            elapsed_before_reminders = time.monotonic() - started
            reminders = 0
            if elapsed_before_reminders < max_cycle_seconds:
                reminders = send_deadline_reminders(db)
            else:
                logger.warning(
                    "Skipping deadline reminder dispatch this cycle because elapsed time (%.1fs) reached budget (%ds).",
                    elapsed_before_reminders,
                    max_cycle_seconds,
                )

            elapsed = time.monotonic() - started
            total_fetched = sum(l.records_fetched for l in logs)
            total_new = sum(l.records_new for l in logs)
            total_updated = sum(l.records_updated for l in logs)
            failed = sum(1 for l in logs if l.status in ("FAILED", "BLOCKED_ROBOTS"))

            logger.info(
                "Monitoring cycle complete in %.2fs: %d sources checked (%d failed/blocked, %d stale recovered), "
                "%d fetched, %d new, %d updated, %d deadline reminders sent.",
                elapsed,
                len(logs),
                failed,
                recovered,
                total_fetched,
                total_new,
                total_updated,
                reminders,
            )
            if elapsed >= interval_seconds * 0.8:
                logger.warning(
                    "Monitoring cycle took %.1fs, approaching/exceeding schedule interval (%ds). "
                    "Consider increasing MONITOR_INTERVAL_MINUTES or checking slow sources.",
                    elapsed,
                    interval_seconds,
                )
            return {
                "duration_seconds": round(elapsed, 2),
                "sources_checked": len(logs),
                "failed_or_blocked": failed,
                "stale_logs_recovered": recovered,
                "records_fetched": total_fetched,
                "records_new": total_new,
                "records_updated": total_updated,
                "deadline_reminders_sent": reminders,
            }
        except Exception:
            elapsed = time.monotonic() - started
            logger.exception("Unhandled error in monitoring cycle after %.2fs.", elapsed)
            db.rollback()
            return {"error": "Unhandled error in monitoring cycle; see logs.", "duration_seconds": round(elapsed, 2)}
        finally:
            db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="ScholarAlert APScheduler monitoring worker")
    parser.add_argument(
        "--run-once",
        action="store_true",
        help="Execute a single monitoring cycle immediately and exit.",
    )
    args = parser.parse_args()

    settings = get_settings()
    settings.validate_security_settings()
    setup_logging(settings.APP_DEBUG)

    db = SessionLocal()
    try:
        seed_initial_sources(db)
    finally:
        db.close()

    if args.run_once:
        logger.info("Manual single monitoring cycle requested (--run-once).")
        run_monitoring_cycle()
        return

    if not settings.WORKER_ENABLED:
        logger.info("WORKER_ENABLED=false; exiting cleanly.")
        return

    interval = max(5, int(settings.MONITOR_INTERVAL_MINUTES))
    misfire_grace = max(60, int(settings.WORKER_MISFIRE_GRACE_SECONDS))
    next_run = datetime.now(timezone.utc) if settings.WORKER_RUN_ON_STARTUP else None

    scheduler = BackgroundScheduler(
        timezone="UTC",
        executors={"default": ThreadPoolExecutor(max_workers=2)},
        job_defaults={
            "coalesce": True,
            "max_instances": 1,
            "misfire_grace_time": misfire_grace,
        },
    )
    scheduler.add_listener(
        _on_scheduler_event,
        EVENT_JOB_MISSED | EVENT_JOB_ERROR | EVENT_JOB_MAX_INSTANCES | EVENT_JOB_EXECUTED,
    )

    job_kwargs = {
        "id": "monitor_sources",
        "name": "run_monitoring_cycle",
        "replace_existing": True,
        "coalesce": True,
        "max_instances": 1,
        "misfire_grace_time": misfire_grace,
    }
    if next_run is not None:
        job_kwargs["next_run_time"] = next_run

    scheduler.add_job(run_monitoring_cycle, "interval", minutes=interval, **job_kwargs)
    scheduler.start()
    logger.info(
        "ScholarAlert background worker started "
        "(interval=%dm, misfire_grace_time=%ds, max_cycle_seconds=%ds, coalesce=True, max_instances=1, run_on_startup=%s).",
        interval,
        misfire_grace,
        max(60, int(settings.WORKER_MAX_CYCLE_SECONDS)),
        settings.WORKER_RUN_ON_STARTUP,
    )

    shutdown_event = threading.Event()

    def _shutdown(signum, frame):
        logger.info("Shutdown signal (%s) received; waiting for any active monitoring cycle to finish...", signum)
        shutdown_event.set()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    try:
        while not shutdown_event.is_set():
            shutdown_event.wait(timeout=5.0)
    finally:
        scheduler.shutdown(wait=True)
        logger.info("ScholarAlert background worker stopped cleanly.")


if __name__ == "__main__":
    main()
