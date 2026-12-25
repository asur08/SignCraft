"""Outbound WhatsApp. Sandbox records the message; live goes through the outbox to Meta's Graph API."""

import re
from datetime import timedelta
from urllib.parse import quote

import httpx
from sqlalchemy import select

from ..db import current_tenant_id, db
from ..models import Notification, Tenant, WhatsAppMessage, utcnow
from ..errors import AppError
from . import storage
from .security import cfg, decrypt, public_file_url
from .tasks import Permanent, enqueue, gave_up, handler

REPLY_WINDOW = timedelta(hours=24)  # Meta allows free-form messages only within 24h of the customer's last one


GRAPH = "https://graph.facebook.com"
MAX_MEDIA = 25 * 1024 * 1024
# Meta's error codes, in words the counter can act on.
REASONS = {
    131047: "more than 24 hours have passed since the customer's last message. Call them, or ask them to message you first",
    131026: "this number cannot receive it. Check that it is on WhatsApp",
    131042: "there is a payment problem on your WhatsApp account at Meta",
    131056: "too many messages went to this number. Wait a few minutes",
    130429: "WhatsApp is busy. Wait a few minutes",
    132001: "the message template is not approved at Meta yet",
    190: "the WhatsApp access token has expired. Enter a new one in Shop settings",
}
MEDIA_NAMES = {"image": "Photo", "sticker": "Sticker", "audio": "Voice note", "video": "Video", "document": "File"}
MEDIA_EXT = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "audio/ogg": "ogg",
    "audio/mpeg": "mp3",
    "audio/mp4": "m4a",
    "audio/aac": "aac",
    "audio/amr": "amr",
    "video/mp4": "mp4",
    "video/3gpp": "3gp",
    "application/pdf": "pdf",
}


USER_ID = re.compile(r"[A-Z]{2}\.[A-Za-z0-9._-]{1,150}")


def is_phone(address: str) -> bool:
    """A chat address is a phone number, or Meta's user ID when the customer uses a username and hides the number."""
    return address.startswith("+")


def who(address: str, name: str = "", contact_phone: str = "") -> str:
    """A customer in words. Meta's ID means nothing to staff."""
    number = address if is_phone(address) else contact_phone or "number hidden"
    return (
        f"{name} ({number})"
        if name
        else number
        if is_phone(address) or contact_phone
        else "a customer with a hidden number"
    )


def manual_mode(tenant) -> bool:
    """A live server, but this shop has not connected WhatsApp yet: staff send each message from their own phone."""
    return not cfg().is_sandbox and not (tenant.whatsapp_phone_number_id and tenant.whatsapp_access_token_encrypted)


def current_tenant() -> Tenant:
    return db.scalar(select(Tenant).where(Tenant.id == current_tenant_id()))


def send(
    phone: str,
    body: str,
    *,
    buttons=None,
    document: str = "",
    filename: str = "",
    template: str = "",
    params=None,
    about: str = "",
) -> WhatsAppMessage:
    """Queue one message. `template` is the approved template used when the reply window has closed."""
    kind = "buttons" if buttons else "document" if document else "text"
    manual = manual_mode(current_tenant())
    msg = WhatsAppMessage(
        customer_phone=phone,
        direction="out",
        kind=kind,
        body=body,
        status="manual" if manual else "simulated" if cfg().is_sandbox else "queued",
        payload_json={
            "buttons": buttons or [],
            "document": document,
            "filename": filename,
            "template": template,
            "params": params or [],
            **({"about": about} if about else {}),
        },
    )
    db.add(msg)
    db.flush()
    if msg.status == "queued":
        enqueue("send_whatsapp", {"message_id": str(msg.id)})
    return msg


def hand_link(msg: WhatsAppMessage) -> str:
    """Opens the shop's own WhatsApp with the message ready. Staff press Send there."""
    text, document = msg.body, msg.payload_json.get("document")
    if document:
        text += f"\n{public_file_url(document)}"
    return f"https://wa.me/{msg.customer_phone.lstrip('+')}?text={quote(text, safe='')}"


def _within_window(phone: str) -> bool:
    last = db.scalar(
        select(WhatsAppMessage.created_at)
        .where(WhatsAppMessage.customer_phone == phone, WhatsAppMessage.direction == "in")
        .order_by(WhatsAppMessage.created_at.desc())
        .limit(1)
    )
    return bool(last and utcnow() - last < REPLY_WINDOW)


