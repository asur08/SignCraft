"""Laser pricing, GST rates, customer files, failed messages, refund reminders and the bot asking for help."""

import dataclasses
import json

import httpx
import pytest
from sqlalchemy import select

from app.config import load_config
from app.db import db, tenant_scope
from app.models import BackgroundTask, WhatsAppMessage
from app.services import tasks, whatsapp

from .conftest import H
from .test_whatsapp import say, sign

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 50


@pytest.fixture
def live(app, monkeypatch):
    """Live mode with a fake Meta: replies maps part of a URL to its answer."""
    monkeypatch.setitem(app.config, "SC", dataclasses.replace(app.config["SC"], integration_mode="live"))
    replies = {}
    # A live shop needs its WhatsApp keys, or messages are left for staff to send by hand.
    from app.db import db, system_scope
    from app.models import Tenant
    from app.services import security

    with app.app_context(), system_scope():
        shop = db.scalar(select(Tenant).where(Tenant.slug == "mcs-kochi"))
        shop.whatsapp_access_token_encrypted = security.encrypt("test-token")
        db.commit()

    def answer(url):
        return next(r for part, r in replies.items() if part in url)

    class Stream:
        def __init__(self, response):
            self.response = response

        def __enter__(self):
            return self.response

        def __exit__(self, *_):
            return False

    monkeypatch.setattr(httpx, "post", lambda url, **kw: answer(url))
    monkeypatch.setattr(httpx, "get", lambda url, **kw: answer(url))
    monkeypatch.setattr(httpx, "stream", lambda method, url, **kw: Stream(answer(url)))
    yield replies
    with app.app_context(), system_scope():
        db.scalar(select(Tenant).where(Tenant.slug == "mcs-kochi")).whatsapp_access_token_encrypted = ""
        db.commit()


def hook(anon, value):
    body = json.dumps(
        {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "demo-mcs"}, **value}}]}]}
    ).encode()
    r = anon.client.post(
        "/api/webhooks/whatsapp/mcs-kochi",
        data=body,
        headers={"X-Hub-Signature-256": "sha256=" + sign("demo-app-secret", body)},
    )
    assert r.status_code == 200


def incoming(anon, phone, mid, kind, content):
    hook(anon, {"messages": [{"from": phone, "id": mid, "type": kind, kind: content}]})


def run_tasks(app, tenant):
    with app.app_context():
        tasks.run_due(tenant_id=tenant)
        db.remove()


def titles(api):
    return [n["title"] for n in api.get("/notifications")]


def failure(code, status=400):
    return httpx.Response(status, json={"error": {"code": code, "message": "no"}})


# --- laser ---------------------------------------------------------------------------------------------------------


def test_bot_never_prices_laser_work(mcs):
    p = "+919800100001"
    for text in ("acrylic laser cutting", "3mm", "2 pcs"):
        say(mcs, p, text)
    thread = say(mcs, p, "tomorrow")
    assert "cutting time" in thread[-1]["body"]
    assert not any("Estimate" in m["body"] or "₹" in m["body"] for m in thread)
    note = next(n for n in mcs.get("/notifications") if p in n["body"])
    assert "Acrylic Laser Cutting" in note["title"] and "3mm" in note["title"] and "2 pcs" in note["title"]
    assert len(say(mcs, p, "are you there?")) == len(thread) + 1  # staff own the chat now


def test_laser_enquiry_needs_minutes(mcs, anon):
    item = next(i for i in mcs.get("/rate-card") if i["pricing_type"] == "sheet_laser")
    anon.form(
        "/public/enquiry/mcs-kochi",
        {"name": "L", "phone": "9800100002", "item_id": item["id"], "size": "3mm", "quantity": "1"},
    )
    e = next(x for x in mcs.get("/enquiries") if x["phone"] == "+919800100002")
    assert "laser minutes" in mcs.post(f"/enquiries/{e['id']}/quote", {}, 400)["error"]
    quote = mcs.post(f"/enquiries/{e['id']}/quote", {"sheets": "1", "minutes": "10"}, 201)["quote"]
    assert quote["subtotal"] == "1020.00"


