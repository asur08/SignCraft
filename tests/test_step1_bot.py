"""The WhatsApp bot: orders need a clear yes, unsure messages reach a person, prices are read right."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db import db, tenant_scope
from app.models import WhatsAppSession
from app.services import intake, nlp, whatsapp
from tests.test_whatsapp import say, sign


def chat(api, p):
    return next(s for s in api.get("/inbox") if s["phone"] == p)


def quoted(api, p):
    last = say(api, p, "Star flex 10 x 4 feet, 1 pcs, tomorrow")[-1]
    assert last["buttons"], last["body"]
    return last


def orders(api, p):
    return [j for j in api.get("/jobs") if j["customer"]["phone"] == p]


def age(tenants, p, hours):
    with tenant_scope(tenants["mcs-kochi"].id):
        s = db.scalar(select(WhatsAppSession).where(WhatsAppSession.customer_phone == p))
        s.last_message_at -= timedelta(hours=hours)
        if s.last_staff_at:
            s.last_staff_at -= timedelta(hours=hours)
        db.commit()


@pytest.mark.parametrize(
    "text",
    [
        "yes",
        "Yes please",
        "OK",
        "ok sir",
        "sheri",
        "ശരി",
        "athe",
        "Confirm",
        "ok, confirm the order",
        "Confirm & Pay 50%",
        "go ahead",
        "Yes 👍",
    ],
)
def test_yes(text):
    assert intake.is_yes(text)


@pytest.mark.parametrize(
    "text",
    [
        "don't confirm",
        "do not confirm",
        "no",
        "no thanks",
        "ok?",
        "confirm?",
        "not ok",
        "ok but smaller",
        "yes but 5 pcs",
        "please",
        "I will confirm tomorrow",
        "last price?",
        "sir",
        "",
        "ok thanks",
        "venda",
    ],
)
def test_not_yes(text):
    assert not intake.is_yes(text)


def test_no_never_makes_an_order(mcs):
    p = "+919833300001"
    quoted(mcs, p)
    last = say(mcs, p, "Don't confirm, too costly")[-1]
    assert orders(mcs, p) == [] and "Our team will reply" in last["body"]
    assert chat(mcs, p)["needs_reply"] and chat(mcs, p)["state"] == "human"


def test_plain_yes_makes_the_order(mcs):
    p = "+919833300002"
    quoted(mcs, p)
    assert "Order confirmed" in say(mcs, p, "ok sheri")[-1]["body"] and len(orders(mcs, p)) == 1


def test_question_after_price_goes_to_staff_not_menu(mcs):
    p = "+919833300003"
    quoted(mcs, p)
    say(mcs, p, "last price?")
    thread = say(mcs, p, "are you there?")
    assert not any("Welcome" in m["body"] for m in thread)
    assert sum("Our team will reply" in m["body"] for m in thread) == 1  # said once, not after every line
    n = mcs.get("/notifications")
    assert sum("last price?" in x["body"] for x in n) == 1 and not any("are you there?" in x["body"] for x in n)
    assert orders(mcs, p) == []


def test_old_button_confirms_only_its_own_estimate(mcs):
    a, b = "+919833300004", "+919833300005"
    first = quoted(mcs, a)["buttons"][0]["id"]
    quoted(mcs, b)
    say(mcs, b, "Confirm", first)  # another customer's button
    assert orders(mcs, a) == [] == orders(mcs, b) and chat(mcs, b)["needs_reply"]
    say(mcs, a, "Confirm", first)
    assert len(orders(mcs, a)) == 1


def test_question_after_an_order(mcs):
    p = "+919833300006"
    quoted(mcs, p)
    say(mcs, p, "yes")
    assert "Welcome" not in say(mcs, p, "when will it be ready?")[-1]["body"]
    assert chat(mcs, p)["needs_reply"] and len(orders(mcs, p)) == 1


def test_thanks_needs_no_answer(mcs):
    p = "+919833300007"
    quoted(mcs, p)
    say(mcs, p, "yes")
    n = len(say(mcs, p, "Thank you sir"))
    assert not chat(mcs, p)["needs_reply"]
    assert len(say(mcs, p, "ok thanks")) == n + 1


def test_waiting_chats_are_counted_and_cleared(mcs):
    p = "+919833300008"
    say(mcs, p, "talk to designer")
    waiting = mcs.get("/stats")["needs_human"]
    assert mcs.get("/inbox")[0]["needs_reply"]
    mcs.post(f"/inbox/{p}/reply", {"text": "Hello"})
    assert mcs.get("/stats")["needs_human"] == waiting - 1
    say(mcs, p, "I need it bigger")
    assert mcs.get("/stats")["needs_human"] == waiting
    mcs.post(f"/inbox/{p}/answered")
    assert mcs.get("/stats")["needs_human"] == waiting - 1 and chat(mcs, p)["state"] == "human"


def test_chat_goes_back_to_the_bot(mcs):
    p = "+919833300009"
    say(mcs, p, "talk to designer")
    mcs.post(f"/inbox/{p}/bot")
    assert "Which one" in say(mcs, p, "flex banner")[-1]["body"]


def test_bot_returns_after_a_quiet_day_only_when_nothing_waits(mcs, tenants):
    p = "+919833300010"
    say(mcs, p, "talk to designer")
    age(tenants, p, 30)
    assert "Welcome" not in say(mcs, p, "hi")[-1]["body"]  # nobody answered yet
    mcs.post(f"/inbox/{p}/reply", {"text": "Hello"})
    assert "Welcome" not in say(mcs, p, "hi")[-1]["body"]  # staff are in the chat
    mcs.post(f"/inbox/{p}/answered")
    age(tenants, p, 30)
    assert "Welcome" in say(mcs, p, "Hi")[-1]["body"]


def test_quiet_day_then_a_question_still_goes_to_staff(mcs, tenants):
    p = "+919833300011"
    say(mcs, p, "talk to designer")
    mcs.post(f"/inbox/{p}/reply", {"text": "Hello"})
    age(tenants, p, 30)
    say(mcs, p, "is it ready")
    assert chat(mcs, p)["needs_reply"]


def test_price_waits_for_staff_unless_the_item_is_instant(mcs):
    p = "+919833300012"
    last = say(mcs, p, "Backlit flex 10 x 4 feet, 1 pcs, tomorrow")[-1]
    assert "Our team will check" in last["body"] and "₹" not in last["body"] and "10 x 4 feet" in last["body"]
    assert "Needed: Backlit" not in last["body"]
    c = chat(mcs, p)
    assert c["needs_reply"] and c["quote"]["status"] == "draft"
    assert orders(mcs, p) == [] and "Order confirmed" not in say(mcs, p, "yes")[-1]["body"]
    mcs.post(f"/quotes/{c['quote']['id']}/send")
    sent = mcs.get(f"/inbox/{p}")[-1]
    assert "₹1,652.00" in sent["body"] and sent["buttons"][0]["id"] == f"confirm_order:{c['quote']['id']}"
    assert not chat(mcs, p)["needs_reply"]
    assert "Order confirmed" in say(mcs, p, "yes")[-1]["body"]


def test_big_order_waits_for_staff(mcs):
    p = "+919833300013"
    last = say(mcs, p, "Star flex 100 x 40 feet, 1 pcs, tomorrow")[-1]
    assert "Our team will check" in last["body"]


def test_yes_to_a_price_sent_from_the_counter(mcs):
    item = next(i for i in mcs.get("/rate-card") if i["name"] == "Normal Flex")
    q = mcs.post(
        "/quotes",
        {
            "customer_name": "Q",
            "phone": "9833300014",
            "send": True,
            "lines": [{"item_id": item["id"], "width": 10, "height": 10, "quantity": 1}],
        },
        201,
    )
    assert "Order confirmed" in say(mcs, "+919833300014", "Yes")[-1]["body"]
    assert next(x for x in mcs.get("/quotes") if x["id"] == q["id"])["status"] == "converted"


@pytest.mark.parametrize(
    "text",
    [
        "2 flex 6x4 feet and 1 flex 3x2 feet",
        "10 mugs and 5 trophies",
        "flex and mugs",
        "8 inch trophies 10 pcs, 6 inch trophies 20 pcs",
    ],
)
def test_two_things_in_one_message_go_to_staff(mcs, text):
    assert nlp.several(text)
    p = "+9198333002%02d" % (len(text) % 100)
    assert "₹" not in say(mcs, p, text)[-1]["body"] and chat(mcs, p)["needs_reply"]


@pytest.mark.parametrize(
    "text",
    [
        "Star flex 10 x 4 adi, 2 ennam, naale 4pm",
        "25 wooden mementos 8 inch",
        "100 visiting cards by 12/12",
        "acrylic trophy with uv print, 10 pcs",
    ],
)
def test_one_thing_is_not_several(text):
    assert not nlp.several(text)


@pytest.mark.parametrize(
    "text,want",
    [
        ("6'6\" x 4'", ("6.5", "4", "feet")),
        ("6 ft 6 in x 4 ft", ("6.5", "4", "feet")),
        ("6'6 x 3'3", ("6.5", "3.25", "feet")),
        ("6 x 4", ("6", "4", "feet")),
        ("24 x 36 inch", ("24", "36", "inches")),
        ("6' x 4'", ("6", "4", "feet")),
    ],
)
def test_sizes(text, want):
    d = nlp.dimensions(text)
    assert (d["width"], d["height"], d["unit"]) == want


@pytest.mark.parametrize(
    "text,want",
    [
        ("1,000 pcs", 1000),
        ("1,00,000 pcs", 100000),
        ("100 visiting cards", 100),
        ("10-15 mugs", None),
        ("-5 pcs", None),
        ("25 wooden mementos", 25),
    ],
)
def test_quantities(text, want):
    assert nlp.quantity(text) == want


@pytest.mark.parametrize(
    "text,want",
    [
        ("1,000", 1000),
        ("5", 5),
        ("5.", 5),
        ("around 20", 20),
        ("-5", None),
        ("10 or 15", None),
        ("2.5", None),
        ("0", None),
        ("98470 12345", None),
        ("some", None),
    ],
)
def test_bare_quantity(text, want):
    assert nlp.bare_quantity(text) == want


def test_hundred_cards_are_one_box(mcs):
    p = "+919833300015"
    for t in ("visiting card", "250"):
        last = say(mcs, p, t)[-1]
    assert "When" in last["body"]
    say(mcs, p, "tomorrow")  # 250 is not a whole number of boxes
    assert chat(mcs, p)["needs_reply"] and chat(mcs, p)["quote"] is None
    for phone, text, count in (
        ("+919833300016", "200 visiting cards tomorrow", "2 packs (200 pcs)"),
        ("+919833300017", "2 boxes visiting cards tomorrow", "2 packs (200 pcs)"),
    ):
        say(mcs, phone, text)
        assert count in chat(mcs, phone)["quote"]["lines"][0]


# ---- customers who hide their number behind a WhatsApp username


def deliver(anon, *messages, contacts=()):
    body = json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {"phone_number_id": "demo-mcs"},
                                "contacts": list(contacts),
                                "messages": list(messages),
                            }
                        }
                    ]
                }
            ]
        }
    ).encode()
    return anon.client.post(
        "/api/webhooks/whatsapp/mcs-kochi",
        data=body,
        headers={"X-Hub-Signature-256": "sha256=" + sign("demo-app-secret", body)},
    ).status_code


def text_msg(mid, body, **kw):
    return {"id": mid, "type": "text", "text": {"body": body}, **kw}


def test_username_customer_gets_asked_for_a_number(anon, mcs):
    uid = "IN.13491208655302741918"
    who = [{"user_id": uid, "profile": {"name": "Anu", "username": "@anu"}}]
    assert (
        deliver(anon, text_msg("u1", "Star flex 10 x 4 feet, 1 pcs, tomorrow", from_user_id=uid), contacts=who) == 200
    )
    assert "phone number" in mcs.get(f"/inbox/{uid}")[-1]["body"]
    deliver(anon, text_msg("u2", "98333 00301", from_user_id=uid), contacts=who)
    c = chat(mcs, uid)
    assert (
        c["hidden_number"]
        and c["name"] == "Anu"
        and c["contact_phone"] == "+919833300301"
        and c["quote"]["status"] == "draft"
    )
    mcs.post(f"/quotes/{c['quote']['id']}/send")
    assert "₹1,038.40" in mcs.get(f"/inbox/{uid}")[-1]["body"]  # in this chat, not to the typed number
    assert mcs.get("/inbox/+919833300301") == []
    mcs.post(f"/inbox/{uid}/reply", {"text": "ok"})
    assert any("Anu (+919833300301)" in n["body"] for n in mcs.get("/notifications"))


def test_username_chat_joins_the_number_when_it_appears(anon, mcs):
    uid, e164 = "IN.777", "+919833300302"
    deliver(anon, text_msg("j1", "talk to designer", from_user_id=uid))
    deliver(anon, text_msg("j2", "hello?", **{"from": e164[1:], "from_user_id": uid}))
    assert [m["body"] for m in mcs.get(f"/inbox/{e164}")][::2][:1] == ["talk to designer"]
    assert chat(mcs, e164)["needs_reply"] and not any(s["phone"] == uid for s in mcs.get("/inbox"))
    deliver(anon, text_msg("j3", "now hidden again", from_user_id=uid))
    assert mcs.get(f"/inbox/{e164}")[-1]["body"] == "now hidden again"


def test_live_send_uses_the_user_id(tenants):
    from app.models import WhatsAppMessage

    with tenant_scope(tenants["mcs-kochi"].id):
        p = whatsapp._graph_payload(
            WhatsAppMessage(customer_phone="IN.777", direction="out", body="b", payload_json={})
        )
        assert p["recipient"] == "IN.777" and "to" not in p


def test_one_broken_message_does_not_block_the_rest(anon, mcs):
    good = "+919833300303"
    assert (
        deliver(
            anon, {"id": "b1", "type": "text", "from": "919833300304"}, text_msg("b2", "hi\u0000", **{"from": good[1:]})
        )
        == 200
    )
    assert "Welcome" in mcs.get(f"/inbox/{good}")[-1]["body"]
    for _ in range(6):
        mcs.post("/sandbox/run-tasks")
    assert any(
        n["title"] == "A WhatsApp message could not be read" and "+919833300304" in n["body"]
        for n in mcs.get("/notifications")
    )
