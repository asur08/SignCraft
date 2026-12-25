"""Messages with no answer, lost payment notices, bill gaps, chat prices, things WhatsApp sends that are not words."""

import json
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.db import db, tenant_scope
from app.models import BackgroundTask, Payment, WhatsAppMessage
from app.services import razorpay, tasks
from tests.test_whatsapp import say, sign

JOB = {"customer_name": "Step Four", "title": "Shop board", "category": "flex_signage", "total_amount": 900}


@pytest.fixture
def live(app, tenants, monkeypatch):
    import dataclasses

    monkeypatch.setitem(app.config, "SC", dataclasses.replace(app.config["SC"], integration_mode="live"))
    t = tenants["mcs-kochi"]
    with tenant_scope(t.id):
        yield t


def test_no_answer_from_whatsapp_waits_for_a_person(live, monkeypatch, app):
    from tests.conftest import login

    calls = []

    def silent(*a, **k):
        calls.append(1)
        raise httpx.ReadTimeout("no answer")

    monkeypatch.setattr(httpx, "post", silent)
    msg = WhatsAppMessage(customer_phone="+919833800101", direction="out", body="Hi", status="queued", payload_json={})
    db.add(msg)
    db.commit()
    mid = str(msg.id)
    tasks.HANDLERS["send_whatsapp"]({"message_id": mid})
    db.commit()
    assert msg.status == "unsure" and calls == [1]
    api = login(app, "owner@mcskochi.in")
    note = next(n for n in api.get("/notifications") if n["kind"] == "message_unsure")
    assert note["chat"] == "+919833800101"
    api.post(f"/inbox/messages/{mid}/arrived")
    api.post(f"/inbox/messages/{mid}/arrived", {}, 409)


def test_lost_paid_notice_is_found_by_asking(mcs, tenants, monkeypatch):
    job = mcs.post("/jobs", {**JOB, "phone": "9833800102"}, 201)
    link = mcs.post(f"/jobs/{job['id']}/payment-link", {}, 201)
    assert mcs.post(f"/jobs/{job['id']}/payments/{link['id']}/check") == {"asked": False}  # only the shop's own UPI
    assert "<svg" in mcs.get(f"/jobs/{job['id']}/payments/{link['id']}/qr")["qr_svg"]
    with tenant_scope(tenants["mcs-kochi"].id):
        p = db.scalar(select(Payment).where(Payment.razorpay_payment_link_id == link["link_id"]))
        p.provider_url = "https://rzp.example/x"
        db.commit()
        assert mcs.post(f"/jobs/{job['id']}/payments/{link['id']}/check") == {"asked": True}
        monkeypatch.setattr(razorpay, "paid_on", lambda t, link_id: ("pay_found", Decimal("900")))
        for _ in range(2):
            tasks.HANDLERS["check_link"]({"payment_id": link["id"]})
            db.commit()
    done = mcs.get(f"/jobs/{job['id']}")
    assert (done["paid"], done["balance"]) == ("900.00", "0.00")


def test_open_link_is_asked_about_daily_and_not_for_ever(mcs, tenants, monkeypatch):
    job = mcs.post("/jobs", {**JOB, "phone": "9833800103"}, 201)
    link = mcs.post(f"/jobs/{job['id']}/payment-link", {}, 201)
    monkeypatch.setattr(razorpay, "paid_on", lambda *a: None)
    with tenant_scope(tenants["mcs-kochi"].id):
        db.scalar(select(Payment).where(Payment.razorpay_payment_link_id == link["link_id"])).provider_url = "https://x"
        waiting = lambda: len(
            list(
                db.scalars(
                    select(BackgroundTask).where(
                        BackgroundTask.kind == "check_link",
                        BackgroundTask.payload_json["payment_id"].astext == link["id"],
                    )
                )
            )
        )
        before = waiting()
        tasks.HANDLERS["check_link"]({"payment_id": link["id"], "again": 2})
        db.flush()
        assert waiting() == before + 1
        tasks.HANDLERS["check_link"]({"payment_id": link["id"], "again": 0})
        db.flush()
        assert waiting() == before + 1
        db.rollback()


def test_bill_says_what_is_missing(mcs):
    job = mcs.post("/jobs", {**JOB, "phone": "9833800104", "total_amount": 60000}, 201)
    gaps = " ".join(mcs.get(f"/jobs/{job['id']}")["bill_gaps"]).lower()
    assert "address" in gaps


def test_price_from_a_chat_stays_in_that_chat(mcs):
    p = "+919833800105"
    say(mcs, p, "I want a flex")
    item = next(i for i in mcs.get("/rate-card") if i["name"] == "Normal Flex")
    quote = {
        "customer_name": "Biju",
        "phone": p,
        "chat": p,
        "send": True,
        "lines": [{"item_id": item["id"], "width": 5, "height": 4, "unit": "feet", "quantity": 1}],
    }
    made = mcs.post("/quotes", quote, 201)
    chat = next(c for c in mcs.get("/inbox") if c["phone"] == p)
    assert chat["quote"]["id"] == made["id"]
    say(mcs, p, "yes")
    assert next(c for c in mcs.get("/inbox") if c["phone"] == p)["quote"]["status"] == "converted"
    words = mcs.get(f"/inbox/{p}")
    assert any("/track/" in m["body"] for m in words)
    mcs.post("/quotes", {**quote, "chat": "+919833800199"}, 404)


def test_estimate_follow_up(mcs):
    item = next(i for i in mcs.get("/rate-card") if i["name"] == "Normal Flex")
    lines = [{"item_id": item["id"], "width": 5, "height": 4, "unit": "feet", "quantity": 1}]
    q = mcs.post("/quotes", {"customer_name": "F", "phone": "9833800106", "send": True, "lines": lines}, 201)
    assert q["number"] in mcs.get(f"/quotes/{q['id']}/message")["text"]
    mcs.post(f"/quotes/{q['id']}/message")
    assert "did you see our estimate" in mcs.get("/inbox/%2B919833800106")[-1]["body"]
    draft = mcs.post("/quotes", {"customer_name": "F", "phone": "9833800106", "lines": lines}, 201)
    mcs.get(f"/quotes/{draft['id']}/message", 409)


@pytest.mark.parametrize("kind", ["location", "contacts", "unsupported"])
def test_what_the_bot_cannot_read_reaches_staff(anon, mcs, kind):
    who = f"91983380012{['location', 'contacts', 'unsupported'].index(kind)}"
    extra = {
        "location": {"location": {"latitude": 9.98, "longitude": 76.28, "name": "Our shop"}},
        "contacts": {"contacts": [{"name": {"formatted_name": "Ravi"}, "phones": [{"phone": "+91 98470 12345"}]}]},
        "unsupported": {},
    }[kind]
    value = {
        "metadata": {"phone_number_id": "demo-mcs"},
        "contacts": [{"wa_id": who, "profile": {"name": "Z"}}],
        "messages": [{"from": who, "id": f"wamid.{kind}", "type": kind, **extra}],
    }
    data = json.dumps({"entry": [{"changes": [{"value": value}]}]}).encode()
    for _ in range(2):
        r = anon.client.post(
            "/api/webhooks/whatsapp/mcs-kochi",
            data=data,
            headers={"X-Hub-Signature-256": "sha256=" + sign("demo-app-secret", data)},
        )
        assert r.status_code == 200, r.data
    chat = next(c for c in mcs.get("/inbox") if c["phone"] == f"+{who}")
    assert chat["needs_reply"]
