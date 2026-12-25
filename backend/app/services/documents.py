"""Branded estimate and GST invoice PDFs."""

import io
from datetime import datetime, timezone
from decimal import Decimal
from html import escape
from zoneinfo import ZoneInfo

import pymupdf

from ..engines.pricing import money
from ..engines.textshape import FONT_DIR
from . import gst as tax

CSS = """
@font-face {font-family: shop; src: url(Latin-Regular.ttf);}
@font-face {font-family: shop; font-weight: bold; src: url(Latin-Bold.ttf);}
* {font-family: shop, sans-serif; font-size: 10px; color: #16202B;}
h1 {font-size: 20px; margin: 0;} h2 {font-size: 13px; margin: 14px 0 6px;}
td, th {padding: 5px 6px; vertical-align: top;} th {text-align: left;}
.r {text-align: right;} .m {color: #56616E;} table {width: 100%;}
"""


def inr(value) -> str:
    """Indian digit grouping: 1,25,000.00"""
    whole, frac = f"{money(value):.2f}".split(".")
    sign, whole = ("-", whole[1:]) if whole.startswith("-") else ("", whole)
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups, head = [head[-2:], *groups], head[:-2]
    return f"{sign}₹{','.join([*groups, tail])}.{frac}"


def _render(body: str) -> bytes:
    out = io.BytesIO()
    writer = pymupdf.DocumentWriter(out)
    story = pymupdf.Story(html=body, user_css=CSS, archive=pymupdf.Archive(str(FONT_DIR)))
    page = pymupdf.paper_rect("a4")
    more = 1
    while more:
        device = writer.begin_page(page)
        more, _ = story.place(page + (42, 42, -42, -42))
        story.draw(device)
        writer.end_page()
    writer.close()
    return out.getvalue()


def _header(tenant, title: str, number: str, customer, place: str = "", at: datetime | None = None) -> str:
    e = escape
    today = (at or datetime.now(timezone.utc)).astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y")
    gst = f"<br>GSTIN {e(tenant.gstin)}" if tenant.gstin else ""
    cust_gst = f"<br>GSTIN {e(customer.gstin)}" if customer.gstin else ""
    company = f"<br>{e(customer.company_name)}" if customer.company_name else ""
    address = f"<br>{e(customer.address)}" if getattr(customer, "address", "") else ""
    place = f"<p>Place of supply: {e(place)}</p>" if place else ""
    return f"""<table><tr><td><h1 style="color:{e(tenant.primary_color)}">{e(tenant.name)}</h1>
<p class="m">{e(tenant.tagline)}</p><p>{e(tenant.address)}<br>{e(tenant.phone)}{gst}</p></td>
<td class="r"><h1>{title}</h1><p>{e(number)}<br>{today}</p></td></tr></table><hr>
<h2>For</h2><p>{e(customer.name)}{company}{address}<br>{e(customer.phone_whatsapp)}{cust_gst}</p>{place}"""


def _totals(rows) -> str:
    return (
        "<hr><table>"
        + "".join(
            f'<tr><td class="r">{escape(k)}</td><td class="r" style="width:110px"><b>{inr(v)}</b></td></tr>'
            for k, v in rows
        )
        + "</table>"
    )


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
    rows = ""
    for l in quote.line_items_json:
        extra = "".join(f"<br>{escape(a['name'])}: {inr(a['amount'])}" for a in l["addons"])
        setup = f"<br>Design and setup: {inr(l['setup_fee'])}" if float(l["setup_fee"]) else ""
        rate = f'<td class="r">{float(l["gst_percent"]):g}%</td>' if with_gst else ""
        rows += f"""<tr><td><b>{escape(l["name"])}</b><br><span class="m">{escape(l["detail"])}</span>{extra}{setup}</td>
{rate}<td class="r">{inr(l.get("list", l["taxable"]))}</td></tr>"""
    head = '<th class="r">GST</th>' if with_gst else ""
    body = (
        _header(tenant, "Estimate", quote.quote_number, customer)
        + f"""
<h2>Items</h2><table><tr><th>Item</th>{head}<th class="r">Amount</th></tr>{rows}</table>"""
    )
    taxes = tax_rows(tenant, customer, quote.gst_amount)
    off = sum(
        (Decimal(str(l.get("list", l["taxable"]))) - Decimal(str(l["taxable"])) for l in quote.line_items_json),
        Decimal(0),
    )
    less = [("Discount" + (" (before GST)" if taxes else ""), -off)] if off else []
    body += _totals(
        [*less, ("Subtotal", quote.subtotal), *taxes, ("Total", quote.total_amount)]
        if taxes
        else [*less, ("Total", quote.total_amount)]
    )
    body += '<p class="m">Estimate valid for 7 days. Work starts after artwork approval and 50% advance.</p>'
    return _render(body)


