import hashlib
import hmac
import json
from datetime import timedelta

from sqlalchemy import select

from app.db import db, system_scope, tenant_scope
from app.models import BackgroundTask, Tenant, WhatsAppMessage
from app.services import tasks, whatsapp


def sign(secret, body):
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def say(api, phone, text, button=""):
    api.post("/sandbox/whatsapp", {"phone": phone, "text": text, "button_id": button, "name": "Biju"})
    return api.get(f"/inbox/{phone}")


def test_flex_quote_to_job(mcs):
    p = "+919800000001"
    assert "1. Flex & Signage" in say(mcs, p, "Hi")[-1]["body"]
    assert "Star Flex" in say(mcs, p, "1")[-1]["body"]
    assert "size" in say(mcs, p, "Star flex")[-1]["body"]
    assert "How many" in say(mcs, p, "6 x 4 feet")[-1]["body"]
    assert "When" in say(mcs, p, "2")[-1]["body"]
    last = say(mcs, p, "tomorrow 4pm")[-1]
    assert "₹1,246.08" in last["body"] and [b["id"].split(":")[0] for b in last["buttons"]] == [
        "confirm_order",
        "talk_designer",
    ]
    assert mcs.client.get(last["document"]).data.startswith(b"%PDF")
    last = say(mcs, p, "Confirm & Pay Advance", "confirm_order")[-1]
    assert "₹623.04" in last["body"] and "/pay/" in last["body"]
    job = next(j for j in mcs.get("/jobs") if j["customer"]["phone"] == p)
    assert job["total"] == "1246.08" and job["due_at"]
    assert "already confirmed" in say(mcs, p, "Confirm", "confirm_order")[-1]["body"]
    assert sum(j["customer"]["phone"] == p for j in mcs.get("/jobs")) == 1


def test_one_shot_manglish(mcs):
    p = "+919800000002"
    last = say(mcs, p, "Star flex venam 10 x 4 adi, 1 ennam, naale 5pm")[-1]
    assert "Estimate QT-" in last["body"] and "₹1,038.40" in last["body"]


def test_trophy_sizes_and_slab(mcs):
    p = "+919800000003"
    say(mcs, p, "2")
    say(mcs, p, "acrylic star")
    assert "8-inch" in say(mcs, p, "hmm")[-1]["body"]
    say(mcs, p, "8 inch")
    say(mcs, p, "25 pcs")
    assert "₹8,555.00" in say(mcs, p, "Saturday")[-1]["body"]


def test_custom_item_raises_hot_lead(mcs):
    p = "+919800000004"
    last = say(mcs, p, "3D LED ACP signboard for my shop")[-1]
    assert "site visit" in last["body"]
    assert any(n["title"] == "Hot Custom Lead — Site Visit Required" for n in mcs.get("/notifications"))


def test_designer_handover_silences_bot_and_staff_reply(mcs):
    p = "+919800000005"
    say(mcs, p, "hi")
    n = len(say(mcs, p, "I want to talk to a designer"))
    assert len(say(mcs, p, "are you there?")) == n + 1  # only their own message
    mcs.post(f"/inbox/{p}/reply", {"text": "Yes, here"})
    assert "Welcome" in say(mcs, p, "menu")[-1]["body"]


def webhook(mid, text="hi", number="demo-mcs"):
    return json.dumps(
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {"phone_number_id": number},
                                "contacts": [{"wa_id": "919800000006", "profile": {"name": "Z"}}],
                                "messages": [
                                    {"from": "919800000006", "id": mid, "type": "text", "text": {"body": text}}
                                ],
                            }
                        }
                    ]
                }
            ]
        }
    ).encode()


