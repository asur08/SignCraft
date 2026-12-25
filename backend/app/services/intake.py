"""WhatsApp sales receptionist: a small state machine over rule-based (optionally LLM-assisted) reading."""

import re
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ..db import current_tenant_id, db
from ..engines import pricing
from ..errors import AppError
from ..models import Customer, Job, Notification, Quote, RateCardItem, WhatsAppMessage, WhatsAppSession, utcnow
from . import documents, llm, nlp, storage, whatsapp
from .security import public_file_url
from . import gst as tax
from .messages import track_url
from .jobs import convert_quote, find, get_or_create_customer, next_number
from .plan import locked
from .whatsapp import is_phone

MENU = (
    ("flex_signage", "Flex & Signage"),
    ("trophies_mementos", "Trophies & Mementos"),
    ("uv_gifts", "UV Gifts & Printing"),
    ("laser_cutting", "Laser Cutting / Custom"),
)
RESTART = re.compile(r"\s*(menu|start|restart|start again)\W*", re.I)
GREETING = re.compile(r"\s*((hi|hello|hey|namaskaram|നമസ്കാരം|ഹലോ)\W*)+(there|sir|chetta|bro)?\W*", re.I)
HUMAN = re.compile(r"\b(designer|human|talk to|agent|real person|samsarik\w*)\b|സംസാരി", re.I)
# An order needs a plain yes: every word is a yes or a courtesy. "Don't confirm", "ok?" and "ok but smaller" go to staff.
YES = r"yes|yeah|yep|ya|ok|okay|sure|confirm|confirmed|proceed|go ahead|sheri|sari|ശരി|athe|അതെ|urappichu|urappikkam|ഉറപ്പ്|ഉറപ്പിച്ചു"
POLITE = r"please|pls|plz|sir|madam|chetta|chechi|bro|it|the|my|order|and|pay|advance|50"
THANKS = re.compile(
    r"[\s🙏😊.!]*(?:(?:ok(?:ay)? )?(?:thanks?|thank you|thank u|tnx|thx|nandi|നന്ദി)[\s,.!🙏😊]*(?:a lot|so much|very much|sir|madam|chetta|chechi|bro)?[\s.!🙏😊]*|🙏[\s🙏]*)",
    re.I,
)
MAX_MISSES = 2  # answers the bot may fail to understand before a person takes over
QUESTIONS = {
    "size": "What size do you need? For example: 6 x 4 feet / എത്ര വലിപ്പം വേണം?",
    "quantity": "How many pieces? / എത്ര എണ്ണം വേണം?",
    "deadline": "When do you need it? For example: tomorrow, Saturday 4pm / എപ്പോൾ വേണം?",
    "phone": "What is your phone number, so our team can reach you? / നിങ്ങളുടെ ഫോൺ നമ്പർ?",
}
INSTANT_LIMIT = Decimal(50000)  # a bigger order is always checked by a person first
QUIET = timedelta(hours=24)  # after this long with nothing unanswered, the bot may take the chat again
SAME_BURST = timedelta(minutes=10)
TEAM_WILL_REPLY = "Thank you. Our team will reply here shortly. / ഞങ്ങൾ ഉടൻ മറുപടി തരാം."


HOURS = re.compile(
    r"\b(?:shop|you)\b.*\b(?:open|closed?|closing)\b|\b(?:open|closing|shop) (?:time|timings?|hours?)\b"
    r"|\btimings?\b\s*\??$|\bworking hours\b|\bwhen (?:do|will) you (?:open|close)\b",
    re.I,
)
WHERE = re.compile(
    r"\bwhere (?:are|is) (?:you|the shop|your shop)\b|\b(?:shop |your )(?:location|address)\b"
    r"|^\s*(?:location|address)\s*\??\s*$|\bevid[ae]ya(?:anu)?\b|എവിടെ(?:യാണ്)?\s*\??$",
    re.I,
)
STATUS = re.compile(
    r"\b(?:is|when will|has) (?:my|the) (?:order|job|work)\b|\b(?:order|job) status\b|\bstatus of my\b"
    r"|\bmy (?:order|job|work) (?:ready|done|aayo)\b|\b(?:ready|kazhinjo) aayo\b|റെഡി ആയോ",
    re.I,
)
CANCEL = re.compile(
    r"\s*(?:(?:please|pls) )?(?:cancel(?: (?:it|this|my order|order|the order))?|venda|vendaa|വേണ്ട)\W*", re.I
)
CHANGE = re.compile(r"instead|\bwant|\bneed|venam|venda|change|\bnot\b|വേണം", re.I)
STAGE_WORDS = {
    "new": "received",
    "designing": "being designed",
    "proof_sent": "waiting for your approval of the proof",
    "approved_production": "being made",
    "ready_pickup": "ready for pickup",
}
STALE = timedelta(days=7)  # the estimate says it holds this long


