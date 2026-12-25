"""GST rules for the three kinds of shop.

- No GSTIN (most small shops, under the registration limit): no GST on quotes, a plain "Bill".
- GSTIN with the composition scheme: no GST may be collected, a "Bill of supply".
- GSTIN, regular: GST is charged and the bill is a "Tax invoice" with HSN/SAC and place of supply.
"""

import re
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from ..engines import pricing
from ..errors import AppError

IST = ZoneInfo("Asia/Kolkata")
HSN = re.compile(r"\d{4}(\d{2}){0,2}")  # 4, 6 or 8 digits; SAC codes are 6
COMPOSITION_NOTE = "Composition taxable person, not eligible to collect tax on supplies."

RATES = (0, 5, 18)  # the 12% rate ended on 22 September 2025

# GST state codes, as used in the first two digits of a GSTIN.
STATES = {
    "01": "Jammu and Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman and Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
}


def charges_gst(tenant) -> bool:
    return bool(tenant.gstin) and not tenant.gst_composition


def rate(value) -> Decimal:
    percent = pricing.num(value, "GST")
    if percent not in RATES:
        raise AppError("GST must be 0, 5 or 18. The 12% rate ended in September 2025.")
    return percent


def document_title(tenant) -> str:
    if charges_gst(tenant):
        return "Tax invoice"
    return "Bill of supply" if tenant.gstin else "Bill"


def hsn_code(value) -> str:
    code = re.sub(r"\s", "", "" if value is None else str(value))
    if code and not HSN.fullmatch(code):
        raise AppError("HSN or SAC code should be 4, 6 or 8 digits, such as 4911 or 998912.")
    return code


def state_code(value) -> str:
    code = "" if value is None else str(value).strip()
    if code and code not in STATES:
        raise AppError("Choose a state from the list.")
    return code


def state_label(code: str) -> str:
    return f"{STATES[code]} ({code})" if code in STATES else ""


def shop_state(tenant) -> str:
    return tenant.gstin[:2] if tenant.gstin else ""


def place_of_supply(tenant, customer) -> str:
    """The customer's GSTIN decides first, then the state saved on the customer, else a local sale."""
    if customer.gstin:
        return customer.gstin[:2]
    return customer.state_code or shop_state(tenant)


def is_interstate(tenant, customer) -> bool:
    home, pos = shop_state(tenant), place_of_supply(tenant, customer)
    return bool(home and pos and home != pos)


def financial_year(now: datetime | None = None) -> str:
    """Indian financial year, April to March: 2026-27."""
    d = (now or datetime.now(IST)).astimezone(IST)
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}"
