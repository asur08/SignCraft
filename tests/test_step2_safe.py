"""Safe to run: heavy files, health, alerts, trial and unpaid shops, no-keys WhatsApp, slow payment links."""

import dataclasses
import time
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app.db import db, system_scope
from app.engines import limits, svgtools
from app.errors import AppError
from app.models import BackgroundTask, Tenant, utcnow
from app.services import health, razorpay, security, tasks

from .test_whatsapp import say

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="10mm" height="10mm">%s</svg>'


def test_use_bomb_and_loop_are_refused():
    bomb = (
        b'<defs><g id="a0"><path d="M0 0h1"/></g>'
        + b"".join(b'<g id="a%d">%s</g>' % (i, b'<use href="#a%d"/>' % (i - 1) * 10) for i in range(1, 12))
        + b'</defs><use href="#a11"/>'
    )
    with pytest.raises(AppError, match="repeated"):
        svgtools.parse_svg(SVG % bomb)
    with pytest.raises(AppError, match="without end"):
        svgtools.parse_svg(SVG % b'<g id="a"><use xlink:href="#a"/></g>')
    svgtools.parse_svg(SVG % b'<path id="p" d="M0 0h1"/><use href="#p"/>')


def test_heavy_work_is_stopped(monkeypatch):
    monkeypatch.setattr(limits, "SECONDS", 3)
    started = time.monotonic()
    with pytest.raises(AppError) as e:
        limits.heavy(time.sleep, 30)
    assert e.value.code == "TOO_HEAVY" and time.monotonic() - started < 20
    with pytest.raises(AppError) as e:
        limits.heavy(bytearray, 3 * 1024**3)  # more than the child may use
    assert e.value.code == "TOO_HEAVY"
    with pytest.raises(AppError, match="not an SVG"):  # an ordinary refusal comes back unchanged
        limits.heavy(svgtools.parse_svg, b"<html/>")


def test_health_reports_a_stuck_worker(app):
    web = app.test_client()
    assert web.get("/api/health").status_code == 200
    with app.app_context(), system_scope():
        shop = db.scalar(select(Tenant).where(Tenant.slug == "mcs-kochi"))
        task = BackgroundTask(tenant_id=shop.id, kind="nothing", payload_json={}, run_at=utcnow() - timedelta(hours=1))
        db.add(task)
        db.commit()
        try:
            res = web.get("/api/health")
            assert res.status_code == 503 and "background tasks" in res.get_json()["error"]
        finally:
            db.delete(task)
            db.commit()


def test_alerts_are_not_repeated(monkeypatch):
    sent = []
    monkeypatch.setattr(health.httpx, "post", lambda url, **kw: sent.append(kw["content"]))
    health._last.clear()
    health.alert("", "x", "no address")
    health.alert("https://alerts.example/t", "x", "broken")
    health.alert("https://alerts.example/t", "x", "broken again")
    for _ in range(100):
        if sent:
            break
        time.sleep(0.01)
    assert sent == [b"SignCraft: broken"]


JOB = {"customer_name": "Step Two", "title": "Sign", "category": "uv_gifts", "total_amount": 1000}


def encrypted(app, value):
    with app.app_context():
        return security.encrypt(value)


@pytest.fixture
def shop(app):
    """Change mcs-kochi for one test and put it back."""
    before: dict = {}

    def change(**fields):
        with app.app_context(), system_scope():
            t = db.scalar(select(Tenant).where(Tenant.slug == "mcs-kochi"))
            for k, v in fields.items():
                before.setdefault(k, getattr(t, k))
                setattr(t, k, v)
            db.commit()

    yield change
    change(**dict(before))


@pytest.fixture
def go_live(app, monkeypatch):
    def offline(*args, **kw):
        raise httpx.ConnectError("tests never leave this computer")

    def switch():
        monkeypatch.setitem(app.config, "SC", dataclasses.replace(app.config["SC"], integration_mode="live"))
        for name in ("post", "get", "stream"):
            monkeypatch.setattr(httpx, name, offline)

    return switch


def test_trial_end_and_unpaid_stop_new_jobs_only(mcs, shop):
    job = mcs.post("/jobs", {**JOB, "phone": "9833400001"}, 201)
    for chat, state in (
        ("+919833400003", {"subscription_plan": "trial", "trial_ends_at": utcnow() - timedelta(days=1)}),
        (
            "+919833400006",
            {
                "subscription_plan": "paid",
                "subscription_status": "past_due",
                "past_due_since": utcnow() - timedelta(days=8),
            },
        ),
    ):
        shop(**state)
        assert mcs.get("/auth/me")["tenant"]["locked"]
        mcs.post("/jobs", {**JOB, "phone": "9833400002"}, 402)
        mcs.post(f"/jobs/{job['id']}/payments", {"amount": 100, "mode": "cash"}, 201)
        mcs.post(f"/jobs/{job['id']}/move", {"status": "designing"})
        last = say(mcs, chat, "Hi")[-1]["body"]
        assert "call us" in last


def test_without_whatsapp_keys_messages_are_sent_by_hand(mcs, go_live):
    go_live()
    job = mcs.post("/jobs", {**JOB, "phone": "9833400004"}, 201)
    mcs.post(f"/jobs/{job['id']}/move", {"status": "ready_pickup"})
    assert mcs.get("/auth/me")["tenant"]["whatsapp_manual"]
    mine = [m for m in mcs.get("/outbox") if m["phone"] == "+919833400004"]
    assert mine and mine[0]["name"] == "Step Two" and mine[0]["link"].startswith("https://wa.me/919833400004?text=")
    mcs.post(f"/outbox/{mine[0]['id']}/sent")
    assert mine[0]["id"] not in [m["id"] for m in mcs.get("/outbox")]
    mcs.post(f"/outbox/{mine[0]['id']}/skip")  # a second press changes nothing


def test_razorpay_link_is_made_in_the_background(app, mcs, anon, shop, go_live, monkeypatch):
    shop(razorpay_key_id="rzp_test_x", razorpay_key_secret_encrypted=encrypted(app, "s"))
    go_live()
    monkeypatch.setattr(razorpay, "create_link", lambda *a: ("plink_rzp_step2", "https://rzp.example/step2"))
    job = mcs.post("/jobs", {**JOB, "phone": "9833400005"}, 201)
    link = mcs.post(f"/jobs/{job['id']}/payment-link", None, 201)
    ours = link["link"].rsplit("/", 1)[-1]
    assert anon.get(f"/public/pay/{ours}")["online_url"] in (None, "")
    with app.app_context():
        tasks.run_due()
    assert anon.get(f"/public/pay/{ours}")["online_url"] == "https://rzp.example/step2"
