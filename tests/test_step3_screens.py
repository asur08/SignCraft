"""Warnings before sending, one pickup message, approval recorded by staff, search."""

import io

from PIL import Image

JOB = {"customer_name": "Screen Person", "title": "Door plate", "category": "uv_gifts", "total_amount": 700}


def messages(api, phone):
    return [m for m in api.get(f"/inbox/%2B91{phone}") if "ready for pickup" in m["body"]]


def test_pickup_message_is_previewed_and_sent_once(mcs):
    job = mcs.post("/jobs", {**JOB, "phone": "9833700001"}, 201)
    preview = mcs.get(f"/jobs/{job['id']}/ready-message")
    assert preview["send"] and "₹700.00" in preview["text"]
    move = lambda to, **kw: mcs.post(f"/jobs/{job['id']}/move", {"status": to, **kw})
    move("ready_pickup", notify=False)
    assert not messages(mcs, "9833700001")
    for _ in range(2):
        move("designing")
        move("ready_pickup")
    assert len(messages(mcs, "9833700001")) == 1
    assert mcs.get(f"/jobs/{job['id']}")["ready_sent_at"]


def test_staff_can_record_a_phone_approval(mcs):
    job = mcs.post("/jobs", {**JOB, "phone": "9833700002"}, 201)
    mcs.post(f"/jobs/{job['id']}/artwork/approve", {"how": "phone"}, 409)  # nothing to approve yet
    png = io.BytesIO()
    Image.new("RGB", (60, 40), "white").save(png, "PNG")
    mcs.form(f"/jobs/{job['id']}/artwork", {"file": (io.BytesIO(png.getvalue()), "a.png")})
    out = mcs.post(f"/jobs/{job['id']}/artwork/approve", {"how": "phone", "note": "Spoke to the owner"})
    assert out["status"] == "approved_production" and out["artwork"]["status"] == "approved"
    assert out["artwork"]["approved_by"] and out["artwork"]["approved_note"] == "By phone. Spoke to the owner"


def test_search_finds_delivered_jobs_by_name_phone_and_number(mcs, hub):
    job = mcs.post("/jobs", {**JOB, "phone": "9833700003", "customer_name": "Zacharia Findme"}, 201)
    mcs.post(f"/jobs/{job['id']}/move", {"status": "delivered", "settlement": {"mode": "cash"}})
    for words in ("findme", "98337 00003", job["number"]):
        assert job["id"] in [j["id"] for j in mcs.get(f"/jobs?search={words}")]
    assert not hub.get("/jobs?search=findme")
    assert job["id"] not in [j["id"] for j in mcs.get("/jobs?search=%25%25")]
