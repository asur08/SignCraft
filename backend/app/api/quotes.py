import uuid

from flask import Blueprint, g, request
from sqlalchemy import func, or_, select

from ..clean import clean
from ..db import db
from ..engines import pricing
from ..errors import AppError
from ..models import Customer, Quote, RateCardItem, WhatsAppMessage, WhatsAppSession, utcnow
from ..services import documents, intake, messages, nlp, whatsapp
from ..services import gst as tax
from ..services import jobs as svc
from .common import body, iso, job_json, like, ok, page_of, payment_json, quote_json, roles, text

bp = Blueprint("quotes", __name__)


def _price(d: dict) -> list[dict]:
    specs = d.get("lines")
    if not isinstance(specs, list) or not 1 <= len(specs) <= 30 or not all(isinstance(s, dict) for s in specs):
        raise AppError("Add at least one item.")
    charge_gst, lines = tax.charges_gst(whatsapp.current_tenant()), []
    for s in specs:
        item = svc.find(RateCardItem, s.get("item_id"), "Rate card item") if s.get("item_id") else None
        if item and not item.is_active:
            raise AppError(f"{item.name} is switched off in the rate card.")
        if item and not (item.pricing_type == "custom_quote" and s.get("amount")):
            lines.append(pricing.price_line(item, s, charge_gst))
        elif item:  # priced after the site visit
            lines.append(
                pricing.manual_line(
                    name=item.name,
                    amount=s["amount"],
                    quantity_=s.get("quantity", 1),
                    category=item.category,
                    percent=item.gst_percent if charge_gst else 0,
                    item_id=str(item.id),
                    hsn=item.hsn_code,
                    detail=text(s, "detail", 200),
                )
            )
        else:
            lines.append(
                pricing.manual_line(
                    name=text(s, "name", 160, "Name the extra line."),
                    amount=s.get("amount"),
                    quantity_=s.get("quantity", 1),
                    percent=tax.rate(s.get("gst_percent", 18)) if charge_gst else 0,
                    detail=text(s, "detail", 200),
                )
            )
    return lines


def _discount(d: dict):
    return pricing.money(pricing.num(d.get("discount") or 0, "Discount"))


@bp.post("/quotes/calculate")
@roles("counter_staff", "designer")
def calculate():
    d = body()
    return ok(pricing.price_quote(_price(d), _discount(d)))


@bp.post("/quotes")
@roles("counter_staff", "designer")
def create():
    d = body()
    lines = _price(d)
    if any(l["requires_site_visit"] for l in lines):
        raise AppError("This item needs a site visit before it can be quoted.")
    customer = svc.get_or_create_customer(
        text(d, "customer_name", 160, "Enter the customer's name."), text(d, "phone", 30, "Enter a WhatsApp number.")
    )
    quote = intake.make_quote(customer, lines, "counter", _discount(d))
    if d.get("chat"):  # made from a conversation: the estimate and the customer's "yes" stay in it
        session = _chat(text(d, "chat", 160))
        session.collected_data_json = {**session.collected_data_json, "quote_id": str(quote.id)}
        db.flush()
    if d.get("send"):
        intake.send_estimate(quote, customer)
    db.commit()
    return ok(quote_json(quote, customer), 201)


@bp.post("/quotes/<quote_id>/send")
@roles("counter_staff", "designer")
def send(quote_id):
    """Send a saved draft, such as one made from an online enquiry after staff checked it."""
    quote = svc.find(Quote, quote_id, "Quote", lock=True)
    if quote.status != "draft":
        raise AppError("Only a draft estimate can be sent.", 409, "NOT_DRAFT")
    customer = svc.find(Customer, quote.customer_id, "Customer")
    intake.send_estimate(quote, customer)
    db.commit()
    return ok(quote_json(quote, customer))


