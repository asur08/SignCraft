"""Rows from Excel, CSV or a messy pasted list."""

import csv
import io
import re
import zipfile

from openpyxl import load_workbook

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


def _from_table(table: list[list]) -> list[dict]:
    table = [[("" if c is None else str(c)).strip() for c in r] for r in table]
    table = [r for r in table if any(r)][:MAX_BYTES_ROWS]
    if not table:
        raise AppError("The file is empty.")
    heads = [canonical(c) for c in table[0]]
    if not set(heads) & (set(ALIASES) | {"custom_1", "custom_2"}):
        if len(table[0]) > 1:
            raise AppError("The first row needs column names, such as name, rank, category.")
        return [{"name": r[0]} for r in table]
    return [{h: v for h, v in zip(heads, r) if h} for r in table[1:]]


def parse_file(data: bytes, filename: str) -> list[dict]:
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
    """Handles numbered lists, WhatsApp forward stamps and 'name - rank - category' lines."""
    rows = []
    for line in text.splitlines()[:MAX_BYTES_ROWS]:
        line = re.sub(r"^\s*\[[^\]]*\]\s*[^:]{1,40}:\s*", "", line)  # [12/03, 4:15 pm] Priya:
        line = re.sub(r"[‎‏•*_]", "", line).strip()
        m = re.match(r"^\(?(\d{1,4})\s*[.):\-]\s*(.+)$", line)
        serial, line = (m.group(1), m.group(2).strip()) if m else ("", line)
        line = re.sub(r"^[-–—]\s*", "", line)
        if not line or line.endswith(":") or re.match(r"^https?://", line):
            continue
        parts = [p.strip() for p in re.split(r"\s*[\t|;,]\s*|\s+[-–—]\s+|\s*:\s+", line) if p.strip()]
        if not parts:
            continue
        row = {"name": parts[0]}
        extras = []
        for p in parts[1:]:
            hit = RANK.search(p)
            if hit and "rank" not in row:
                row = {**row, "rank": hit.group(0)}
                p = (p[: hit.start()] + p[hit.end() :]).strip(" ()")
            if p:
                extras.append(p)
        hit = RANK.search(row["name"])
        if hit and "rank" not in row:
            row = {
                **row,
                "rank": hit.group(0),
                "name": (row["name"][: hit.start()] + row["name"][hit.end() :]).strip(" ()-"),
            }
        for key, val in zip(("category", "custom_1", "custom_2"), extras):
            row = {**row, key: val}
        rows.append({**row, "serial": serial or str(len(rows) + 1)})
    if not rows:
        raise AppError("No names found. Paste one name per line.")
    return rows
