"""Branded estimate and GST invoice PDFs."""
import io
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

import pymupdf

from ..engines.pricing import money
from ..engines.textshape import FONT_DIR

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


def _header(tenant, title: str, number: str, customer) -> str:
    e = escape
    today = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y")
    gst = f"<br>GSTIN {e(tenant.gstin)}" if tenant.gstin else ""
    cust_gst = f"<br>GSTIN {e(customer.gstin)}" if customer.gstin else ""
    company = f"<br>{e(customer.company_name)}" if customer.company_name else ""
    return f"""<table><tr><td><h1 style="color:{e(tenant.primary_color)}">{e(tenant.name)}</h1>
<p class="m">{e(tenant.tagline)}</p><p>{e(tenant.address)}<br>{e(tenant.phone)}{gst}</p></td>
<td class="r"><h1>{title}</h1><p>{e(number)}<br>{today}</p></td></tr></table><hr>
<h2>For</h2><p>{e(customer.name)}{company}<br>{e(customer.phone_whatsapp)}{cust_gst}</p>"""


def _totals(rows) -> str:
    return "<hr><table>" + "".join(
        f'<tr><td class="r">{escape(k)}</td><td class="r" style="width:110px"><b>{inr(v)}</b></td></tr>' for k, v in rows
    ) + "</table>"


def tax_rows(tenant, customer, gst):
    """Same state: CGST + SGST. Different state: IGST. No customer GSTIN is treated as a local sale."""
    if not gst:
        return []
    if tenant.gstin and customer.gstin and tenant.gstin[:2] != customer.gstin[:2]:
        return [("IGST", gst)]
    half = money(gst / 2)
    return [("CGST", half), ("SGST", gst - half)]


def estimate_pdf(tenant, customer, quote) -> bytes:
    rows = ""
    for l in quote.line_items_json:
        extra = "".join(f"<br>{escape(a['name'])}: {inr(a['amount'])}" for a in l["addons"])
        setup = f"<br>Design and setup: {inr(l['setup_fee'])}" if float(l["setup_fee"]) else ""
        rows += f"""<tr><td><b>{escape(l['name'])}</b><br><span class="m">{escape(l['detail'])}</span>{extra}{setup}</td>
<td class="r">{float(l['gst_percent']):g}%</td><td class="r">{inr(l['taxable'])}</td></tr>"""
    body = _header(tenant, "Estimate", quote.quote_number, customer) + f"""
<h2>Items</h2><table><tr><th>Item</th><th class="r">GST</th><th class="r">Amount</th></tr>{rows}</table>"""
    body += _totals([("Subtotal", quote.subtotal), *tax_rows(tenant, customer, quote.gst_amount),
                     ("Total", quote.total_amount)])
    body += '<p class="m">Estimate valid for 7 days. Work starts after artwork approval and 50% advance.</p>'
    return _render(body)


def invoice_pdf(tenant, customer, job) -> bytes:
    title = "Tax invoice" if tenant.gstin else "Receipt"
    taxable = job.total_amount - job.gst_amount
    body = _header(tenant, title, job.invoice_number, customer) + f"""
<h2>Items</h2><table><tr><th>Item</th><th class="r">Qty</th><th class="r">Amount</th></tr>
<tr><td><b>{escape(job.title)}</b><br><span class="m">{escape(job.specifications_text)}</span></td>
<td class="r">{job.quantity}</td><td class="r">{inr(taxable)}</td></tr></table>"""
    body += _totals([("Taxable value", taxable), *tax_rows(tenant, customer, job.gst_amount),
                     ("Total", job.total_amount), ("Paid", job.amount_paid), ("Balance", job.balance_due)])
    return _render(body + f'<p class="m">Job {escape(job.job_number)}. Thank you for your business.</p>')