# --- GST -----------------------------------------------------------------------------------------------------------


def test_twelve_percent_gst_is_gone(mcs, new_job):
    items = mcs.get("/rate-card")
    assert not [i["name"] for i in items if float(i["gst_percent"]) == 12]
    mug = next(i for i in items if "Mug" in i["name"])
    path = f"/rate-card/{mug['id']}"
    assert "September 2025" in mcs.call("put", path, 400, {**mug, "gst_percent": "12"})["error"]
    assert mcs.call("put", path, 200, {**mug, "gst_percent": "5"})["gst_percent"] == "5"
    body = {"customer_name": "G", "phone": "9800100003", "title": "G", "category": "uv_gifts", "total_amount": 100}
    mcs.post("/jobs", {**body, "gst_percent": 12}, 400)
    mcs.post("/jobs", {**body, "gst_percent": 5}, 201)


# --- customer files ------------------------------------------------------------------------------------------------


def test_customer_photo_is_saved_and_shown(app, anon, mcs, hub, tenants, live):
    p = "+919800100010"
    incoming(anon, p[1:], "wamid.photo", "image", {"id": "777", "mime_type": "image/png"})
    msg = mcs.get(f"/inbox/{p}")[0]
    assert (msg["body"], msg["kind"], msg["saving"]) == ("Photo", "image", True)
    live.update(
        {
            "/777": httpx.Response(200, json={"url": "https://lookaside.example/file"}),
            "lookaside": httpx.Response(200, content=PNG),
            "/messages": httpx.Response(200, json={"messages": [{"id": "wamid.o1"}]}),
        }
    )
    run_tasks(app, tenants["mcs-kochi"].id)
    msg = mcs.get(f"/inbox/{p}")[0]
    assert not msg["saving"] and msg["filename"] == "Photo.png"
    assert mcs.client.get(msg["document"]).data == PNG
    assert hub.client.get(msg["document"]).status_code == 404
    assert "Photo from a customer" in titles(mcs)


def test_album_gets_one_answer_and_keeps_the_question(anon, mcs):
    p = "+919800100011"
    say(mcs, p, "star flex")
    for i in range(3):
        incoming(anon, p[1:], f"wamid.album{i}", "image", {"id": f"a{i}", "mime_type": "image/jpeg"})
    out = [m["body"] for m in mcs.get(f"/inbox/{p}") if m["direction"] == "out"]
    assert len(out) == 2 and "What size" in out[-1]
    assert "How many" in say(mcs, p, "6 x 4 feet")[-1]["body"]


def test_photo_with_words_is_read_as_a_message(anon, mcs):
    p = "+919800100012"
    incoming(
        anon, p[1:], "wamid.cap", "image", {"id": "c1", "mime_type": "image/jpeg", "caption": "star flex 6 x 4 feet"}
    )
    thread = mcs.get(f"/inbox/{p}")
    assert thread[0]["body"].startswith("star flex") and "How many" in thread[-1]["body"]


def test_voice_note_goes_to_staff_and_reaction_is_ignored(anon, mcs):
    p = "+919800100013"
    incoming(anon, p[1:], "wamid.react", "reaction", {"message_id": "x", "emoji": "👍"})
    assert mcs.get(f"/inbox/{p}") == []
    incoming(anon, p[1:], "wamid.voice", "audio", {"id": "v1", "mime_type": "audio/ogg; codecs=opus", "voice": True})
    assert "listen" in mcs.get(f"/inbox/{p}")[-1]["body"]
    assert next(s for s in mcs.get("/inbox") if s["phone"] == p)["state"] == "human"


