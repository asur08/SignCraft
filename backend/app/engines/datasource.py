"""Rows from Excel, CSV or a messy pasted list."""

import csv
import io
import re
import unicodedata
import zipfile

from openpyxl import load_workbook

from ..clean import clean
from ..errors import AppError

ALIASES = {
    "name": {"name", "student", "student name", "participant", "recipient", "full name", "പേര്"},
    "rank": {"rank", "position", "place", "prize"},
    "category": {"category", "event", "item", "section", "class"},
    "date": {"date", "day"},
    "serial": {"serial", "sl", "sl no", "s no", "no", "sr no", "serial no"},
}
RANK = re.compile(
    r"\b(1st|2nd|3rd|\d+th|first|second|third|winner|runner[- ]?up|champion)\b(?:\s+(?:prize|place|rank|position))?",
    re.I,
)
MAX_BYTES_ROWS = 5000


def canonical(header: str) -> str:
    h = re.sub(r"[._]+", " ", str(header or "")).strip().lower()
    for key, names in ALIASES.items():
        if h in names:
            return key
    return re.sub(r"\W+", "_", h).strip("_")


RANK_ONLY = re.compile(rf"[(]?{RANK.pattern}[)]?", re.I)
# A request or a greeting, not a person.
NOTE = re.compile(
    r"^\W*(please|pls|plz|kindly|thanks|thank you|good (morning|afternoon|evening))\b"
    r"|^\W*(hi|hello|dear)(\s+(sir|madam|all|team|bro|chetta|chechi))?\W*$|^\W*total\b.*\d|^\W*note\s*:"
    r"|\b(by|before|on) (mon|tues|wednes|thurs|fri|satur|sun)day\b|\b(by|before) (today|tomorrow|evening|morning)\b"
    r"|\b(names? (are|is|list|below)|list of|name ?plates?|deliver(y|ed)? (by|on|before|date)|need(ed)? (by|on|before))\b"
    r"|^\W*(urgent|asap|deliver)\b"
    r"|<media omitted>|പേരുകൾ|ദയവായി|നന്ദി",
    re.I,
)
SPARE = ("category", "custom_1", "custom_2")
GUESS_ROWS = 200


def _cell(c) -> str:
    if c is None:
        return ""
    return clean(str(int(c)) if isinstance(c, float) and c.is_integer() else str(c)).strip()


def _head(row: list[str]) -> list[str] | None:
    heads = [canonical(c) for c in row]
    known = set(heads) & (set(ALIASES) | {"custom_1", "custom_2"})
    # "Anjali, Winner" is not a heading, "Name" alone is
    return heads if "name" in known or len(known) > 1 or (known and len(row) == 1) else None


def _guess(table: list[list[str]]) -> list[str]:
    """Name the columns of a list that has no heading row: ranks, running numbers, then the most varied words."""
    width = max(len(r) for r in table)
    columns = [[r[i] for r in table[:GUESS_ROWS] if i < len(r) and r[i]] for i in range(width)]
    keys: list[str] = [""] * width
    for i, values in enumerate(columns):
        most = lambda test: bool(values) and sum(bool(test(v)) for v in values) > len(values) * 0.6
        if "rank" not in keys and most(RANK_ONLY.fullmatch):
            keys[i] = "rank"
        elif most(lambda v: re.fullmatch(r"[\d.,/ -]+", v)):
            keys[i] = "number"
    words = [i for i, k in enumerate(keys) if not k and columns[i]]
    if words:
        varied = lambda i: round(len(set(columns[i])) * len(columns[i]) / max(1, len(table)) / len(columns[i]), 1)
        keys[max(words, key=lambda i: (varied(i), -i))] = "name"
    if "number" in keys:
        first = keys.index("number")
        keys[first] = "serial" if len(set(columns[first])) == len(columns[first]) else ""
    spare = iter(k for k in SPARE)
    return [k if k and k != "number" else next(spare, f"column_{i + 1}") for i, k in enumerate(keys)]


def _from_table(table: list[list]) -> tuple[list[dict], list[str]]:
    """(rows, lines left out)."""
    table = [[_cell(c) for c in r] for r in table]
    table = [r for r in table if any(r)][:MAX_BYTES_ROWS]
    if not table:
        raise AppError("The file is empty.")
    skipped = []
    at = next((i for i, r in enumerate(table[:10]) if _head([c for c in r if c])), None)
    if at is not None:
        skipped += [" ".join(filter(None, r)) for r in table[:at]]  # a title above the headings
        heads, body = [canonical(c) for c in table[at]], table[at + 1 :]
    else:
        body = table
        if sum(len([c for c in r if c]) > 1 for r in table) * 2 > len(table):  # a title or a note fills one cell
            body = [r for r in table if len([c for c in r if c]) > 1]
            skipped += [" ".join(filter(None, r)) for r in table if len([c for c in r if c]) == 1]
        heads = _guess(body)
    rows = []
    for r in body:
        filled = [c for c in r if c]
        if len(filled) == 1 and NOTE.search(filled[0]):
            skipped.append(filled[0])
        else:
            rows.append({h: v for h, v in zip(heads, r) if h})
    if not rows:
        raise AppError("The file has headings but no names under them.")
    return rows, skipped


def parse_file(data: bytes, filename: str) -> list[dict]:
    return read_file(data, filename)[0]