def _graph_payload(msg: WhatsAppMessage) -> dict:
    p = msg.payload_json
    address = msg.customer_phone
    base = {
        "messaging_product": "whatsapp",
        **({"to": address.lstrip("+")} if is_phone(address) else {"recipient": address}),
    }
    if p.get("template") and not _within_window(msg.customer_phone):
        return {
            **base,
            "type": "template",
            "template": {
                "name": p["template"],
                "language": {"code": "en"},
                "components": [{"type": "body", "parameters": [{"type": "text", "text": str(v)} for v in p["params"]]}],
            },
        }
    if p.get("buttons"):
        interactive = {
            "type": "button",
            "body": {"text": msg.body[:1024]},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": b["id"], "title": b["title"][:20]}} for b in p["buttons"][:3]
                ]
            },
        }
        if p.get("document"):
            interactive["header"] = {
                "type": "document",
                "document": {"link": public_file_url(p["document"]), "filename": p["filename"]},
            }
        return {**base, "type": "interactive", "interactive": interactive}
    if p.get("document"):
        return {
            **base,
            "type": "document",
            "document": {"link": public_file_url(p["document"]), "filename": p["filename"], "caption": msg.body[:1024]},
        }
    return {**base, "type": "text", "text": {"body": msg.body[:4096]}}


@handler("send_whatsapp")
def _deliver(payload: dict) -> None:
    msg = db.scalar(select(WhatsAppMessage).where(WhatsAppMessage.id == payload["message_id"]))
    if msg is None or msg.status != "queued":
        return
    if msg.payload_json.get("trying"):  # the app stopped in the middle of an earlier try
        _unsure(msg)
        return
    tenant, body = current_tenant(), _graph_payload(msg)
    url, token = (
        f"{GRAPH}/{cfg().graph_version}/{tenant.whatsapp_phone_number_id}/messages",
        decrypt(tenant.whatsapp_access_token_encrypted),
    )
    _trying(msg, True)
    try:
        r = httpx.post(url, headers={"Authorization": f"Bearer {token}"}, json=body, timeout=20)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):  # it never left
        _trying(msg, False)
        raise
    except httpx.TransportError:  # it left, and no answer came
        _unsure(msg)
        return
    if r.status_code >= 400:
        _trying(msg, False)
    _check(r)
    msg.provider_message_id = r.json()["messages"][0]["id"]
    msg.status = "sent"


def _trying(msg: WhatsAppMessage, on: bool) -> None:
    """Saved at once, so a second try after a crash knows the first may have gone out."""
    msg.payload_json = {
        **{k: v for k, v in msg.payload_json.items() if k != "trying"},
        **({"trying": True} if on else {}),
    }
    db.commit()


def _unsure(msg: WhatsAppMessage) -> None:
    """Sending again could reach the customer twice, so a person looks first."""
    msg.status = "unsure"
    msg.payload_json = {k: v for k, v in msg.payload_json.items() if k != "trying"}
    db.add(
        Notification(
            kind="message_unsure",
            title=f"A WhatsApp message to {who(msg.customer_phone)} may have been sent",
            body=f"WhatsApp did not answer. Look on the shop's phone, then mark it or send it again.\n{msg.body[:200]}",
            chat=msg.customer_phone,
        )
    )


def arrived(msg: WhatsAppMessage) -> None:
    if msg.status != "unsure":
        raise AppError("This message is not waiting for a check.", 409, "NOT_UNSURE")
    msg.status = "sent"


def _check(r: httpx.Response) -> None:
    """Busy and server errors are worth another try. A refusal is not, so staff hear about it straight away."""
    if r.status_code < 400:
        return
    try:
        code = r.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        code = None
    error = f"code={code} status={r.status_code} {r.text[:300]}"
    raise (RuntimeError if r.status_code == 429 or r.status_code >= 500 or code in (130429, 131056) else Permanent)(
        error
    )


def _reason(code) -> str:
    return REASONS.get(code, "WhatsApp did not accept it")


def mark_failed(msg: WhatsAppMessage, code=None) -> None:
    """Show the failure in the chat and as an alert."""
    if msg.status == "failed":
        return
    msg.status = "failed"
    msg.payload_json = {**msg.payload_json, "error": _reason(code)}
    db.add(
        Notification(
            kind="message_failed",
            title=f"WhatsApp message to {who(msg.customer_phone)} was not delivered",
            body=f"Reason: {_reason(code)}.\n{msg.body[:200]}",
            chat=msg.customer_phone,
        )
    )


