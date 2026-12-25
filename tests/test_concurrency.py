"""Races and stale-state cases found in the database review."""

import json
import threading
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db import db, tenant_scope
from app.models import Job, Notification
from app.services import jobs as svc
from tests.test_proof import approve_new
from tests.test_whatsapp import sign


def race(app, *fns):
    """Run each function in its own thread and session, released together; return their errors."""
    gate, errors = threading.Barrier(len(fns)), []

    def work(fn):
        with app.app_context():
            try:
                fn(gate)
                db.commit()
            except Exception as exc:  # collected for the assertion
                errors.append(exc)
                db.rollback()
            finally:
                db.remove()

    threads = [threading.Thread(target=work, args=(f,)) for f in fns]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    return errors


def in_mcs(tenants, fn):
    tid = tenants["mcs-kochi"].id

    def run(gate):
        with tenant_scope(tid):
            fn(gate)
            db.commit()  # requests commit inside the scope

    return run


def test_child_insert_then_numbering_does_not_deadlock(app, tenants):
    def step(gate):
        db.add(Notification(kind="x", title="x"))
        db.flush()  # takes KEY SHARE on the tenant row
        gate.wait()
        svc.next_number("next_invoice_number")

    assert race(app, in_mcs(tenants, step), in_mcs(tenants, step)) == []


def test_webhook_and_counter_payment_do_not_deadlock(app, tenants, mcs, new_job):
    for _ in range(4):
        j = new_job()
        link = mcs.post(f"/jobs/{j['id']}/payment-link", None, 201)

        def hook(gate):
            gate.wait()
            svc.capture_link(link["link_id"], "pay_" + link["link_id"], Decimal("5500"))

        def counter(gate):
            job = svc.find(Job, j["id"], "Job", lock=True)
            gate.wait()
            threading.Event().wait(0.15)
            svc.record_payment(job, 100, "cash")

        assert race(app, in_mcs(tenants, hook), in_mcs(tenants, counter)) == []


def test_same_new_customer_twice_at_once(app, tenants):
    def step(gate):
        gate.wait()
        svc.get_or_create_customer("New", "9811100011")
        threading.Event().wait(0.1)

    assert race(app, in_mcs(tenants, step), in_mcs(tenants, step)) == []


def test_order_counter_keeps_both_orders(app, tenants, mcs):
    with tenant_scope(tenants["mcs-kochi"].id):
        cid = svc.get_or_create_customer("Counter", "9811100012").id
        db.commit()

    def step(gate):
        c = svc.find(svc.Customer, cid, "Customer")
        gate.wait()
        svc.create_job(customer=c, title="t", category="uv_gifts", total=10)

    assert race(app, in_mcs(tenants, step), in_mcs(tenants, step)) == []
    assert next(c for c in mcs.get("/customers") if c["phone"] == "+919811100012")["total_orders"] == 2


def test_overpayment_is_flagged(mcs, new_job, tenants):
    j = new_job()
    link = mcs.post(f"/jobs/{j['id']}/payment-link", None, 201)
    mcs.post(f"/jobs/{j['id']}/payments", {"amount": 5500, "mode": "cash"}, 201)
    with tenant_scope(tenants["mcs-kochi"].id):
        svc.capture_link(link["link_id"], "pay_late", Decimal("5500"))
        db.commit()
    assert any(n["kind"] == "refund_due" and j["number"] in n["title"] for n in mcs.get("/notifications"))


def test_lower_total_and_cancel_retire_links(mcs, anon, new_job):
    j = new_job()
    link = mcs.post(f"/jobs/{j['id']}/payment-link", None, 201)
    mcs.call("patch", f"/jobs/{j['id']}", 200, {"total_amount": 8000})
    assert not anon.get(f"/public/pay/{link['link_id']}")["payable"]
    link = mcs.post(f"/jobs/{j['id']}/payment-link", None, 201)
    mcs.post(f"/jobs/{j['id']}/move", {"status": "cancelled"})
    assert not anon.get(f"/public/pay/{link['link_id']}")["payable"]
    mcs.post(f"/jobs/{j['id']}/move", {"status": "designing"}, 409)


def test_unknown_paid_link_alerts_owner(anon, mcs):
    body = json.dumps(
        {
            "event": "payment_link.paid",
            "payload": {
                "payment_link": {"entity": {"id": "plink_ghost"}},
                "payment": {"entity": {"id": "pay_ghost", "amount": 12300}},
            },
        }
    ).encode()
    anon.client.post(
        "/api/webhooks/razorpay/mcs-kochi", data=body, headers={"X-Razorpay-Signature": sign("demo-rzp-secret", body)}
    )
    assert any("pay_ghost" in n["body"] for n in mcs.get("/notifications"))


def test_approval_cannot_be_undone_in_database(mcs, anon, new_job, ctx):
    art = approve_new(mcs, anon, new_job())
    with pytest.raises(DBAPIError, match="approved"):
        db.execute(text("UPDATE artwork_versions SET approval_status='pending' WHERE id=:i"), {"i": art["id"]})


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE jobs SET balance_due = 999999 WHERE id=:i",
        "UPDATE payments SET paid_at = NULL WHERE job_id=:i AND status='captured'",
    ],
)
def test_money_rules_hold_in_database(new_job, ctx, sql):
    with pytest.raises(DBAPIError):
        db.execute(text(sql), {"i": new_job()["id"]})