def invoice_pdf(tenant, customer, job, lines: list[dict]) -> bytes:
    """Tax invoice, bill of supply or plain bill, depending on how the shop is registered for GST."""
    e, with_gst = escape, tax.charges_gst(tenant)
    place = tax.state_label(tax.place_of_supply(tenant, customer)) if tenant.gstin else ""
    show_hsn = with_gst or any(l["hsn"] for l in lines)
    head = (
        "<th>Item</th>"
        + ("<th>HSN/SAC</th>" if show_hsn else "")
        + '<th class="r">Qty</th>'
        + ('<th class="r">GST</th><th class="r">Taxable value</th>' if with_gst else '<th class="r">Amount</th>')
    )
    rows = ""
    for l in lines:
        detail = f'<br><span class="m">{e(l["detail"])}</span>' if l["detail"] else ""
        hsn = f"<td>{e(l['hsn']) or '-'}</td>" if show_hsn else ""
        money_cells = (
            f'<td class="r">{_pct(l["percent"])}</td><td class="r">{inr(l["taxable"])}</td>'
            if with_gst
            else f'<td class="r">{inr(l["taxable"] + l["gst"])}</td>'
        )
        rows += f'<tr><td><b>{e(l["name"])}</b>{detail}</td>{hsn}<td class="r">{l["quantity"]}</td>{money_cells}</tr>'
    body = _header(tenant, tax.document_title(tenant), job.invoice_number, customer, place, job.invoiced_at)
    body += f"<h2>Items</h2><table><tr>{head}</tr>{rows}</table>"
    taxable = sum((l["taxable"] for l in lines), Decimal(0))
    totals = [("Taxable value", taxable), *tax_rows_by_rate(tenant, customer, lines)] if with_gst else []
    body += _totals([*totals, ("Total", job.total_amount), ("Paid", job.amount_paid), ("Balance", job.balance_due)])
    if with_gst:
        body += '<p class="m">Tax payable on reverse charge: No.</p>'
    elif tenant.gstin:
        body += f'<p class="m">{tax.COMPOSITION_NOTE}</p>'
    return _render(body + f'<p class="m">Job {e(job.job_number)}. Thank you for your business.</p>')


def credit_note_pdf(tenant, customer, job, number: str, reason: str, at: datetime) -> bytes:
    """Cancels one bill in full."""
    bill = job.invoice_json or {}
    body = _header(tenant, "Credit note", number, customer, at=at)
    body += (
        f"<h2>Cancels bill {escape(job.invoice_number)}</h2><p>Dated {job.invoiced_at.astimezone(tax.IST):%d %b %Y}, "
        f"job {escape(job.job_number)}: {escape(job.title)}</p><p>Reason: {escape(reason)}</p>"
    )
    gst = Decimal(str(bill.get("gst", job.gst_amount)))
    total = Decimal(str(bill.get("total", job.total_amount)))
    body += _totals(
        [("Taxable value", total - gst), *tax_rows(tenant, customer, gst), ("Total credited", total)]
        if gst
        else [("Total credited", total)]
    )
    return _render(body)


MODE_WORDS = {"upi_link": "UPI", "upi_qr": "UPI", "cash": "Cash", "card": "Card", "bank_transfer": "Bank transfer"}


def receipt_pdf(tenant, customer, job, payment, number: str) -> bytes:
    """Proof of money received after the bill was made."""
    body = _header(tenant, "Receipt", number, customer, at=payment.paid_at)
    body += (
        f"<h2>Payment received</h2><p>{MODE_WORDS[payment.payment_mode]} payment for bill "
        f"{escape(job.invoice_number)}, job {escape(job.job_number)}: {escape(job.title)}</p>"
    )
    body += _totals(
        [
            ("Received", payment.amount),
            ("Bill total", job.total_amount),
            ("Paid so far", job.amount_paid),
            ("Balance", job.balance_due),
        ]
    )
    return _render(body + '<p class="m">Thank you.</p>')
