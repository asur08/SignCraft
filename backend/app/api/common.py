"""Shared request helpers and serializers."""

from functools import wraps

from flask import g, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from ..clean import clean
from ..engines import photo
from ..engines.limits import heavy
from ..engines.pricing import to_json
from ..errors import AppError
from ..services import jobs as job_service
from ..services import messages
from ..services import storage
from ..services.security import base_url

limiter = Limiter(get_remote_address, storage_uri="memory://")  # ponytail: per-process; use Redis with many workers


def ok(data=None, status=200):
    return jsonify(success=True, data=to_json(data)), status


def body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise AppError("Send a JSON object.")
    return clean(data)


def text(data: dict, key: str, limit: int, required: str = "") -> str:
    value = data.get(key)
    value = "" if value is None else clean(str(value)).strip()
    if required and not value:
        raise AppError(required)
    if len(value) > limit:
        raise AppError(f"{key.replace('_', ' ').capitalize()} is too long.")
    return value


def roles(*allowed):
    """Owner is always allowed."""

    def wrap(fn):
        @wraps(fn)
        def inner(*a, **k):
            if g.user.role not in ("owner", *allowed):
                raise AppError("Your role cannot do this.", 403, "FORBIDDEN")
            return fn(*a, **k)

        return inner

    return wrap