@bp.get("/quotes")
@roles("counter_staff", "designer")
def list_quotes():
    query = (
        select(Quote, Customer)
        .join(Customer, Customer.id == Quote.customer_id)
        .order_by(Quote.created_at.desc(), Quote.id)
    )
    if words := clean(request.args.get("search", "")).strip()[:80]:
        query = query.where(or_(Customer.name.ilike(like(words)), Quote.quote_number.ilike(like(words))))
    return ok([quote_json(q, c) for q, c in db.execute(page_of(query))])


@bp.get("/quotes/<quote_id>/message")
@roles("counter_staff", "designer")
def follow_up_words(quote_id):
    return ok({"text": messages.for_quote(svc.find(Quote, quote_id, "Quote"))["text"]})


@bp.post("/quotes/<quote_id>/message")
@roles("counter_staff", "designer")
def follow_up(quote_id):
    quote = svc.find(Quote, quote_id, "Quote", lock=True)
    messages.send(intake.chat_of(quote), messages.for_quote(quote), f"estimate:{quote.id}")
    db.commit()
    return ok()


@bp.post("/quotes/<quote_id>/convert")
@roles("counter_staff")
def convert(quote_id):
    d = body()
    how = d.get("advance", "link")
    how = "link" if how is True else "none" if how is False else how
    if how not in ("link", "paid", "none"):
        raise AppError("Say what happened with the advance.")
    job, link = svc.convert_quote(
        svc.find(Quote, quote_id, "Quote"),
        advance=how == "link",
        amount=d.get("amount"),
        title=text(d, "title", 200),
        due_at=svc.parse_due(d.get("due_at")),
    )
    if how == "paid":
        svc.record_payment(job, d.get("amount"), text(d, "mode", 20), by=g.user.name)
    customer = svc.find(Customer, job.customer_id, "Customer")
    if link:
        whatsapp.send(
            customer.phone_whatsapp,
            f"Order {job.job_number} confirmed. Pay the advance of {documents.inr(link.amount)}: {link.link_url}",
            template="advance_due",
            params=[job.job_number, documents.inr(link.amount), link.link_url],
        )
    db.commit()
    return ok({"job": job_json(job, customer), "payment": payment_json(link) if link else None}, 201)


@bp.get("/inbox")
@roles("counter_staff", "designer")
def inbox():
    """Chats that wait for a person come first."""
    sessions = list(
        db.scalars(
            select(WhatsAppSession)
            .order_by(WhatsAppSession.needs_reply.desc(), WhatsAppSession.last_message_at.desc())
            .limit(100)
        )
    )
    ids = {uuid.UUID(q) for s in sessions if (q := s.collected_data_json.get("quote_id"))}
    quotes = {str(q.id): q for q in db.scalars(select(Quote).where(Quote.id.in_(ids)))}
    return ok([_chat_json(s, quotes.get(s.collected_data_json.get("quote_id"))) for s in sessions])


def _chat_json(s, quote):
    return {
        "phone": s.customer_phone,
        "name": s.customer_name,
        "state": s.current_state,
        "last_at": iso(s.last_message_at),
        "needs_reply": s.needs_reply,
        "hidden_number": not whatsapp.is_phone(s.customer_phone),
        "contact_phone": s.contact_phone,
        "quote": {
            "id": str(quote.id),
            "number": quote.quote_number,
            "total": quote.total_amount,
            "status": quote.status,
            "lines": [f"{l['name']}, {l['detail']}" for l in quote.line_items_json],
        }
        if quote
        else None,
    }


def _chat(phone: str) -> WhatsAppSession:
    session = db.scalar(
        select(WhatsAppSession)
        .where(WhatsAppSession.customer_phone.in_([phone, nlp.normalize_phone(phone) or phone]))
        .with_for_update()
    )
    if session is None:
        raise AppError("Conversation not found", 404, "NOT_FOUND")
    return session


@bp.post("/inbox/<phone>/answered")
@roles("counter_staff", "designer")
def answered(phone):
    """Staff dealt with it another way, such as a call."""
    session = _chat(phone)
    session.needs_reply, session.last_staff_at = False, utcnow()
    db.commit()
    return ok()


