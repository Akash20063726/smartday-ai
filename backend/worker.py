"""
SmartDay AI — Persistent Background Reminder Worker

Runs independently of the FastAPI web process (e.g., as a Render Background Worker).
Polls the shared database for due task reminders (deadline & start_time), delivers Web Push
notifications via pywebpush across Windows and Android subscriptions, and handles retries safely.
"""
import logging
import signal
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config  # noqa: E402
from app.database import SessionLocal, migrate_db  # noqa: E402
from app.services import push_service, worker_service  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("smartday.worker.runner")

_running = True


def _handle_shutdown(signum, frame):
    global _running
    logger.info("Shutdown signal (%s) received. Stopping reminder worker gracefully...", signum)
    _running = False


def run_worker_loop(once: bool = False):
    signal.signal(signal.SIGINT, _handle_shutdown)
    signal.signal(signal.SIGTERM, _handle_shutdown)

    logger.info("Running safe database migration check...")
    migrate_db()

    logger.info(
        "SmartDay AI Reminder Worker started | env=%s | poll=%ss | vapid_configured=%s | tz=%s",
        config.ENVIRONMENT,
        config.WORKER_POLL_INTERVAL_SECONDS,
        push_service.is_vapid_configured(),
        config.DEFAULT_TIMEZONE,
    )

    while _running:
        db = SessionLocal()
        try:
            stats = worker_service.process_due_reminders(db)
            if stats["claimed"] > 0:
                logger.info("Worker tick summary: %s", stats)
        except Exception as exc:
            logger.exception("Error during worker poll cycle: %s", exc)
        finally:
            db.close()

        if once:
            break

        for _ in range(config.WORKER_POLL_INTERVAL_SECONDS):
            if not _running:
                break
            time.sleep(1)

    logger.info("SmartDay AI Reminder Worker stopped.")


if __name__ == "__main__":
    run_worker_loop()
