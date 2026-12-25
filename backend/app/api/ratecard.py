from flask import Blueprint
from sqlalchemy import select

from ..db import db
from ..engines import pricing
from ..errors import AppError
from ..models import CATEGORIES, PRICING_TYPES, RateCardItem
from ..services.gst import hsn_code
from ..services.gst import rate as gst_rate
from ..services.jobs import find
from ..services.starter import RATES
from .common import body, ok, roles, text

bp = Blueprint("ratecard", __name__)


def item_json(i):
    return {
        "id": str(i.id),
        "category": i.category,
        "name": i.name,
        "pricing_type": i.pricing_type,
        "base_rate": i.base_rate,
        "min_units": i.min_chargeable_units,
        "multiplier": i.material_multiplier,
        "setup_fee": i.setup_fee,
        "tiers": i.tier_json,
        "addons": i.addons_json,
        "gst_percent": i.gst_percent,
        "hsn_code": i.hsn_code,
        "is_active": i.is_active,
        "instant_price": i.instant_price,
        "pack_size": i.pack_size,
        "aliases": i.aliases,
    }


def _tiers(kind: str, raw) -> dict:
    if not isinstance(raw, dict):
        raise AppError("Price slabs are not valid.")
    if kind == "tiered_unit":
        if not raw:
            raise AppError("Add at least one size with a slab.")
        return {str(size)[:40]: _slabs(size, slabs) for size, slabs in raw.items()}
    if kind == "sheet_laser":
        rates = raw.get("thickness_rates")
        if not isinstance(rates, dict) or not rates:
            raise AppError("Add at least one thickness.")
        return {"thickness_rates": {str(k)[:20]: str(pricing.num(v, f"Rate for {k}")) for k, v in rates.items()}}
    return {}


def _slabs(size, slabs) -> list[dict]:
    """Slabs must start at 1 and meet with no gap or overlap; only the last may be open-ended."""
    if not isinstance(slabs, list) or not slabs or not all(isinstance(s, dict) for s in slabs):
        raise AppError(f"{size}: add at least one slab.")
    out = sorted(
        (
            {
                "min": pricing.quantity(s.get("min")),
                "max": pricing.quantity(s["max"]) if s.get("max") not in (None, "") else None,
                "rate": str(pricing.num(s.get("rate"), "Rate")),
            }
            for s in slabs
        ),
        key=lambda s: s["min"],
    )
    expected = 1
    for i, s in enumerate(out):
        is_last = i == len(out) - 1
        if s["min"] != expected or (s["max"] is None and not is_last) or (s["max"] is not None and s["max"] < s["min"]):
            raise AppError(f"{size}: slabs must run from 1 upward with no gaps or overlaps.")
        expected = (s["max"] or 0) + 1
    return out


def _addons(raw) -> list[dict]:
    if not isinstance(raw, list) or not all(isinstance(a, dict) for a in raw):
        raise AppError("Add-ons are not valid.")
    out = []
    for a in raw:
        if a.get("per", "piece") not in pricing.ADDON_PER:
            raise AppError("An add-on is charged per sq.ft, running foot, piece or job.")
        out.append(
            {
                "name": text(a, "name", 60, "Name each add-on."),
                "per": a.get("per", "piece"),
                "rate": str(pricing.num(a.get("rate"), "Add-on rate")),
            }
        )
    return out


def _apply(item: RateCardItem, d: dict) -> None:
    item.name = text(d, "name", 160, "Enter a name.")
    item.category, item.pricing_type = d.get("category"), d.get("pricing_type")
    if item.category not in CATEGORIES or item.pricing_type not in PRICING_TYPES:
        raise AppError("Choose a category and pricing type.")
    item.gst_percent = gst_rate(d.get("gst_percent", 18))
    item.hsn_code = hsn_code(d.get("hsn_code"))
    item.base_rate = pricing.num(d.get("base_rate") or 0, "Rate")
    item.min_chargeable_units = pricing.num(d.get("min_units") or 0, "Minimum")
    item.material_multiplier = pricing.num(d.get("multiplier") or 1, "Multiplier", strict=True)
    if item.material_multiplier > 100:
        raise AppError("The multiplier can be at most 100.")
    item.setup_fee = pricing.num(d.get("setup_fee") or 0, "Setup fee")
    item.tier_json = _tiers(item.pricing_type, d.get("tiers") or {})
    item.addons_json = _addons(d.get("addons") or [])
    item.instant_price = bool(d.get("instant_price")) and item.pricing_type in ("per_sqft", "tiered_unit")
    item.pack_size = pricing.quantity(d.get("pack_size") or 1)
    item.is_active = bool(d.get("is_active", True))
    item.aliases = text(d, "aliases", 300)


@bp.get("/rate-card")
@roles("counter_staff", "designer")
def list_items():
    return ok(
        [item_json(i) for i in db.scalars(select(RateCardItem).order_by(RateCardItem.category, RateCardItem.name))]
    )


@bp.post("/rate-card")
@roles()
def create():
    item = RateCardItem()
    _apply(item, body())
    db.add(item)
    db.commit()
    return ok(item_json(item), 201)


@bp.post("/rate-card/starter")
@roles()
def starter():
    """Example items for a shop with an empty price list. They arrive switched off, so the owner checks each price."""
    if db.scalar(select(RateCardItem.id).limit(1)):
        raise AppError("You already have items in your price list.", 409, "HAS_ITEMS")
    for category, name, kind, rate, minimum, tiers, addons, gst in RATES:
        db.add(
            RateCardItem(
                category=category,
                name=name,
                pricing_type=kind,
                base_rate=rate,
                min_chargeable_units=minimum,
                tier_json=tiers,
                addons_json=addons,
                gst_percent=gst,
                is_active=False,
                pack_size=100 if "box of 100" in name else 1,
            )
        )
    db.commit()
    return ok({"added": len(RATES)}, 201)


@bp.put("/rate-card/<item_id>")
@roles()
def update(item_id):
    item = find(RateCardItem, item_id, "Item")
    _apply(item, body())
    db.commit()
    return ok(item_json(item))