def _answer(session, text: str) -> str:
    """Plain questions the shop's saved details can answer, at any point in a chat."""
    tenant = whatsapp.current_tenant()
    if STATUS.search(text):
        jobs = db.scalars(
            select(Job)
            .join(Customer, Customer.id == Job.customer_id)
            .where(Customer.phone_whatsapp == session.customer_phone, Job.status.not_in(("delivered", "cancelled")))
            .order_by(Job.created_at.desc())
            .limit(5)
        )
        return "\n".join(f"{j.job_number} {j.title}: {STAGE_WORDS[j.status]}. {track_url(j)}" for j in jobs)
    if HOURS.search(text) and tenant.shop_hours:
        return f"We are open {tenant.shop_hours}."
    if WHERE.search(text) and tenant.address:
        return "\n".join(v for v in (tenant.address, tenant.google_maps_url) if v)
    return ""


def is_yes(text: str) -> bool:
    if "?" in text:
        return False
    words = re.sub(r"[\s,.!&%👍👌🙏]+", " ", text.lower()).strip()
    return bool(
        re.fullmatch(rf"(?:(?:{YES}|{POLITE})(?: |$))+", words) and re.search(rf"(?:^| )(?:{YES})(?: |$)", words)
    )


def quote_buttons(quote) -> list[dict]:
    """The button names its estimate, so an old button can never confirm a newer price."""
    return [
        {"id": f"confirm_order:{quote.id}", "title": "Confirm & Pay 50%"},
        {"id": "talk_designer", "title": "Talk to Designer"},
    ]


def _items(category: str) -> list[RateCardItem]:
    return list(
        db.scalars(
            select(RateCardItem)
            .where(RateCardItem.category == category, RateCardItem.is_active.is_(True))
            .order_by(RateCardItem.name)
        )
    )


def _menu(phone: str) -> None:
    rows = "\n".join(f"{i}. {label}" for i, (_, label) in enumerate(MENU, 1))
    whatsapp.send(
        phone,
        f"Welcome to {whatsapp.current_tenant().name}! What can we make for you?\n{rows}\n"
        "Reply with a number or describe it in English, Malayalam or Manglish.",
    )


def _pick_item(text: str, items: list[RateCardItem]):
    if (m := re.fullmatch(r"\s*(\d{1,2})\s*", text)) and 1 <= int(m.group(1)) <= len(items):
        return items[int(m.group(1)) - 1]
    words = set(re.findall(r"[^\W_]{3,}", text.lower()))
    scored = [(len(words & set(re.findall(r"[^\W_]{3,}", i.name.lower()))), i) for i in items]
    best = max(scored, key=lambda s: s[0], default=(0, None))
    tied = sum(1 for s, _ in scored if s == best[0])
    return best[1] if best[0] and tied == 1 else None


def _by_other_name(text: str):
    """The names a shop added for an item, such as its Malayalam name."""
    low = text.lower()
    hits = [
        i
        for i in db.scalars(select(RateCardItem).where(RateCardItem.is_active.is_(True), RateCardItem.aliases != ""))
        if any(
            n.strip() and re.search(rf"(?<![^\W_]){re.escape(n.strip().lower())}", low) for n in i.aliases.split(",")
        )
    ]
    return hits[0] if len(hits) == 1 else None


