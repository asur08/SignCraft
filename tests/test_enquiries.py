"""The shop's shareable order form: customers send a request, staff check it and turn it into an estimate."""

import io
from datetime import timedelta

import pytest

from app.models import utcnow

from tests.conftest import Api, login
from tests.test_bills_staff_trial import shop, tenant_row

FORM = "/public/enquiry/mcs-kochi"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def items(anon, path=FORM):
    return {i["name"]: i for i in anon.get(path)["items"]}


def send(anon, status=201, path=FORM, **fields):
    data = {"name": "Anitha", "phone": "9895200001", "quantity": "1", **fields}
    return anon.form(path, data, status)


def new_enquiries(api):
    return {e["phone"]: e for e in api.get("/enquiries")}


def test_form_lists_the_shops_items_without_prices(anon):
    page = anon.get(FORM)
    assert page["accepting"] is True and page["tenant"]["name"]
    by_name = {i["name"]: i for i in page["items"]}
    assert by_name["Star Flex"]["kind"] == "area"
    assert by_name["Acrylic Star Trophy"]["kind"] == "size" and by_name["Acrylic Star Trophy"]["sizes"]
    assert by_name["3D LED ACP Signboard"]["kind"] == "custom"
    assert all(set(i) == {"id", "category", "name", "kind", "sizes"} for i in page["items"])  # no rates leak
    anon.get("/public/enquiry/no-such-shop", 404)


def test_enquiry_lands_on_the_board_with_its_file(anon, mcs):
    flex = items(anon)["Star Flex"]
    send(
        anon,
        phone="9895200010",
        item_id=flex["id"],
        width="10",
        height="4",
        unit="feet",
        quantity="2",
        due_at="2099-01-10T11:30:00Z",
        notes="Shop name in red",
        attachment=(io.BytesIO(PNG), "logo.png"),
    )
    e = new_enquiries(mcs)["+919895200010"]
    assert e["summary"] == "Star Flex, 10 x 4 feet, 2 pcs"
    assert e["category"] == "flex_signage" and e["notes"] == "Shop name in red" and e["due_at"].startswith("2099-01-10")
    assert mcs.client.get(e["attachment"]).data == PNG
    titles = [n["title"] for n in mcs.get("/notifications")]
    assert "New online enquiry from Anitha" in titles


@pytest.mark.parametrize(
    "fields, message",
    [
        ({"name": ""}, "Enter your name."),
        ({"phone": "123"}, "valid WhatsApp number"),
        ({"category": "flex_signage"}, "Tell us a little"),
        ({}, "Choose what you need."),
        ({"category": "cakes", "notes": "x"}, "Choose what you need."),
        ({"category": "flex_signage", "notes": "x", "due_at": "2020-01-01T10:00:00Z"}, "already passed"),
        ({"category": "flex_signage", "notes": "x", "quantity": "0"}, "Quantity"),
    ],
)
def test_form_checks_what_the_customer_typed(anon, fields, message):
    out = send(anon, 400, **{"phone": "9895200020", **fields})
    assert message in out["error"]


def test_size_and_unit_must_come_from_the_item(anon):
    named = items(anon)
    trophy, flex = named["Acrylic Star Trophy"], named["Star Flex"]
    assert "size from the list" in send(anon, 400, phone="9895200021", item_id=trophy["id"], size="99-inch")["error"]
    assert (
        "feet, inches"
        in send(anon, 400, phone="9895200021", item_id=flex["id"], width="2", height="3", unit="yards")["error"]
    )
    send(anon, phone="9895200021", item_id=trophy["id"], size=trophy["sizes"][0], quantity="12")


def test_bots_that_fill_the_hidden_field_are_ignored(anon, mcs):
    send(anon, phone="9895200030", category="uv_gifts", notes="spam", website="http://spam.example")
    assert "+919895200030" not in new_enquiries(mcs)


def test_one_number_cannot_flood_the_shop(anon, monkeypatch):
    from app.services import enquiries

    for _ in range(enquiries.PER_PHONE_PER_HOUR):
        send(anon, phone="9895200040", category="uv_gifts", notes="mug")
    assert send(anon, 429, phone="9895200040", category="uv_gifts", notes="mug")["code"] == "TOO_MANY"
    monkeypatch.setattr(enquiries, "PER_SHOP_PER_DAY", 1)
    assert "very busy" in send(anon, 429, phone="9895200041", category="uv_gifts", notes="mug")["error"]


def test_shop_past_its_trial_does_not_take_enquiries(app, anon):
    owner = shop(app, "expired@orders.example")
    path = f"/public/enquiry/{owner.get('/auth/me')['tenant']['slug']}"
    tenant_row(app, "expired@orders.example", trial_ends_at=utcnow() - timedelta(days=1))
    assert anon.get(path)["accepting"] is False
    assert send(anon, 409, path=path, category="uv_gifts", notes="mug")["code"] == "NOT_ACCEPTING"


