"""WhatsApp sales receptionist: a small state machine over rule-based (optionally LLM-assisted) reading."""
import re
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ..db import current_tenant_id, db
from ..engines import pricing
from ..errors import AppError
from ..models import Notification, Quote, RateCardItem, WhatsAppMessage, WhatsAppSession, utcnow
from . import documents, llm, nlp, storage, whatsapp
from . import gst as tax
from .jobs import convert_quote, find, get_or_create_customer, next_number

MENU = (("flex_signage", "Flex & Signage"), ("trophies_mementos", "Trophies & Mementos"),
        ("uv_gifts", "UV Gifts & Printing"), ("laser_cutting", "Laser Cutting / Custom"))
RESET = re.compile(r"^\s*(hi|hello|hey|menu|start|restart|namaskaram|നമസ്കാരം|ഹലോ)\W*$", re.I)
HUMAN = re.compile(r"\b(designer|human|talk to|agent|real person|samsarik\w*)\b|സംസാരി", re.I)
CONFIRM = re.compile(r"confirm|pay advance|go ahead|ok(?:ay)? proceed|urappichu|ഉറപ്പ", re.I)
BUTTONS = [{"id": "confirm_order", "title": "Confirm & Pay 50%"}, {"id": "talk_designer", "title": "Talk to Designer"}]
MAX_MISSES = 2  # answers the bot may fail to understand before a person takes over
QUESTIONS = {
    "size": "What size do you need? For example: 6 x 4 feet / എത്ര വലിപ്പം വേണം?",
    "quantity": "How many pieces? / എത്ര എണ്ണം വേണം?",
    "deadline": "When do you need it? For example: tomorrow, Saturday 4pm / എപ്പോൾ വേണം?",
}


def _items(category: str) -> list[RateCardItem]:
    return list(db.scalars(select(RateCardItem).where(
        RateCardItem.category == category, RateCardItem.is_active.is_(True)).order_by(RateCardItem.name)))


def _menu(phone: str) -> None:
    rows = "\n".join(f"{i}. {label}" for i, (_, label) in enumerate(MENU, 1))
    whatsapp.send(phone, f"Welcome to {whatsapp.current_tenant().name}! What can we make for you?\n{rows}\n"
                         "Reply with a number or describe it in English, Malayalam or Manglish.")


def _pick_item(text: str, items: list[RateCardItem]):
    if (m := re.fullmatch(r"\s*(\d{1,2})\s*", text)) and 1 <= int(m.group(1)) <= len(items):
        return items[int(m.group(1)) - 1]
    words = set(re.findall(r"[^\W_]{3,}", text.lower()))
    scored = [(len(words & set(re.findall(r"[^\W_]{3,}", i.name.lower()))), i) for i in items]
    best = max(scored, key=lambda s: s[0], default=(0, None))
    tied = sum(1 for s, _ in scored if s == best[0])
    return best[1] if best[0] and tied == 1 else None


def _read(text: str, data: dict, awaiting: str) -> dict:
    """Merge everything the message reveals, then use the pending question to read bare answers."""
    found = dict(data)
    smart = llm.extract("Extract a print-shop inquiry. unit is feet, inches, cm or mm.", text,
                        ("category", "width", "height", "unit", "quantity"))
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
    if qty := nlp.quantity(text):
        found["quantity"] = qty
    elif awaiting == "quantity" and (m := re.search(r"\d{1,6}", text)) and int(m.group(0)):
        found["quantity"] = int(m.group(0))
    if due := nlp.due_date(text):
        found["deadline"], found["due_at"] = text.strip()[:80], due.isoformat()
    elif awaiting == "deadline":
        found["deadline"] = text.strip()[:80]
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
            if size.lower() in text.lower() or (number and re.search(
                    rf"\b{re.escape(number.group(0))}\s*-?\s*(inch|in\b|\"|mm|ഇഞ്ച്)", text, re.I)):
                found["size"] = size
    return found


