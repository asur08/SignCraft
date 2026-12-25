"""The shop's shareable order form (no login) and the staff side that turns enquiries into estimates."""

from flask import Blueprint, request
from sqlalchemy import select

from ..db import db, system_scope, tenant_scope
from ..errors import AppError
from ..models import Enquiry, Tenant
from ..services import enquiries as svc
from ..services import razorpay, whatsapp
from ..services.jobs import find
from ..services.security import base_url
from .common import body, file_url, iso, limiter, ok, quote_json, roles, upload

bp = Blueprint("enquiries", __name__)


def _shop(slug: str) -> Tenant:
    with system_scope():  # slug lookup, like the webhooks
        tenant = db.scalar(select(Tenant).where(Tenant.slug == slug, Tenant.is_active.is_(True)))
    if tenant is None:
        raise AppError("This order form link is not valid.", 404, "NOT_FOUND")
    return tenant


def order_link(slug: str) -> str:
    return f"{base_url()}/order/{slug}"


@bp.get("/public/enquiry/<slug>")
@limiter.limit("60/minute")
def form(slug):
    tenant = _shop(slug)
    with tenant_scope(tenant.id):
        return ok(
            {
                "tenant": {
                    "name": tenant.name,
                    "color": tenant.primary_color,
                    "phone": tenant.phone,
                    "tagline": tenant.tagline,
                },
                "accepting": svc.accepting(tenant),
                "items": svc.menu(),
            }
        )


@bp.post("/public/enquiry/<slug>")
@limiter.limit("5/minute;30/hour")
def submit(slug):
    tenant = _shop(slug)
    if request.form.get("website"):  # a field people never see; bots fill it in
        return ok({"received": True}, 201)
    with tenant_scope(tenant.id):
        if not svc.accepting(tenant):
            raise AppError(
                "This shop is not taking online orders right now. Please call or WhatsApp them.", 409, "NOT_ACCEPTING"
            )
        file = upload("attachment", svc.ATTACHMENTS, required=False)
        svc.submit(request.form.to_dict(), file, request.remote_addr or "")
        db.commit()
        return ok({"received": True}, 201)


def enquiry_json(e: Enquiry) -> dict:
    return {
        "id": str(e.id),
        "name": e.customer_name,
        "phone": e.phone,
        "category": e.category,
        "item_id": str(e.item_id) if e.item_id else None,
        "item_name": e.item_name,
        "width": e.width,
        "height": e.height,
        "unit": e.unit,
        "size": e.size,
        "quantity": e.quantity,
        "due_at": iso(e.due_at),
        "notes": e.notes,
        "attachment": file_url(e.attachment_url),
        "status": e.status,
        "quote_id": str(e.quote_id) if e.quote_id else None,
        "summary": svc.summary(e),
        "created_at": iso(e.created_at),
    }


@bp.get("/enquiries")
def list_enquiries():
    q = select(Enquiry)
    if request.args.get("status", "new") != "all":
        q = q.where(Enquiry.status == "new")
    return ok([enquiry_json(e) for e in db.scalars(q.order_by(Enquiry.created_at.desc()).limit(200))])


@bp.get("/enquiry-link")
def link():
    url = order_link(whatsapp.current_tenant().slug)
    return ok({"url": url, "qr_svg": razorpay.qr_svg(url)})


@bp.post("/enquiries/<enquiry_id>/quote")
@roles("counter_staff", "designer")
def make_quote(enquiry_id):
    d, e = body(), find(Enquiry, enquiry_id, "Enquiry", lock=True)
    quote, customer = svc.to_quote(e, d)
    db.commit()
    return ok({"enquiry": enquiry_json(e), "quote": quote_json(quote, customer)}, 201)


@bp.post("/enquiries/<enquiry_id>/close")
@roles("counter_staff", "designer")
def close(enquiry_id):
    e = find(Enquiry, enquiry_id, "Enquiry", lock=True)
    svc.close(e)
    db.commit()
    return ok(enquiry_json(e))
