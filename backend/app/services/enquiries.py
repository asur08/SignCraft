"""Public order form: customers say what they need; staff check it and turn it into a quote.

Nothing here prices anything for the customer, so no price is promised before the shop has looked.
"""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select

from ..clean import clean
from ..db import db
from ..engines import pricing
from ..errors import AppError
from ..models import CATEGORIES, Enquiry, Notification, Quote, RateCardItem, Tenant, utcnow
from . import gst as tax
from . import intake, storage, whatsapp
from .plan import locked
from .jobs import find, get_or_create_customer, parse_due
from .nlp import normalize_phone

PER_PHONE_PER_HOUR = 3
PER_SHOP_PER_DAY = 200
ATTACHMENTS = ("png", "jpg", "jpeg", "pdf")
KINDS = {"per_sqft": "area", "tiered_unit": "size", "sheet_laser": "size", "custom_quote": "custom"}


def accepting(tenant: Tenant) -> bool:
    """A shop that is switched off, unpaid or past its free trial does not take new enquiries."""
    return tenant.is_active and not locked(tenant)


def menu() -> list[dict]:
    """What the form offers: the shop's own active rate-card items, without prices."""
    items = db.scalars(
        select(RateCardItem).where(RateCardItem.is_active.is_(True)).order_by(RateCardItem.category, RateCardItem.name)
    )
    return [
        {
            "id": str(i.id),
            "category": i.category,
            "name": i.name,
            "kind": KINDS[i.pricing_type],
            "sizes": intake.size_options(i),
        }
        for i in items
    ]


def _clean(value, limit: int) -> str:
    return clean("" if value is None else str(value)).strip()[:limit]


def _number(value, label: str) -> Decimal | None:
    if value in (None, ""):
        return None
    return pricing.money(pricing.num(value, label, strict=True))


def _check_limits(phone: str) -> None:
    now = utcnow()
    recent = db.scalar(
        select(func.count(Enquiry.id)).where(Enquiry.phone == phone, Enquiry.created_at > now - timedelta(hours=1))
    )
    if recent >= PER_PHONE_PER_HOUR:
        raise AppError("We already have your enquiries. The shop will message you soon on WhatsApp.", 429, "TOO_MANY")
    today = db.scalar(select(func.count(Enquiry.id)).where(Enquiry.created_at > now - timedelta(days=1)))
    if today >= PER_SHOP_PER_DAY:
        raise AppError("The shop is very busy right now. Please call or WhatsApp them directly.", 429, "TOO_MANY")


def submit(d: dict, file: tuple[bytes, str] | None, ip: str) -> Enquiry:
    name = _clean(d.get("name"), 120)
    if not name:
        raise AppError("Enter your name.")
    phone = normalize_phone(_clean(d.get("phone"), 30))
    if not phone:
        raise AppError("Enter a valid WhatsApp number, such as 98470 12345.")
    _check_limits(phone)

    item, category = None, _clean(d.get("category"), 40) or None
    if d.get("item_id"):
        item = find(RateCardItem, d["item_id"], "Item")
        if not item.is_active:
            raise AppError("That item is not available now. Choose another one.")
        category = item.category
    if category not in CATEGORIES:
        raise AppError("Choose what you need.")

    width = height = None
    unit = ""
    if item is not None and item.pricing_type == "per_sqft":
        width, height = _number(d.get("width"), "Width"), _number(d.get("height"), "Height")
        unit = _clean(d.get("unit"), 10) or "feet"
        if unit not in pricing.FEET_PER_UNIT:
            raise AppError("Choose feet, inches, cm or mm.")
        if (width is None) != (height is None):
            raise AppError(f"Enter the {'height' if height is None else 'width'} too.")
        if width:
            pricing.square_feet(width, height, unit)  # refuses a size nobody can print
    size = _clean(d.get("size"), 60)
    if size and (item is None or size not in intake.size_options(item)):
        raise AppError("Choose a size from the list.")
    quantity = pricing.quantity(d.get("quantity") or 1)
    due = parse_due(d.get("due_at"))
    if due and due < utcnow() - timedelta(days=1):
        raise AppError("The date you need it by has already passed.")
    notes = _clean(d.get("notes"), 2000)
    if item is None and not notes:
        raise AppError("Tell us a little about what you need.")

    enquiry = Enquiry(
        customer_name=name,
        phone=phone,
        category=category,
        item_id=item.id if item else None,
        item_name=item.name if item else "",
        width=width,
        height=height,
        unit=unit,
        size=size,
        quantity=quantity,
        due_at=due,
        notes=notes,
        status="new",
        client_ip=(ip or "")[:64],
    )
    if file:
        enquiry.attachment_url = storage.save(file[0], "enquiries", storage.ext_of(file[1]))
    db.add(enquiry)
    db.add(Notification(kind="enquiry", title=f"New online enquiry from {name}", body=summary(enquiry)[:500]))
    db.flush()
    return enquiry


def _plain(d: Decimal) -> str:
    return format(d.normalize(), "f")


def summary(e: Enquiry) -> str:
    parts = [e.item_name or e.category.replace("_", " ")]
    if e.width and e.height:
        parts.append(f"{_plain(e.width)} x {_plain(e.height)} {e.unit}")
    if e.size:
        parts.append(e.size)
    parts.append(f"{e.quantity} pcs")
    return ", ".join(parts)


def to_quote(e: Enquiry, d: dict) -> tuple[Quote, object]:
    """Staff checked the enquiry: price it from the rate card as a draft estimate. Staff may correct the details."""
    if e.status != "new":
        raise AppError(
            "This enquiry already has an estimate." if e.status == "quoted" else "This enquiry is closed.",
            409,
            "ENQUIRY_DONE",
        )
    item_id = d.get("item_id") or e.item_id
    if not item_id:
        raise AppError("Choose a rate card item first.")
    item = find(RateCardItem, item_id, "Rate card item")
    if not item.is_active:
        raise AppError(f"{item.name} is switched off in the rate card.")
    data = {
        "width": d.get("width") or e.width,
        "height": d.get("height") or e.height,
        "unit": d.get("unit") or e.unit or "feet",
        "quantity": d.get("quantity") or e.quantity,
        "size": d.get("size") or e.size or None,
    }
    data = {k: (_plain(v) if isinstance(v, Decimal) else v) for k, v in data.items() if v not in (None, "")}
    spec = intake.spec_from(data, item)
    spec.update({k: d[k] for k in ("sheets", "minutes") if d.get(k) not in (None, "")})
    if item.pricing_type == "sheet_laser" and "minutes" not in spec:
        raise AppError("Enter the laser minutes, so the price covers the cutting.")
    line = pricing.price_line(item, spec, tax.charges_gst(whatsapp.current_tenant()))
    if line["requires_site_visit"]:
        raise AppError("This item needs a site visit. Call the customer and price it by hand.")
    customer = get_or_create_customer(e.customer_name, e.phone)
    quote = intake.make_quote(
        customer, [{**line, "due_at": e.due_at.isoformat() if e.due_at else None}], "enquiry_form"
    )
    e.status, e.quote_id = "quoted", quote.id
    return quote, customer


def close(e: Enquiry) -> None:
    if e.status != "new":
        raise AppError("Only a new enquiry can be closed.", 409, "ENQUIRY_DONE")
    e.status = "closed"