def read_file(data: bytes, filename: str) -> tuple[list[dict], list[str]]:
    ext = filename.lower().rsplit(".", 1)[-1]
    if ext == "xlsx":
        try:
            if sum(i.file_size for i in zipfile.ZipFile(io.BytesIO(data)).infolist()) > 100 * 1024 * 1024:
                raise ValueError("expands too large")
            ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
            rows = []
            for i, r in enumerate(ws.iter_rows(values_only=True, max_col=40)):
                if i > MAX_BYTES_ROWS:
                    break
                rows.append([c.strftime("%d-%m-%Y") if hasattr(c, "strftime") else c for c in r])
        except Exception:
            raise AppError("This Excel file could not be read. Save it as .xlsx and try again.")
        return _from_table(rows)
    if ext == "csv":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
        return _from_table(list(csv.reader(io.StringIO(text))))
    raise AppError("Upload an .xlsx or .csv file.")


def parse_pasted(text: str) -> list[dict]:
    return read_pasted(text)[0]


STAMP = re.compile(
    r"^\s*\[[^\]]*\]\s*[^:]{1,40}:\s*"  # [12/03, 4:15 pm] Priya:
    r"|^\s*\d{1,2}/\d{1,2}/\d{2,4},? \d{1,2}:\d{2}(?:\s*[ap]m)? - [^:]{1,40}:\s*",  # 12/03/26, 4:15 pm - Priya:
    re.I,
)


def read_pasted(text: str) -> tuple[list[dict], list[str]]:
    """Numbered lists, WhatsApp forward stamps, 'name - rank - category' lines and cells copied from Excel.

    Returns (rows, lines left out), so staff can put a line back."""
    raw = clean(text).splitlines()[:MAX_BYTES_ROWS]
    lines = [re.sub(r"[\u200e\u200f•*_]", "", STAMP.sub("", x)).strip(" \r") for x in raw]
    lines = [x for x in lines if x.strip()]
    if len(lines) > 1 and sum("\t" in x for x in lines) * 2 > len(lines):
        return _from_table([x.split("\t") for x in lines])
    read, skipped = [], []
    for line in lines:
        m = re.match(r"^\s*\(?(\d{1,4})\s*[.):\-]\s*(.+)$", line)
        serial, rest = (m.group(1), m.group(2).strip()) if m else ("", line.strip())
        rest = re.sub(r"^[-–—]\s*", "", rest)
        rest = "".join(c for c in rest if unicodedata.category(c) != "So").strip()  # 🏆 and other pictures
        if not rest or rest.endswith(":") or re.match(r"^https?://", rest) or NOTE.search(rest):
            skipped += [line.strip()] if rest else []
            continue
        parts = [p.strip() for p in re.split(r"\s*[|;,]\s*|\s+[-–—]\s+|\s*:\s+", rest) if p.strip()]
        if parts:
            read.append((serial, parts, line.strip()))
    numbered = [r for r in read if r[0]]
    if len(numbered) >= 3 and len(numbered) >= len(read) * 0.6:  # the rest are headings such as "Senior group"
        skipped += [r[2] for r in read if not r[0]]
        read = numbered
    if len(read) == 1 and len(read[0][1]) > 2 and not any(RANK.search(p) for p in read[0][1]):
        read = [("", [p], p) for p in read[0][1]]  # "Anu, Manu, Sanu" on one line
    if read and (heads := _head(read[0][1])) and len(read) > 1:
        table = [[c for c in r[1]] for r in read[1:]]
        return [
            {**dict(zip(heads, r)), "serial": s or str(i)} for i, (r, (s, *_)) in enumerate(zip(table, read[1:]), 1)
        ], skipped
    if not read:
        raise AppError("No names found. Paste one name per line.")
    return _people(read), skipped


def _people(read: list[tuple]) -> list[dict]:
    many = [r[1] for r in read if len(r[1]) > 1]
    spot = 0
    if len(many) > 2 and len(many) == len(read):  # "Class 10A, Anjali": the name is where the words vary most
        first, second = ([RANK.sub("", r[i]).strip() for r in many] for i in (0, 1))
        spot = 1 if len(set(second)) > len(set(first)) * 1.5 and "" not in second else 0
    rows = []
    for serial, parts, _ in read:
        row: dict = {}
        extras = []
        if len(parts) > 1 and RANK_ONLY.fullmatch(parts[0]):  # "1st - Anjali"
            row["rank"], parts = parts[0].strip("()"), parts[1:]
        elif spot:
            parts = [parts[1], parts[0], *parts[2:]]
        name = parts[0]
        for p in parts[1:]:
            hit = RANK.search(p)
            if hit and "rank" not in row:
                row["rank"] = hit.group(0)
                p = (p[: hit.start()] + p[hit.end() :]).strip(" ()")
            if p:
                extras.append(p)
        hit = RANK.search(name)
        rest = (name[: hit.start()] + name[hit.end() :]).strip(" ()-") if hit else ""
        if hit and rest and "rank" not in row:
            row["rank"], name = hit.group(0), rest
        extras = [*extras[:2], ", ".join(extras[2:])] if len(extras) > 3 else extras
        rows.append({"name": name, **row, **dict(zip(SPARE, extras)), "serial": serial or str(len(rows) + 1)})
    return rows