def _read(text: str, data: dict, awaiting: str) -> dict:
    """Merge everything the message reveals, then use the pending question to read bare answers."""
    found = dict(data)
    smart = llm.extract(
        "Extract a print-shop inquiry. unit is feet, inches, cm or mm.",
        text,
        ("category", "width", "height", "unit", "quantity"),
    )
    if smart.get("category") in nlp.CATEGORY_WORDS and not found.get("category"):
        found["category"] = smart["category"]
    if not found.get("category"):
        m = re.fullmatch(r"\s*([1-4])\s*", text)
        cat = MENU[int(m.group(1)) - 1][0] if m else nlp.detect_category(text)
        if cat:
            found["category"] = cat
        if m:
            return found
    if dims := nlp.dimensions(text):
        found |= dims
    elif smart.get("width") and smart.get("height") and smart.get("unit") in pricing.FEET_PER_UNIT:
        found |= {k: str(smart[k]) for k in ("width", "height", "unit")}
    boxes = nlp.packs(text)
    if qty := boxes or nlp.quantity(text) or (nlp.bare_quantity(text) if awaiting == "quantity" else None):
        found["quantity"], found["in_packs"] = qty, bool(boxes)
    if awaiting == "phone" and (number := nlp.phone(text)):
        found["phone"] = number
    if due := nlp.due_date(text):
        found["deadline"], found["due_at"] = text.strip()[:80], due.isoformat()
    elif awaiting == "deadline" and nlp.VAGUE_DATE.search(text):
        found["deadline"] = text.strip()[:80]  # staff are told to check it
    if not found.get("item_id") and (named := _by_other_name(text)):
        found["category"], found["item_id"] = named.category, str(named.id)
    if found.get("category") and not found.get("item_id") and awaiting in ("item", ""):
        if item := _pick_item(text, _items(found["category"])):
            found["item_id"] = str(item.id)
    if awaiting == "size" and found.get("item_id"):
        item = find(RateCardItem, found["item_id"], "Item")
        options = list(size_options(item))
        if (m := re.fullmatch(r"\s*(\d{1,2})\s*", text)) and 1 <= int(m.group(1)) <= len(options):
            found["size"] = options[int(m.group(1)) - 1]
    if found.get("item_id") and not found.get("size"):
        for size in size_options(find(RateCardItem, found["item_id"], "Item")):
            number = re.match(r"[\d.]+", size)
            if size.lower() in text.lower() or (
                number and re.search(rf"\b{re.escape(number.group(0))}\s*-?\s*(inch|in\b|\"|mm|ഇഞ്ച്)", text, re.I)
            ):
                found["size"] = size
    return found


def size_options(item) -> list[str]:
    if item.pricing_type == "tiered_unit":
        return list(item.tier_json or {})
    if item.pricing_type == "sheet_laser":
        return list((item.tier_json or {}).get("thickness_rates", {}))
    return []


def _next_question(data: dict, hidden: bool = False) -> tuple[str, str]:
    """(what is missing, how to ask). `hidden` customers keep their number private on WhatsApp, so ask for one."""
    if not data.get("category"):
        return "category", ""
    items = _items(data["category"])
    if not data.get("item_id") and len(items) == 1:
        data["item_id"] = str(items[0].id)  # nothing to choose between
    if not data.get("item_id"):
        rows = "\n".join(f"{i}. {x.name}" for i, x in enumerate(items, 1))
        return "item", f"Which one suits you?\n{rows}\nReply with a number."
    item = find(RateCardItem, data["item_id"], "Item")
    if item.pricing_type == "custom_quote":
        return "", ""
    if item.pricing_type == "per_sqft" and not data.get("width"):
        return "size", QUESTIONS["size"]
    if (opts := size_options(item)) and not data.get("size"):
        if len(opts) == 1:
            data["size"] = opts[0]
        else:
            return "size", "Which size?\n" + "\n".join(f"{i}. {o}" for i, o in enumerate(opts, 1))
    for key in ("quantity", "deadline"):
        if not data.get(key):
            pack = f" One pack has {item.pack_size}." if key == "quantity" and item.pack_size > 1 else ""
            return key, QUESTIONS[key] + pack
    if hidden and not data.get("phone"):
        return "phone", QUESTIONS["phone"]
    return "", ""


