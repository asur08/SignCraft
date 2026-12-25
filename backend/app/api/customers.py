import re

from flask import Blueprint, g, request
from sqlalchemy import func, or_, select

from ..clean import clean
from ..db import db
from ..errors import AppError
from ..models import Customer, Job
from ..services.gst import state_code
from ..services.jobs import change_phone, find
from ..services.nlp import normalize_phone
from .common import body, customer_json, like, ok, page_of, roles, text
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
    """Who owes most comes first, then the newest customers."""
    due = func.coalesce(func.sum(Job.balance_due).filter(Job.status != "cancelled"), 0)
    query = (
        select(Customer, due)
        .outerjoin(Job, (Job.customer_id == Customer.id) & (Job.tenant_id == Customer.tenant_id))
        .group_by(Customer.id)
        .order_by(due.desc(), Customer.created_at.desc(), Customer.id)
    )
    if words := clean(request.args.get("search", "")).strip()[:80]:
        matches = [Customer.name.ilike(like(words)), Customer.company_name.ilike(like(words))]
        if len(digits := re.sub(r"\D", "", words)) >= 4:
            matches.append(Customer.phone_whatsapp.like(f"%{digits}%"))
        query = query.where(or_(*matches))
    return ok([{**customer_json(c), "outstanding": d} for c, d in db.execute(page_of(query))])


@bp.get("/customers/owed")
@roles("counter_staff")
def owed():
    return ok(
        {"total": db.scalar(select(func.coalesce(func.sum(Job.balance_due), 0)).where(Job.status != "cancelled"))}
    )


@bp.get("/customers/lookup")
@roles("counter_staff", "designer")
def lookup():
    """Whose number is this? Asked while a form is filled in, because two people can share one."""
    e164 = normalize_phone(request.args.get("phone", ""))
    c = db.scalar(select(Customer).where(Customer.phone_whatsapp == e164)) if e164 else None
    return ok({"name": c.name, "company_name": c.company_name} if c else None)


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