@bp.post("/inbox/<phone>/bot")
@roles("counter_staff", "designer")
def give_to_bot(phone):
    """The bot answers the customer's next message, starting a new enquiry."""
    session = _chat(phone)
    session.current_state, session.collected_data_json, session.needs_reply = "menu", {}, False
    session.last_staff_at = utcnow()
    db.commit()
    return ok()


@bp.get("/inbox/<phone>")
@roles("counter_staff", "designer")
def thread(phone):
    rows = list(
        db.scalars(
            select(WhatsAppMessage)
            .where(WhatsAppMessage.customer_phone == phone)
            .order_by(WhatsAppMessage.created_at.desc())
            .limit(200)
        )
    )
    return ok(
        [
            {
                "id": str(m.id),
                "direction": m.direction,
                "kind": m.kind,
                "body": m.body,
                "status": m.status,
                "buttons": m.payload_json.get("buttons", []),
                "at": iso(m.created_at),
                "document": f"/api/files/{m.payload_json['document']}" if m.payload_json.get("document") else "",
                "filename": m.payload_json.get("filename", ""),
                "error": m.payload_json.get("error", ""),
                "saving": bool(m.payload_json.get("media"))
                and not m.payload_json.get("document")
                and not m.payload_json.get("error"),
            }
            for m in reversed(rows)
        ]
    )


@bp.post("/inbox/<phone>/reply")
@roles("counter_staff", "designer")
def reply(phone):
    session = _chat(phone)
    session.current_state = "human"  # a staff reply takes the chat from the bot
    session.needs_reply, session.last_staff_at = False, utcnow()
    whatsapp.send(session.customer_phone, text(body(), "text", 4000, "Type a message."))
    db.commit()
    return ok()


@bp.post("/inbox/messages/<message_id>/retry")
@roles("counter_staff", "designer")
def retry(message_id):
    whatsapp.retry(svc.find(WhatsAppMessage, message_id, "Message", lock=True))
    db.commit()
    return ok()


@bp.post("/inbox/messages/<message_id>/arrived")
@roles("counter_staff", "designer")
def arrived(message_id):
    whatsapp.arrived(svc.find(WhatsAppMessage, message_id, "Message", lock=True))
    db.commit()
    return ok()


@bp.get("/outbox")
@roles("counter_staff", "designer")
def outbox():
    """Messages waiting for a person to send them."""
    rows = list(
        db.scalars(
            select(WhatsAppMessage)
            .where(WhatsAppMessage.status == "manual")
            .order_by(WhatsAppMessage.created_at.desc())
            .limit(50)
        )
    )
    names = dict(
        db.execute(
            select(Customer.phone_whatsapp, Customer.name).where(
                Customer.phone_whatsapp.in_([m.customer_phone for m in rows])
            )
        ).all()
    )
    return ok(
        [
            {
                "id": str(m.id),
                "phone": m.customer_phone,
                "name": names.get(m.customer_phone, ""),
                "body": m.body,
                "at": iso(m.created_at),
                "link": whatsapp.hand_link(m),
            }
            for m in rows
            if whatsapp.is_phone(m.customer_phone)
        ]
    )


@bp.post("/outbox/<message_id>/<any(sent, skip):result>")
@roles("counter_staff", "designer")
def outbox_done(message_id, result):
    msg = svc.find(WhatsAppMessage, message_id, "Message", lock=True)
    if msg.status == "manual":
        msg.status = "by_hand" if result == "sent" else "not_sent"
        db.commit()
    return ok()


@bp.get("/stats")
def stats():
    if g.user.role == "machine_operator":
        return ok({"needs_human": 0})
    unread = db.scalar(select(func.count(WhatsAppSession.id)).where(WhatsAppSession.needs_reply.is_(True)))
    return ok({"needs_human": unread})