def test_another_shops_item_is_refused(anon):
    mcs_item = items(anon)["Star Flex"]
    send(anon, 404, path="/public/enquiry/kochi-print-hub", phone="9895200050", item_id=mcs_item["id"])


def test_switched_off_item_is_refused(anon, mcs):
    item = mcs.post(
        "/rate-card",
        {"category": "uv_gifts", "name": "Old keychain", "pricing_type": "custom_quote", "is_active": False},
        201,
    )
    assert "not available" in send(anon, 400, phone="9895200051", item_id=item["id"])["error"]


def test_staff_turn_an_enquiry_into_a_draft_estimate_then_send_it(app, anon, mcs):
    flex = items(anon)["Star Flex"]
    send(anon, name="Biju", phone="9895200060", item_id=flex["id"], width="10", height="4", quantity="1")
    e = new_enquiries(mcs)["+919895200060"]
    out = mcs.post(f"/enquiries/{e['id']}/quote", {}, 201)
    quote = out["quote"]
    assert out["enquiry"]["status"] == "quoted" and out["enquiry"]["quote_id"] == quote["id"]
    assert quote["status"] == "draft" and quote["source"] == "enquiry_form" and quote["customer"]["name"] == "Biju"
    assert float(quote["total"]) > 0 and "10 × 4 feet" in quote["lines"][0]["detail"]
    assert "+919895200060" not in new_enquiries(mcs)  # off the board once quoted
    assert mcs.post(f"/enquiries/{e['id']}/quote", {}, 409)["code"] == "ENQUIRY_DONE"

    sent = mcs.post(f"/quotes/{quote['id']}/send", {})
    assert sent["status"] == "sent"
    thread = mcs.get("/inbox/%2B919895200060")
    assert any(quote["number"] in m["body"] for m in thread)
    assert mcs.post(f"/quotes/{quote['id']}/send", {}, 409)["code"] == "NOT_DRAFT"
    assert any(e2["id"] == e["id"] for e2 in mcs.get("/enquiries?status=all"))


def test_staff_can_pick_the_item_when_the_customer_was_not_sure(anon, mcs):
    named = items(anon)
    send(anon, phone="9895200070", category="trophies_mementos", notes="Sports day, 15 trophies", quantity="15")
    e = new_enquiries(mcs)["+919895200070"]
    assert e["item_id"] is None and e["summary"] == "trophies mementos, 15 pcs"
    assert "Choose a rate card item" in mcs.post(f"/enquiries/{e['id']}/quote", {}, 400)["error"]
    assert (
        "site visit"
        in mcs.post(f"/enquiries/{e['id']}/quote", {"item_id": named["3D LED ACP Signboard"]["id"]}, 400)["error"]
    )
    trophy = named["Acrylic Star Trophy"]
    quote = mcs.post(f"/enquiries/{e['id']}/quote", {"item_id": trophy["id"], "size": trophy["sizes"][0]}, 201)["quote"]
    assert quote["lines"][0]["name"] == "Acrylic Star Trophy"


def test_staff_can_close_an_enquiry_and_roles_are_checked(app, anon, mcs):
    send(anon, phone="9895200080", category="uv_gifts", notes="Not serious")
    e = new_enquiries(mcs)["+919895200080"]
    login(app, "operator@mcskochi.in").post(f"/enquiries/{e['id']}/close", {}, 403)
    assert login(app, "counter@mcskochi.in").post(f"/enquiries/{e['id']}/close", {})["status"] == "closed"
    assert mcs.post(f"/enquiries/{e['id']}/close", {}, 409)["code"] == "ENQUIRY_DONE"
    assert "closed" in mcs.post(f"/enquiries/{e['id']}/quote", {}, 409)["error"]


def test_other_shops_cannot_see_or_act_on_an_enquiry(anon, mcs, hub):
    send(anon, phone="9895200090", category="uv_gifts", notes="Mugs")
    e = new_enquiries(mcs)["+919895200090"]
    assert all(x["id"] != e["id"] for x in hub.get("/enquiries?status=all"))
    hub.post(f"/enquiries/{e['id']}/close", {}, 404)
    hub.post("/enquiries/not-a-uuid/quote", {}, 404)


def test_order_link_and_qr_code(mcs):
    link = mcs.get("/enquiry-link")
    assert link["url"].endswith("/order/mcs-kochi") and link["qr_svg"].startswith("<svg")


def test_staff_routes_need_login(app):
    Api(app.test_client()).get("/enquiries", 401)
