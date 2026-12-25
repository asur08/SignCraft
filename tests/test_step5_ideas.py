"""Customer corrections on the proof, the order page, one-tap messages, the Today list, order again."""

import io
import json

import pytest
from PIL import Image

from tests.conftest import login

JOB = {"customer_name": "Step Five", "title": "Medal plates", "category": "trophies_mementos", "total_amount": 1500}
PLATE = b"""<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 100 50">
<text x="5" y="20" font-size="8">{{name}}</text><text x="5" y="40" font-size="5">{{rank}}</text></svg>"""
ROWS = [
    {"name": "Anjali Menon", "rank": "First", "phone": "secret"},
    {"name": "Biju Varghes", "rank": "Second", "phone": "x"},
]


@pytest.fixture
def plates(mcs):
    def make(phone):
        job = mcs.post("/jobs", {**JOB, "phone": phone, "quantity": 2}, 201)
        out = mcs.form(
            "/bulk/merge",
            {
                "template": (io.BytesIO(PLATE), "medal.svg"),
                "rows": json.dumps(ROWS),
                "job_id": job["id"],
                "laser": "1",
                "min_pt": "7",
            },
        )
        return job, out["artwork"]

    return make


def token(art):
    return art["proof_link"].rsplit("/", 1)[1]


def test_customer_corrects_a_name_and_approves(anon, mcs, plates):
    job, art = plates("9833900001")
    t = token(art)
    page = anon.get(f"/public/proof/{t}")
    assert page["names"][1] == {"name": "Biju Varghes", "rank": "Second"} and "secret" not in json.dumps(page)

    fix = {"i": 1, "values": {"name": "Biju Varghese"}}
    r = anon.client.post(f"/api/public/proof/{t}/plate", json=fix, headers={"X-Requested-With": "signcraft"})
    assert r.status_code == 200 and r.mimetype == "image/jpeg"
    Image.open(io.BytesIO(r.data)).load()
    assert anon.get(f"/public/proof/{t}")["names"][1]["name"] == "Biju Varghes"  # looking saves nothing

    for bad in (
        [{"i": 9, "values": {"name": "X"}}],
        [{"i": 0, "values": {"name": " "}}],
        [{"i": True, "values": {}}],
        "x",
    ):
        anon.post(f"/public/proof/{t}/approve", {"acknowledged": True, "fixes": bad}, 400)
    done = anon.post(f"/public/proof/{t}/approve", {"acknowledged": True, "fixes": [fix]})
    assert done["status"] == "approved" and done["token"] != t

    full = mcs.get(f"/jobs/{job['id']}")
    new, old = full["versions"]
    assert (full["status"], new["status"], new["version"]) == ("approved_production", "approved", 2)
    assert old["status"] == "changes_requested" and "Biju Varghes to Biju Varghese" in old["feedback"]
    assert mcs.get(f"/jobs/{job['id']}/design")["rows"][1]["name"] == "Biju Varghese"
    note = next(n for n in mcs.get("/notifications") if n["job_id"] == job["id"] and n["kind"] == "approved")
    assert "Biju Varghese" in note["body"]
    assert anon.get(f"/public/proof/{t}")["next"] == done["token"]
    anon.post(f"/public/proof/{t}/approve", {"acknowledged": True, "fixes": [fix]}, 409)
    r = anon.client.post(f"/api/public/proof/{t}/plate", json=fix, headers={"X-Requested-With": "signcraft"})
    assert r.status_code == 409
    # The proof link was not sent again: the customer was already on the page.
    assert sum("/proof/" in m["body"] for m in mcs.get("/inbox/%2B919833900001")) == 1


def test_untouched_names_make_no_new_version(anon, mcs, plates):
    job, art = plates("9833900002")
    same = [{"i": 0, "values": {"name": "Anjali Menon"}}]
    assert anon.post(f"/public/proof/{token(art)}/approve", {"acknowledged": True, "fixes": same})["token"] == token(
        art
    )
    assert len(mcs.get(f"/jobs/{job['id']}")["versions"]) == 1


def test_plain_artwork_has_no_names(anon, mcs):
    job = mcs.post("/jobs", {**JOB, "phone": "9833900003"}, 201)
    png = io.BytesIO()
    Image.new("RGB", (60, 40), "white").save(png, "PNG")
    art = mcs.form(f"/jobs/{job['id']}/artwork", {"file": (io.BytesIO(png.getvalue()), "a.png")})
    assert anon.get(f"/public/proof/{token(art)}")["names"] == []
    mcs.get(f"/jobs/{job['id']}/design", 404)


def test_order_page_follows_the_job_and_takes_the_balance(anon, mcs):
    job = mcs.post("/jobs", {**JOB, "phone": "9833900004", "advance_paid": 500, "payment_mode": "cash"}, 201)
    t = job["track_link"].rsplit("/", 1)[1]
    page = anon.get(f"/public/track/{t}")
    assert page["job"]["status"] == "new" and page["money"]["balance"] == "1000.00" and page["proof"] is None
    assert "9833900004" not in json.dumps(page) and "Step Five" not in json.dumps(page)
    first, again = anon.post(f"/public/track/{t}/pay"), anon.post(f"/public/track/{t}/pay")
    assert "/pay/" in first["link"] and first == again
    mcs.post(f"/jobs/{job['id']}/payments", {"amount": 1000, "mode": "cash"}, 201)
    anon.post(f"/public/track/{t}/pay", {}, 409)
    mcs.post(f"/jobs/{job['id']}/invoice")
    bill = anon.get(f"/public/track/{t}")["bill"]
    assert anon.client.get(bill[bill.index("/api/") :]).data.startswith(b"%PDF")
    anon.get("/public/track/wrong", 404)


