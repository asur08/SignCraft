"""Rule-based reading of English, Malayalam and Manglish order text."""

import re
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from ..engines.pricing import FEET_PER_UNIT
from . import llm

IST = ZoneInfo("Asia/Kolkata")
# English words match from the start of a word, so "open" is not a pen and "design" is not a sign.
CATEGORY_WORDS = {
    "flex_signage": r"\b(?:flex|banner|sign(?:s|age|board)?\b|board|hoarding|vinyl|sunboard|standee)|ഫ്ലെക്സ്|ഫ്ലക്സ്|ബാനർ|ബോർഡ്",
    "trophies_mementos": r"\b(?:troph|memento|momento|shield|medal|plaque|award)|ട്രോഫി|മെമന്റോ|മൊമെന്റോ|ഷീൽഡ്",
    "uv_gifts": r"\b(?:uv\b|mug|gift|pens?\b|bottle|key ?chain)|മഗ്|ഗിഫ്റ്റ്|സമ്മാന",
    "laser_cutting": r"\b(?:laser|acrylic cut|mdf|cnc|engrav)|ലേസർ|കട്ടിംഗ്",
    "print_stationery": r"\b(?:visiting card|business card|letter ?head|bill book|notice|brochure|poster)|നോട്ടീസ്|കാർഡ്",
}
# "not flex", "flex venda": the customer is saying what they do not want.
NEGATED = re.compile(
    r"\b(?:not|no|don'?t want|dont need|instead of)\s+(?:a |an |any |the )?[a-z]+(?: board)?"
    r"|[a-z]+\s+(?:venda|vendaa|alla)\b|\S+\s+വേണ്ട",
    re.I,
)
UNITS = {
    "feet": r"feet|foot|ft\.?|adi|അടി|['’]",
    "inches": r"inch(?:es)?|in\b|inchu|ഇഞ്ച്|[\"”]",
    "cm": r"cms?|സെ\.?മീ",
    "mm": r"mms?|മി\.?മീ",
}
_UNIT = "|".join(UNITS.values())
DIM = re.compile(rf"(\d+(?:\.\d+)?)\s*({_UNIT})?\s*(?:x|×|\*|by|into|gunam)\s*(\d+(?:\.\d+)?)\s*({_UNIT})?", re.I)
_ALONG, _ACROSS = r"(?:neelam|length|നീളം)", r"(?:veethi|vീതി|width|വീതി|uyaram|height|ഉയരം)"
NUMBER_WORDS = {
    1: "one|onnu|oru|ഒന്ന്|ഒരു",
    2: "two|randu|rand|രണ്ട്",
    3: "three|moonnu|moonu|മൂന്ന്",
    4: "four|naalu|nalu|നാല്",
    5: "five|anchu|അഞ്ച്",
    6: "six|aaru|ആറ്",
    7: "seven|ezhu|ഏഴ്",
    8: "eight|ettu|എട്ട്",
    9: "nine|onpathu|ഒമ്പത്",
    10: "ten|pathu|പത്ത്",
}
# 6'6", 6 ft 6 in, and 6'6 when it is followed by "x" or the end of the text
FEET_INCHES = re.compile(
    r"(\d+)\s*(?:(?:feet|foot|ft\.?|adi|അടി|['’])\s*(\d{1,2}(?:\.\d+)?)\s*(?:inch(?:es)?|in\b|inchu|ഇഞ്ച്|[\"”]|'')"
    r"|['’]\s*(\d{1,2})(?=\s*(?:x|×|\*|by\b|$)))",
    re.I,
)
RANGE = re.compile(r"\d+\s*(?:-|–|to|or)\s*\d+", re.I)
INCHES = re.compile(r"(\d+(?:\.\d+)?)\s*-?\s*(?:inch|in\b|\"|”|ഇഞ്ച്)", re.I)
PACKS = re.compile(r"(?<![\d.,-])(\d{1,5})\s*(?:box|pack)(?:es|ets?|s)?\b", re.I)
QTY = re.compile(
    r"(?<![\d.-])(\d{1,6})(?!\d)\s*(?:pcs?|pieces?|nos?\.?|numbers?|qty|ennam|ennem|എണ്ണം|copies|(?:(?!adv|total|bal|rs)[^\W\d]+ ){0,2}(?:memento|momento|troph|mug|plaque|medal|board|banner|badge|card|key ?chain|name ?plate))",
    re.I,
)
DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
LOCAL_DAYS = (
    r"തിങ്ക|thinka",
    r"ചൊവ്വ|chovva",
    r"ബുധ|budhan",
    r"വ്യാഴ|vyazh",
    r"വെള്ളിയാഴ്ച|velliyazh",
    r"ശനിയ|ശനി(?![^\s,.!?])|shaniyazh",
    r"ഞായ|njayar|nhayar",
)  # Monday first
MONTHS = (
    "jan(?:uary)?",
    "feb(?:ruary)?",
    "mar(?:ch)?",
    "apr(?:il)?",
    "may",
    "june?",
    "july?",
    "aug(?:ust)?",
    "sep(?:t(?:ember)?)?",
    "oct(?:ober)?",
    "nov(?:ember)?",
    "dec(?:ember)?",
)
_MONTH = "|".join(MONTHS)
MONTH_DAY = re.compile(
    rf"\b(?:(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?({_MONTH})|({_MONTH})\.?\s*(\d{{1,2}})(?:st|nd|rd|th)?)\b"
)
# Words that are a fair answer to "when?", even though no day can be read from them.
VAGUE_DATE = re.compile(r"asap|urgent|soon|week|month|hurry|any ?time|pettenn|udane|വേഗം|പെട്ടെന്ന്|ഉടൻ|ആഴ്ച|\d", re.I)
AMOUNT = r"(?:rs\.?|inr|₹)?\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(k\b)?"
JOB_FIELDS = (
    "customer_name",
    "phone",
    "title",
    "category",
    "quantity",
    "specifications",
    "total_amount",
    "advance_paid",
    "payment_mode",
    "due_at",
)


