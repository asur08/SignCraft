"""Branded estimate and GST invoice PDFs."""

import io
import re
import textwrap
from datetime import datetime, timezone
from decimal import Decimal
from html import escape
from zoneinfo import ZoneInfo

import pymupdf

from ..engines.pricing import money
from ..engines.textshape import FONT_DIR
from ..errors import AppError
from . import gst as tax
from . import storage

CSS = """
@font-face {font-family: shop; src: url(Latin-Regular.ttf);}
@font-face {font-family: shop; font-weight: bold; src: url(Latin-Bold.ttf);}
* {font-family: shop, sans-serif; font-size: 10px; color: #16202B;}
body {margin: 0;} p {margin: 0 0 6px;} h1 {font-size: 20px; margin: 0;} h2 {font-size: 13px; margin: 8px 0 4px;}
.t {line-height: 1.6;} .r {text-align: right;} .m {color: #56616E;}
"""
LEFT, TOP, RIGHT, BOTTOM = 42, 42, 553, 800
LINE = (0.80, 0.83, 0.87)
LONG_WORD = re.compile(r"\S{25,}")


def inr(value) -> str:
    """Indian digit grouping: 1,25,000.00"""
    whole, frac = f"{money(value):.2f}".split(".")
    sign, whole = ("-", whole[1:]) if whole.startswith("-") else ("", whole)
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups, head = [head[-2:], *groups], head[:-2]
    return f"{sign}₹{','.join([*groups, tail])}.{frac}"


class Sheet:
    """Rows placed one at a time, each cell in its own box: a long word cannot push a column off the page, and a row
    that does not fit moves whole to the next page, so nothing is ever lost."""

    def __init__(self):
        self.out = io.BytesIO()
        self.writer = pymupdf.DocumentWriter(self.out)
        self.archive = pymupdf.Archive(str(FONT_DIR))
        self.rules: list[tuple[int, float]] = []
        self.page = -1
        self.picture = b""
        self._new_page()

    def _new_page(self) -> None:
        if self.page >= 0:
            self.writer.end_page()
        self.device, self.page, self.y = self.writer.begin_page(pymupdf.paper_rect("a4")), self.page + 1, TOP

    def _story(self, html: str):
        return pymupdf.Story(html=html or "<p></p>", user_css=CSS, archive=self.archive)

    def row(self, *cells: tuple[int, int, str], gap: float = 4) -> None:
        """Cells are (left, right, html), each shorter than a page.

        The height is measured first: near the foot of a page the engine can drop lines and report that all is well."""
        stories = [(a, b, self._story(html)) for a, b, html in cells]
        height = max(s.place(pymupdf.Rect(a, 0, b, 5000))[1][3] for a, b, s in stories)
        if self.y > TOP and self.y + height > BOTTOM:
            self._new_page()
        for a, b, s in stories:
            s.reset()
            s.place(pymupdf.Rect(a, self.y, b, self.y + height + 2))
            s.draw(self.device)
        self.y += height + gap

    def item(self, columns, title: str, lines: list[str], *others: str) -> None:
        """One line of a bill. Long details continue in rows of their own, so they can run over to the next page."""
        parts = [lines[i : i + 12] for i in range(0, len(lines), 12)] or [[]]
        for i, part in enumerate(parts):
            words = "<br>".join([f"<b>{e(title)}</b>", *part] if i == 0 else part)
            cells = columns(f"<p>{words}</p>", *(others if i == 0 else [""] * len(others)))
            self.row(*cells, gap=0 if i < len(parts) - 1 else 4)

    def logo(self, data: bytes) -> None:
        self.picture = data
        self.y += 46

    def rule(self) -> None:
        self.rules.append((self.page, self.y))
        self.y += 5

    def finish(self) -> bytes:
        self.writer.end_page()
        self.writer.close()
        doc = pymupdf.open(stream=self.out.getvalue(), filetype="pdf")
        for page, y in self.rules:
            doc[page].draw_line((LEFT, y), (RIGHT, y), color=LINE, width=0.7)
        if self.picture:
            box = pymupdf.Rect(LEFT, 36, LEFT + 140, 80)
            size = pymupdf.Pixmap(self.picture)
            width = min(box.width, box.height * size.width / size.height)
            doc[0].insert_image(pymupdf.Rect(LEFT, 36, LEFT + width, 80), stream=self.picture)
        if len(doc) > 1:
            for i, page in enumerate(doc, 1):
                page.insert_text((RIGHT - 60, 822), f"Page {i} of {len(doc)}", fontsize=8, color=(0.34, 0.38, 0.43))
        return doc.tobytes(garbage=3, deflate=True)


def e(value) -> str:
    """Safe text for a page, with a place to break in every very long word (a web link, a code)."""
    broken = LONG_WORD.sub(lambda m: "\u200b".join(re.findall(r".{1,12}", m.group(0))), str(value or ""))
    return escape(broken).replace("\n", "<br>")


def _lines(text: str) -> list[str]:
    """A long note as short lines."""
    return [
        f'<span class="m">{e(part)}</span>'
        for line in str(text or "").splitlines()
        for part in textwrap.wrap(line, 300, break_long_words=True)
    ]


