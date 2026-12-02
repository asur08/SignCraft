"""Inbound webhooks. Signature first, then idempotent processing."""
import hmac
import json
import logging
from decimal import Decimal

from flask import Blueprint, Response, request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ..db import current_tenant_id, db, tenant_scope
from ..errors import AppError
from ..models import Tenant, WhatsAppMessage
from ..services import intake
from ..services.jobs import capture_link
from ..services.nlp import normalize_phone
from ..services.security import cfg, decrypt, valid_hmac
from .common import limiter, ok

bp = Blueprint("webhooks", __name__)
log = logging.getLogger(__name__)


def _tenant(slug: str) -> Tenant:
    t = db.scalar(select(Tenant).where(Tenant.slug == slug, Tenant.is_active.is_(True)))
    if t is None:
        raise AppError("Not found", 404, "NOT_FOUND")
    return t


def _payload() -> dict:
    try:
        data = json.loads(request.get_data())
    except ValueError:
        raise AppError("Bad payload")
    if not isinstance(data, dict):
        raise AppError("Bad payload")
    return data


@bp.get("/webhooks/whatsapp/<slug>")
@limiter.limit("60/minute")
def verify(slug):
    expected = decrypt(_tenant(slug).whatsapp_verify_token_encrypted)
    given = request.args.get("hub.verify_token", "")
    if request.args.get("hub.mode") != "subscribe" or not expected or not hmac.compare_digest(expected, given):
        raise AppError("Verification failed", 403, "FORBIDDEN")
    return Response(request.args.get("hub.challenge", ""), mimetype="text/plain")


def ingest(phone: str, text: str, name: str, message_id: str, button_id: str = "") -> bool:
    """Log and handle one message inside tenant scope. False when it was seen before."""
    e164 = normalize_phone(phone)
    if not e164:
        return False
    new_id = db.scalar(insert(WhatsAppMessage).values(
        tenant_id=current_tenant_id(), customer_phone=e164, direction="in", kind="button" if button_id else "text", body=text,
        payload_json={}, provider_message_id=message_id, status="received").on_conflict_do_nothing().returning(WhatsAppMessage.id))
    if new_id is None:
        db.rollback()
        return False
    intake.handle_message(e164, text, name=name, button_id=button_id)
    db.commit()
    return True


def _read(msg: dict) -> tuple[str, str]:
    kind = msg.get("type")
    if kind == "text":
        return str(msg["text"]["body"])[:4000], ""
    if kind == "interactive" and "button_reply" in msg["interactive"]:
        r = msg["interactive"]["button_reply"]
        return str(r.get("title", "")), str(r.get("id", ""))
    if kind == "button":
        return str(msg["button"].get("text", "")), str(msg["button"].get("payload", ""))
    media = msg.get(kind) if isinstance(msg.get(kind), dict) else {}
    return str(media.get("caption") or f"[{kind}]")[:4000], ""


@bp.post("/webhooks/whatsapp/<slug>")
@limiter.limit("600/minute")
def whatsapp(slug):
    t = _tenant(slug)
    sig = request.headers.get("X-Hub-Signature-256", "").removeprefix("sha256=")
    if not valid_hmac(decrypt(t.whatsapp_app_secret_encrypted), request.get_data(), sig):
        raise AppError("Bad signature", 401, "BAD_SIGNATURE")
    with tenant_scope(t.id):
        for entry in _payload().get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                if value.get("metadata", {}).get("phone_number_id") != t.whatsapp_phone_number_id:
                    continue
                names = {c.get("wa_id"): c.get("profile", {}).get("name", "") for c in value.get("contacts", [])}
                for msg in value.get("messages", []):
                    text, button = _read(msg)
                    ingest(msg["from"], text, names.get(msg["from"], ""), msg["id"], button)
    return ok()


@bp.post("/webhooks/razorpay/<slug>")
@limiter.limit("600/minute")
def razorpay(slug):
    t = _tenant(slug)
    if not valid_hmac(decrypt(t.razorpay_webhook_secret_encrypted), request.get_data(),
                      request.headers.get("X-Razorpay-Signature", "")):
        raise AppError("Bad signature", 401, "BAD_SIGNATURE")
    data = _payload()
    if data.get("event") == "payment_link.paid":
        try:
            pay, link_id = data["payload"]["payment"]["entity"], data["payload"]["payment_link"]["entity"]["id"]
            pay_id, amount = str(pay["id"]), Decimal(int(pay["amount"])) / 100
        except (KeyError, TypeError, ValueError):
            raise AppError("Bad payload")
        with tenant_scope(t.id):
            job = capture_link(link_id, pay_id, amount)
            if job is None:
                log.info("Razorpay link already captured or unknown for %s", slug)
            db.commit()
    return ok()


SUBSCRIPTION_STATUS = {"subscription.activated": "active", "subscription.charged": "active",
                       "subscription.halted": "past_due", "subscription.pending": "past_due",
                       "subscription.cancelled": "cancelled"}


@bp.post("/webhooks/razorpay-platform")
@limiter.limit("600/minute")
def platform():
    if not valid_hmac(cfg().platform_webhook_secret, request.get_data(), request.headers.get("X-Razorpay-Signature", "")):
        raise AppError("Bad signature", 401, "BAD_SIGNATURE")
    data = _payload()
    status = SUBSCRIPTION_STATUS.get(data.get("event"))
    if status:
        try:
            sub, at = data["payload"]["subscription"]["entity"], int(data["created_at"])
            sub_id = str(sub["id"])
        except (KeyError, TypeError, ValueError):
            raise AppError("Bad payload")
        t = db.scalar(select(Tenant).where(Tenant.razorpay_subscription_id == sub_id).with_for_update())
        if t and at > t.subscription_event_at:  # replayed and late events change nothing
            t.subscription_event_at = at
            t.subscription_status = status
            plan = next((p for p, pid in cfg().plan_ids.items() if pid and pid == sub.get("plan_id")), None)
            if plan and status == "active":
                t.subscription_plan = plan
            db.commit()
    return ok()