def priced_units(item, pieces: int) -> int:
    """The rate is per pack, customers count in pieces: 200 cards are 2 boxes."""
    if pieces % item.pack_size:
        raise AppError(
            f"{item.name} comes in packs of {item.pack_size}. Enter {item.pack_size}, {item.pack_size * 2} and so on."
        )
    return pieces // item.pack_size


def spec_from(data: dict, item) -> dict:
    spec = {k: data[k] for k in ("width", "height", "unit", "quantity") if k in data}
    if "quantity" in spec:
        if data.get("in_packs") and item.pack_size == 1:
            raise AppError("The customer asked for boxes, but this item is priced per piece.")
        if not data.get("in_packs"):
            spec["quantity"] = priced_units(item, pricing.quantity(spec["quantity"]))
    if item.pricing_type == "tiered_unit":
        spec["size"] = data.get("size")
    if item.pricing_type == "sheet_laser":
        spec["thickness"] = data.get("size")
    return spec


def make_quote(customer, lines: list[dict], source: str, discount: Decimal = Decimal(0)) -> Quote:
    q = pricing.price_quote(lines, discount)
    quote = Quote(
        quote_number=f"QT-{next_number('next_quote_number')}",
        customer_id=customer.id,
        line_items_json=pricing.to_json(q["lines"]),
        subtotal=q["subtotal"],
        gst_amount=q["gst_amount"],
        total_amount=q["total_amount"],
        status="draft",
        source=source,
    )
    db.add(quote)
    db.flush()
    quote.pdf_url = storage.save(documents.estimate_pdf(whatsapp.current_tenant(), customer, quote), "quotes", "pdf")
    return quote


def _who(session) -> str:
    return whatsapp.who(session.customer_phone, session.customer_name, session.contact_phone)


def _alert(session, title: str, body: str = "") -> None:
    session.needs_reply = True
    db.add(
        Notification(
            kind="handover",
            title=title[:200],
            body=f"{_who(session)}{': ' + body if body else ''}"[:500],
            chat=session.customer_phone,
        )
    )


def _to_staff(session, title: str, reply: str, body: str = "") -> None:
    _alert(session, title, body)
    session.current_state = "human"
    whatsapp.send(session.customer_phone, reply)


def _wait_for_staff(session, text: str, burst: bool) -> None:
    """The bot does not know the answer. Say so once, and tell staff about every message that waits."""
    first = session.current_state != "human"
    session.current_state = "human"
    if not (burst and session.needs_reply):  # one alert for a customer who types in short lines
        _alert(session, "A customer is waiting for your reply", text)
    session.needs_reply = True
    if first:
        whatsapp.send(session.customer_phone, TEAM_WILL_REPLY)


def _hot_lead(session, reason: str) -> None:
    db.add(
        Notification(
            kind="hot_lead", title="Site visit needed", body=f"{_who(session)}: {reason}", chat=session.customer_phone
        )
    )
    session.current_state, session.needs_reply = "human", True
    whatsapp.send(
        session.customer_phone,
        "This one needs a quick measurement before we can price it. "
        "Our team will call you shortly to fix a site visit.",
    )


def _hand_over(session) -> None:
    _to_staff(session, "Customer wants to talk to a designer", "Sure, our designer will message you here shortly.")


def _laser_request(session, item, data: dict) -> None:
    """Cutting time depends on the drawing, so a person prices it. Never send a price without it."""
    asked = ", ".join(str(v) for v in (item.name, data.get("size"), _count(data), data.get("deadline")) if v)
    _to_staff(
        session,
        f"Price this laser job: {asked}",
        "Thank you! The price depends on the cutting time. Please send your drawing or photo here, and our team "
        "will reply with the price.",
    )