def size_options(item) -> list[str]:
    if item.pricing_type == "tiered_unit":
        return list(item.tier_json or {})
    if item.pricing_type == "sheet_laser":
        return list((item.tier_json or {}).get("thickness_rates", {}))
    return []


def _next_question(data: dict) -> tuple[str, str]:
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
            return key, QUESTIONS[key]
    return "", ""


def spec_from(data: dict, item) -> dict:
    spec = {k: data[k] for k in ("width", "height", "unit", "quantity") if k in data}
    if item.pricing_type == "tiered_unit":
        spec["size"] = data.get("size")
    if item.pricing_type == "sheet_laser":
        spec["thickness"] = data.get("size")
    return spec


def make_quote(customer, lines: list[dict], source: str) -> Quote:
    q = pricing.price_quote(lines)
    quote = Quote(quote_number=f"QT-{next_number('next_quote_number')}", customer_id=customer.id,
                  line_items_json=pricing.to_json(q["lines"]), subtotal=q["subtotal"], gst_amount=q["gst_amount"],
                  total_amount=q["total_amount"], status="draft", source=source)
    db.add(quote)
    db.flush()
    quote.pdf_url = storage.save(documents.estimate_pdf(whatsapp.current_tenant(), customer, quote), "quotes", "pdf")
    return quote


def _hot_lead(session, reason: str) -> None:
    db.add(Notification(kind="hot_lead", title="Hot Custom Lead — Site Visit Required",
                        body=f"{session.customer_name or session.customer_phone} ({session.customer_phone}): {reason}"))
    session.current_state = "human"
    whatsapp.send(session.customer_phone, "This one needs a quick measurement before we can price it. "
                                          "Our team will call you shortly to fix a site visit.")


def _hand_over(session) -> None:
    db.add(Notification(kind="handover", title="Customer wants to talk to a designer",
                        body=f"{session.customer_name or session.customer_phone} ({session.customer_phone})"))
    session.current_state = "human"
    whatsapp.send(session.customer_phone, "Sure, our designer will message you here shortly.")


def _to_staff(session, title: str, reply: str) -> None:
    db.add(Notification(kind="handover", title=title,
                        body=f"{session.customer_name or session.customer_phone} ({session.customer_phone})"))
    session.current_state = "human"
    whatsapp.send(session.customer_phone, reply)


def _laser_request(session, item, data: dict) -> None:
    """Cutting time depends on the drawing, so a person prices it. Never send a price without it."""
    asked = ", ".join(str(v) for v in (item.name, data.get("size"), f"{data['quantity']} pcs", data.get("deadline")) if v)
    _to_staff(session, f"Price this laser job: {asked}"[:200],
              "Thank you! The price depends on the cutting time. Please send your drawing or photo here, and our team "
              "will reply with the price.")


def _send_quote(session, data: dict) -> None:
    item = find(RateCardItem, data["item_id"], "Item")
    if item.pricing_type == "sheet_laser":
        _laser_request(session, item, data)
        return
    try:
        line = pricing.price_line(item, spec_from(data, item), tax.charges_gst(whatsapp.current_tenant()))
    except AppError as exc:
        db.add(Notification(kind="handover", title="Bot could not price an inquiry",
                            body=f"{session.customer_phone}: {exc.message}"))
        session.current_state = "human"
        whatsapp.send(session.customer_phone, "Let me get our team to price this for you. They will reply here shortly.")
        return
    if line["requires_site_visit"]:
        _hot_lead(session, item.name)
        return
    customer = get_or_create_customer(session.customer_name, session.customer_phone)
    quote = make_quote(customer, [{**line, "due_at": data.get("due_at")}], "whatsapp_bot")
    quote.status = "sent"
    session.current_state = "quoted"
    session.collected_data_json = {**data, "quote_id": str(quote.id)}
    whatsapp.send(session.customer_phone, f"Estimate {quote.quote_number}\n{line['name']}\n{line['detail']}\n"
                  f"Total {documents.inr(quote.total_amount)}{documents.gst_words(quote)}.", buttons=BUTTONS,
                  document=quote.pdf_url, filename=f"{quote.quote_number}.pdf")


