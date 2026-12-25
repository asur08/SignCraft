"""A typical price list for a Kerala sign and trophy shop: example rates for the owner to correct."""


def addon(name, rate, per):
    return {"name": name, "rate": str(rate), "per": per}


FLEX_ADDONS = [
    addon("eyelets", 5, "piece"),
    addon("wooden_frame", 18, "sqft"),
    addon("pasting", 10, "sqft"),
    addon("lamination", 12, "sqft"),
]


def slabs(a, b, c):
    return [
        {"min": 1, "max": 10, "rate": str(a)},
        {"min": 11, "max": 50, "rate": str(b)},
        {"min": 51, "max": None, "rate": str(c)},
    ]


RATES = [
    ("flex_signage", "Normal Flex", "per_sqft", 12, 10, {}, FLEX_ADDONS, 18),
    ("flex_signage", "Star Flex", "per_sqft", 22, 10, {}, FLEX_ADDONS, 18),
    ("flex_signage", "Backlit Flex", "per_sqft", 35, 10, {}, FLEX_ADDONS, 18),
    ("flex_signage", "Vinyl + 3mm Sunboard", "per_sqft", 65, 4, {}, [addon("lamination", 12, "sqft")], 18),
    ("flex_signage", "3D LED ACP Signboard", "custom_quote", 0, 0, {}, [], 18),
    (
        "trophies_mementos",
        "Acrylic Star Trophy",
        "tiered_unit",
        0,
        0,
        {"6-inch": slabs(280, 230, 190), "8-inch": slabs(350, 290, 240), "10-inch": slabs(450, 380, 320)},
        [],
        18,
    ),
    (
        "trophies_mementos",
        "Wooden Memento Plaque",
        "tiered_unit",
        0,
        0,
        {"8-inch": slabs(380, 340, 300), "10-inch": slabs(480, 430, 390)},
        [addon("gift box", 40, "piece")],
        5,
    ),
    ("uv_gifts", "UV Printed Ceramic Mug", "tiered_unit", 0, 0, {"11 oz": slabs(220, 180, 150)}, [], 5),
    (
        "laser_cutting",
        "Acrylic Laser Cutting",
        "sheet_laser",
        12,
        0,
        {"thickness_rates": {"3mm": "900", "5mm": "1500", "8mm": "2600"}},
        [],
        18,
    ),
    (
        "print_stationery",
        "Visiting Cards (box of 100)",
        "tiered_unit",
        0,
        0,
        {"Matte 300gsm": slabs(250, 220, 190)},
        [],
        18,
    ),
]
