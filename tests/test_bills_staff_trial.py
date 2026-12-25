"""Step 1 of the plan: bills that fit each kind of shop, staff logins that can be switched off, and a trial that ends."""

import re
from datetime import timedelta

import pymupdf
from sqlalchemy import select

from tests.conftest import Api

PASSWORD = "long-enough-1"
SLABS = {"Std": [{"min": 1, "max": None, "rate": "1180"}]}


def shop(app, email, **settings):
    """A brand-new shop from signup, so each test owns its numbering and settings."""
    api = Api(app.test_client())
    api.post("/auth/signup", {"business": email.split("@")[0], "email": email, "password": PASSWORD}, 201)
    if settings:
        api.call("put", "/settings", 200, settings)
    return api


def sign_in(app, email, password=PASSWORD, status=200):
    api = Api(app.test_client())
    api.call("post", "/auth/login", status, {"email": email, "password": password})
    return api


def pdf_text(api, url):
    doc = pymupdf.open(stream=api.client.get(url).data, filetype="pdf")
    return " ".join("".join(page.get_text() for page in doc).split())


def deliver(api, job):
    return api.post(f"/jobs/{job['id']}/move", {"status": "delivered", "settlement": {"mode": "cash"}})


def job(api, phone, total="1180", **kw):
    return api.post(
        "/jobs",
        {
            "customer_name": "Biju",
            "phone": phone,
            "title": "Shop board",
            "category": "trophies_mementos",
            "total_amount": total,
            **kw,
        },
        201,
    )


def tenant_row(app, email, **changes):
    from app.db import db, system_scope
    from app.models import Tenant

    with app.app_context(), system_scope():
        t = db.scalar(select(Tenant).where(Tenant.email == email))
        for key, value in changes.items():
            setattr(t, key, value)
        db.commit()
        db.remove()


def test_shop_without_gstin_gets_a_plain_bill_with_yearly_numbers(app, monkeypatch):
    api = shop(app, "small@bills.example")
    first, second = deliver(api, job(api, "9895100001")), deliver(api, job(api, "9895100002"))
    assert re.fullmatch(r"INV/\d{4}-\d{2}/0001", first["invoice_number"])
    assert second["invoice_number"].endswith("/0002")
    text = pdf_text(api, first["invoice"])
    assert "Bill" in text and "₹1,180.00" in text
    for word in ("Tax invoice", "Bill of supply", "CGST", "IGST", "Place of supply"):
        assert word not in text
    from app.services import gst

    monkeypatch.setattr(gst, "financial_year", lambda now=None: "2099-00")  # April: a new year starts again at 1
    assert deliver(api, job(api, "9895100003"))["invoice_number"] == "INV/2099-00/0001"


def test_composition_shop_gets_bill_of_supply_without_gst(app):
    api = shop(app, "compo@bills.example", gstin="32ABCDE1234F1Z5", gst_composition=True)
    assert api.get("/auth/me")["tenant"]["charges_gst"] is False
    item = api.post(
        "/rate-card",
        {
            "name": "Board",
            "category": "trophies_mementos",
            "pricing_type": "tiered_unit",
            "gst_percent": 18,
            "hsn_code": "4911",
            "tiers": SLABS,
        },
        201,
    )
    q = api.post(
        "/quotes",
        {"customer_name": "Biju", "phone": "9895100011", "lines": [{"item_id": item["id"], "quantity": 1}]},
        201,
    )
    assert q["gst"] == "0.00" and q["total"] == "1180.00"
    j = deliver(api, api.post(f"/quotes/{q['id']}/convert", {"advance": False}, 201)["job"])
    text = pdf_text(api, j["invoice"])
    assert "Bill of supply" in text and "Composition taxable person" in text and "4911" in text
    assert "CGST" not in text and "IGST" not in text


def test_regular_shop_tax_invoice_has_hsn_place_and_right_tax(app):
    api = shop(app, "regular@bills.example", gstin="32ABCDE1234F1Z5")
    item = api.post(
        "/rate-card",
        {
            "name": "Board",
            "category": "trophies_mementos",
            "pricing_type": "tiered_unit",
            "gst_percent": 18,
            "hsn_code": "4911",
            "tiers": SLABS,
        },
        201,
    )
    assert item["hsn_code"] == "4911"
    q = api.post(
        "/quotes",
        {"customer_name": "Ravi", "phone": "9895100021", "lines": [{"item_id": item["id"], "quantity": 2}]},
        201,
    )
    customer = api.call(
        "patch",
        f"/customers/{q['customer']['id']}",
        200,
        {"name": "Ravi", "state_code": "29", "address": "MG Road, Bengaluru"},
    )
    assert customer["state_code"] == "29"
    j = deliver(api, api.post(f"/quotes/{q['id']}/convert", {"advance": False}, 201)["job"])
    text = pdf_text(api, j["invoice"])
    for part in (
        "Tax invoice",
        "HSN/SAC",
        "4911",
        "Place of supply: Karnataka (29)",
        "IGST 18%",
        "MG Road, Bengaluru",
        "reverse charge: No",
    ):
        assert part in text, part
    assert "CGST" not in text
    local = deliver(api, job(api, "9895100022", gst_percent=18, hsn_code="998912"))
    text = pdf_text(api, local["invoice"])
    assert "Place of supply: Kerala (32)" in text and "CGST 9%" in text and "SGST 9%" in text and "998912" in text