def test_meta_webhook_signature_dedupe_and_verify(anon, mcs):
    c, url, body = anon.client, "/api/webhooks/whatsapp/mcs-kochi", webhook("wamid.1")
    assert c.post(url, data=body).status_code == 401
    assert c.post(url, data=body, headers={"X-Hub-Signature-256": "sha256=" + sign("wrong", body)}).status_code == 401
    good = {"X-Hub-Signature-256": "sha256=" + sign("demo-app-secret", body)}
    for _ in range(2):
        assert c.post(url, data=body, headers=good).status_code == 200
    msgs = mcs.get("/inbox/+919800000006")
    assert [m["direction"] for m in msgs] == ["in", "out"]
    other = webhook("wamid.2", number="someone-else")
    c.post(url, data=other, headers={"X-Hub-Signature-256": "sha256=" + sign("demo-app-secret", other)})
    assert len(mcs.get("/inbox/+919800000006")) == 2
    # a tenant with no secret saved must reject everything
    assert (
        c.post(
            "/api/webhooks/whatsapp/kochi-print-hub",
            data=body,
            headers={"X-Hub-Signature-256": "sha256=" + sign("", body)},
        ).status_code
        == 401
    )
    q = "?hub.mode=subscribe&hub.challenge=77&hub.verify_token="
    assert c.get(url + q + "demo-verify").data == b"77"
    assert c.get(url + q + "bad").status_code == 403
    assert c.get("/api/webhooks/whatsapp/kochi-print-hub" + q).status_code == 403


def test_razorpay_webhook(anon, mcs, new_job):
    j = new_job()
    link = mcs.post(f"/jobs/{j['id']}/payment-link", None, 201)
    body = json.dumps(
        {
            "event": "payment_link.paid",
            "payload": {
                "payment_link": {"entity": {"id": link["link_id"]}},
                "payment": {"entity": {"id": "pay_1", "amount": 550000}},
            },
        }
    ).encode()
    url = "/api/webhooks/razorpay/mcs-kochi"
    assert anon.client.post(url, data=body, headers={"X-Razorpay-Signature": "bad"}).status_code == 401
    # valid signature for the wrong tenant's endpoint must not work
    assert (
        anon.client.post(
            "/api/webhooks/razorpay/kochi-print-hub",
            data=body,
            headers={"X-Razorpay-Signature": sign("demo-rzp-secret", body)},
        ).status_code
        == 401
    )
    for _ in range(2):
        assert (
            anon.client.post(
                url, data=body, headers={"X-Razorpay-Signature": sign("demo-rzp-secret", body)}
            ).status_code
            == 200
        )
    j = mcs.get(f"/jobs/{j['id']}")
    assert (j["paid"], j["balance"]) == ("8500.00", "0.00")


def test_platform_billing_webhook_locks_and_unlocks(anon, hub):
    sub = "sub_by_hand_1"  # plans are collected by hand now; an operator records the subscription
    with system_scope():
        shop = db.scalar(select(Tenant).where(Tenant.slug == "kochi-print-hub"))
        shop.razorpay_subscription_id = sub
        db.commit()

    def event(name, at):
        body = json.dumps(
            {"event": name, "created_at": at, "payload": {"subscription": {"entity": {"id": sub}}}}
        ).encode()
        return anon.client.post(
            "/api/webhooks/razorpay-platform",
            data=body,
            headers={"X-Razorpay-Signature": sign("dev-only-not-secret", body)},
        ).status_code

    assert event("subscription.halted", 100) == 200
    # A bad category gets 400 while the shop is open and 402 once it is locked, and saves nothing either way.
    new = {"customer_name": "A", "phone": "9895300001", "title": "t", "category": "nothing", "total_amount": 1}
    hub.post("/jobs", new, 400)  # a failed charge gets seven days of grace
    with system_scope():
        shop = db.scalar(
            select(Tenant).where(Tenant.slug == "kochi-print-hub").execution_options(populate_existing=True)
        )
        shop.past_due_since -= timedelta(days=8)
        db.commit()
    assert hub.post("/jobs", new, 402)["code"] == "SUBSCRIPTION"
    hub.get("/jobs")
    event("subscription.charged", 200)
    hub.post("/jobs", new, 400)
    event("subscription.halted", 100)  # replay
    hub.post("/jobs", {}, 400)


