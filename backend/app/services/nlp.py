"""Rule-based reading of English, Malayalam and Manglish order text."""
import re
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from ..engines.pricing import FEET_PER_UNIT
from . import llm

IST = ZoneInfo("Asia/Kolkata")
CATEGORY_WORDS = {
    "flex_signage": r"flex|banner|sign|board|hoarding|vinyl|sunboard|standee|ഫ്ലെക്സ്|ഫ്ലക്സ്|ബാനർ|ബോർഡ്",
    "trophies_mementos": r"troph|memento|momento|shield|medal|plaque|award|ട്രോഫി|മെമന്റോ|മൊമെന്റോ|ഷീൽഡ്",
    "uv_gifts": r"\buv\b|mug|gift|pen\b|bottle|key ?chain|മഗ്|ഗിഫ്റ്റ്|സമ്മാന",
    "laser_cutting": r"laser|acrylic cut|mdf|cnc|engrav|ലേസർ|കട്ടിംഗ്",
    "print_stationery": r"visiting card|business card|letter ?head|bill book|notice|brochure|poster|നോട്ടീസ്|കാർഡ്",
}
UNITS = {
    "feet": r"feet|foot|ft\.?|adi|അടി|['’]", "inches": r"inch(?:es)?|in\b|inchu|ഇഞ്ച്|[\"”]",
    "cm": r"cms?|സെ\.?മീ", "mm": r"mms?|മി\.?മീ",
}
_UNIT = "|".join(UNITS.values())
DIM = re.compile(rf"(\d+(?:\.\d+)?)\s*({_UNIT})?\s*(?:x|×|\*|by|into|gunam)\s*(\d+(?:\.\d+)?)\s*({_UNIT})?", re.I)
# 6'6", 6 ft 6 in, and 6'6 when it is followed by "x" or the end of the text
FEET_INCHES = re.compile(r"(\d+)\s*(?:(?:feet|foot|ft\.?|adi|അടി|['’])\s*(\d{1,2}(?:\.\d+)?)\s*(?:inch(?:es)?|in\b|inchu|ഇഞ്ച്|[\"”]|'')"
                         r"|['’]\s*(\d{1,2})(?=\s*(?:x|×|\*|by\b|$)))", re.I)
RANGE = re.compile(r"\d+\s*(?:-|–|to|or)\s*\d+", re.I)
INCHES = re.compile(r"(\d+(?:\.\d+)?)\s*-?\s*(?:inch|in\b|\"|”|ഇഞ്ച്)", re.I)
PACKS = re.compile(r"(?<![\d.,-])(\d{1,5})\s*(?:box|pack)(?:es|ets?|s)?\b", re.I)
QTY = re.compile(r"(?<![\d.-])(\d{1,6})(?!\d)\s*(?:pcs?|pieces?|nos?\.?|numbers?|qty|ennam|ennem|എണ്ണം|copies|(?:\w+ ){0,2}(?:memento|momento|troph|mug|plaque|medal|board|banner|badge|card|key ?chain|name ?plate))", re.I)
DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
        "തിങ്കൾ": 0, "ചൊവ്വ": 1, "ബുധൻ": 2, "വ്യാഴം": 3, "വെള്ളി": 4, "ശനി": 5, "ഞായർ": 6}
AMOUNT = r"(?:rs\.?|inr|₹)?\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(k\b)?"
JOB_FIELDS = ("customer_name", "phone", "title", "category", "quantity", "specifications", "total_amount",
              "advance_paid", "payment_mode", "due_at")


def detect_category(text: str) -> str | None:
    return next((c for c, p in CATEGORY_WORDS.items() if re.search(p, text, re.I)), None)


def _unit(raw: str | None) -> str | None:
    return next((u for u, p in UNITS.items() if raw and re.fullmatch(p, raw.strip(), re.I)), None)


def tidy_numbers(text: str) -> str:
    """1,000 becomes 1000, and 6'6" or 6 ft 6 in becomes 6.5 ft."""
    text = re.sub(r"(?<![\d,])\d{1,3}(?:,\d{2})*,\d{3}(?![\d,])", lambda m: m.group(0).replace(",", ""), text)

    def feet(m):
        value = Decimal(m.group(1)) + Decimal(m.group(2) or m.group(3)) / 12
        return f"{value.quantize(Decimal('0.001')).normalize():f} ft"
    return FEET_INCHES.sub(feet, text)


def dimensions(text: str) -> dict:
    m = DIM.search(tidy_numbers(text))
    if not m:
        return {}
    first, second = _unit(m.group(2)), _unit(m.group(4))
    unit, width = second or first or "feet", m.group(1)
    if first and first != unit:
        width = str((Decimal(width) * FEET_PER_UNIT[first] / FEET_PER_UNIT[unit]).quantize(Decimal("0.001")))
    return {"width": width, "height": m.group(3), "unit": unit}


def quantity(text: str) -> int | None:
    m = QTY.search(_no_sizes(text))
    return int(m.group(1)) if m and int(m.group(1)) > 0 else None


def _no_sizes(text: str) -> str:
    """"6 x 4 feet flex banner" is a size, and "10-15 mugs" is not a number to price."""
    return RANGE.sub(" ", DIM.sub(" ", tidy_numbers(text)))


def bare_quantity(text: str) -> int | None:
    """The answer to "How many pieces?" with no unit. Only when there is exactly one whole number."""
    numbers = re.findall(r"-?\d[\d.,/-]*", _no_sizes(text))
    if len(numbers) != 1 or not re.fullmatch(r"\d{1,6}\.?", numbers[0]):
        return None
    return int(numbers[0].rstrip(".")) or None


