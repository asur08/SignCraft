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
from ..models import Notification, Tenant, WhatsAppMessage, WhatsAppSession, utcnow
from ..services import intake
from ..services import whatsapp as wa
from ..services.jobs import capture_link
from ..services.nlp import normalize_phone
from ..services.security import cfg, decrypt, valid_hmac
from ..services.tasks import enqueue, gave_up, handler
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
    return _no_nulls(data)


def _no_nulls(value):
    """Postgres cannot store the null character, and no real message needs it."""
    if isinstance(value, str):
        return value.replace("\0", "")
    if isinstance(value, dict):
        return {k: _no_nulls(v) for k, v in value.items()}
    return [_no_nulls(v) for v in value] if isinstance(value, list) else value


@bp.get("/webhooks/whatsapp/<slug>")
@limiter.limit("60/minute")
def verify(slug):
    expected = decrypt(_tenant(slug).whatsapp_verify_token_encrypted)
    given = request.args.get("hub.verify_token", "")
    if request.args.get("hub.mode") != "subscribe" or not expected or not hmac.compare_digest(expected, given):
        raise AppError("Verification failed", 403, "FORBIDDEN")
    return Response(request.args.get("hub.challenge", ""), mimetype="text/plain")


def _chat_of(user_id: str) -> WhatsAppSession | None:
    return db.scalar(select(WhatsAppSession).where(WhatsAppSession.provider_user_id == user_id).with_for_update())


def _address(phone: str, user_id: str) -> str | None:
    """Where this chat lives. Customers with a WhatsApp username may arrive with Meta's user ID and no number."""
    e164 = normalize_phone(phone)
    user_id = user_id if wa.USER_ID.fullmatch(user_id) else phone if wa.USER_ID.fullmatch(phone) else ""
    if not user_id:
        return e164
    known = _chat_of(user_id)
    if e164 is None:
        return known.customer_phone if known else user_id
    if known and known.customer_phone != e164 and not wa.is_phone(known.customer_phone):
        _join(known, e164)  # the hidden customer now shows the number: keep one chat
    return e164


def _join(hidden: WhatsAppSession, e164: str) -> None:
    for m in db.scalars(select(WhatsAppMessage).where(WhatsAppMessage.customer_phone == hidden.customer_phone)):
        m.customer_phone = e164
    same = db.scalar(select(WhatsAppSession).where(WhatsAppSession.customer_phone == e164).with_for_update())
    if same is None:
        hidden.customer_phone = e164
    else:
        if hidden.last_message_at > same.last_message_at:  # carry on where the customer is now
            same.current_state, same.collected_data_json = hidden.current_state, hidden.collected_data_json
        same.needs_reply = same.needs_reply or hidden.needs_reply
        db.delete(hidden)
    db.flush()


def ingest(
    phone: str,
    text: str,
    name: str,
    message_id: str,
    button_id: str = "",
    kind: str = "text",
    media: dict | None = None,
    user_id: str = "",
) -> bool:
    """Log and handle one message inside tenant scope. False when it was seen before."""
    e164 = _address(phone, user_id)
    if not e164:
        return False
    new_id = db.scalar(
        insert(WhatsAppMessage)
        .values(
            tenant_id=current_tenant_id(),
            customer_phone=e164,
            direction="in",
            kind="button" if button_id else kind,
            body=text or wa.media_name(kind),
            payload_json={"media": media} if media else {},
            provider_message_id=message_id,
            status="received",
        )
        .on_conflict_do_nothing()
        .returning(WhatsAppMessage.id)
    )
    if new_id is None:
        db.rollback()
        return False
    if media:
        wa.fetch_later(db.get_one(WhatsAppMessage, new_id))
    session = intake.handle_message(e164, text, name=name, button_id=button_id, media=kind if media else "")
    session.provider_user_id = (user_id or ("" if wa.is_phone(e164) else e164)) or session.provider_user_id
    db.commit()
    return True