def test_bad_codes_are_refused(app):
    api = shop(app, "codes@bills.example", gstin="32ABCDE1234F1Z5")
    base = {
        "name": "Board",
        "category": "trophies_mementos",
        "pricing_type": "tiered_unit",
        "gst_percent": 18,
        "tiers": SLABS,
    }
    for bad in ("49", "49A1", "4911123"):
        api.post("/rate-card", {**base, "hsn_code": bad}, 400)
    api.post(
        "/jobs",
        {
            "customer_name": "B",
            "phone": "9895100031",
            "title": "x",
            "category": "trophies_mementos",
            "total_amount": "100",
            "hsn_code": "abcd",
        },
        400,
    )
    c = job(api, "9895100032")["customer"]
    api.call("patch", f"/customers/{c['id']}", 400, {"name": "B", "state_code": "99"})


def test_owner_switches_staff_off_and_on_and_sets_a_password(app):
    owner = shop(app, "owner@staff.example")
    owner.post("/users", {"name": "Op", "email": "op@staff.example", "role": "designer", "password": PASSWORD}, 201)
    op = sign_in(app, "op@staff.example")
    op_id = next(u["id"] for u in owner.get("/users") if u["email"] == "op@staff.example")
    me = next(u for u in owner.get("/users") if u["you"])

    off = owner.call("patch", f"/users/{op_id}", 200, {"active": False})
    assert off["active"] is False
    op.get("/auth/me", 401)  # logged out at once
    sign_in(app, "op@staff.example", status=403)
    sign_in(app, "op@staff.example", "wrong-password", status=401)  # a wrong password says nothing more

    owner.call("patch", f"/users/{op_id}", 200, {"active": True, "password": "brand-new-pass", "role": "counter_staff"})
    sign_in(app, "op@staff.example", status=401)
    op = sign_in(app, "op@staff.example", "brand-new-pass")
    assert op.get("/auth/me")["user"]["role"] == "counter_staff"

    owner.call("patch", f"/users/{me['id']}", 400, {"active": False})
    owner.call("patch", f"/users/{op_id}", 400, {"active": "no"})
    op.call("patch", f"/users/{me['id']}", 403, {"active": False})
    other = shop(app, "other@staff.example")
    other.call("patch", f"/users/{op_id}", 404, {"active": False})  # another shop cannot reach this login


def test_changing_your_password_logs_out_other_devices(app):
    phone = shop(app, "pw@staff.example")
    laptop = sign_in(app, "pw@staff.example")
    phone.post("/auth/password", {"current_password": "nope-nope-nope", "new_password": "another-pass-1"}, 400)
    phone.post("/auth/password", {"current_password": PASSWORD, "new_password": "short"}, 400)
    phone.post("/auth/password", {"current_password": PASSWORD, "new_password": "another-pass-1"})
    assert phone.get("/auth/me")["user"]["email"] == "pw@staff.example"
    laptop.get("/auth/me", 401)
    sign_in(app, "pw@staff.example", status=401)
    sign_in(app, "pw@staff.example", "another-pass-1")


def test_trial_ends_and_then_only_reading_and_billing_work(app):
    from app.models import utcnow

    api = shop(app, "trial@bills.example")
    tenant = api.get("/auth/me")["tenant"]
    assert tenant["trial_ends_at"] and tenant["trial_over"] is False
    job(api, "9895100041")
    tenant_row(app, "trial@bills.example", trial_ends_at=utcnow() - timedelta(minutes=1))
    assert api.get("/auth/me")["tenant"]["trial_over"] is True
    r = api.post(
        "/jobs",
        {
            "customer_name": "B",
            "phone": "9895100042",
            "title": "x",
            "category": "trophies_mementos",
            "total_amount": "100",
        },
        402,
    )
    assert r["code"] == "TRIAL_ENDED"
    assert len(api.get("/jobs")) == 1
    api.post("/auth/password", {"current_password": PASSWORD, "new_password": "another-pass-1"})
    tenant_row(app, "trial@bills.example", trial_ends_at=None)  # no end date: demo and pilot shops
    job(api, "9895100043")


def test_seeded_trial_shop_has_no_end_date(hub):
    assert hub.get("/auth/me")["tenant"]["trial_over"] is False
