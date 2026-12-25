"""Who sees what, alerts per person, shared phones, lists that go on, logo, reset links, installable app."""

import io

import pytest
from PIL import Image
from sqlalchemy import select

from tests.conftest import login

JOB = {"title": "Brass plate", "category": "trophies_mementos", "total_amount": 700}


def job_for(api, phone, **kw):
    return api.post("/jobs", {**JOB, "customer_name": "Step Four", "phone": phone, **kw}, 201)


def png(color="red", size=(80, 40)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return io.BytesIO(out.getvalue())


def test_machine_staff_see_work_not_money(app, mcs):
    job = job_for(mcs, "9833800001")
    op = login(app, "operator@mcskochi.in")
    for path in ("/inbox", "/quotes", "/outbox", "/rate-card", "/customers", "/reports/today", "/enquiries"):
        op.get(path, 403)
    op.get(f"/jobs/{job['id']}/ready-message", 403)
    seen = op.get(f"/jobs/{job['id']}")
    assert not {"total", "balance", "track_link", "invoice"} & set(seen) and "phone" not in seen["customer"]
    assert "phone" not in next(j for j in op.get("/jobs") if j["id"] == job["id"])["customer"]

    mcs.post(f"/jobs/{job['id']}/move", {"status": "approved_production", "machine": "laser"})
    before = len(mcs.get("/inbox/%2B919833800001"))
    op.post(f"/jobs/{job['id']}/move", {"status": "ready_pickup"})
    assert len(mcs.get("/inbox/%2B919833800001")) == before  # counter staff tell the customer
    note = next(n for n in mcs.get("/notifications") if n["job_id"] == job["id"] and n["kind"] == "finished")
    assert "finished" in note["title"]
    assert note["id"] not in [n["id"] for n in op.get("/notifications")]
    assert mcs.post(f"/jobs/{job['id']}/ready-message")["ready_sent_at"]
    mcs.post(f"/jobs/{job['id']}/ready-message", {}, 409)
    assert "ready for pickup" in mcs.get("/inbox/%2B919833800001")[-1]["body"]


def test_designer_cannot_change_a_price(app, mcs):
    job = job_for(mcs, "9833800002")
    designer = login(app, "designer@mcskochi.in")
    designer.call("patch", f"/jobs/{job['id']}", 403, {"total_amount": 1})
    designer.call("patch", f"/jobs/{job['id']}", 200, {"specifications": "Matt finish"})


def test_each_person_has_their_own_read_marks(app, mcs):
    from app.db import db, tenant_scope
    from app.models import Notification, Tenant

    with app.app_context():
        shop = db.scalar(select(Tenant).where(Tenant.slug == "mcs-kochi"))
        with tenant_scope(shop.id):
            db.add_all([Notification(kind="test", title="One"), Notification(kind="test", title="Two")])
            db.commit()
        db.remove()
    counter = login(app, "counter@mcskochi.in")
    one, two = (next(n for n in mcs.get("/notifications") if n["title"] == t) for t in ("One", "Two"))
    mcs.post("/notifications/read", {"id": one["id"]})
    read = lambda api: {n["title"]: n["read"] for n in api.get("/notifications")}
    assert read(mcs)["One"] and not read(mcs)["Two"] and not read(counter)["One"]
    mcs.post("/notifications/read")
    assert read(mcs)["Two"] and not read(counter)["Two"]


def test_two_people_on_one_phone(mcs):
    assert mcs.get("/customers/lookup?phone=9833800003") is None
    job_for(mcs, "9833800003", customer_name="Anil")
    assert mcs.get("/customers/lookup?phone=98338%2000003")["name"] == "Anil"
    job = job_for(mcs, "9833800003", customer_name="Sunitha")
    assert (job["customer"]["name"], job["contact_name"]) == ("Anil", "Sunitha")
    assert job_for(mcs, "9833800003", customer_name="anil ")["contact_name"] == ""
    assert "Hi Sunitha" in mcs.get(f"/jobs/{job['id']}/message/track")["text"]
    assert job["id"] in [j["id"] for j in mcs.get("/jobs?search=sunitha")]


def test_lists_go_on_past_the_first_page(hub):
    ids = []
    for i in range(52):
        job = job_for(hub, f"98338{10000 + i}", customer_name=f"Paged {i}", total_amount=0)
        ids.append(job["id"])
    first, second = hub.get("/customers?search=paged"), hub.get("/customers?search=paged&page=2")
    assert len(first) == 50 and len(second) == 2 and not {c["id"] for c in first} & {c["id"] for c in second}
    hub.call("patch", f"/jobs/{ids[0]}", 200, {"total_amount": 100})
    hub.post(f"/jobs/{ids[0]}/move", {"status": "delivered", "settlement": {"mode": "cash"}})
    assert ids[0] in [j["id"] for j in hub.get("/jobs?list=delivered")]
    assert hub.get("/jobs?list=delivered&page=9") == [] and hub.get("/jobs?list=delivered&page=x")


def test_logo_shows_on_customer_pages_and_bills(anon, mcs):
    out = mcs.form("/settings/logo", {"file": (png(), "logo.png")})
    url = out["logo"]
    assert url.startswith("/api/public/logo/mcs-kochi")
    r = anon.client.get(url)
    assert r.status_code == 200 and r.mimetype == "image/png"
    job = job_for(mcs, "9833800004")
    bill = mcs.client.get(mcs.post(f"/jobs/{job['id']}/invoice")["invoice"]).data
    import fitz

    assert fitz.open(stream=bill)[0].get_images()
    assert mcs.call("delete", "/settings/logo")["logo"] == ""
    assert anon.client.get("/api/public/logo/mcs-kochi").status_code == 404
    mcs.form("/settings/logo", {"file": (io.BytesIO(b"junk"), "logo.png")}, 400)


def test_iphone_photo_becomes_a_jpeg(mcs):
    pillow_heif = pytest.importorskip("pillow_heif")
    heic = io.BytesIO()
    pillow_heif.from_pillow(Image.new("RGB", (120, 90), "green")).save(heic, format="HEIF")
    job = job_for(mcs, "9833800005")
    art = mcs.form(f"/jobs/{job['id']}/artwork", {"file": (io.BytesIO(heic.getvalue()), "IMG_1.HEIC")})
    assert art["source"].endswith(".jpg") and art["pages"] == 1
    mcs.form(f"/jobs/{job['id']}/artwork", {"file": (io.BytesIO(b"junk"), "IMG_2.heic")}, 400)


def test_reset_link_works_once(app, anon):
    from app.admin import login_link
    from app.db import db, system_scope
    from app.models import User

    who = select(User).where(User.email == "designer@mcskochi.in")
    with app.app_context(), system_scope():
        before = db.scalar(who).password_hash
        token = login_link("designer@mcskochi.in").split("/reset/")[1]
        db.remove()
    old = login(app, "designer@mcskochi.in")
    assert anon.get(f"/auth/reset/{token}")["name"]
    anon.post(f"/auth/reset/{token}", {"password": "short"}, 400)
    anon.post(f"/auth/reset/{token}", {"password": "a-longer-password"})
    anon.post(f"/auth/reset/{token}", {"password": "a-longer-password"}, 404)
    anon.get("/auth/reset/nonsense", 404)
    old.get("/jobs", 401)  # every open session ends
    anon.post("/auth/login", {"email": "designer@mcskochi.in", "password": "a-longer-password"})
    with app.app_context(), system_scope():
        db.scalar(who).password_hash = before
        db.commit()
        db.remove()


def test_app_can_be_installed(tmp_path):
    from flask import Flask
    from types import SimpleNamespace

    from app.web import register_web

    for name in ("index.html", "sw.js", "manifest.webmanifest"):
        (tmp_path / name).write_text(name)
    site = Flask("site")
    site.config["SC"] = SimpleNamespace(web_dir=tmp_path)
    register_web(site)
    client = site.test_client()
    assert client.get("/sw.js").data == b"sw.js" and "javascript" in client.get("/sw.js").mimetype
    assert "sandbox" not in client.get("/sw.js").headers["Content-Security-Policy"]
    assert client.get("/manifest.webmanifest").data == b"manifest.webmanifest"
    assert client.get("/track/abc").data == b"index.html"
    assert client.post("/share").status_code == 303
