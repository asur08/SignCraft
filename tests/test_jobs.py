from datetime import datetime

import pytest

from app.services import nlp

LINE = "Rotary Club Cochin, 25 wooden mementos 8 inch, total 8500, advance 3000 gpay, delivery Saturday 4pm"


def thread(api, phone="+919895000001"):
    return [m["body"] for m in api.get(f"/inbox/{phone}")]


def test_balance_math_and_payment_guards(mcs, new_job):
    j = new_job()
    assert (j["paid"], j["balance"], j["payment_status"]) == ("3000.00", "5500.00", "partial")
    p = f"/jobs/{j['id']}/payments"
    for amount in (0, -5, 5500.01, "NaN", "abc"):
        mcs.post(p, {"amount": amount, "mode": "cash"}, 400)
    mcs.post(p, {"amount": 10, "mode": "barter"}, 400)
    assert mcs.post(p, {"amount": "500.50", "mode": "cash"}, 201)["balance"] == "4999.50"
    j = mcs.post(p, {"amount": "4999.50", "mode": "upi_qr"}, 201)
    assert (j["balance"], j["payment_status"]) == ("0.00", "paid")


def test_ready_for_pickup_sends_link_once_and_paid_link_clears_balance(mcs, anon, new_job):
    j = new_job(phone="9895000002")
    move = f"/jobs/{j['id']}/move"
    mcs.post(move, {"status": "ready_pickup"})
    mcs.post(move, {"status": "ready_pickup"})
    msgs = thread(mcs, "+919895000002")
    assert len(msgs) == 1
    for part in ("₹5,500.00", "/pay/", "maps.google", "9:30 am"):
        assert part in msgs[0]
    mcs.post(move, {"status": "designing"})
    mcs.post(move, {"status": "ready_pickup"})
    links = [p for p in mcs.get(f"/jobs/{j['id']}")["payments"] if p["status"] == "pending"]
    assert len(links) == 1 and links[0]["amount"] == "5500.00"
    page = anon.get(f"/public/pay/{links[0]['link_id']}")
    assert page["payable"] and "am=5500.00" in page["upi_uri"] and page["qr"].startswith("<svg")
    mcs.post("/sandbox/pay", {"link_id": links[0]["link_id"]})
    mcs.post("/sandbox/pay", {"link_id": links[0]["link_id"]}, 409)
    assert mcs.get(f"/jobs/{j['id']}")["balance"] == "0.00"
    assert not anon.get(f"/public/pay/{links[0]['link_id']}")["payable"]


def test_counter_payment_retires_oversized_link(mcs, anon, new_job):
    j = new_job()
    link = mcs.post(f"/jobs/{j['id']}/payment-link", None, 201)
    mcs.post(f"/jobs/{j['id']}/payments", {"amount": 100, "mode": "cash"}, 201)
    assert not anon.get(f"/public/pay/{link['link_id']}")["payable"]


def test_delivery_gate_then_invoice_and_delayed_review(mcs, new_job):
    j = new_job(phone="9895000003")
    move = f"/jobs/{j['id']}/move"
    r = mcs.post(move, {"status": "delivered"}, 409)
    assert r["code"] == "BALANCE_DUE" and r["data"]["balance_due"] == "5500.00"
    assert mcs.get(f"/jobs/{j['id']}")["status"] == "new"
    mcs.post(move, {"status": "delivered", "settlement": {"mode": "iou"}}, 400)
    j = mcs.post(move, {"status": "delivered", "settlement": {"mode": "cash"}})
    assert j["balance"] == "0.00" and j["invoice_number"].startswith("INV/20")
    assert mcs.client.get(j["invoice"]).data.startswith(b"%PDF")
    assert not any("review" in m for m in thread(mcs, "+919895000003"))  # waits two hours
    mcs.post("/sandbox/run-tasks")
    assert sum("review" in m for m in thread(mcs, "+919895000003")) == 1
    mcs.post(move, {"status": "designing"}, 409)
    mcs.call("patch", f"/jobs/{j['id']}", 409, {"title": "x"})


