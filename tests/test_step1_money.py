"""Orders and money: corrections, refunds, no double saving, edits with history, bills that never change."""

import threading
from decimal import Decimal

import fitz
import pytest

from tests.conftest import login

FIX = "/jobs/{}/payments/{}/correct"


def pay(api, job, amount, status=201, **kw):
    return api.post(f"/jobs/{job['id']}/payments", {"amount": amount, "mode": "cash", **kw}, status)


def pdf_text(api, url):
    return "".join(p.get_text() for p in fitz.open(stream=api.client.get(url).data, filetype="pdf"))


def test_same_form_twice_saves_one_payment(mcs, new_job):
    j = new_job()
    for _ in range(3):
        out = pay(mcs, j, 300, request_key="form-1")
    assert out["paid"] == "3300.00"
    assert pay(mcs, j, 400, 409, request_key="form-1")["code"] == "ALREADY_SAVED"
    assert pay(mcs, j, 300, request_key="form-2")["paid"] == "3600.00"


def test_retry_of_the_last_payment_is_not_refused(mcs, new_job):
    """The balance is already zero on the second try, which must not look like an error."""
    j = new_job()
    assert pay(mcs, j, 5500, request_key="full-1")["balance"] == "0.00"
    assert pay(mcs, j, 5500, request_key="full-1")["paid"] == "8500.00"


def test_same_new_job_form_twice_saves_one_job(mcs, new_job):
    first = new_job(request_key="job-form-1")
    d = {
        "customer_name": "Test Client",
        "phone": "9895000001",
        "title": "Test plaque",
        "category": "trophies_mementos",
        "total_amount": "8500",
        "advance_paid": "3000",
        "payment_mode": "upi_qr",
        "request_key": "job-form-1",
    }
    again = mcs.post("/jobs", d)
    assert again["id"] == first["id"] and again["paid"] == "3000.00"
    assert mcs.post("/jobs", {**d, "title": "Another"}, 409)["code"] == "ALREADY_SAVED"


def test_two_job_saves_at_the_same_moment(app, mcs):
    d = {
        "customer_name": "Race",
        "phone": "9895110001",
        "title": "Race plaque",
        "category": "trophies_mementos",
        "total_amount": "100",
        "request_key": "race-1",
    }
    codes, barrier = [], threading.Barrier(4)
    apis = [login(app, "owner@mcskochi.in") for _ in range(4)]

    def go(api):
        barrier.wait()
        codes.append(api.client.post("/api/jobs", json=d, headers={"X-Requested-With": "signcraft"}).status_code)

    ts = [threading.Thread(target=go, args=(a,)) for a in apis]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes) == [200, 200, 200, 201]
    assert sum(j["title"] == "Race plaque" for j in mcs.get("/jobs")) == 1


def test_wrong_amount_is_corrected_and_kept_on_record(mcs, new_job):
    j = pay(mcs, new_job(), 5000)
    wrong = next(p for p in mcs.get(f"/jobs/{j['id']}")["payments"] if p["amount"] == "5000.00")
    path = FIX.format(j["id"], wrong["id"])
    mcs.post(path, {"amount": 500, "mode": "cash"}, 400)  # a reason is needed
    j = mcs.post(path, {"reason": "Typed one zero too many", "amount": 500, "mode": "cash"})
    assert (j["paid"], j["balance"]) == ("3500.00", "5000.00")
    row = next(p for p in mcs.get(f"/jobs/{j['id']}")["payments"] if p["id"] == wrong["id"])
    assert (
        row["status"] == "voided"
        and row["void_reason"] == "Typed one zero too many"
        and row["voided_by"] == "MCS Owner"
    )
    mcs.post(path, {"reason": "again"}, 409)


def test_failed_correction_changes_nothing(mcs, new_job):
    j = pay(mcs, new_job(), 500)
    p = next(p for p in mcs.get(f"/jobs/{j['id']}")["payments"] if p["amount"] == "500.00")
    mcs.post(FIX.format(j["id"], p["id"]), {"reason": "x", "amount": 99999, "mode": "cash"}, 400)
    j = mcs.get(f"/jobs/{j['id']}")
    assert j["paid"] == "3500.00" and all(x["status"] == "captured" for x in j["payments"])


