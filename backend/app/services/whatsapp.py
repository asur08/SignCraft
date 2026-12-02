"""Outbound WhatsApp. Sandbox records the message; live goes through the outbox to Meta's Graph API."""
from datetime import timedelta

import httpx
from sqlalchemy import select

from ..db import current_tenant_id, db
from ..models import Tenant, WhatsAppMessage, utcnow
from .security import cfg, decrypt, public_file_url
from .tasks import enqueue, handler

REPLY_WINDOW = timedelta(hours=24)  # Meta allows free-form messages only within 24h of the customer's last one


def current_tenant() -> Tenant:
    return db.scalar(select(Tenant).where(Tenant.id == current_tenant_id()))


def send(phone: str, body: str, *, buttons=None, document: str = "", filename: str = "", template: str = "",
         params=None) -> WhatsAppMessage:
    """Queue one message. `template` is the approved template used when the reply window has closed."""
    kind = "buttons" if buttons else "document" if document else "text"
    msg = WhatsAppMessage(
        customer_phone=phone, direction="out", kind=kind, body=body,
        status="simulated" if cfg().is_sandbox else "queued",
        payload_json={"buttons": buttons or [], "document": document, "filename": filename, "template": template,
                      "params": params or []})
    db.add(msg)
    db.flush()
    if not cfg().is_sandbox:
        enqueue("send_whatsapp", {"message_id": str(msg.id)})
    return msg


def _within_window(phone: str) -> bool:
    last = db.scalar(select(WhatsAppMessage.created_at).where(
        WhatsAppMessage.customer_phone == phone, WhatsAppMessage.direction == "in"
    ).order_by(WhatsAppMessage.created_at.desc()).limit(1))
    return bool(last and utcnow() - last < REPLY_WINDOW)


def _graph_payload(msg: WhatsAppMessage) -> dict:
    p = msg.payload_json
    base = {"messaging_product": "whatsapp", "to": msg.customer_phone.lstrip("+")}
    if p.get("template") and not _within_window(msg.customer_phone):
        return {**base, "type": "template", "template": {
            "name": p["template"], "language": {"code": "en"},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": str(v)} for v in p["params"]]}]}}
    if p.get("buttons"):
        interactive = {"type": "button", "body": {"text": msg.body[:1024]}, "action": {"buttons": [
            {"type": "reply", "reply": {"id": b["id"], "title": b["title"][:20]}} for b in p["buttons"][:3]]}}
        if p.get("document"):
            interactive["header"] = {"type": "document", "document": {
                "link": public_file_url(p["document"]), "filename": p["filename"]}}
        return {**base, "type": "interactive", "interactive": interactive}
    if p.get("document"):
        return {**base, "type": "document", "document": {
            "link": public_file_url(p["document"]), "filename": p["filename"], "caption": msg.body[:1024]}}
    return {**base, "type": "text", "text": {"body": msg.body[:4096]}}


@handler("send_whatsapp")
def _deliver(payload: dict) -> None:
    msg = db.scalar(select(WhatsAppMessage).where(WhatsAppMessage.id == payload["message_id"]))
    if msg is None or msg.status == "sent":
        return
    tenant = current_tenant()
    r = httpx.post(
        f"https://graph.facebook.com/{cfg().graph_version}/{tenant.whatsapp_phone_number_id}/messages",
        headers={"Authorization": f"Bearer {decrypt(tenant.whatsapp_access_token_encrypted)}"},
        json=_graph_payload(msg), timeout=20)
    if r.status_code >= 400:
        raise RuntimeError(f"WhatsApp rejected the message: {r.status_code} {r.text[:300]}")
    msg.provider_message_id = r.json()["messages"][0]["id"]
    msg.status = "sent"