def _label(name: str) -> str:
    """wooden_frame is stored; "Wooden frame" is printed."""
    return name.replace("_", " ").strip().capitalize() if "_" in name or name.islower() else name


def _start(tenant, title: str, number: str, customer, place: str = "", at: datetime | None = None) -> Sheet:
    sheet = Sheet()
    logo = _logo(tenant)
    if logo:
        sheet.logo(logo)
    today = (at or datetime.now(timezone.utc)).astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y")
    shop = [e(tenant.address), e(tenant.phone), f"GSTIN {e(tenant.gstin)}" if tenant.gstin else ""]
    sheet.row(
        (
            LEFT,
            340,
            f'<h1 style="color:{e(tenant.primary_color)}">{e(tenant.name)}</h1><p class="m">{e(tenant.tagline)}</p>'
            f"<p>{'<br>'.join(v for v in shop if v)}</p>",
        ),
        (350, RIGHT, f'<h1 class="r">{e(title)}</h1><p class="r">{e(number)}<br>{today}</p>'),
    )
    sheet.rule()
    who = [
        e(customer.name),
        e(customer.company_name),
        e(getattr(customer, "address", "")),
        e(customer.phone_whatsapp),
        f"GSTIN {e(customer.gstin)}" if customer.gstin else "",
        f"Place of supply: {e(place)}" if place else "",
    ]
    sheet.row((LEFT, RIGHT, f"<h2>For</h2><p>{'<br>'.join(v for v in who if v)}</p>"))
    return sheet


def _logo(tenant) -> bytes | None:
    key = getattr(tenant, "logo_key", "")
    try:
        return storage.load(key, tenant.id) if key else None
    except AppError:  # a lost picture must never stop a bill
        return None


def _totals(sheet: Sheet, rows) -> None:
    sheet.rule()
    labels, values = "<br>".join(e(k) for k, _ in rows), "<br>".join(inr(v) for _, v in rows)
    sheet.row((LEFT, 440, f'<p class="r t">{labels}</p>'), (445, RIGHT, f'<p class="r t"><b>{values}</b></p>'))


def _note(sheet: Sheet, words: str) -> None:
    sheet.row((LEFT, RIGHT, f'<p class="m">{e(words)}</p>'))


def _round_off(total, taxable, gst) -> list[tuple[str, Decimal]]:
    off = money(total) - money(taxable) - money(gst)
    return [("Rounding", off)] if off else []


def gst_words(quote) -> str:
    """For WhatsApp messages: shops that charge no GST must not say "including GST"."""
    return " including GST" if quote.gst_amount else ""


def _pct(value) -> str:
    return f"{Decimal(value).normalize():f}%"


def tax_rows(tenant, customer, gst):
    """Same state: CGST + SGST. Different state (from GSTIN or the customer's saved state): IGST."""
    if not gst:
        return []
    if tax.is_interstate(tenant, customer):
        return [("IGST", gst)]
    half = money(gst / 2)
    return [("CGST", half), ("SGST", gst - half)]


def tax_rows_by_rate(tenant, customer, lines) -> list[tuple[str, Decimal]]:
    """GST split per rate, as a tax invoice shows it: CGST 9% and SGST 9%, or IGST 18%."""
    by_rate: dict[Decimal, Decimal] = {}
    for l in lines:
        if l["gst"]:
            by_rate[l["percent"]] = by_rate.get(l["percent"], Decimal(0)) + l["gst"]
    rows = []
    for rate, amount in sorted(by_rate.items()):
        if tax.is_interstate(tenant, customer):
            rows.append((f"IGST {_pct(rate)}", amount))
        else:
            half = money(amount / 2)
            rows += [(f"CGST {_pct(rate / 2)}", half), (f"SGST {_pct(rate / 2)}", amount - half)]
    return rows


def estimate_pdf(tenant, customer, quote) -> bytes:
    with_gst = tax.charges_gst(tenant)
    sheet = _start(tenant, "Estimate", quote.quote_number, customer)
    edge = 400 if with_gst else 440
    columns = lambda item, rate, amount: [
        (LEFT, edge, item),
        *([(405, 440, f'<p class="r">{rate}</p>')] if with_gst else []),
        (445, RIGHT, f'<p class="r">{amount}</p>'),
    ]
    sheet.row(*columns("<p><b>Item</b></p>", "<b>GST</b>", "<b>Amount</b>"))
    for l in quote.line_items_json:
        extra = [f"{e(_label(a['name']))}: {inr(a['amount'])}" for a in l["addons"]]
        setup = [f"Design and setup: {inr(l['setup_fee'])}"] if Decimal(str(l["setup_fee"])) else []
        sheet.item(
            columns,
            l["name"],
            [*_lines(l["detail"]), *extra, *setup],
            _pct(l["gst_percent"]),
            inr(l.get("list", l["taxable"])),
        )
    taxes = tax_rows(tenant, customer, quote.gst_amount)
    off = sum(
        (Decimal(str(l.get("list", l["taxable"]))) - Decimal(str(l["taxable"])) for l in quote.line_items_json),
        Decimal(0),
    )
    less = [("Discount" + (" (before GST)" if taxes else ""), -off)] if off else []
    round_off = _round_off(quote.total_amount, quote.subtotal, quote.gst_amount)
    middle = [("Subtotal", quote.subtotal), *taxes, *round_off] if taxes or round_off else []
    _totals(sheet, [*less, *middle, ("Total", quote.total_amount)])
    _note(sheet, "Estimate valid for 7 days. Work starts after artwork approval and 50% advance.")
    return sheet.finish()