def test_refund_on_a_cancelled_job(mcs, new_job):
    j = new_job()
    mcs.post(f"/jobs/{j['id']}/move", {"status": "cancelled"})
    path = f"/jobs/{j['id']}/refunds"
    mcs.post(path, {"amount": 100, "mode": "cash"}, 400)
    mcs.post(path, {"amount": 3001, "mode": "cash", "reason": "Event called off"}, 400)
    for _ in range(2):
        j = mcs.post(path, {"amount": 3000, "mode": "cash", "reason": "Event called off", "request_key": "r1"}, 201)
    assert j["paid"] == "0.00"
    first = next(p for p in mcs.get(f"/jobs/{j['id']}")["payments"] if p["type"] == "advance")
    assert "refund" in mcs.post(FIX.format(j["id"], first["id"]), {"reason": "x"}, 400)["error"].lower()


def test_link_payment_can_only_be_refunded(mcs, new_job):
    j = new_job()
    link = mcs.post(f"/jobs/{j['id']}/payment-link", None, 201)
    mcs.post("/sandbox/pay", {"link_id": link["link_id"]})
    p = next(p for p in mcs.get(f"/jobs/{j['id']}")["payments"] if p["link_id"])
    mcs.post(FIX.format(j["id"], p["id"]), {"reason": "x"}, 400)


def test_money_roles_and_other_shops(app, hub, mcs, new_job):
    j = new_job()
    p = mcs.get(f"/jobs/{j['id']}")["payments"][0]
    for api, status in (
        (login(app, "designer@mcskochi.in"), 403),
        (login(app, "operator@mcskochi.in"), 403),
        (hub, 404),
    ):
        api.post(FIX.format(j["id"], p["id"]), {"reason": "x"}, status)
        api.post(f"/jobs/{j['id']}/refunds", {"amount": 1, "mode": "cash", "reason": "x"}, status)
    other = new_job()
    mcs.post(FIX.format(other["id"], p["id"]), {"reason": "x"}, 404)  # another job's payment


def test_edit_keeps_history(mcs, new_job):
    j = new_job(quantity=10)
    path = f"/jobs/{j['id']}"
    out = mcs.call(
        "patch", path, 200, {"title": "New name", "quantity": 12, "total_amount": "8450", "reason": "Round off"}
    )
    assert (out["title"], out["quantity"], out["balance"]) == ("New name", 12, "5450.00")
    log = mcs.get(path)["changes"]
    assert len(log) == 1 and log[0]["by"] == "MCS Owner"
    assert {(c["what"], c["from"], c["to"]) for c in log[0]["changes"]} == {
        ("Job title", "Test plaque", "New name"),
        ("Quantity", "10", "12"),
        ("Total", "₹8,500.00", "₹8,450.00"),
    }
    assert log[0]["changes"][-1]["why"] == "Round off"
    mcs.call("patch", path, 200, {"title": "New name"})
    assert len(mcs.get(path)["changes"]) == 1
    mcs.call("patch", path, 400, {"title": ""})
    mcs.call("patch", path, 400, {"quantity": 0})


def test_price_added_later_carries_gst(mcs, new_job):
    j = new_job(total_amount=0, advance_paid=0)
    out = mcs.call("patch", f"/jobs/{j['id']}", 200, {"total_amount": 1180})
    assert (out["gst"], out["balance"], out["payment_status"]) == ("180.00", "1180.00", "unpaid")
    assert mcs.call("patch", f"/jobs/{j['id']}", 200, {"gst_percent": 5})["gst"] == "56.19"


def test_wrong_number_on_a_new_customer(mcs, new_job):
    j = new_job(customer_name="Lissy", phone="9895220001")
    out = mcs.call("patch", f"/jobs/{j['id']}", 200, {"phone": "9895220002"})
    assert out["customer"]["phone"] == "+919895220002" and out["customer"]["id"] == j["customer"]["id"]
    assert not any(c["phone"] == "+919895220001" for c in mcs.get("/customers"))


def test_wrong_number_that_belongs_to_someone_else(mcs, new_job):
    theirs, j = new_job(customer_name="Asha", phone="9895220011"), new_job(customer_name="Lissy", phone="9895220012")
    err = mcs.call("patch", f"/customers/{j['customer']['id']}", 409, {"name": "Lissy", "phone": "9895220011"})
    assert "Asha" in err["error"]
    out = mcs.call("patch", f"/jobs/{j['id']}", 200, {"phone": "9895220011"})
    assert out["customer"]["id"] == theirs["customer"]["id"]
    people = {c["phone"]: c for c in mcs.get("/customers")}
    assert people["+919895220011"]["total_orders"] == 2 and people["+919895220011"]["total_spend"] == "6000.00"
    assert people["+919895220012"]["total_orders"] == 0


