"""Is the app really working, and telling someone when it is not."""

import logging
import threading
import time
from datetime import timedelta

import httpx
from sqlalchemy import func, select, text

from ..db import db, system_scope
from ..models import BackgroundTask, utcnow

log = logging.getLogger(__name__)
STUCK = timedelta(minutes=10)  # a task this late means the worker is not working
QUIET = 600  # seconds between two alerts of one kind, so a broken app does not flood a phone
_last: dict[str, float] = {}


def check() -> list[str]:
    """What is wrong, in words. Empty means all is well."""
    try:
        with system_scope():
            db.execute(text("SELECT 1"))
            late = db.scalar(
                select(func.count(BackgroundTask.id)).where(
                    BackgroundTask.status == "queued", BackgroundTask.run_at < utcnow() - STUCK
                )
            )
    except Exception:
        log.exception("Health check: database")
        db.rollback()
        return ["database"]
    return ["background tasks"] if late else []


def alert(url: str, kind: str, message: str) -> None:
    """Post a short note to the address in ALERT_URL, such as an ntfy.sh topic. Never carries customer details."""
    if not url or time.monotonic() - _last.get(kind, -QUIET) < QUIET:
        return
    _last[kind] = time.monotonic()

    def post():
        try:
            httpx.post(url, content=f"SignCraft: {message}".encode(), timeout=10)
        except Exception:
            log.warning("Could not send an alert")

    threading.Thread(target=post, daemon=True).start()