def _call_us(session, text: str) -> None:
    """The shop cannot take new orders in SignCraft. The customer is told to ring, and staff still see the message."""
    phone = whatsapp.current_tenant().phone
    number = f" on {phone}" if phone else ""
    _to_staff(
        session,
        "A customer wants to order",
        f"Please call us{number} to place your order. / ഓർഡർ ചെയ്യാൻ ദയവായി വിളിക്കൂ.",
        text,
    )


def _count(data: dict) -> str:
    return f"{data['quantity']} {'packs' if data.get('in_packs') else 'pcs'}"


def _noted(item, data: dict) -> str:
    size = f"{data['width']} x {data['height']} {data['unit']}" if data.get("width") else data.get("size", "")
    due = (
        f"{datetime.fromisoformat(data['due_at']):%A %d %b, %I:%M %p}"
        if data.get("due_at")
        else f"{data['deadline']} (we will confirm the date)"
    )
    return "\n".join(v for v in (item.name, size, _count(data), f"Needed: {due}") if v)


def _send_quote(session, data: dict) -> None:
    """Everything is known. Items the shop marked for instant prices get one now; for the rest staff check a draft."""
    item = find(RateCardItem, data["item_id"], "Item")
    if item.pricing_type == "sheet_laser":
        _laser_request(session, item, data)
        return
    if item.pricing_type == "custom_quote":
        _hot_lead(session, item.name)
        return
    noted = _noted(item, data)
    wait = f"Thank you. This is what I noted:\n{noted}\nOur team will check it and send you the price here."
    try:
        line = pricing.price_line(item, spec_from(data, item), tax.charges_gst(whatsapp.current_tenant()))
    except AppError as exc:
        _to_staff(session, "Bot could not price an inquiry", wait, exc.message)
        return
    hidden = not is_phone(session.customer_phone)
    customer = get_or_create_customer(session.customer_name, data["phone"] if hidden else session.customer_phone)
    check = "" if data.get("due_at") else data["deadline"]
    quote = make_quote(customer, [{**line, "due_at": data.get("due_at"), "date_note": check}], "whatsapp_bot")
    session.collected_data_json = {**data, "quote_id": str(quote.id)}
    if hidden or not item.instant_price or quote.total_amount > INSTANT_LIMIT:
        _to_staff(
            session, f"Check and send a price: {documents.inr(quote.total_amount)}", wait, noted.replace("\n", ", ")
        )
        return
    quote.status = "sent"
    session.current_state = "quoted"
    whatsapp.send(
        session.customer_phone,
        f"Estimate {quote.quote_number}\n{line['name']}\n{line['detail']}\n"
        f"Total {documents.inr(quote.total_amount)}{documents.gst_words(quote)}.",
        buttons=quote_buttons(quote),
        document=quote.pdf_url,
        filename=f"{quote.quote_number}.pdf",
    )


def _asked_in(quote) -> WhatsAppSession | None:
    return db.scalar(
        select(WhatsAppSession)
        .where(WhatsAppSession.collected_data_json["quote_id"].astext == str(quote.id))
        .with_for_update()
    )


def chat_of(quote) -> str:
    """The address the estimate went to."""
    session = _asked_in(quote)
    return session.customer_phone if session else find(Customer, quote.customer_id, "Customer").phone_whatsapp


def send_estimate(quote, customer) -> None:
    """Staff send a price. It goes to the chat it was asked in, and "yes" there confirms this estimate."""
    session = _asked_in(quote)
    if session is None:
        session = _session(customer.phone_whatsapp, customer.name)
    quote.status = "sent"
    session.current_state, session.needs_reply, session.last_staff_at = "quoted", False, utcnow()
    session.collected_data_json = {**session.collected_data_json, "quote_id": str(quote.id)}
    whatsapp.send(
        session.customer_phone,
        f"Hi {customer.name}, your estimate {quote.quote_number} is "
        f"{documents.inr(quote.total_amount)}{documents.gst_words(quote)}.",
        document=quote.pdf_url,
        buttons=quote_buttons(quote),
        filename=f"{quote.quote_number}.pdf",
        template="estimate_ready",
        params=[customer.name, quote.quote_number, documents.inr(quote.total_amount), public_file_url(quote.pdf_url)],
    )


