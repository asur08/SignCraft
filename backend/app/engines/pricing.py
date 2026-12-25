"""Rate-card math. Pure functions, Decimal in and out."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from ..errors import AppError

CENT = Decimal("0.01")
FEET_PER_UNIT = {
    "feet": Decimal(1),
    "inches": Decimal(1) / 12,
    "cm": Decimal(1) / Decimal("30.48"),
    "mm": Decimal(1) / Decimal("304.8"),
}
MAX_VALUE = Decimal(100_000_000)  # ten crore
MAX_FEET = Decimal(1000)
MAX_DISCRETE_QTY = 100_000


def money(value) -> Decimal:
    return Decimal(value).quantize(CENT, ROUND_HALF_UP)


def num(value, label: str, *, minimum=Decimal(0), strict=False) -> Decimal:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise AppError(f"{label} must be a number")
    if d.is_finite() and d > MAX_VALUE:
        raise AppError(f"{label} is too large. Check the number.")
    if not d.is_finite() or d < minimum or (strict and d == minimum):
        raise AppError(f"{label} must be {'more than' if strict else 'at least'} {minimum}")
    return d


def quantity(value) -> int:
    d = num(value, "Quantity", strict=True)
    if d != d.to_integral_value():
        raise AppError("Quantity must be a whole number")
    if d > MAX_DISCRETE_QTY:
        raise AppError(f"Quantity can be at most {MAX_DISCRETE_QTY:,}.")
    return int(d)


def _sides(width, height, unit: str) -> tuple[Decimal, Decimal]:
    """Width and height in feet."""
    if unit not in FEET_PER_UNIT:
        raise AppError(f"Unit must be one of {', '.join(FEET_PER_UNIT)}")
    sides = [num(v, name, strict=True) * FEET_PER_UNIT[unit] for v, name in ((width, "Width"), (height, "Height"))]
    if max(sides) > MAX_FEET:
        raise AppError(f"That size is more than {MAX_FEET} feet. Check the numbers and the unit.")
    return sides[0], sides[1]


def square_feet(width, height, unit: str) -> Decimal:
    w, h = _sides(width, height, unit)
    return w * h


def edge_feet(width, height, unit: str) -> Decimal:
    """All the way round one piece, for frames and eyelets priced by the running foot."""
    return 2 * sum(_sides(width, height, unit))


ADDON_PER = ("sqft", "foot", "piece", "job")


def _addon_lines(item, names, sqft: Decimal, qty: int, spec: dict) -> list[dict]:
    """Add-on `per`: sqft, foot (round the edge of every piece), piece, or job (one flat charge)."""
    catalog = {a["name"]: a for a in item.addons_json or []}
    unknown = [n for n in names if n not in catalog]
    if unknown:
        raise AppError(f"Unknown add-on: {', '.join(unknown)}")
    factor = {"sqft": sqft, "piece": Decimal(qty), "job": Decimal(1)}
    if item.pricing_type == "per_sqft":
        factor["foot"] = edge_feet(spec.get("width"), spec.get("height"), spec.get("unit", "feet")) * qty
    out = []
    for n in dict.fromkeys(names):
        per = catalog[n].get("per", "piece")
        if per not in factor:
            raise AppError(f"{n.replace('_', ' ').capitalize()} is priced per foot, but this item has no size.")
        out.append({"name": n, "amount": money(Decimal(str(catalog[n]["rate"])) * factor[per])})
    return out


def _per_sqft(item, spec, qty):
    each = square_feet(spec.get("width"), spec.get("height"), spec.get("unit", "feet"))
    actual = each * qty
    charged = max(actual, Decimal(item.min_chargeable_units or 0))  # minimum applies to the whole line
    rate = Decimal(item.base_rate) * Decimal(item.material_multiplier or 1)
    detail = f"{spec['width']} × {spec['height']} {spec.get('unit', 'feet')} × {qty} = {money(charged)} sq.ft @ ₹{money(rate)}"
    if charged > actual:
        detail += f" (minimum {money(charged)} sq.ft)"
    return charged * rate, charged, detail


def _tiered(item, spec, qty):
    tiers_by_size = item.tier_json or {}
    size = spec.get("size") or next(iter(tiers_by_size), None)
    tiers = tiers_by_size.get(size)
    if not tiers:
        raise AppError(f"Choose a size: {', '.join(tiers_by_size) or 'none set up'}")
    for t in sorted(tiers, key=lambda t: t["min"]):
        if qty >= t["min"] and (t.get("max") is None or qty <= t["max"]):
            rate = Decimal(str(t["rate"]))
            pack = getattr(item, "pack_size", None) or 1
            count = f"{qty} packs ({qty * pack} pcs)" if pack > 1 else f"{qty} pcs"
            return rate * qty, Decimal(0), f"{count} {size} @ ₹{money(rate)}"
    raise AppError(f"No price slab covers {qty} pieces")


def _sheet_laser(item, spec, qty):
    cfg = item.tier_json or {}
    sheets_by_thickness = cfg.get("thickness_rates", {})
    thickness = spec.get("thickness") or next(iter(sheets_by_thickness), None)
    if thickness not in sheets_by_thickness:
        raise AppError(f"Choose a thickness: {', '.join(sheets_by_thickness)}")
    sheets = num(spec.get("sheets", 1), "Sheets", strict=True)
    minutes = num(spec.get("minutes", 0), "Laser minutes")
    sheet_rate = Decimal(str(sheets_by_thickness[thickness]))
    minute_rate = Decimal(item.base_rate)
    amount = (sheets * sheet_rate + minutes * minute_rate) * qty
    return (
        amount,
        Decimal(0),
        f"{sheets} sheet(s) {thickness} @ ₹{money(sheet_rate)} + {minutes} min @ ₹{money(minute_rate)}, × {qty}",
    )


CALCULATORS = {"per_sqft": _per_sqft, "tiered_unit": _tiered, "sheet_laser": _sheet_laser}


def price_line(item, spec: dict, charge_gst: bool = True) -> dict:
    """Price one line. custom_quote items return requires_site_visit with no amounts."""
    qty = quantity(spec.get("quantity", 1))
    percent = Decimal(item.gst_percent) if charge_gst else Decimal(0)  # no GSTIN or composition: no GST
    base = {
        "item_id": str(item.id),
        "name": item.name,
        "category": item.category,
        "quantity": qty,
        "gst_percent": percent,
        "hsn": getattr(item, "hsn_code", "") or "",
        "unit": "packs" if (getattr(item, "pack_size", None) or 1) > 1 else "pcs",
    }
    if item.pricing_type == "custom_quote":
        zero = Decimal("0.00")
        return {
            **base,
            "requires_site_visit": True,
            "detail": "Site visit needed before pricing",
            "addons": [],
            "setup_fee": zero,
            "taxable": zero,
            "gst": zero,
            "total": zero,
        }
    amount, sqft, detail = CALCULATORS[item.pricing_type](item, spec, qty)
    addons = _addon_lines(item, spec.get("addons") or [], sqft, qty, spec)
    setup = money(item.setup_fee or 0) if spec.get("include_setup", True) else Decimal("0.00")
    taxable = money(amount) + sum((a["amount"] for a in addons), Decimal(0)) + setup
    gst = money(taxable * percent / 100)
    return {
        **base,
        "requires_site_visit": False,
        "detail": detail,
        "addons": addons,
        "setup_fee": setup,
        "taxable": taxable,
        "gst": gst,
        "total": taxable + gst,
    }


def whole_rupees(value: Decimal) -> Decimal:
    """Nobody pays 80 paise at a counter."""
    return money(value.quantize(Decimal(1), ROUND_HALF_UP)) if value >= 1 else money(value)


def price_quote(lines: list[dict], discount: Decimal = Decimal(0)) -> dict:
    """discount is money off the final total, GST included. The total is rounded to the rupee."""
    if discount:
        total = sum((l["total"] for l in lines), Decimal(0))
        if not 0 < discount < total:
            raise AppError("The discount must be less than the total.")
        shared = apportion(lines, whole_rupees(total - discount))
        lines = [{**new, "list": old["taxable"]} for old, new in zip(lines, shared)]
    subtotal = sum((l["taxable"] for l in lines), Decimal("0.00"))
    gst = sum((l["gst"] for l in lines), Decimal("0.00"))
    total = whole_rupees(subtotal + gst)
    if total > MAX_VALUE:
        raise AppError("The total is too large. Check the sizes and quantities.")
    return {
        "lines": lines,
        "subtotal": subtotal,
        "gst_amount": gst,
        "round_off": total - subtotal - gst,
        "total_amount": total,
        "requires_site_visit": any(l["requires_site_visit"] for l in lines),
    }


def apportion(lines: list[dict], total: Decimal) -> list[dict]:
    """Share a new GST-inclusive total over the lines by size, keeping each line's own GST rate.

    A discount (or a changed price) then never invents a blended rate, and the lines add up exactly."""
    was = sum((Decimal(str(l["taxable"])) + Decimal(str(l["gst"])) for l in lines), Decimal(0))
    if not was:
        raise AppError("This estimate has no priced items.")
    out, left = [], money(total)
    for i, l in enumerate(lines):
        share = (
            left if i == len(lines) - 1 else money((Decimal(str(l["taxable"])) + Decimal(str(l["gst"]))) * total / was)
        )
        left -= share
        gst = gst_from_inclusive(share, Decimal(str(l["gst_percent"])))
        out.append({**l, "taxable": share - gst, "gst": gst, "total": share})
    return out


def manual_line(
    *, name: str, amount, percent, quantity_=1, category="print_stationery", item_id=None, hsn="", detail=""
) -> dict:
    """A line whose price staff typed: an extra, or a site-visit board priced after the visit. Amount is before GST."""
    taxable, percent = money(num(amount, "Price", strict=True)), Decimal(percent)
    gst = money(taxable * percent / 100)
    qty = quantity(quantity_)
    return {
        "item_id": item_id,
        "name": name,
        "category": category,
        "quantity": qty,
        "gst_percent": percent,
        "hsn": hsn,
        "requires_site_visit": False,
        "detail": detail or f"{qty} × {name}",
        "addons": [],
        "setup_fee": Decimal("0.00"),
        "taxable": taxable,
        "gst": gst,
        "total": taxable + gst,
    }


def gst_from_inclusive(total: Decimal, percent: Decimal) -> Decimal:
    return money(total - total * 100 / (100 + percent))


def to_json(value):
    """Decimals become strings so money never passes through a float."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: to_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json(v) for v in value]
    return value
