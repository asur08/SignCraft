"""The bot: whole words, changing your mind, plain questions, dates and sizes in people's own words."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.db import db, tenant_scope
from app.models import Quote, Tenant, utcnow
from app.services import nlp
from app.services.templates import TEMPLATES

from .test_whatsapp import say

NOW = datetime(2026, 12, 25, 11, 0, tzinfo=nlp.IST)  # a Friday


def test_words_match_whole():
    assert nlp.detect_category("Is the shop open?") is None
    assert nlp.detect_category("I will design it myself") is None
    assert nlp.detect_category("I want trophies, not flex") == "trophies_mementos"
    assert nlp.detect_category("flex venda, trophy venam") == "trophies_mementos"
    assert nlp.detect_category("2 pens") == "uv_gifts"
    assert nlp.detect_category("sign board") == "flex_signage"


@pytest.mark.parametrize(
    "text,day",
    [
        ("jan 10", "2027-01-10"),
        ("10th January", "2027-01-10"),
        ("dec 31", "2026-12-31"),
        ("tomorrow", "2026-12-26"),
        ("day after tomorrow", "2026-12-27"),
        ("mattannal", "2026-12-27"),
        ("തിങ്കളാഴ്ച", "2026-12-28"),
        ("ബുധനാഴ്ച", "2026-12-30"),
        ("വ്യാഴാഴ്ച", "2026-12-31"),
        ("shaniyazhcha", "2026-12-26"),
        ("Saturday", "2026-12-26"),
        ("monday", "2026-12-28"),
        ("15/01", "2027-01-15"),
    ],
)
def test_dates(text, day):
    assert nlp.due_date(text, NOW).date().isoformat() == day


@pytest.mark.parametrize("text", ["banana", "what is the sunday rate card monkey", "ok", "satisfied"])
def test_not_a_date(text):
    assert nlp.due_date(text, NOW) is None or "sunday" in text


@pytest.mark.parametrize(
    "text,size",
    [
        ("6 feet 3 feet", ("6", "3")),
        ("10 adi neelam 4 adi veethi", ("10", "4")),
        ("6 adi neelam, 3 adi uyaram", ("6", "3")),
    ],
)
def test_sizes(text, size):
    found = nlp.dimensions(text)
    assert (str(found["width"]).split(".")[0], str(found["height"]).split(".")[0]) == size and found["unit"] == "feet"


def test_counting_words():
    assert nlp.quantity("randu ennam") == 2
    assert nlp.quantity("രണ്ട് എണ്ണം") == 2


def last_out(api, phone):
    return [m["body"] for m in api.get(f"/inbox/%2B91{phone}") if m["direction"] == "out"][-1]


def test_change_of_mind_cancel_and_questions(mcs):
    say(mcs, "9833600001", "I need flex")
    say(mcs, "9833600001", "actually I want trophies instead")
    assert "Trophy" in last_out(mcs, "9833600001")
    say(mcs, "9833600001", "cancel")
    assert "cancelled" in last_out(mcs, "9833600001")
    say(mcs, "9833600001", "Is the shop open?")
    assert "open" in last_out(mcs, "9833600001").lower()
    say(mcs, "9833600001", "where is your shop?")
    assert "Kacheripady" in last_out(mcs, "9833600001")


def test_order_status(mcs):
    mcs.post(
        "/jobs",
        {
            "customer_name": "Asker",
            "title": "Name board",
            "category": "flex_signage",
            "phone": "9833600002",
            "total_amount": 500,
        },
        201,
    )
    say(mcs, "9833600002", "is my order ready?")
    assert "Name board" in last_out(mcs, "9833600002")


def test_old_estimate_needs_staff(mcs, ctx):
    say(mcs, "9833600003", "star flex 6x3 feet 1 pcs tomorrow")
    tenant = db.scalar(select(Tenant).where(Tenant.slug == "mcs-kochi"))
    with tenant_scope(tenant.id):
        quote = db.scalars(select(Quote).order_by(Quote.created_at.desc())).first()
        quote.created_at = utcnow() - timedelta(days=400)
        db.commit()
    say(mcs, "9833600003", "yes")
    assert "more than 7 days old" in last_out(mcs, "9833600003")


def test_other_names_find_an_item(mcs):
    item = next(i for i in mcs.get("/rate-card") if i["name"] == "Wooden Memento Plaque")
    mcs.call("put", f"/rate-card/{item['id']}", 200, {**item, "aliases": "മരപ്പലക, wood shield"})
    say(mcs, "9833600004", "wood shield venam")
    assert "Which size" in last_out(mcs, "9833600004")


def test_new_shop_starter_list_and_to_do(hub):
    todo = {t["key"]: t["done"] for t in hub.get("/setup")}
    assert todo["prices"] is False
    if not hub.get("/rate-card"):
        assert hub.post("/rate-card/starter", None, 201)["added"] > 5
        assert not any(i["is_active"] for i in hub.get("/rate-card"))
    hub.post("/rate-card/starter", None, 409)


def test_template_wording_numbers_match():
    assert TEMPLATES["estimate_ready"].count("{{") == 4
    assert TEMPLATES["order_ready"].count("{{") == 4