@pytest.mark.parametrize("big", [True, False])
def test_file_that_cannot_be_saved_is_reported(app, anon, mcs, tenants, live, monkeypatch, big):
    p = f"+91980010002{int(big)}"
    monkeypatch.setattr(whatsapp, "MAX_MEDIA", 10)
    live.update(
        {
            "/888": httpx.Response(200, json={"url": "https://lookaside.example/f"}) if big else failure(100),
            "lookaside": httpx.Response(200, content=b"x" * 50),
            "/messages": httpx.Response(200, json={"messages": [{"id": f"wamid.big{big}"}]}),
        }
    )
    incoming(
        anon,
        p[1:],
        f"wamid.lost{big}",
        "document",
        {"id": "888", "mime_type": "application/x-cdr", "filename": "a.cdr"},
    )
    run_tasks(app, tenants["mcs-kochi"].id)
    msg = mcs.get(f"/inbox/{p}")[0]
    assert (
        ("25 MB" in msg["error"]) is big
        and "send it again" in msg["error"]
        and not msg["document"]
        and not msg["saving"]
    )
    assert f"A file from {p} could not be saved" in titles(mcs)


def test_unknown_file_types_are_kept_as_downloads(app, tenants):
    with app.app_context(), tenant_scope(tenants["mcs-kochi"].id):
        for mime, name, ext in (
            ("application/x-cdr", "logo.cdr", "bin"),
            ("text/html", "x.html", "bin"),
            ("image/jpeg", "", "jpg"),
            ("application/octet-stream", "a.pdf", "pdf"),
        ):
            msg = WhatsAppMessage(
                customer_phone="+919800100014", direction="in", kind="document", body="", payload_json={}
            )
            whatsapp.attach(msg, b"data", mime, name)
            assert msg.payload_json["document"].endswith(f".{ext}")
        db.rollback()


# --- failed messages -----------------------------------------------------------------------------------------------


def outgoing(api, phone):
    return [m for m in api.get(f"/inbox/{phone}") if m["direction"] == "out"][-1]


def test_refused_message_is_shown_and_can_be_sent_again(app, mcs, tenants, live):
    p, tenant = "+919800100030", tenants["mcs-kochi"].id
    with app.app_context(), tenant_scope(tenant):
        whatsapp.send(p, "Your order is ready")
        db.commit()
    live["/messages"] = failure(131047)
    run_tasks(app, tenant)
    msg = outgoing(mcs, p)
    assert msg["status"] == "failed" and "24 hours" in msg["error"]
    assert titles(mcs).count(f"WhatsApp message to {p} was not delivered") == 1
    live["/messages"] = httpx.Response(200, json={"messages": [{"id": "wamid.again"}]})
    mcs.post(f"/inbox/messages/{msg['id']}/retry")
    run_tasks(app, tenant)
    msg = outgoing(mcs, p)
    assert (msg["status"], msg["error"]) == ("sent", "")
    assert mcs.post(f"/inbox/messages/{msg['id']}/retry", None, 409)["code"] == "NOT_FAILED"


def test_busy_whatsapp_is_retried_before_giving_up(app, mcs, tenants, live):
    p, tenant = "+919800100031", tenants["mcs-kochi"].id
    with app.app_context(), tenant_scope(tenant):
        msg_id = str(whatsapp.send(p, "Hello").id)
        db.commit()
    live["/messages"] = failure(2, 503)
    run_tasks(app, tenant)
    assert outgoing(mcs, p)["status"] == "queued"
    with app.app_context(), tenant_scope(tenant):
        task = db.scalar(select(BackgroundTask).where(BackgroundTask.payload_json["message_id"].astext == msg_id))
        task.attempts, task.run_at = tasks.MAX_ATTEMPTS, task.created_at  # a worker that died on its last try
        db.commit()
    run_tasks(app, tenant)
    assert outgoing(mcs, p)["status"] == "failed"