def _read(msg: dict) -> tuple[str, str, dict | None]:
    """(text, button id, attached file)."""
    kind = msg.get("type")
    if kind == "text":
        return str(msg["text"]["body"])[:4000], "", None
    if kind == "interactive" and "button_reply" in msg["interactive"]:
        r = msg["interactive"]["button_reply"]
        return str(r.get("title", "")), str(r.get("id", "")), None
    if kind == "button":
        return str(msg["button"].get("text", "")), str(msg["button"].get("payload", "")), None
    if kind == "contacts":
        people = [c for c in msg.get("contacts") or [] if isinstance(c, dict)]
        return (
            "Contact: "
            + ", ".join(
                f"{(c.get('name') or {}).get('formatted_name', '')} {p.get('phone') or p.get('wa_id') or ''}".strip()
                for c in people
                for p in c.get("phones") or []
            )[:4000],
            "",
            None,
        )
    media = msg.get(kind) if isinstance(msg.get(kind), dict) else {}
    if kind in wa.MEDIA_NAMES and media.get("id"):
        return (
            str(media.get("caption") or "")[:4000],
            "",
            {
                "id": str(media["id"]),
                "mime": str(media.get("mime_type", ""))[:100],
                "filename": str(media.get("filename", ""))[:160],
            },
        )
    return str(media.get("caption") or f"[{kind}]")[:4000], "", None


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
                for status in value.get("statuses", []):
                    try:
                        wa.record_status(status)
                        db.commit()
                    except Exception:
                        db.rollback()
                        log.exception("A delivery report could not be read")
                for msg in value.get("messages", []):
                    _one(msg, value.get("contacts", []))
    return ok()


def _name(msg: dict, contacts: list) -> str:
    ids = {msg.get("from"), msg.get("from_user_id")} - {None, ""}
    return next(
        (
            str((c.get("profile") or {}).get("name") or "")
            for c in contacts
            if isinstance(c, dict) and ids & {c.get("wa_id"), c.get("user_id")}
        ),
        "",
    )


def _one(msg: dict, contacts: list) -> None:
    """One bad message must not block the others in the same delivery, or make Meta resend them for days."""
    name = _name(msg, contacts)
    try:
        _handle(msg, name)
    except Exception:
        db.rollback()
        log.exception("An inbound message failed. It will be tried again.")
        enqueue("inbound_message", {"message": msg, "name": name})
        db.commit()


@handler("inbound_message")
def _again(payload: dict) -> None:
    _handle(payload["message"], payload["name"])


@gave_up("inbound_message")
def _unread(payload: dict, error: str) -> None:
    msg = payload["message"] if isinstance(payload["message"], dict) else {}
    number = normalize_phone(str(msg.get("from") or ""))
    body = msg["text"].get("body", "") if isinstance(msg.get("text"), dict) else ""
    db.add(
        Notification(
            kind="handover",
            title="A WhatsApp message could not be read",
            body=f"{payload['name'] or 'A customer'} ({number or 'number hidden'}): {str(body)[:300]}\n"
            "It is not in the inbox. Check WhatsApp and reply from there.",
        )
    )


def _handle(msg: dict, name: str) -> None:
    if msg.get("type") == "reaction":  # a thumbs-up needs no answer
        return
    text, button, media = _read(msg)
    ingest(
        str(msg.get("from") or ""),
        text,
        name,
        msg["id"],
        button,
        msg["type"] if media else "text",
        media,
        str(msg.get("from_user_id") or ""),
    )


@bp.post("/webhooks/razorpay/<slug>")
@limiter.limit("600/minute")
def razorpay(slug):
    t = _tenant(slug)
    if not valid_hmac(
        decrypt(t.razorpay_webhook_secret_encrypted),
        request.get_data(),
        request.headers.get("X-Razorpay-Signature", ""),
    ):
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


SUBSCRIPTION_STATUS = {
    "subscription.activated": "active",
    "subscription.charged": "active",
    "subscription.halted": "past_due",
    "subscription.pending": "past_due",
    "subscription.cancelled": "cancelled",
}


@bp.post("/webhooks/razorpay-platform")
@limiter.limit("600/minute")
def platform():
    if not valid_hmac(
        cfg().platform_webhook_secret, request.get_data(), request.headers.get("X-Razorpay-Signature", "")
    ):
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
            if status == "past_due" and t.subscription_status != "past_due":
                t.past_due_since = utcnow()
            elif status == "active":
                t.past_due_since = None
            t.subscription_status = status
            plan = next((p for p, pid in cfg().plan_ids.items() if pid and pid == sub.get("plan_id")), None)
            if plan and status == "active":
                t.subscription_plan = plan
            db.commit()
    return ok()