def test_credit_delivery_keeps_balance_then_finalizes(mcs, new_job):
    j = new_job(phone="9895000004")
    j = mcs.post(f"/jobs/{j['id']}/move", {"status": "delivered", "settlement": {"mode": "credit"}})
    assert j["on_credit"] and j["balance"] == "5500.00"
    number = j["invoice_number"]  # the goods left, so the customer gets a bill today
    assert number and mcs.post(f"/jobs/{j['id']}/invoice")["invoice_number"] == number
    owed = next(c for c in mcs.get("/customers") if c["phone"] == "+919895000004")
    assert owed["outstanding"] == "5500.00"
    j = mcs.post(f"/jobs/{j['id']}/payments", {"amount": 5500, "mode": "bank_transfer"}, 201)
    assert j["invoice_number"] == number
    mcs.post("/sandbox/run-tasks")
    assert sum("review" in m for m in thread(mcs, "+919895000004")) == 1


def test_roles_on_money(app, new_job):
    from tests.conftest import login

    j, op = new_job(), login(app, "operator@mcskochi.in")
    op.post(f"/jobs/{j['id']}/move", {"status": "designing"}, 403)
    op.post(f"/jobs/{j['id']}/payments", {"amount": 1, "mode": "cash"}, 403)
    op.post(f"/jobs/{j['id']}/move", {"status": "delivered", "settlement": {"mode": "cash"}}, 403)
    login(app, "designer@mcskochi.in").get("/settings", 403)


def test_edit_total(mcs, new_job):
    j = new_job()
    path = f"/jobs/{j['id']}"
    mcs.call("patch", path, 400, {"total_amount": 100})
    assert (
        mcs.call("patch", path, 200, {"total_amount": 9000, "machine": "laser", "due_at": "2027-01-01T10:00:00+05:30"})[
            "balance"
        ]
        == "6000.00"
    )
    mcs.call("patch", path, 400, {"machine": "toaster"})
    mcs.call("patch", path, 400, {"due_at": "2027-01-01T10:00:00"})


def test_smart_paste_example(mcs):
    r = mcs.post("/jobs/smart-paste", {"text": LINE})
    assert (r["customer_name"], r["quantity"], r["category"]) == ("Rotary Club Cochin", 25, "trophies_mementos")
    assert (r["total_amount"], r["advance_paid"], r["payment_mode"]) == ("8500.00", "3000.00", "upi_qr")
    due = datetime.fromisoformat(r["due_at"])
    assert (due.weekday(), due.hour) == (5, 16)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("6x4 ft flex", {"width": "6", "height": "4", "unit": "feet"}),
        ("10 x 4 അടി", {"width": "10", "height": "4", "unit": "feet"}),
        ('24" x 36"', {"width": "24", "height": "36", "unit": "inches"}),
        ("600mm x 400mm", {"width": "600", "height": "400", "unit": "mm"}),
        ("8 adi x 3 adi venam", {"width": "8", "height": "3", "unit": "feet"}),
        ("hello", {}),
    ],
)
def test_dimensions(text, expected):
    assert nlp.dimensions(text) == expected


def test_language_parsing():
    assert nlp.quantity("25 ennam venam") == 25 and nlp.quantity("10 എണ്ണം") == 10
    assert nlp.detect_category("ട്രോഫി വേണം") == "trophies_mementos"
    now = datetime(2026, 12, 2, 10, tzinfo=nlp.IST)
    assert nlp.due_date("naale 4pm", now).isoformat() == "2026-12-03T16:00:00+05:30"
    assert nlp.due_date("നാളെ", now).day == 3 and nlp.due_date("31/02", now) is None
    assert nlp.due_date("in 3 days", now).day == 5
    assert nlp.normalize_phone("098470 12345") == nlp.normalize_phone("+91 98470-12345") == "+919847012345"
    assert nlp.normalize_phone("12345") is None