def detect_category(text: str) -> str | None:
    wanted = NEGATED.sub(" ", text)
    return next((c for c, p in CATEGORY_WORDS.items() if re.search(p, wanted, re.I)), None)


def _unit(raw: str | None) -> str | None:
    return next((u for u, p in UNITS.items() if raw and re.fullmatch(p, raw.strip(), re.I)), None)


def tidy_numbers(text: str) -> str:
    """1,000 becomes 1000, and 6'6" or 6 ft 6 in becomes 6.5 ft."""
    text = re.sub(r"(?<![\d,])\d{1,3}(?:,\d{2})*,\d{3}(?![\d,])", lambda m: m.group(0).replace(",", ""), text)

    def feet(m):
        value = Decimal(m.group(1)) + Decimal(m.group(2) or m.group(3)) / 12
        return f"{value.quantize(Decimal('0.001')).normalize():f} ft"

    text = FEET_INCHES.sub(feet, text)
    for number, words in NUMBER_WORDS.items():  # only in front of a counting word
        text = re.sub(
            rf"(?<![^\W\d_])(?:{words})(?=\s+(?:ennam|ennem|എണ്ണം|pcs|pieces?|nos\b))", str(number), text, flags=re.I
        )
    # "10 adi neelam 4 adi veethi" and "6 feet 3 feet" are sizes
    text = re.sub(
        rf"(\d+(?:\.\d+)?)\s*({_UNIT})?\s*{_ALONG}[\s,]*(?:and\s+)?(\d+(?:\.\d+)?)\s*({_UNIT})?\s*{_ACROSS}",
        r"\1 \2 x \3 \4",
        text,
        flags=re.I,
    )
    return re.sub(
        r"(\d+(?:\.\d+)?)\s*(feet|foot|ft\.?|adi|അടി)\s+(?:and\s+)?(\d+(?:\.\d+)?)\s*(feet|foot|ft\.?|adi|അടി)(?![^\W\d_])",
        r"\1 \2 x \3 \4",
        text,
        flags=re.I,
    )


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
    """ "6 x 4 feet flex banner" is a size, and "10-15 mugs" is not a number to price."""
    return RANGE.sub(" ", DIM.sub(" ", tidy_numbers(text)))


