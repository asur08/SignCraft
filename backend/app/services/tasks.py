"""DB-backed task queue and its worker thread."""

import logging
import threading
from datetime import timedelta

from flask import current_app, has_app_context
from sqlalchemy import select

from ..db import db, system_scope, tenant_scope
from ..models import BackgroundTask, utcnow
from .health import alert

log = logging.getLogger(__name__)
HANDLERS: dict = {}
GAVE_UP: dict = {}
MAX_ATTEMPTS = 5
LEASE = timedelta(minutes=5)


class Permanent(Exception):
    """Trying again cannot help, so the task fails at once."""


def handler(kind: str):
    def register(fn):
        HANDLERS[kind] = fn
        return fn

    return register


def gave_up(kind: str):
    """Register what to do, inside the shop's scope, once a task has failed for good: fn(payload, error)."""

    def register(fn):
        GAVE_UP[kind] = fn
        return fn

    return register


def _give_up(task: BackgroundTask) -> None:
    task.status = "failed"
    if has_app_context():
        alert(
            current_app.config["SC"].alert_url,
            "task",
            f"a background task ({task.kind}) failed for good. Check the logs.",
        )
    if fn := GAVE_UP.get(task.kind):
        fn(task.payload_json, task.last_error)


def enqueue(kind: str, payload: dict, delay: timedelta = timedelta()) -> BackgroundTask:
    task = BackgroundTask(kind=kind, payload_json=payload, run_at=utcnow() + delay)
    db.add(task)
    return task


def run_due(tenant_id=None, include_future: bool = False, limit: int = 50) -> int:
    """Claim and run tasks one at a time. A claim is a lease, so a crashed worker's task is retried."""
    done = 0
    for _ in range(limit):
        with system_scope():
            query = select(BackgroundTask).where(BackgroundTask.status == "queued")
            if not include_future:
                query = query.where(BackgroundTask.run_at <= utcnow())
            if tenant_id:
                query = query.where(BackgroundTask.tenant_id == tenant_id)
            task = db.scalar(query.order_by(BackgroundTask.run_at).limit(1).with_for_update(skip_locked=True))
            if task is None:
                db.rollback()
                return done
            task.attempts += 1
            task.run_at = utcnow() + LEASE
            if task.attempts > MAX_ATTEMPTS:
                task.last_error = task.last_error or "Worker stopped while running this task"
                with tenant_scope(task.tenant_id):
                    _give_up(task)
                    db.commit()
                continue
            claimed = (task.id, task.tenant_id, task.kind, dict(task.payload_json))
            db.commit()
        _execute(*claimed)
        done += 1
    return done


def _execute(task_id, tenant_id, kind, payload):
    with tenant_scope(tenant_id):
        try:
            HANDLERS[kind](payload)
            # Same commit as the handler's work, so a crash cannot leave finished work queued.
            db.scalar(select(BackgroundTask).where(BackgroundTask.id == task_id)).status = "done"
            db.commit()
            return
        except Exception as exc:
            db.rollback()
            error, hopeless = f"{type(exc).__name__}: {exc}"[:500], isinstance(exc, Permanent)
            log.exception("Task %s (%s) failed", task_id, kind)
        task = db.scalar(select(BackgroundTask).where(BackgroundTask.id == task_id))
        task.last_error = error
        if hopeless or task.attempts >= MAX_ATTEMPTS:
            _give_up(task)
        else:
            task.run_at = utcnow() + timedelta(seconds=30 * 2**task.attempts)
        db.commit()


def start_worker(app, interval: float = 2.0) -> threading.Event:
    stop = threading.Event()

    def loop():
        with app.app_context():
            while not stop.wait(interval):
                try:
                    run_due()
                except Exception as exc:
                    log.exception("Worker loop error")
                    alert(
                        app.config["SC"].alert_url,
                        "worker",
                        f"the background worker hit an error ({type(exc).__name__}).",
                    )
                finally:
                    db.remove()

    threading.Thread(target=loop, name="signcraft-worker", daemon=True).start()
    return stop