def invoice_pdf(tenant, customer, job, lines: list[dict]) -> bytes:
    """Tax invoice, bill of supply or plain bill, depending on how the shop is registered for GST."""
    with_gst = tax.charges_gst(tenant)
    place = tax.state_label(tax.place_of_supply(tenant, customer)) if tenant.gstin else ""
    show_hsn = with_gst or any(l["hsn"] for l in lines)
    sheet = _start(tenant, tax.document_title(tenant), job.invoice_number, customer, place, job.invoiced_at)

    def columns(item, hsn, qty, rate, amount):
        right = lambda v: f'<p class="r">{v}</p>'
        return [
            (LEFT, 275 if show_hsn else 335, item),
            *([(280, 335, f"<p>{hsn}</p>")] if show_hsn else []),
            (340, 400, right(qty)),
            *([(402, 440, right(rate))] if with_gst else []),
            (445, RIGHT, right(amount)),
        ]

    words = ("Item", "HSN/SAC", "Qty", "GST", "Taxable value" if with_gst else "Amount")
    sheet.row(*columns(f"<p><b>{words[0]}</b></p>", *(f"<b>{w}</b>" for w in words[1:])))
    for l in lines:
        sheet.item(
            columns,
            l["name"],
            _lines(l["detail"]),
            e(l["hsn"]) or "-",
            f"{l['quantity']} {e(l.get('unit') or 'pcs')}",
            _pct(l["percent"]),
            inr(l["taxable"] if with_gst else l["taxable"] + l["gst"]),
        )
    taxable = sum((l["taxable"] for l in lines), Decimal(0))
    gst = sum((l["gst"] for l in lines), Decimal(0))
    totals = [("Taxable value", taxable), *tax_rows_by_rate(tenant, customer, lines)] if with_gst else []
    totals += _round_off(job.total_amount, taxable, gst)
    _totals(sheet, [*totals, ("Total", job.total_amount), ("Paid", job.amount_paid), ("Balance", job.balance_due)])
    if with_gst:
        _note(sheet, "Tax payable on reverse charge: No.")
    elif tenant.gstin:
        _note(sheet, tax.COMPOSITION_NOTE)
    _note(sheet, f"Job {job.job_number}. Thank you for your business.")
    sheet.row(
        (
            300,
            RIGHT,
            f'<p class="r">For {e(tenant.name)}</p><p>&nbsp;</p><p>&nbsp;</p><p class="r m">Authorised signatory</p>',
        )
    )
    return sheet.finish()


def credit_note_pdf(tenant, customer, job, number: str, reason: str, at: datetime) -> bytes:
    """Cancels one bill in full."""
    bill = job.invoice_json or {}
    sheet = _start(tenant, "Credit note", number, customer, at=at)
    sheet.row(
        (
            LEFT,
            RIGHT,
            f"<h2>Cancels bill {e(job.invoice_number)}</h2><p>Dated {job.invoiced_at.astimezone(tax.IST):%d %b %Y}, "
            f"job {e(job.job_number)}: {e(job.title)}</p><p>Reason: {e(reason)}</p>",
        )
    )
    gst = Decimal(str(bill.get("gst", job.gst_amount)))
    total = Decimal(str(bill.get("total", job.total_amount)))
    taxable = sum((Decimal(str(l["taxable"])) for l in bill.get("lines", [])), Decimal(0)) or total - gst
    rows = [("Taxable value", taxable), *tax_rows(tenant, customer, gst), *_round_off(total, taxable, gst)]
    _totals(sheet, [*(rows if gst else []), ("Total credited", total)])
    return sheet.finish()


MODE_WORDS = {"upi_link": "UPI", "upi_qr": "UPI", "cash": "Cash", "card": "Card", "bank_transfer": "Bank transfer"}


def receipt_pdf(tenant, customer, job, payment, number: str) -> bytes:
    """Proof of money received after the bill was made."""
    sheet = _start(tenant, "Receipt", number, customer, at=payment.paid_at)
    sheet.row(
        (
            LEFT,
            RIGHT,
            f"<h2>Payment received</h2><p>{MODE_WORDS[payment.payment_mode]} payment for bill "
            f"{e(job.invoice_number)}, job {e(job.job_number)}: {e(job.title)}</p>",
        )
    )
    _totals(
        sheet,
        [
            ("Received", payment.amount),
            ("Bill total", job.total_amount),
            ("Paid so far", job.amount_paid),
            ("Balance", job.balance_due),
        ],
    )
    _note(sheet, "Thank you.")
    return sheet.finish()