def bare_quantity(text: str) -> int | None:
    """The answer to "How many pieces?" with no unit. Only when there is exactly one whole number."""
    numbers = re.findall(r"-?\d[\d.,/-]*", _no_sizes(text))
    if len(numbers) != 1 or not re.fullmatch(r"\d{1,6}\.?", numbers[0]):
        return None
    return int(numbers[0].rstrip(".")) or None


def packs(text: str) -> int | None:
    """ "2 boxes" when an item is sold by the box."""
    m = PACKS.search(tidy_numbers(text))
    return int(m.group(1)) or None if m else None


def several(text: str) -> bool:
    """More than one size, quantity or kind of work in one message. Reading only the first would price half the order."""
    tidy = tidy_numbers(text)
    sizes = {re.sub(r"\s+", "", m.group(0).lower()) for m in DIM.finditer(tidy)}
    rest = _no_sizes(text)
    counts, inches = {int(q) for q in QTY.findall(rest)}, set(INCHES.findall(rest))
    kinds = [c for c, p in CATEGORY_WORDS.items() if re.search(p, text, re.I)]
    return (
        len(sizes) > 1
        or len(counts) > 1
        or len(inches) > 1
        or (len(kinds) > 1 and bool(re.search(r"\band\b|&|\+", text, re.I)))
    )


def due_date(text: str, now: datetime | None = None) -> datetime | None:
    now = now or datetime.now(IST)
    low = text.lower()
    day = None
    if re.search(r"day after tomorrow|mattannal|mattanal|മറ്റന്നാൾ", low):
        day = now.date() + timedelta(days=2)
    elif m := MONTH_DAY.search(low):
        number = int(m.group(1) or m.group(4))
        month = next(i for i, p in enumerate(MONTHS, 1) if re.fullmatch(p, m.group(2) or m.group(3)))
        try:
            day = now.date().replace(month=month, day=number)
            if day < now.date():
                day = day.replace(year=day.year + 1)
        except ValueError:
            return None
    elif re.search(r"\btoday\b|\binnu\b|ഇന്ന്", low):
        day = now.date()
    elif re.search(r"tomorrow|naale|nale|നാളെ", low):
        day = now.date() + timedelta(days=1)
    elif m := re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b(?!\s*(?:days?|divasam|ദിവസം))", low):
        year = int(m.group(3) or now.year)
        try:
            day = now.date().replace(
                year=year + 2000 if year < 100 else year, month=int(m.group(2)), day=int(m.group(1))
            )
            if not m.group(3) and day < now.date():
                day = day.replace(year=day.year + 1)
        except ValueError:
            return None
    elif m := re.search(r"(?:in\s+)?(\d{1,2})\s*(?:days?|divasam|ദിവസം)", low):
        day = now.date() + timedelta(days=int(m.group(1)))
    else:
        m = re.search(r"\b(mon|tue|wed|thu|fri|sat|sun)(?:(?:s|nes|rs|ur)?day)?\b", low)
        weekday = DAYS[m.group(1)] if m else next((i for i, p in enumerate(LOCAL_DAYS) if re.search(p, low)), None)
        if weekday is not None:
            day = now.date() + timedelta(days=(weekday - now.weekday()) % 7 or 7)
    if day is None or abs((day - now.date()).days) > 3 * 366:  # nobody orders for the year 9999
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


_LABELS = {
    "total_amount": r"\btotal|\bamount|\bbill(?! ?book)|ആകെ",
    "advance_paid": r"\badvance|\badv\b|അഡ്വാൻസ്",
    "balance": r"\bbalance|\bbal\b|ബാക്കി",
}