def packs(text: str) -> int | None:
    """"2 boxes" when an item is sold by the box."""
    m = PACKS.search(tidy_numbers(text))
    return int(m.group(1)) or None if m else None


def several(text: str) -> bool:
    """More than one size, quantity or kind of work in one message. Reading only the first would price half the order."""
    tidy = tidy_numbers(text)
    sizes = {re.sub(r"\s+", "", m.group(0).lower()) for m in DIM.finditer(tidy)}
    rest = _no_sizes(text)
    counts, inches = {int(q) for q in QTY.findall(rest)}, set(INCHES.findall(rest))
    kinds = [c for c, p in CATEGORY_WORDS.items() if re.search(p, text, re.I)]
    return (len(sizes) > 1 or len(counts) > 1 or len(inches) > 1
            or (len(kinds) > 1 and bool(re.search(r"\band\b|&|\+", text, re.I))))


def due_date(text: str, now: datetime | None = None) -> datetime | None:
    now = now or datetime.now(IST)
    low = text.lower()
    day = None
    if re.search(r"\btoday\b|innu|ഇന്ന്", low):
        day = now.date()
    elif re.search(r"tomorrow|naale|nale|നാളെ", low):
        day = now.date() + timedelta(days=1)
    elif m := re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b(?!\s*(?:days?|divasam|ദിവസം))", low):
        year = int(m.group(3) or now.year)
        try:
            day = now.date().replace(year=year + 2000 if year < 100 else year, month=int(m.group(2)), day=int(m.group(1)))
            if not m.group(3) and day < now.date():
                day = day.replace(year=day.year + 1)
        except ValueError:
            return None
    elif m := re.search(r"(?:in\s+)?(\d{1,2})\s*(?:days?|divasam|ദിവസം)", low):
        day = now.date() + timedelta(days=int(m.group(1)))
    else:
        m = re.search(r"\b(mon|tue|wed|thu|fri|sat|sun)(?:\w*day)?\b", low) or re.search(
            "(" + "|".join(k for k in DAYS if not k.isascii()) + ")", low)
        if m:
            ahead = (DAYS[m.group(1)] - now.weekday()) % 7
            day = now.date() + timedelta(days=ahead or 7)
    if day is None:
        return None
    t = re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)\b", low)
    hour, minute = 18, 0
    if t and 1 <= int(t.group(1)) <= 12 and int(t.group(2) or 0) < 60:
        hour = int(t.group(1)) % 12 + (12 if t.group(3) == "pm" else 0)
        minute = int(t.group(2) or 0)
    return datetime.combine(day, time(hour, minute), IST)


def phone(text: str) -> str | None:
    m = re.search(r"(?:\+?91[\s-]?)?\b([6-9]\d{4}[\s-]?\d{5})\b", text)
    return "+91" + re.sub(r"\D", "", m.group(1)) if m else None


def normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 10 and digits[0] in "6789":
        return "+91" + digits
    if len(digits) == 11 and digits[0] == "0":
        return "+91" + digits[1:]
    return "+" + digits if 11 <= len(digits) <= 15 and digits[0] != "0" else None


def _amount(pattern: str, text: str) -> str | None:
    m = re.search(pattern + r"\s*(?:amount|paid)?\s*[:=-]?\s*" + AMOUNT, text, re.I)
    if not m:
        return None
    value = float(m.group(1).replace(",", "") or 0) * (1000 if m.group(2) else 1)
    return f"{value:.2f}"


def parse_job(text: str) -> dict:
    """One pasted or dictated line to job-card fields."""
    mode = next((m for m, p in (("upi_qr", r"g ?pay|gpay|upi|phonepe|paytm"), ("cash", r"\bcash\b|പണം"),
                                ("card", r"\bcard\b(?! print)"), ("bank_transfer", r"neft|imps|bank"))
                 if re.search(p, text, re.I)), None)
    head = re.split(r"[,\n;]", text.strip())[0].strip()
    parts = [p.strip() for p in re.split(r"[,\n;]", text) if p.strip()]
    skip = r"total|advance|adv\b|deliver|g ?pay|balance|\b[6-9]\d{9}\b"
    specs = [p for p in parts[1:] if not re.search(skip, p, re.I)]
    due = due_date(text)
    rules = {
        "customer_name": head if len(head) <= 80 and not quantity(head) else None,
        "phone": phone(text), "title": (specs or [head])[0][:120], "category": detect_category(text),
        "quantity": quantity(text), "specifications": ", ".join(specs) or None,
        "total_amount": _amount(r"(?:\btotal|\bamount|\bbill|ആകെ)", text),
        "advance_paid": _amount(r"(?:advance|adv)", text), "payment_mode": mode,
        "due_at": due.isoformat() if due else None,
    }
    smart = llm.extract("Extract a print-shop job card. due_at is ISO 8601 in +05:30; amounts are plain numbers; "
                        f"today is {datetime.now(IST):%A %Y-%m-%d}.", text, JOB_FIELDS)
    if smart.get("category") not in CATEGORY_WORDS:
        smart.pop("category", None)
    if smart.get("payment_mode") not in ("upi_qr", "cash", "card", "bank_transfer"):
        smart.pop("payment_mode", None)
    return {k: smart.get(k, rules[k]) for k in JOB_FIELDS}