def test_customer_number_can_be_corrected(mcs, new_job):
    j = new_job(customer_name="Ravi", phone="9895220021")
    mcs.call("patch", f"/customers/{j['customer']['id']}", 400, {"name": "Ravi", "phone": "12"})
    assert (
        mcs.call("patch", f"/customers/{j['customer']['id']}", 200, {"name": "Ravi", "phone": "9895220022"})["phone"]
        == "+919895220022"
    )


def test_bill_never_changes_and_later_money_gets_a_receipt(mcs, new_job):
    j = new_job(phone="9895220031")
    j = mcs.post(f"/jobs/{j['id']}/move", {"status": "delivered", "settlement": {"mode": "credit"}})
    url, before = j["invoice"], mcs.client.get(j["invoice"]).data
    assert j["invoiced_at"] and j["invoice_number"] in pdf_text(mcs, url)
    j = pay(mcs, j, 2000)
    j = pay(mcs, j, 3500)
    assert j["invoice"] == url and mcs.client.get(url).data == before
    receipts = [p["receipt"] for p in mcs.get(f"/jobs/{j['id']}")["payments"] if p["receipt"]]
    words = [pdf_text(mcs, r) for r in receipts]
    assert len(words) == 2
    assert any(f"{j['number']}-R1" in w and "3,500.00" in w for w in words)  # balance after the first
    assert any(f"{j['number']}-R2" in w and "0.00" in w for w in words)
    mcs.post(f"/jobs/{j['id']}/invoice")
    assert mcs.get(f"/jobs/{j['id']}")["invoice"] == url


def test_link_paid_after_the_bill_gets_a_receipt(mcs, new_job):
    j = new_job(phone="9895220032")
    mcs.post(f"/jobs/{j['id']}/move", {"status": "delivered", "settlement": {"mode": "credit"}})
    link = mcs.post(f"/jobs/{j['id']}/payment-link", None, 201)
    mcs.post("/sandbox/pay", {"link_id": link["link_id"]})
    p = next(p for p in mcs.get(f"/jobs/{j['id']}")["payments"] if p["link_id"])
    assert "Receipt" in pdf_text(mcs, p["receipt"]) and "5,500.00" in pdf_text(mcs, p["receipt"])


def test_bill_date_is_the_day_it_was_made(tenants, mcs, new_job):
    from datetime import datetime, timezone

    import pymupdf

    from app.services import documents

    class C:
        name = company_name = address = gstin = ""
        phone_whatsapp = "+919895000000"

    sheet = documents._start(tenants["mcs-kochi"], "Bill", "1", C, at=datetime(2026, 3, 31, 19, 0, tzinfo=timezone.utc))
    text = pymupdf.open(stream=sheet.finish(), filetype="pdf")[0].get_text()
    assert "01 Apr 2026" in text  # already April in India


def test_money_owed_after_delivery_is_listed(mcs, new_job):
    j = new_job(phone="9895220041")
    mcs.post(f"/jobs/{j['id']}/move", {"status": "delivered", "settlement": {"mode": "credit"}})
    assert j["id"] in [x["id"] for x in mcs.get("/jobs?owed=1")]
    pay(mcs, j, 5500)
    owed = mcs.get("/jobs?owed=1")
    assert j["id"] not in [x["id"] for x in owed] and all(Decimal(x["balance"]) > 0 for x in owed)


def test_correction_after_delivery_puts_the_balance_back(mcs, new_job):
    j = new_job(phone="9895220051")
    j = mcs.post(f"/jobs/{j['id']}/move", {"status": "delivered", "settlement": {"mode": "cash"}})
    p = next(p for p in mcs.get(f"/jobs/{j['id']}")["payments"] if p["amount"] == "5500.00")
    j = mcs.post(FIX.format(j["id"], p["id"]), {"reason": "Card failed"})
    assert j["balance"] == "5500.00" and j["on_credit"]
    assert j["id"] in [x["id"] for x in mcs.get("/jobs?owed=1")]


@pytest.mark.parametrize("key", ["x" * 65])
def test_odd_request_keys(mcs, new_job, key):
    pay(mcs, new_job(), 1, 400, request_key=key)