def _confirm(session) -> None:
    quote = find(Quote, session.collected_data_json.get("quote_id"), "Quote")
    if quote.status == "converted":
        whatsapp.send(session.customer_phone, "Your order is already confirmed. We will message you here with updates.")
        return
    job, link = convert_quote(quote)
    session.current_state = "ordered"
    pay = f"\nPay the 50% advance of {documents.inr(link.amount)} here: {link.link_url}" if link else ""
    whatsapp.send(session.customer_phone, f"Order confirmed! Your job number is {job.job_number}.{pay}")
    db.add(Notification(kind="order", title=f"WhatsApp order {job.job_number}", job_id=job.id,
                        body=f"{job.title}, {documents.inr(job.total_amount)}"))


FILE_THANKS = "Thank you, we have your file."


def _file_received(session, kind: str) -> None:
    """A photo or file with no words. Staff see it in the chat; the bot goes on with its question."""
    who = f"{session.customer_name or session.customer_phone} ({session.customer_phone})"
    db.add(Notification(kind="customer_file", title=f"{whatsapp.media_name(kind)} from a customer", body=who))
    if session.current_state == "human":
        return
    if kind in ("audio", "video"):  # the bot cannot listen
        _to_staff(session, "A customer sent a voice note or video", "Thank you! Our team will listen and reply here shortly.")
        return
    last = db.scalar(select(WhatsAppMessage).where(
        WhatsAppMessage.customer_phone == session.customer_phone, WhatsAppMessage.direction == "out")
        .order_by(WhatsAppMessage.created_at.desc()).limit(1))
    if last and last.body.startswith(FILE_THANKS) and utcnow() - last.created_at < timedelta(minutes=2):
        return  # one answer for a whole album
    question = ""
    if session.current_state.startswith("collect:"):
        question = _next_question(dict(session.collected_data_json))[1]
    whatsapp.send(session.customer_phone, f"{FILE_THANKS} {question or 'Tell us what you need, or reply MENU to see the choices.'}")


def handle_message(phone: str, text: str, *, name: str = "", button_id: str = "", media: str = "") -> WhatsAppSession:
    """Process one inbound message. The caller has already logged and de-duplicated it."""
    db.execute(insert(WhatsAppSession).values(tenant_id=current_tenant_id(), customer_phone=phone,
                                              customer_name=name[:160]).on_conflict_do_nothing())
    session = db.scalar(select(WhatsAppSession).where(WhatsAppSession.customer_phone == phone).with_for_update())
    session.last_message_at = utcnow()
    session.customer_name = session.customer_name or name[:160]
    state = session.current_state

    if media and not text:
        _file_received(session, media)
    elif button_id == "talk_designer" or (not button_id and HUMAN.search(text)):
        _hand_over(session)
    elif state == "quoted" and (button_id == "confirm_order" or (not button_id and CONFIRM.search(text))):
        _confirm(session)
    elif button_id == "confirm_order" and session.collected_data_json.get("quote_id"):
        _confirm(session)
    elif RESET.match(text):
        session.current_state, session.collected_data_json = "collect:category", {}
        _menu(phone)
    elif state == "human":
        pass  # staff own the chat until the customer sends "menu"
    else:
        fresh = state in ("menu", "quoted", "ordered")
        before = {} if fresh else {k: v for k, v in session.collected_data_json.items() if k != "misses"}
        asked = "" if fresh else state.partition(":")[2]
        data = _read(text, before, asked)
        awaiting, question = _next_question(data)
        misses = session.collected_data_json.get("misses", 0) + 1 if awaiting and awaiting == asked and data == before else 0
        session.collected_data_json = {**data, "misses": misses}
        if misses >= MAX_MISSES:
            _to_staff(session, "The bot could not understand a customer",
                      "Sorry, I did not understand that. Our team will reply here shortly.")
        elif awaiting == "category":
            session.current_state = "collect:category"
            _menu(phone)
        elif awaiting:
            session.current_state = f"collect:{awaiting}"
            whatsapp.send(phone, question)
        else:
            _send_quote(session, data)
    return session
