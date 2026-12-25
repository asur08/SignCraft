import re

from flask import Blueprint, g
from sqlalchemy import func, select

from ..db import db
from ..errors import AppError
from ..models import Customer, Job
from ..services.gst import state_code
from ..services.jobs import change_phone, find
from .common import body, customer_json, ok, roles, text
from .jobs import serialize

bp = Blueprint("customers", __name__)
GSTIN = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]")


def gstin(data: dict) -> str:
    value = text(data, "gstin", 20).upper()
    if value and not GSTIN.fullmatch(value):
        raise AppError("GSTIN should be 15 characters, such as 32ABCDE1234F1Z5.")
    return value


@bp.get("/customers")
@roles("counter_staff")
def ledger():
    due = func.coalesce(func.sum(Job.balance_due).filter(Job.status != "cancelled"), 0)
    rows = db.execute(
        select(Customer, due)
        .outerjoin(Job, (Job.customer_id == Customer.id) & (Job.tenant_id == Customer.tenant_id))
        .group_by(Customer.id)
        .order_by(due.desc(), Customer.name)
        .limit(500)
    )
    return ok([{**customer_json(c), "outstanding": d} for c, d in rows])


@bp.get("/customers/<customer_id>")
@roles("counter_staff")
def detail(customer_id):
    c = find(Customer, customer_id, "Customer")
    jobs = list(db.scalars(select(Job).where(Job.customer_id == c.id).order_by(Job.created_at.desc()).limit(100)))
    return ok({**customer_json(c), "jobs": serialize(jobs) if jobs else []})


@bp.patch("/customers/<customer_id>")
@roles("counter_staff")
def update(customer_id):
    d, c = body(), find(Customer, customer_id, "Customer", lock=True)
    if d.get("phone"):
        change_phone(c, text(d, "phone", 30), g.user.name)
    c.name = text(d, "name", 160, "Enter a name.")
    c.company_name, c.email, c.gstin = text(d, "company_name", 160), text(d, "email", 200), gstin(d)
    if "address" in d:
        c.address = text(d, "address", 1000)
    if "state_code" in d:
        c.state_code = state_code(d["state_code"])
    db.commit()
    return ok(customer_json(c))