def test_delivery_reports(app, anon, mcs, hub, tenants, live):
    p, tenant = "+919800100032", tenants["mcs-kochi"].id
    with app.app_context(), tenant_scope(tenant):
        whatsapp.send(p, "Hello")
        db.commit()
    live["/messages"] = httpx.Response(200, json={"messages": [{"id": "wamid.report"}]})
    run_tasks(app, tenant)
    for given, shown in (("read", "read"), ("delivered", "read")):  # late reports do not go backwards
        hook(anon, {"statuses": [{"id": "wamid.report", "status": given}]})
        assert outgoing(mcs, p)["status"] == shown
    for _ in range(2):
        hook(anon, {"statuses": [{"id": "wamid.report", "status": "failed", "errors": [{"code": 131026}]}]})
    msg = outgoing(mcs, p)
    assert msg["status"] == "failed" and "on WhatsApp" in msg["error"]
    assert titles(mcs).count(f"WhatsApp message to {p} was not delivered") == 1
    hook(anon, {"statuses": [{"id": "wamid.unknown", "status": "failed"}]})
    hub.post(f"/inbox/messages/{msg['id']}/retry", None, 404)


# --- refunds -------------------------------------------------------------------------------------------------------


def test_cancelling_a_paid_job_reminds_about_the_refund(mcs, new_job):
    paid, unpaid = new_job(), new_job(advance_paid=0)
    for j in (paid, unpaid):
        mcs.post(f"/jobs/{j['id']}/move", {"status": "cancelled"})
    due = [
        n for n in mcs.get("/notifications") if n["kind"] == "refund_due" and n["job_id"] in (paid["id"], unpaid["id"])
    ]
    assert [n["job_id"] for n in due] == [paid["id"]] and "₹3,000.00" in due[0]["body"]


# --- the bot asks for help -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("n, opening", [(1, "hi"), (2, "star flex")])
def test_bot_calls_a_person_after_two_misses(mcs, n, opening):
    p = f"+91980010004{n}"
    say(mcs, p, opening)
    first = say(mcs, p, "ennikku ariyilla")
    assert "did not understand" not in first[-1]["body"]
    assert "did not understand" in say(mcs, p, "???")[-1]["body"]
    assert next(s for s in mcs.get("/inbox") if s["phone"] == p)["state"] == "human"
    assert "Welcome" in say(mcs, p, "menu")[-1]["body"]


def test_only_one_item_is_not_a_question(mcs):
    assert "How many" in say(mcs, "+919800100044", "mugs please")[-1]["body"]


def test_a_good_answer_clears_the_misses(mcs):
    p = "+919800100043"
    for text in ("star flex", "hmm", "6 x 4 feet", "hmm"):
        thread = say(mcs, p, text)
    assert "How many" in thread[-1]["body"]


# --- demo ----------------------------------------------------------------------------------------------------------


def test_demo_links_follow_the_address_in_use(app, mcs, new_job, monkeypatch):
    j = new_job()
    link = mcs.post(f"/jobs/{j['id']}/payment-link", None, 201)["link"]
    assert link.startswith("http://localhost:5173/pay/")
    monkeypatch.setitem(app.config, "SC", dataclasses.replace(app.config["SC"], public_base_url="auto"))
    demo, client = "https://demo.trycloudflare.com", app.test_client()
    client.post(
        "/api/auth/login", base_url=demo, headers=H, json={"email": "owner@mcskochi.in", "password": "Demo@1234"}
    )
    job = client.get(f"/api/jobs/{j['id']}", base_url=demo).get_json()["data"]
    assert job["payments"][0]["link"].startswith(f"{demo}/pay/")
    assert mcs.get("/enquiry-link")["url"].startswith("http://localhost/order/")
    with pytest.raises(RuntimeError):
        load_config(public_base_url="auto", integration_mode="live")


def test_demo_has_sample_chats_and_estimates(mcs):
    names = {s["name"]: s["state"] for s in mcs.get("/inbox")}
    assert names["Biju Varma"] == "quoted" and names["Sr. Annie, Little Flower School"] == "human"
    photo = next(m for m in mcs.get("/inbox/+919847012003") if m["document"])
    assert mcs.client.get(photo["document"]).data.startswith(b"\x89PNG")
    assert any(len(q["lines"]) == 2 for q in mcs.get("/quotes"))