def _amounts(text: str) -> tuple[dict, bool]:
    """Money by the word next to it, on either side: "advance 1000" and "1000 advance". (found, is it doubtful)."""
    text = re.sub(r"(?:\+?91[\s-]?)?\b[6-9]\d{4}[\s-]?\d{5}\b", " ", tidy_numbers(text))
    text = DIM.sub(" ", MONTH_DAY.sub(" ", text))
    text = re.sub(rf"\bsub[\s-]?total\W*{AMOUNT}", " ", text, flags=re.I)  # not what the customer pays
    text = re.sub(r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b|\b\d{1,2}(?:[:.]\d{2})?\s*[ap]m\b", " ", text, flags=re.I)
    text = QTY.sub(lambda m: m.group(0).lstrip("0123456789"), PACKS.sub(" ", text))
    label = "|".join(f"(?P<{k}>{p})" for k, p in _LABELS.items())
    tokens = []  # labels and numbers, in the order they were written; None where a comma or a new line parts them
    for m in re.finditer(rf"{label}|(?P<n>{AMOUNT})|(?P<stop>[,;\n])", text, re.I):
        if m.group("n"):
            value = float(re.search(r"[\d,.]+", m.group("n")).group(0).replace(",", "")) * (
                1000 if re.search(r"k$", m.group("n").strip(), re.I) else 1
            )
            tokens.append(value)
        else:
            tokens.append(None if m.group("stop") else m.lastgroup)

    def read(step: int) -> dict:
        used, out = set(), {}
        for i, t in enumerate(tokens):
            j = i + step
            if isinstance(t, str) and t not in out and 0 <= j < len(tokens) and j not in used:
                if isinstance(tokens[j], float):
                    used.add(j)
                    out[t] = tokens[j]
        return out

    after, before = read(1), read(-1)
    found = before if len(before) > len(after) else {**before, **after} if not _clash(before, after) else after
    doubtful = len(before) == len(after) > 0 and before != after
    loose = [t for t in tokens if isinstance(t, float) and t not in found.values() and t >= 100]
    if "total_amount" not in found:
        if {"advance_paid", "balance"} <= set(found):
            found["total_amount"], doubtful = found["advance_paid"] + found["balance"], True
        elif len(loose) == 1 and loose[0] > found.get("advance_paid", 0):
            found["total_amount"], doubtful = loose[0], True
    if found.get("advance_paid", 0) > found.get("total_amount", float("inf")):
        doubtful = True
    return {k: f"{v:.2f}" for k, v in found.items() if k != "balance"}, doubtful


def _clash(a: dict, b: dict) -> bool:
    """The same number read for two different words."""
    return any(v == w and k != x for k, v in a.items() for x, w in b.items())


def parse_job(text: str) -> dict:
    """One pasted or dictated line to job-card fields."""
    mode = next(
        (
            m
            for m, p in (
                ("upi_qr", r"g ?pay|gpay|upi|phonepe|paytm"),
                ("cash", r"\bcash\b|പണം"),
                ("card", r"\bcard\b(?! print)"),
                ("bank_transfer", r"neft|imps|bank"),
            )
            if re.search(p, text, re.I)
        ),
        None,
    )
    head = re.split(r"[,\n;]", text.strip())[0].strip()
    parts = [p.strip() for p in re.split(r"[,\n;]", text) if p.strip()]
    skip = r"total|advance|adv\b|deliver|g ?pay|balance|\b[6-9]\d{9}\b"
    specs = [p for p in parts[1:] if not re.search(skip, p, re.I)]
    due = due_date(text)
    money, unsure = _amounts(text)
    rules = {
        "customer_name": head if len(head) <= 80 and not quantity(head) else None,
        "phone": phone(text),
        "title": (specs or [head])[0][:120],
        "category": detect_category(text),
        "quantity": quantity(text),
        "specifications": ", ".join(specs) or None,
        "total_amount": money.get("total_amount"),
        "advance_paid": money.get("advance_paid"),
        "payment_mode": mode,
        "due_at": due.isoformat() if due else None,
    }
    smart = llm.extract(
        "Extract a print-shop job card. due_at is ISO 8601 in +05:30; amounts are plain numbers; "
        f"today is {datetime.now(IST):%A %Y-%m-%d}.",
        text,
        JOB_FIELDS,
    )
    if smart.get("category") not in CATEGORY_WORDS:
        smart.pop("category", None)
    if smart.get("payment_mode") not in ("upi_qr", "cash", "card", "bank_transfer"):
        smart.pop("payment_mode", None)
    doubtful = [k for k in ("total_amount", "advance_paid") if unsure and rules[k] and k not in smart]
    if several(text) and rules["quantity"]:
        doubtful.append("quantity")
    return {**{k: smart.get(k, rules[k]) for k in JOB_FIELDS}, "doubtful": doubtful}