def _uuid(value) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _confirm(session, quote_id: str, text: str) -> None:
    current = session.collected_data_json.get("quote_id")
    quote = db.scalar(select(Quote).where(Quote.id == _uuid(quote_id or current)))
    mine = quote is not None and (
        str(quote.id) == current
        or find(Customer, quote.customer_id, "Customer").phone_whatsapp == session.customer_phone
    )
    if not mine or quote.status not in ("sent", "converted"):
        _wait_for_staff(session, text, False)
        return
    if quote.status == "converted":
        whatsapp.send(session.customer_phone, "Your order is already confirmed. We will message you here with updates.")
        return
    if utcnow() - quote.created_at > STALE:
        _to_staff(
            session,
            "Confirm today's price for an old estimate",
            "That estimate is more than 7 days old, so our team will confirm today's price here.",
            quote.quote_number,
        )
        return
    if locked(whatsapp.current_tenant()):
        _call_us(session, text)
        return
    job, link = convert_quote(quote)
    session.current_state = "ordered"
    pay = f"\nPay the 50% advance of {documents.inr(link.amount)} here: {link.link_url}" if link else ""
    whatsapp.send(
        session.customer_phone,
        f"Order confirmed! Your job number is {job.job_number}.{pay}\nFollow your order: {track_url(job)}",
    )
    db.add(
        Notification(
            kind="order",
            title=f"WhatsApp order {job.job_number}",
            job_id=job.id,
            body=f"{job.title}, {documents.inr(job.total_amount)}",
        )
    )


WITH_PEOPLE = ("human", "quoted", "ordered")  # past the bot's questions: anything unclear goes to staff
FILE_THANKS = "Thank you, we have your file."


def _file_received(session, kind: str, burst: bool) -> None:
    """A photo or file with no words. Staff see it in the chat; the bot goes on with its question."""
    if session.current_state in WITH_PEOPLE:
        _wait_for_staff(session, whatsapp.media_name(kind), burst)
        return
    db.add(
        Notification(
            kind="customer_file",
            title=f"{whatsapp.media_name(kind)} from a customer",
            body=_who(session),
            chat=session.customer_phone,
        )
    )
    if kind in ("audio", "video"):  # the bot cannot listen
        _to_staff(
            session, "A customer sent a voice note or video", "Thank you! Our team will listen and reply here shortly."
        )
        return
    last = db.scalar(
        select(WhatsAppMessage)
        .where(WhatsAppMessage.customer_phone == session.customer_phone, WhatsAppMessage.direction == "out")
        .order_by(WhatsAppMessage.created_at.desc())
        .limit(1)
    )
    if last and last.body.startswith(FILE_THANKS) and utcnow() - last.created_at < timedelta(minutes=2):
        return  # one answer for a whole album
    question = ""
    if session.current_state.startswith("collect:"):
        question = _next_question(dict(session.collected_data_json), not is_phone(session.customer_phone))[1]
    whatsapp.send(
        session.customer_phone,
        f"{FILE_THANKS} {question or 'Tell us what you need, or reply MENU to see the choices.'}",
    )


def _session(address: str, name: str = "") -> WhatsAppSession:
    """The locked chat for this address, made if it is new."""
    db.execute(
        insert(WhatsAppSession)
        .values(tenant_id=current_tenant_id(), customer_phone=address, customer_name=name[:160])
        .on_conflict_do_nothing()
    )
    return db.scalar(select(WhatsAppSession).where(WhatsAppSession.customer_phone == address).with_for_update())


def _start(session, text: str = "") -> None:
    if locked(whatsapp.current_tenant()):
        _call_us(session, text or "Asked to start an order")
        return
    if not db.scalar(select(RateCardItem.id).where(RateCardItem.is_active.is_(True)).limit(1)):
        _wait_for_staff(session, text or "Said hello", False)  # no price list yet: the bot stays quiet about prices
        return
    session.current_state, session.collected_data_json = "collect:category", {}
    if text:
        _collect(session, text)
    else:
        _menu(session.customer_phone)


