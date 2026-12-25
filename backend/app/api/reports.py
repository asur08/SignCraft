"""Money that came in today, and the month's bills for the accountant."""

import io
import re
from datetime import datetime, timedelta
from decimal import Decimal

from flask import Blueprint, Response, request
from openpyxl import Workbook
from sqlalchemy import select

from ..db import db
from ..engines.pricing import money
from ..errors import AppError
from ..models import Customer, Job, Payment, RateCardItem
from ..services import gst as tax
from ..services import whatsapp
from .common import ok, roles

bp = Blueprint("reports", __name__)
ZERO = Decimal("0.00")


def _brief(job: Job, name: str) -> dict:
    return {
        "id": str(job.id),
        "number": job.job_number,
        "title": job.title,
        "customer": name,
        "balance": job.balance_due,
    }


@bp.get("/setup")
def setup():
    """What a new shop still has to do. The bot quotes nothing until there is a price list."""
    t = whatsapp.current_tenant()
    some = lambda q: db.scalar(q.limit(1)) is not None
    return ok(
        [
            {"key": k, "done": bool(done), "text": text}
            for k, text, done in (
                (
                    "prices",
                    "Check your prices and switch items on",
                    some(select(RateCardItem.id).where(RateCardItem.is_active.is_(True))),
                ),
                ("upi", "Add your UPI ID, so customers can pay", t.upi_id),
                ("address", "Add your shop address and opening hours", t.address and t.shop_hours),
                ("job", "Make your first job", some(select(Job.id))),
            )
        ]
    )


@bp.get("/reports/today")
@roles("counter_staff")
def today():
    start = datetime.now(tax.IST).replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    received: dict[str, Decimal] = {}
    refunded = ZERO
    for p in db.scalars(
        select(Payment).where(Payment.status == "captured", Payment.paid_at >= start, Payment.paid_at < end)
    ):
        if p.payment_type == "refund":
            refunded += p.amount
        else:
            mode = "upi" if p.payment_mode.startswith("upi") else p.payment_mode
            received[mode] = received.get(mode, ZERO) + p.amount
    names = Customer.id == Job.customer_id
    due = db.execute(
        select(Job, Customer.name)
        .join(Customer, names)
        .where(Job.status.not_in(("delivered", "cancelled")), Job.due_at < end)
        .order_by(Job.due_at)
        .limit(100)
    )
    credit = db.execute(
        select(Job, Customer.name)
        .join(Customer, names)
        .where(Job.delivered_at >= start, Job.on_credit.is_(True), Job.balance_due > 0)
        .limit(100)
    )
    return ok(
        {
            "received": received,
            "total": sum(received.values(), ZERO),
            "refunded": refunded,
            "due": [_brief(*r) for r in due],
            "credit": [_brief(*r) for r in credit],
        }
    )


HEADINGS = [
    "Date",
    "Document",
    "Number",
    "Job",
    "Customer",
    "GSTIN",
    "Place of supply",
    "GST %",
    "Taxable value",
    "CGST",
    "SGST",
    "IGST",
    "Total",
]


def _rows(bill: dict, kind: str, number: str, at: datetime, job: Job, sign: int):
    """One row per GST rate, as a return asks for. A credit note counts against the month it is made in."""
    who = bill.get("customer", {})
    lines = bill.get("lines") or [
        {
            "percent": 0,
            "taxable": Decimal(str(bill.get("total", 0))) - Decimal(str(bill.get("gst", 0))),
            "gst": bill.get("gst", 0),
        }
    ]
    rates: dict[Decimal, list[Decimal]] = {}
    for l in lines:
        sums = rates.setdefault(Decimal(str(l["percent"])), [ZERO, ZERO])
        sums[0] += Decimal(str(l["taxable"]))
        sums[1] += Decimal(str(l["gst"]))
    for rate, (taxable, gst) in sorted(rates.items()):
        half = money(gst / 2)
        split = [ZERO, ZERO, gst] if bill.get("interstate") else [half, gst - half, ZERO]
        yield [
            at.astimezone(tax.IST).date(),
            kind,
            number,
            job.job_number,
            who.get("name", ""),
            who.get("gstin", ""),
            tax.state_label(bill.get("place_of_supply", "")),
            float(rate),
            *(float(sign * v) for v in (taxable, *split, taxable + gst)),
        ]


@bp.get("/reports/bills")
@roles("counter_staff")
def bills():
    month = request.args.get("month", "")
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month):
        raise AppError("Choose a month.")
    year, number = map(int, month.split("-"))
    start = datetime(year, number, 1, tzinfo=tax.IST)
    end = datetime(year + (number == 12), number % 12 + 1, 1, tzinfo=tax.IST)
    inside = lambda at: start <= at < end
    rows = []
    for job in db.scalars(select(Job).where((Job.invoiced_at >= start) | (Job.cancelled_bills_json != []))):
        if job.invoiced_at and inside(job.invoiced_at):
            rows += _rows(
                job.invoice_json or {"total": job.total_amount, "gst": job.gst_amount},
                "Bill",
                job.invoice_number,
                job.invoiced_at,
                job,
                1,
            )
        for old in job.cancelled_bills_json:
            made, cancelled = datetime.fromisoformat(old["at"]), datetime.fromisoformat(old["credit_at"])
            if inside(made):
                rows += _rows(old["bill"], "Bill (cancelled)", old["number"], made, job, 1)
            if inside(cancelled):
                rows += _rows(old["bill"], f"Credit note for {old['number']}", old["credit_number"], cancelled, job, -1)
    book = Workbook()
    sheet = book.active
    sheet.title = month
    sheet.append(HEADINGS)
    for row in sorted(rows, key=lambda r: (r[0], r[2])):
        sheet.append(row)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str) and cell.value.startswith(("=", "+", "-", "@")):
                cell.data_type = "s"  # a customer's name must never run as a formula
    for column in "ABCDEFGHIJKLM":
        sheet.column_dimensions[column].width = 16
    out = io.BytesIO()
    book.save(out)
    return Response(
        out.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="bills-{month}.xlsx"'},
    )
