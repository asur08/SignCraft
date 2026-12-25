from decimal import Decimal as D
from types import SimpleNamespace as NS

import pytest

from app.engines.pricing import gst_from_inclusive, price_line, price_quote, square_feet
from app.errors import AppError
from app.services.documents import inr, tax_rows

SLABS = {
    "8-inch": [
        {"min": 1, "max": 10, "rate": "350"},
        {"min": 11, "max": 50, "rate": "290"},
        {"min": 51, "max": None, "rate": "240"},
    ]
}


def item(**kw):
    return NS(
        **{
            "id": "i",
            "name": "Item",
            "category": "flex_signage",
            "pricing_type": "per_sqft",
            "base_rate": D(22),
            "min_chargeable_units": D(10),
            "material_multiplier": D(1),
            "setup_fee": D(0),
            "tier_json": {},
            "addons_json": [],
            "gst_percent": D(18),
            **kw,
        }
    )


@pytest.mark.parametrize(
    "w,h,unit,expected",
    [
        (6, 4, "feet", "24.00"),
        (72, 48, "inches", "24.00"),
        ("182.88", "121.92", "cm", "24.00"),
        ("1828.8", "1219.2", "mm", "24.00"),
    ],
)
def test_unit_conversion(w, h, unit, expected):
    assert round(square_feet(w, h, unit), 2) == D(expected)


def test_flex_with_gst():
    r = price_line(item(), {"width": 6, "height": 4, "unit": "feet", "quantity": 1})
    assert (r["taxable"], r["gst"], r["total"]) == (D("528.00"), D("95.04"), D("623.04"))


def test_minimum_square_feet_applies_to_line():
    assert price_line(item(), {"width": 2, "height": 2, "quantity": 1})["taxable"] == D("220.00")
    assert price_line(item(), {"width": 2, "height": 2, "quantity": 5})["taxable"] == D("440.00")


def test_multiplier_addons_and_setup():
    it = item(
        material_multiplier=D("1.5"),
        setup_fee=D(100),
        addons_json=[
            {"name": "eyelets", "rate": "5", "per": "piece"},
            {"name": "frame", "rate": "18", "per": "sqft"},
            {"name": "fit", "rate": "250", "per": "job"},
        ],
    )
    r = price_line(it, {"width": 6, "height": 4, "quantity": 2, "addons": ["eyelets", "frame", "fit"]})
    assert r["taxable"] == D(48) * 33 + 10 + 48 * 18 + 250 + 100


@pytest.mark.parametrize("qty,rate", [(1, 350), (10, 350), (11, 290), (50, 290), (51, 240), (500, 240)])
def test_slab_boundaries(qty, rate):
    r = price_line(item(pricing_type="tiered_unit", tier_json=SLABS), {"quantity": qty, "size": "8-inch"})
    assert r["taxable"] == D(qty * rate)


def test_sheet_laser():
    it = item(pricing_type="sheet_laser", base_rate=D(12), tier_json={"thickness_rates": {"3mm": "900", "5mm": "1500"}})
    assert price_line(it, {"thickness": "5mm", "sheets": 2, "minutes": 30, "quantity": 1})["taxable"] == D("3360.00")


def test_custom_needs_site_visit():
    r = price_quote([price_line(item(pricing_type="custom_quote"), {})])
    assert r["requires_site_visit"] and r["total_amount"] == 0


@pytest.mark.parametrize(
    "spec",
    [
        {"width": -1, "height": 4},
        {"width": "NaN", "height": 4},
        {"width": "Infinity", "height": 1},
        {"width": 0, "height": 4},
        {"width": 1, "height": 1, "quantity": 0},
        {"width": 1, "height": 1, "quantity": "1.5"},
        {"width": 1, "height": 1, "unit": "yards"},
        {"width": 1, "height": 1, "addons": ["nope"]},
    ],
)
def test_bad_input_rejected(spec):
    with pytest.raises(AppError):
        price_line(item(), spec)


@pytest.mark.parametrize("gst", [0, 5, 12, 18])
def test_gst_rates(gst):
    r = price_line(item(gst_percent=D(gst)), {"width": 10, "height": 10})
    assert r["gst"] == D(22 * gst)


def test_gst_out_of_inclusive_total():
    assert gst_from_inclusive(D("1180"), D(18)) == D("180.00")


def test_indian_grouping_and_tax_split():
    assert inr(1234567.5) == "₹12,34,567.50" and inr(999) == "₹999.00" and inr(-100000) == "-₹1,00,000.00"
    shop, local, far = NS(gstin="32AAAAA0000A1Z5"), NS(gstin="32BBBBB0000B1Z5"), NS(gstin="29BBBBB0000B1Z5")
    assert [k for k, _ in tax_rows(shop, local, D("10.01"))] == ["CGST", "SGST"]
    assert sum(v for _, v in tax_rows(shop, local, D("10.01"))) == D("10.01")
    assert tax_rows(shop, far, D("10"))[0][0] == "IGST"


def test_rate_card_rejects_gappy_slabs(mcs, hub):
    base = {"name": "Badge", "category": "trophies_mementos", "pricing_type": "tiered_unit", "gst_percent": 18}
    bad = {"S": [{"min": 1, "max": 10, "rate": 5}, {"min": 12, "max": None, "rate": 4}]}
    hub.post("/rate-card", {**base, "tiers": bad}, 400)
    hub.post("/rate-card", {**base, "gst_percent": 15, "tiers": SLABS}, 400)
    item = hub.post("/rate-card", {**base, "tiers": SLABS}, 201)
    mcs.post("/quotes/calculate", {"lines": [{"item_id": item["id"], "quantity": 1}]}, 404)
    q = hub.post("/quotes/calculate", {"lines": [{"item_id": item["id"], "quantity": 1}]})
    assert q["gst_amount"] == "0.00" and q["total_amount"] == "350.00"  # no GSTIN, no GST
    hub.call("put", f"/rate-card/{item['id']}", 200, {**base, "name": "Badge 2", "is_active": False, "tiers": SLABS})
    hub.post("/quotes/calculate", {"lines": [{"item_id": item["id"], "quantity": 1}]}, 400)