def handle_message(
    phone: str, text: str, *, name: str = "", button_id: str = "", media: str = "", for_staff: bool = False
) -> WhatsAppSession:
    """Process one inbound message. The caller has already logged and de-duplicated it.

    `for_staff` marks what the bot cannot read at all, such as a location or a contact.

    The bot asks its questions only at the start of a chat. Once there is a price, an order or a person in the chat,
    it acts on a clear yes and passes everything else to staff.
    """
    session, now = _session(phone, name), utcnow()
    quiet = now - max(session.last_message_at, session.last_staff_at or session.last_message_at)
    burst = now - session.last_message_at < SAME_BURST
    session.last_message_at = now
    session.customer_name = session.customer_name or name[:160]
    state = session.current_state
    action, _, quote_id = button_id.partition(":")
    may_return = state in WITH_PEOPLE and quiet > QUIET and not session.needs_reply

    if media and not text:
        _file_received(session, media, burst)
    elif for_staff:
        _wait_for_staff(session, text, burst)
    elif action == "confirm_order":
        _confirm(session, quote_id, text)
    elif not action and (reply := _answer(session, text)):
        whatsapp.send(session.customer_phone, reply)
    elif CANCEL.fullmatch(text) and state.startswith("collect:"):
        session.current_state, session.collected_data_json = "menu", {}
        whatsapp.send(session.customer_phone, "No problem, cancelled. Say hi whenever you need us.")
    elif CANCEL.fullmatch(text) and state in ("quoted", "ordered"):
        _to_staff(session, "A customer wants to cancel", TEAM_WILL_REPLY, text)
    elif action == "talk_designer" or HUMAN.search(text):
        if state == "human":
            _wait_for_staff(session, text, burst)
        else:
            _hand_over(session)
    elif state == "quoted" and is_yes(text):
        _confirm(session, "", text)
    elif RESTART.fullmatch(text):
        _start(session)
    elif may_return and GREETING.fullmatch(text):
        _start(session)
    elif may_return and nlp.detect_category(text):
        _start(session, text)
    elif state in WITH_PEOPLE:
        if not THANKS.fullmatch(text):
            _wait_for_staff(session, text, burst)
    elif GREETING.fullmatch(text):
        _start(session)
    else:
        _collect(session, text)
    return session


def _collect(session, text: str) -> None:
    """One more answer on the way to an estimate."""
    if locked(whatsapp.current_tenant()):
        _call_us(session, text)
        return
    if nlp.several(text):
        _to_staff(session, "A customer wants more than one thing", TEAM_WILL_REPLY, text)
        return
    asked = session.current_state.partition(":")[2]
    asked = "" if asked == "category" else asked
    before = (
        {k: v for k, v in session.collected_data_json.items() if k != "misses"}
        if session.current_state != "menu"
        else {}
    )
    other = nlp.detect_category(text)
    if before.get("category") and other and other != before["category"] and (asked == "item" or CHANGE.search(text)):
        before = {k: v for k, v in before.items() if k in ("quantity", "deadline", "due_at", "phone")}
        asked = ""
    data = _read(text, before, asked)
    awaiting, question = _next_question(data, not is_phone(session.customer_phone))
    stuck = awaiting and awaiting == session.current_state.partition(":")[2] and data == before
    misses = session.collected_data_json.get("misses", 0) + 1 if stuck else 0
    session.collected_data_json = {**data, "misses": misses}
    session.contact_phone = data.get("phone") or session.contact_phone
    if misses >= MAX_MISSES:
        _to_staff(
            session,
            "The bot could not understand a customer",
            "Sorry, I did not understand that. Our team will reply here shortly.",
            text,
        )
    elif awaiting == "category":
        session.current_state = "collect:category"
        _menu(session.customer_phone)
    elif awaiting:
        session.current_state = f"collect:{awaiting}"
        whatsapp.send(session.customer_phone, question)
    else:
        _send_quote(session, data)
