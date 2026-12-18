"""
Standalone APScheduler monitoring worker.
Run as its own persistent process: `python -m app.worker`
"""
import logging
import signal
import sys
import time

from apscheduler.schedulers.background import BackgroundScheduler

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.session import SessionLocal
from app.services.monitor import send_deadline_reminders, sync_all_enabled_sources
from app.services.seed import seed_initial_sources

logger = logging.getLogger("scholaralert.worker")


def run_monitoring_cycle() -> None:
    logger.info("Starting scheduled scholarship monitoring cycle...")
    db = SessionLocal()
    try:
        logs = sync_all_enabled_sources(db)
        reminders = send_deadline_reminders(db)
        logger.info("Monitoring cycle complete: %d sources checked, %d deadline reminders queued.", len(logs), reminders)
    except Exception:
        logger.exception("Unhandled error in monitoring cycle.")
    finally:
        db.close()


def main() -> None:
    settings = get_settings()
    settings.validate_security_settings()
    setup_logging(settings.APP_DEBUG)
    if not settings.WORKER_ENABLED:
        logger.info("WORKER_ENABLED=false; exiting cleanly.")
        return

    db = SessionLocal()
    try:
        seed_initial_sources(db)
    finally:
        db.close()

    scheduler = BackgroundScheduler(timezone="UTC")
    interval = max(5, settings.MONITOR_INTERVAL_MINUTES)
    scheduler.add_job(run_monitoring_cycle, "interval", minutes=interval, id="monitor_sources", replace_existing=True)
    scheduler.start()
    logger.info("ScholarAlert background worker started (interval: %d minutes).", interval)

    def _shutdown(signum, frame):
        logger.info("Shutdown signal received; stopping scheduler...")
        scheduler.shutdown(wait=False)
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    while True:
        time.sleep(10)


if __name__ == "__main__":
    main()