def test_cancelled_order_shows_no_money(anon, mcs):
    job = mcs.post("/jobs", {**JOB, "phone": "9833900005"}, 201)
    mcs.post(f"/jobs/{job['id']}/move", {"status": "cancelled"})
    page = anon.get(f"/public/track/{job['track_link'].rsplit('/', 1)[1]}")
    assert page["job"]["status"] == "cancelled" and page["money"] is None and page["proof"] is None


def test_one_tap_messages_show_their_words_first(mcs):
    job = mcs.post("/jobs", {**JOB, "phone": "9833900006"}, 201)
    path, chat = f"/jobs/{job['id']}/message", "/inbox/%2B919833900006"
    before = len(mcs.get(chat)) if any(c["phone"].endswith("9833900006") for c in mcs.get("/inbox")) else 0
    assert "₹1,500.00" in mcs.get(f"{path}/payment")["text"]
    assert not [p for p in mcs.get(f"/jobs/{job['id']}")["payments"]]  # looking makes no payment link
    mcs.get(f"{path}/bill", 409)
    mcs.get(f"{path}/proof", 409)
    mcs.get(f"{path}/nonsense", 400)
    for kind in ("payment", "late", "track"):
        mcs.post(f"{path}/{kind}")
    sent = [m["body"] for m in mcs.get(chat)][before:]
    assert len(sent) == 3 and "/pay/" in sent[0] and "little longer" in sent[1] and "/track/" in sent[2]
    mcs.post(f"/jobs/{job['id']}/invoice")
    mcs.post(f"{path}/bill")
    assert mcs.get(chat)[-1]["document"]


def test_today_list(app, mcs):
    job = mcs.post("/jobs", {**JOB, "phone": "9833900007"}, 201)
    mcs.post(f"/jobs/{job['id']}/move", {"status": "ready_pickup"})
    find = lambda: next((r for r in mcs.get("/reports/today")["todo"] if r["id"] == job["id"]), None)
    row = find()
    assert (row["kind"], row["amount"], row["phone"], row["reminded_at"]) == (
        "payment",
        "1500.00",
        "+919833900007",
        None,
    )
    mcs.post(f"/jobs/{job['id']}/message/payment")
    assert find()["reminded_at"]
    mcs.post(f"/jobs/{job['id']}/payments", {"amount": 1500, "mode": "cash"}, 201)
    assert find() is None
    late = mcs.post("/jobs", {**JOB, "phone": "9833900008", "due_at": "2026-01-02T10:00:00+05:30"}, 201)
    assert any(r["id"] == late["id"] and r["kind"] == "late" for r in mcs.get("/reports/today")["todo"])
    login(app, "operator@mcskochi.in").get("/reports/today", 403)


def test_order_again_copies_the_work_not_the_money(mcs, plates):
    old, _ = plates("9833900009")
    mcs.post(f"/jobs/{old['id']}/invoice")
    new = mcs.post("/jobs", {**JOB, "phone": "9833900009", "copy_of": old["id"]}, 201)
    assert (new["paid"], new["balance"], new["status"], new["invoice_number"]) == ("0.00", "1500.00", "new", None)
    assert new["gst"] == old["gst"] and new["artwork"] is None
    design = mcs.get(f"/jobs/{old['id']}/design")
    assert design["name"] == "medal.svg" and len(design["rows"]) == 2 and design["options"]["min_pt"] == 7
    assert mcs.client.get(design["file"]).data == PLATE


def test_order_again_keeps_the_last_design_file_and_a_quoted_bill(mcs):
    item = next(i for i in mcs.get("/rate-card") if i["name"] == "Normal Flex")
    lines = [{"item_id": item["id"], "width": 10, "height": 4, "unit": "feet", "quantity": 1}]
    q = mcs.post("/quotes", {"customer_name": "R", "phone": "9833900010", "lines": lines}, 201)
    job = mcs.post(f"/quotes/{q['id']}/convert", {"advance": "none"}, 201)["job"]
    png = io.BytesIO()
    Image.new("RGB", (60, 40), "white").save(png, "PNG")
    mcs.form(f"/jobs/{job['id']}/artwork", {"file": (io.BytesIO(png.getvalue()), "a.png")})
    body = {
        "customer_name": "R",
        "phone": "9833900010",
        "title": job["title"],
        "category": job["category"],
        "total_amount": job["total"],
        "copy_of": job["id"],
    }
    new = mcs.post("/jobs", body, 201)
    assert "Last design" in new["files"][0]["name"] and new["gst"] == job["gst"]
    assert mcs.post(f"/jobs/{new['id']}/invoice")["invoice_number"]