@gave_up("send_whatsapp")
def _send_failed(payload: dict, error: str) -> None:
    msg = db.scalar(select(WhatsAppMessage).where(WhatsAppMessage.id == payload["message_id"]))
    if msg is not None and msg.status == "queued":
        found = re.search(r"code=(\d+)", error)
        mark_failed(msg, int(found.group(1)) if found else None)


def retry(msg: WhatsAppMessage) -> None:
    if msg.direction != "out" or msg.status not in ("failed", "unsure"):
        raise AppError("Only a message that failed can be sent again.", 409, "NOT_FAILED")
    msg.payload_json = {k: v for k, v in msg.payload_json.items() if k != "error"}
    msg.status = "simulated" if cfg().is_sandbox else "queued"
    if not cfg().is_sandbox:
        enqueue("send_whatsapp", {"message_id": str(msg.id)})


def record_status(status: dict) -> None:
    """Meta's delivery report. Reports can arrive late or twice, so a message only ever moves forward."""
    msg = db.scalar(
        select(WhatsAppMessage)
        .where(WhatsAppMessage.provider_message_id == str(status.get("id")), WhatsAppMessage.direction == "out")
        .with_for_update()
    )
    steps, new = ["sent", "delivered", "read"], status.get("status")
    if msg is None or msg.status not in steps:
        return
    if new == "failed":
        errors = status.get("errors")
        mark_failed(
            msg, errors[0].get("code") if isinstance(errors, list) and errors and isinstance(errors[0], dict) else None
        )
    elif new in steps and steps.index(new) > steps.index(msg.status):
        msg.status = new


def media_name(kind: str) -> str:
    return MEDIA_NAMES.get(kind, "File")


def fetch_later(msg: WhatsAppMessage) -> None:
    enqueue("fetch_media", {"message_id": str(msg.id)})


@handler("fetch_media")
def _fetch_media(payload: dict) -> None:
    """Meta deletes customer files after a while, so keep our own copy."""
    msg = db.scalar(select(WhatsAppMessage).where(WhatsAppMessage.id == payload["message_id"]))
    if msg is None or msg.payload_json.get("document"):
        return
    media = msg.payload_json["media"]
    auth = {"Authorization": f"Bearer {decrypt(current_tenant().whatsapp_access_token_encrypted)}"}
    found = httpx.get(f"{GRAPH}/{cfg().graph_version}/{media['id']}", headers=auth, timeout=20)
    _check(found)
    url = found.json()["url"]
    if not url.startswith("https://"):
        raise Permanent("Media address is not https")
    data = bytearray()
    with httpx.stream("GET", url, headers=auth, timeout=60) as r:
        if r.status_code >= 400:
            r.read()
        _check(r)
        for chunk in r.iter_bytes():
            data += chunk
            if len(data) > MAX_MEDIA:
                raise Permanent("File is over 25 MB")
    attach(msg, bytes(data), media.get("mime", ""), media.get("filename", ""))


def attach(msg: WhatsAppMessage, data: bytes, mime: str, filename: str = "") -> None:
    ext = MEDIA_EXT.get(mime.split(";")[0].strip().lower())
    if ext is None:
        ext = storage.ext_of(filename) if storage.ext_of(filename) in storage.TYPES else "bin"
    key = storage.save(data, "whatsapp", ext)
    msg.payload_json = {**msg.payload_json, "document": key, "filename": filename or f"{media_name(msg.kind)}.{ext}"}


@gave_up("fetch_media")
def _media_lost(payload: dict, error: str) -> None:
    msg = db.scalar(select(WhatsAppMessage).where(WhatsAppMessage.id == payload["message_id"]))
    if msg is None:
        return
    why = "it is over 25 MB" if "25 MB" in error else "WhatsApp did not give it to us"
    msg.payload_json = {
        **msg.payload_json,
        "error": f"this file could not be saved because {why}. Ask them to send it again",
    }
    db.add(
        Notification(
            kind="media_failed",
            title=f"A file from {who(msg.customer_phone)} could not be saved",
            body=f"Reason: {why}. Ask the customer to send it again.",
            chat=msg.customer_phone,
        )
    )
