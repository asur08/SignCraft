"""Estimates with many items and discounts, bills and credit notes, the monthly file, today's money, pay claims."""

import io
from datetime import datetime
from decimal import Decimal

from openpyxl import load_workbook

from app.engines import pricing
from app.services import gst as tax

D = Decimal
JOB = {"customer_name": "Step Three", "title": "Sign", "category": "uv_gifts", "total_amount": 1180}


def test_discount_keeps_each_rate():
    lines = [
        {"taxable": D(1000), "gst": D(180), "total": D(1180), "gst_percent": D(18), "requires_site_visit": False},
        {"taxable": D(1000), "gst": D(50), "total": D(1050), "gst_percent": D(5), "requires_site_visit": False},
    ]
    out = pricing.price_quote(lines, D(223))
    assert out["total_amount"] == D("2007.00")
    for line, rate in zip(out["lines"], (18, 5)):
        assert line["gst"] == pricing.gst_from_inclusive(line["total"], D(rate))


def test_many_items_extra_line_discount_and_paid_advance(mcs):
    item = next(i for i in mcs.get("/rate-card") if i["pricing_type"] == "per_sqft")
    lines = [
        {"item_id": item["id"], "width": 6, "height": 4, "quantity": 1},
        {"name": "Fitting at site", "amount": 500, "quantity": 1, "gst_percent": 5},
    ]
    full = mcs.post("/quotes/calculate", {"lines": lines})
    less = mcs.post("/quotes/calculate", {"lines": lines, "discount": 100})
    assert D(full["total_amount"]) - D(less["total_amount"]) == 100
    q = mcs.post("/quotes", {"lines": lines, "discount": 100, "customer_name": "Disc", "phone": "9833500001"}, 201)
    job = mcs.post(
        f"/quotes/{q['id']}/convert",
        {
            "advance": "paid",
            "amount": 300,
            "mode": "cash",
            "title": "Shop board",
            "due_at": "2027-01-05T10:00:00+05:30",
        },
        201,
    )["job"]
    assert job["title"] == "Shop board" and job["paid"] == "300.00" and job["due_at"] and job["total"] == q["total"]
    billed = mcs.post(f"/jobs/{job['id']}/invoice", None)
    assert billed["invoice_number"]


def test_no_price_no_pickup(mcs):
    job = mcs.post("/jobs", {**JOB, "phone": "9833500002", "total_amount": 0}, 201)
    assert mcs.post(f"/jobs/{job['id']}/move", {"status": "ready_pickup"}, 409)["code"] == "NO_PRICE"


def test_bill_early_credit_note_new_bill_and_monthly_file(mcs):
    job = mcs.post("/jobs", {**JOB, "phone": "9833500003"}, 201)
    first = mcs.post(f"/jobs/{job['id']}/invoice", None)
    mcs.call("patch", f"/jobs/{job['id']}", 409, {"total_amount": 900})
    mcs.post(f"/jobs/{job['id']}/move", {"status": "cancelled"}, 409)
    cleared = mcs.post(f"/jobs/{job['id']}/credit-note", {"reason": "Wrong price"})
    assert not cleared["invoice_number"] and cleared["cancelled_bills"][0]["number"] == first["invoice_number"]
    assert cleared["cancelled_bills"][0]["credit_number"].startswith("CN/")
    mcs.call("patch", f"/jobs/{job['id']}", 200, {"total_amount": 900})
    second = mcs.post(f"/jobs/{job['id']}/invoice", None)
    assert second["invoice_number"] != first["invoice_number"]
    month = f"{datetime.now(tax.IST):%Y-%m}"
    res = mcs.client.get(f"/api/reports/bills?month={month}")
    assert res.status_code == 200
    rows = [r for r in load_workbook(io.BytesIO(res.data)).active.values if r[3] == job["number"]]
    assert round(sum(r[-1] for r in rows), 2) == 900  # 1180 billed, 1180 credited, 900 billed again


def test_today_and_i_have_paid(mcs, anon):
    before = D(mcs.get("/reports/today")["received"].get("cash", "0"))
    job = mcs.post("/jobs", {**JOB, "phone": "9833500004"}, 201)
    mcs.post(f"/jobs/{job['id']}/payments", {"amount": 100, "mode": "cash"}, 201)
    assert D(mcs.get("/reports/today")["received"]["cash"]) == before + 100
    link = mcs.post(f"/jobs/{job['id']}/payment-link", None, 201)["link_id"]
    anon.post(f"/public/pay/{link}/claim")
    anon.post(f"/public/pay/{link}/claim")
    assert anon.get(f"/public/pay/{link}")["claimed"]
    mine = [n for n in mcs.get("/notifications") if n["kind"] == "payment_claimed" and n["job_id"] == job["id"]]
    assert len(mine) == 1 and mcs.get(f"/jobs/{job['id']}")["paid"] == "100.00"


def test_keeping_a_file_does_not_move_the_job(mcs):
    job = mcs.post("/jobs", {**JOB, "phone": "9833500005"}, 201)
    mcs.post(f"/jobs/{job['id']}/move", {"status": "ready_pickup"})
    out = mcs.form(f"/jobs/{job['id']}/files", {"file": (io.BytesIO(b"%PDF-1.4 x"), "final.pdf")})
    assert out["status"] == "ready_pickup" and out["files"][0]["name"] == "final.pdf"