def test_live_payload_uses_template_outside_window(tenants):
    with tenant_scope(tenants["mcs-kochi"].id):
        msg = WhatsAppMessage(
            customer_phone="+919811111111",
            direction="out",
            body="b",
            payload_json={"template": "order_ready", "params": ["A", 5], "buttons": [], "document": ""},
        )
        p = whatsapp._graph_payload(msg)
        assert p["type"] == "template" and p["template"]["components"][0]["parameters"][1]["text"] == "5"
        db.add(WhatsAppMessage(customer_phone="+919811111111", direction="in", body="hi"))
        db.flush()
        assert whatsapp._graph_payload(msg)["type"] == "text"


def test_failed_task_retries_then_gives_up(tenants, monkeypatch):
    def boom(_):
        raise RuntimeError("down")

    monkeypatch.setitem(tasks.HANDLERS, "boom", boom)
    tid = tenants["mcs-kochi"].id
    with tenant_scope(tid):
        task = tasks.enqueue("boom", {})
        db.commit()
        tid_task = task.id
    for _ in range(tasks.MAX_ATTEMPTS):
        tasks.run_due(tenant_id=tid, include_future=True, limit=1)
    with tenant_scope(tid):
        row = db.scalar(
            select(BackgroundTask).where(BackgroundTask.id == tid_task).execution_options(populate_existing=True)
        )
        assert (row.status, row.attempts) == ("failed", 5) and "down" in row.last_error


def test_settings_secrets_are_write_only_and_encrypted(hub, tenants):
    s = hub.call(
        "put", "/settings", 200, {"name": "Kochi Print Hub", "razorpay_key_secret": "topsecret", "upi_id": "hub@upi"}
    )
    assert s["secrets"]["razorpay_key_secret"] is True and "topsecret" not in json.dumps(s)
    db.expire_all()
    assert "topsecret" not in tenants["kochi-print-hub"].razorpay_key_secret_encrypted
    for bad in ({"upi_id": "x"}, {"gstin": "123"}, {"primary_color": "red;}"}, {"google_review_url": "javascript:1"}):
        hub.call("put", "/settings", 400, bad)


def test_staff_accounts(hub, app):
    hub.post(
        "/users",
        {"name": "Op", "email": "op@hub.example", "role": "machine_operator", "password": "long-enough-1"},
        201,
    )
    hub.post(
        "/users", {"name": "Op", "email": "owner@mcskochi.in", "role": "designer", "password": "long-enough-1"}, 409
    )
    hub.post("/users", {"name": "Op", "email": "z@hub.example", "role": "god", "password": "long-enough-1"}, 400)
    assert len(hub.get("/users")) == 2


def test_counter_quote_and_convert(mcs):
    item = next(i for i in mcs.get("/rate-card") if i["name"] == "Normal Flex")
    d = {
        "customer_name": "Q",
        "phone": "9800000011",
        "send": True,
        "lines": [{"item_id": item["id"], "width": 10, "height": 10, "quantity": 1, "addons": ["eyelets"]}],
    }
    q = mcs.post("/quotes", d, 201)
    assert q["total"] == "1421.90" and q["status"] == "sent"
    r = mcs.post(f"/quotes/{q['id']}/convert", {}, 201)
    assert r["payment"]["amount"] == "710.95"
    mcs.post(f"/quotes/{q['id']}/convert", {}, 409)
    assert mcs.get("/stats")["needs_human"] >= 0


def test_sandbox_never_exists_in_production(monkeypatch):
    from cryptography.fernet import Fernet
    import pytest
    from app.config import load_config

    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        load_config(env="production")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        load_config(database_url="postgresql+psycopg://u@db.example.com/x")  # APP_ENV forgotten
    prod = {
        "env": "production",
        "secret_key": "s",
        "encryption_key": Fernet.generate_key().decode(),
        "platform_webhook_secret": "p",
    }
    with pytest.raises(RuntimeError, match="INTEGRATION_MODE"):
        load_config(**prod, integration_mode="sandbox")
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    with pytest.raises(RuntimeError, match="TRUSTED_PROXY_HOPS"):
        load_config(**prod, integration_mode="live")
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    assert load_config(**prod, integration_mode="live").is_prod