MAGIC = {
    "pdf": (b"%PDF",),
    "png": (b"\x89PNG",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "xlsx": (b"PK\x03\x04",),
    "webp": (b"RIFF",),
    "webm": (b"\x1a\x45\xdf\xa3",),
    "ogg": (b"OggS",),
    "m4a": (),
    "ttf": (b"\x00\x01\x00\x00", b"true"),
    "otf": (b"OTTO",),
    "mp3": (b"ID3", b"\xff\xfb", b"\xff\xf3"),
    "svg": (),
    "csv": (),
}


def upload(field: str, allowed: tuple[str, ...], required=True) -> tuple[bytes, str] | None:
    f = request.files.get(field)
    if f is None or not f.filename:
        if required:
            raise AppError("Choose a file first.")
        return None
    ext, name = storage.ext_of(f.filename), f.filename
    data = f.read()
    if ext in ("heic", "heif") and "jpg" in allowed and data[4:8] == b"ftyp":  # iPhone photos
        data, name, ext = heavy(photo.to_jpeg, data), name.rsplit(".", 1)[0] + ".jpg", "jpg"
    if ext not in allowed:
        raise AppError(f"Use one of these file types: {', '.join(allowed)}.")
    if not data or (MAGIC[ext] and not data.startswith(MAGIC[ext])):
        raise AppError("The file does not match its type or is empty.")
    return data, clean(name)


def shop_json(t) -> dict:
    """What every customer page shows about the shop."""
    logo = f"/api/public/logo/{t.slug}?v={t.logo_key[-12:-4]}" if t.logo_key else ""
    return {"name": t.name, "color": t.primary_color, "phone": t.phone, "logo": logo}


PAGE = 50


def page_of(query):
    """One page of a list, newest first, from ?page=1 on. A full page means there may be more."""
    try:
        n = min(max(int(request.args.get("page", 1)), 1), 10_000)
    except ValueError:
        n = 1
    return query.limit(PAGE).offset((n - 1) * PAGE)


def like(words: str) -> str:
    """Typed words for ILIKE, with its own wildcards made harmless."""
    return "%" + words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def iso(d):
    return d.isoformat() if d else None


def file_url(key: str) -> str:
    return f"/api/files/{key}" if key else ""


def customer_json(c):
    return {
        "id": str(c.id),
        "name": c.name,
        "company_name": c.company_name,
        "phone": c.phone_whatsapp,
        "email": c.email,
        "gstin": c.gstin,
        "address": c.address,
        "state_code": c.state_code,
        "total_orders": c.total_orders,
        "total_spend": c.total_spend,
    }


def artwork_json(a):
    return {
        "id": str(a.id),
        "version": a.version_number,
        "status": a.approval_status,
        "is_bulk": a.is_bulk_merge,
        "can_repeat": bool(a.merge_json),
        "rows": a.bulk_row_count,
        "proof_link": job_service.proof_url(a),
        "proof_pdf": file_url(a.proof_watermarked_url),
        "pages": len(a.proof_pages_json),
        "thumb": file_url(a.proof_pages_json[0]) if a.proof_pages_json else "",
        "source": file_url(a.source_file_url),
        "print_pdf": file_url(a.print_ready_pdf_url),
        "print_svg": file_url(a.print_ready_svg_url),
        "approved_at": iso(a.approved_at),
        "approved_by": a.approved_by,
        "approved_note": a.approved_note,
        "feedback": a.client_feedback,
        "attachment": file_url(a.feedback_attachment_url),
        "hash": a.artwork_hash,
    }


MONEY = ("total", "paid", "balance", "payment_status", "gst", "cancelled_bills", "on_credit", "invoiced_at")
MONEY += ("invoice_number", "invoice", "track_link", "hsn_code")


def job_json(j, customer, art=None):
    data = _job_json(j, customer, art)
    if g.user.role == "machine_operator":  # what to make and when, not what it costs or who to call
        data = {k: v for k, v in data.items() if k not in MONEY}
        data["customer"] = {k: data["customer"][k] for k in ("id", "name", "company_name")}
    return data


def _job_json(j, customer, art=None):
    return {
        "id": str(j.id),
        "number": j.job_number,
        "title": j.title,
        "category": j.category,
        "machine": j.machine_tag,
        "specs": j.specifications_text,
        "quantity": j.quantity,
        "status": j.status,
        "due_at": iso(j.due_at),
        "total": j.total_amount,
        "paid": j.amount_paid,
        "balance": j.balance_due,
        "payment_status": j.payment_status,
        "gst": j.gst_amount,
        "hsn_code": j.hsn_code,
        "ready_sent_at": iso(j.ready_sent_at),
        "contact_name": j.contact_name,
        "track_link": messages.track_url(j),
        "cancelled_bills": [
            {
                "number": b["number"],
                "pdf": file_url(b["pdf"]),
                "credit_number": b["credit_number"],
                "credit_pdf": file_url(b["credit_pdf"]),
                "reason": b["reason"],
            }
            for b in j.cancelled_bills_json
        ],
        "files": [{"name": f["name"], "url": file_url(f["key"]), "at": f["at"], "by": f["by"]} for f in j.files_json],
        "on_credit": j.on_credit,
        "invoiced_at": iso(j.invoiced_at),
        "invoice_number": j.invoice_number,
        "invoice": file_url(j.invoice_pdf_url),
        "customer": customer_json(customer),
        "artwork": artwork_json(art) if art else None,
    }


def payment_json(p):
    ours = p.link_url.endswith(f"/pay/{p.razorpay_payment_link_id}")  # our own page: follow the current address
    return {
        "id": str(p.id),
        "amount": p.amount,
        "type": p.payment_type,
        "mode": p.payment_mode,
        "status": p.status,
        "link_id": p.razorpay_payment_link_id,
        "can_check": p.status == "pending" and bool(p.provider_url),
        "link": f"{base_url()}/pay/{p.razorpay_payment_link_id}" if ours else p.link_url,
        "paid_at": iso(p.paid_at),
        "note": p.note,
        "by": p.recorded_by,
        "receipt": file_url(p.receipt_pdf_url),
        "voided_at": iso(p.voided_at),
        "voided_by": p.voided_by,
        "void_reason": p.void_reason,
    }


def change_json(c):
    return {"at": iso(c.created_at), "by": c.by_name, "changes": c.changes_json}


def quote_json(q, customer):
    return {
        "id": str(q.id),
        "number": q.quote_number,
        "lines": q.line_items_json,
        "subtotal": q.subtotal,
        "gst": q.gst_amount,
        "total": q.total_amount,
        "pdf": file_url(q.pdf_url),
        "status": q.status,
        "source": q.source,
        "created_at": iso(q.created_at),
        "customer": customer_json(customer),
    }
