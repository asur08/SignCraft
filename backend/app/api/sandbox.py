"""Local simulators. Registered only in sandbox mode outside production; they run the real handlers."""

import uuid

from flask import Blueprint, g
from sqlalchemy import select

from ..db import db
from ..errors import AppError
from ..models import Payment
from ..services.jobs import capture_link
from ..services.tasks import run_due
from .common import body, ok, text
from .webhooks import ingest

bp = Blueprint("sandbox", __name__)


@bp.post("/whatsapp")
def message():
    d = body()
    done = ingest(
        text(d, "phone", 160, "Enter a phone number."),
        text(d, "text", 4000, "Type a message."),
        text(d, "name", 160),
        f"sandbox-{uuid.uuid4()}",
        text(d, "button_id", 80),
    )
    if not done:
        raise AppError("Enter a valid phone number.")
    return ok()


@bp.post("/pay")
def pay():
    link_id = text(body(), "link_id", 60, "Link missing")
    p = db.scalar(select(Payment).where(Payment.razorpay_payment_link_id == link_id))
    if p is None or capture_link(link_id, f"pay_{uuid.uuid4().hex[:14]}", p.amount) is None:
        raise AppError("This link is not payable.", 409, "NOT_PAYABLE")
    db.commit()
    return ok()


@bp.post("/run-tasks")
def tasks():
    """Run this tenant's queued tasks now, including ones scheduled for later."""
    return ok({"ran": run_due(tenant_id=g.tenant.id, include_future=True)})
