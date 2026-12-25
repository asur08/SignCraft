"""Job lifecycle: create, move, pay, deliver, invoice."""

import secrets
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert

from ..db import current_tenant_id, db
from ..engines import pricing, proof
from ..engines.limits import heavy
from ..errors import AppError
from ..models import (
    CATEGORIES,
    JOB_STATUSES,
    MACHINE_TAGS,
    ArtworkVersion,
    BackgroundTask,
    ChangeLog,
    Customer,
    Job,
    Notification,
    Payment,
    Quote,
    RateCardItem,
    Tenant,
    utcnow,
)
from .plan import require_open
from . import documents, razorpay, storage, whatsapp
from . import gst as tax
from .nlp import normalize_phone
from .security import base_url
from .tasks import enqueue, gave_up, handler

REVIEW_DELAY = timedelta(hours=2)
LINK_CHECK_EVERY, LINK_CHECKS = timedelta(days=1), 30
COUNTER_MODES = ("upi_qr", "cash", "card", "bank_transfer")
ZERO = Decimal("0.00")


def find(model, row_id, label: str, lock: bool = False):
    try:
        key = uuid.UUID(str(row_id))
    except ValueError:
        raise AppError(f"{label} not found", 404, "NOT_FOUND")
    stmt = select(model).where(model.id == key)
    if lock:
        # NO KEY UPDATE: inserting child rows (FK KEY SHARE) must not block on this lock
        stmt = stmt.with_for_update(key_share=True).execution_options(populate_existing=True)
    row = db.scalar(stmt)
    if row is None:
        raise AppError(f"{label} not found", 404, "NOT_FOUND")
    return row


def _locked_tenant() -> Tenant:
    return db.scalar(
        select(Tenant)
        .where(Tenant.id == current_tenant_id())
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )


def next_number(field: str) -> int:
    tenant = _locked_tenant()
    value = getattr(tenant, field)
    setattr(tenant, field, value + 1)
    return value


def next_credit_number() -> str:
    tenant, fy = _locked_tenant(), tax.financial_year()
    if tenant.credit_fy != fy:
        tenant.credit_fy, tenant.next_credit_number = fy, 1
    value = tenant.next_credit_number
    tenant.next_credit_number = value + 1
    return f"CN/{fy}/{value:04d}"


def next_invoice_number() -> str:
    """INV/2026-27/0001: one unbroken series per financial year, restarting each April (at most 16 characters)."""
    tenant, fy = _locked_tenant(), tax.financial_year()
    if tenant.invoice_fy != fy:
        tenant.invoice_fy, tenant.next_invoice_number = fy, 1
    value = tenant.next_invoice_number
    tenant.next_invoice_number = value + 1
    return f"INV/{fy}/{value:04d}"


def get_or_create_customer(name: str, phone: str, company: str = "") -> Customer:
    e164 = normalize_phone(phone)
    if not e164:
        raise AppError("Enter a valid WhatsApp number, such as 98470 12345.")
    db.execute(
        insert(Customer)
        .values(
            tenant_id=current_tenant_id(),
            name=(name or "").strip()[:160] or e164,
            phone_whatsapp=e164,
            company_name=company.strip()[:160],
        )
        .on_conflict_do_nothing()
    )
    return db.scalar(select(Customer).where(Customer.phone_whatsapp == e164))


def parse_due(value):
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise AppError("Delivery date is not valid.")
    if d.tzinfo is None:
        raise AppError("Delivery date needs a time zone.")
    if not 2020 <= d.year <= utcnow().year + 5:
        raise AppError("Check the year of the delivery date.")
    return d


def machine_tag(value):
    if value and value not in MACHINE_TAGS:
        raise AppError("Unknown machine")
    return value or None


def create_job(
    *,
    customer: Customer,
    title: str,
    category: str,
    total,
    gst=None,
    quantity=1,
    specs="",
    due_at=None,
    machine=None,
    quote_id=None,
    gst_percent=18,
    hsn="",
    request_key=None,
    contact="",
) -> Job:
    require_open(whatsapp.current_tenant())
    if category not in CATEGORIES:
        raise AppError("Choose a category.")
    if not (title or "").strip():
        raise AppError("Give the job a title.")
    total = pricing.money(pricing.num(total, "Total"))
    percent = pricing.num(gst_percent, "GST") if tax.charges_gst(whatsapp.current_tenant()) else ZERO
    # Lock order everywhere: job, customer, tenant.
    customer.total_orders = Customer.total_orders + 1
    db.flush()
    job = Job(
        job_number=f"JOB-{next_number('next_job_number')}",
        customer_id=customer.id,
        quote_id=quote_id,
        title=title.strip()[:200],
        category=category,
        machine_tag=machine_tag(machine),
        specifications_text=specs or "",
        hsn_code=tax.hsn_code(hsn),
        quantity=pricing.quantity(quantity),
        status="new",
        due_at=due_at,
        total_amount=total,
        gst_amount=gst if gst is not None else pricing.gst_from_inclusive(total, percent),
        amount_paid=ZERO,
        balance_due=total,
        payment_status="unpaid" if total else "paid",
        on_credit=False,
        request_key=request_key,
        contact_name=contact,
    )
    db.add(job)
    db.flush()
    db.refresh(customer, ["total_orders"])
    return job


def other_name(customer: Customer, typed: str) -> str:
    """Two people can share a number. The customer keeps their saved name, and the job keeps the one just typed."""
    typed = " ".join(typed.split())
    return typed[:160] if typed.casefold() not in (customer.name.casefold(), customer.company_name.casefold()) else ""


def greet(job: Job, customer: Customer) -> str:
    return job.contact_name or customer.name


def request_key(value) -> str | None:
    key = "" if value is None else str(value).strip()
    if len(key) > 64:
        raise AppError("Request key is too long.")
    return key or None


def recalc(job: Job) -> None:
    """amount_paid is always the captured payments less the captured refunds."""
    db.flush()
    paid = db.scalar(
        select(
            func.coalesce(func.sum(case((Payment.payment_type == "refund", -Payment.amount), else_=Payment.amount)), 0)
        ).where(Payment.job_id == job.id, Payment.status == "captured")
    )
    if paid < 0:
        raise AppError("The refunds would be more than the money received. Correct the refund first.")
    job.amount_paid = pricing.money(paid)
    job.balance_due = max(job.total_amount - job.amount_paid, ZERO)
    job.payment_status = "paid" if job.balance_due == 0 else "partial" if job.amount_paid else "unpaid"
    if job.status == "delivered" and job.balance_due > 0:
        job.on_credit = True  # goods are out and money is owed
    db.flush()
    customer = find(Customer, job.customer_id, "Customer", lock=True)
    recount(customer)


def recount(customer: Customer) -> None:
    db.flush()
    customer.total_orders, spend = db.execute(
        select(func.count(Job.id), func.coalesce(func.sum(Job.amount_paid), 0)).where(Job.customer_id == customer.id)
    ).one()
    customer.total_spend = pricing.money(spend)


def _payment_type(job: Job, amount: Decimal) -> str:
    if amount >= job.total_amount:
        return "full"
    return "balance" if amount >= job.balance_due else "advance"


def _seen(job: Job, key: str | None, amount: Decimal, mode: str, refund: bool = False) -> Payment | None:
    """The entry an earlier try of this same form already saved. The caller holds the job lock."""
    p = db.scalar(select(Payment).where(Payment.request_key == key)) if key else None
    if p and (
        p.job_id != job.id or p.amount != amount or p.payment_mode != mode or (p.payment_type == "refund") != refund
    ):
        raise AppError(
            f"{documents.inr(p.amount)} was already saved from this form. Close and open the job to see it.",
            409,
            "ALREADY_SAVED",
        )
    return p


def record_payment(job: Job, amount, mode: str, *, key: str | None = None, by: str = "") -> Payment:
    if mode not in COUNTER_MODES:
        raise AppError("Choose how the customer paid.")
    amount = pricing.money(pricing.num(amount, "Amount", strict=True))
    if earlier := _seen(job, key, amount, mode):
        return earlier
    _not_cancelled(job)
    if amount > job.balance_due:
        raise AppError(f"That is more than the balance of {documents.inr(job.balance_due)}.")
    p = Payment(
        job_id=job.id,
        amount=amount,
        payment_type=_payment_type(job, amount),
        payment_mode=mode,
        status="captured",
        paid_at=utcnow(),
        request_key=key,
        recorded_by=by,
    )
    db.add(p)
    recalc(job)
    retire_links(job)
    _receipt(job, p)
    finalize(job)
    return p


def record_refund(job: Job, amount, mode: str, reason: str, *, key: str | None = None, by: str = "") -> Payment:
    """Money handed back to the customer. Allowed on cancelled and delivered jobs too."""
    if mode not in COUNTER_MODES:
        raise AppError("Choose how you returned the money.")
    amount = pricing.money(pricing.num(amount, "Amount", strict=True))
    if earlier := _seen(job, key, amount, mode, refund=True):
        return earlier
    if amount > job.amount_paid:
        raise AppError(f"That is more than the {documents.inr(job.amount_paid)} the customer has paid.")
    p = Payment(
        job_id=job.id,
        amount=amount,
        payment_type="refund",
        payment_mode=mode,
        status="captured",
        paid_at=utcnow(),
        request_key=key,
        recorded_by=by,
        note=reason,
    )
    db.add(p)
    recalc(job)
    retire_links(job)
    return p


def void_payment(job: Job, payment_id, reason: str, by: str) -> Payment:
    """Take a wrong entry out of the sums. The entry stays on the job with who, when and why."""
    p = find(Payment, payment_id, "Payment", lock=True)
    if p.job_id != job.id:
        raise AppError("Payment not found", 404, "NOT_FOUND")
    if p.status != "captured":
        raise AppError("This entry is not counted, so there is nothing to correct.", 409, "NOT_COUNTED")
    if p.razorpay_payment_link_id:
        raise AppError("This money came through a payment link, so it is real. Record a refund instead.")
    p.status, p.voided_at, p.voided_by, p.void_reason = "voided", utcnow(), by, reason
    recalc(job)
    retire_links(job)
    return p


def _receipt(job: Job, p: Payment) -> None:
    """The bill keeps its date and amounts, so money that comes after it gets its own paper."""
    if not job.invoice_number:
        return
    n = db.scalar(select(func.count(Payment.id)).where(Payment.job_id == job.id, Payment.receipt_pdf_url != "")) + 1
    customer = find(Customer, job.customer_id, "Customer")
    p.receipt_pdf_url = storage.save(
        documents.receipt_pdf(whatsapp.current_tenant(), customer, job, p, f"{job.job_number}-R{n}"), "receipts", "pdf"
    )


def _not_cancelled(job: Job) -> None:
    if job.status == "cancelled":
        raise AppError("This job is cancelled.", 409, "JOB_CLOSED")


def retire_links(job: Job) -> None:
    """A pending link for more than is owed (or for a cancelled job) must not stay payable."""
    for p in db.scalars(select(Payment).where(Payment.job_id == job.id, Payment.status == "pending")):
        if p.amount > job.balance_due or job.status == "cancelled":
            _cancel(p)


def _cancel(p: Payment) -> None:
    p.status = "cancelled"
    if not p.link_url.endswith(p.razorpay_payment_link_id or ""):  # Razorpay knows about it
        enqueue("cancel_link", {"link_id": p.razorpay_payment_link_id})


@handler("cancel_link")
def _cancel_at_provider(payload: dict) -> None:
    razorpay.cancel_link(whatsapp.current_tenant(), payload["link_id"])


def payment_link(job: Job, amount: Decimal, kind: str) -> Payment:
    """Reuse a pending link for the same amount so a re-drag does not create duplicates.

    The customer always gets our own page, which works at once. Razorpay is asked in the background, so staff never
    wait for it, and if it is down the page still offers the shop's own UPI."""
    _not_cancelled(job)
    existing = db.scalar(
        select(Payment).where(Payment.job_id == job.id, Payment.status == "pending", Payment.amount == amount)
    )
    if existing:
        return existing
    for old in db.scalars(select(Payment).where(Payment.job_id == job.id, Payment.status == "pending")):
        _cancel(old)  # one live link per job, so nobody pays twice
    link_id, url = razorpay.own_link()
    p = Payment(
        job_id=job.id,
        amount=amount,
        payment_type=kind,
        payment_mode="upi_link",
        status="pending",
        razorpay_payment_link_id=link_id,
        link_url=url,
    )
    db.add(p)
    db.flush()
    if razorpay.uses_razorpay(whatsapp.current_tenant()):
        enqueue("razorpay_link", {"payment_id": str(p.id)})
    return p


@handler("razorpay_link")
def _razorpay_link(payload: dict) -> None:
    job_id = db.scalar(select(Payment.job_id).where(Payment.id == uuid.UUID(payload["payment_id"])))
    if job_id is None:
        return
    job = find(Job, job_id, "Job", lock=True)  # job before payment, as counter payments do
    p = find(Payment, payload["payment_id"], "Payment", lock=True)
    if p.status != "pending":
        return
    customer = find(Customer, job.customer_id, "Customer")
    p.razorpay_payment_link_id, p.provider_url = razorpay.create_link(
        whatsapp.current_tenant(), job, customer, p.amount, f"{job.job_number}-{secrets.token_hex(4)}"
    )
    enqueue("check_link", {"payment_id": str(p.id), "again": LINK_CHECKS}, LINK_CHECK_EVERY)


@handler("check_link")
def _check_link(payload: dict) -> None:
    """Razorpay's own "paid" notice can get lost. Ask about an open link once a day, or when staff tap Check payment."""
    p = db.scalar(select(Payment).where(Payment.id == uuid.UUID(payload["payment_id"])))
    if p is None or not p.provider_url or p.status == "captured":
        return
    if done := razorpay.paid_on(whatsapp.current_tenant(), p.razorpay_payment_link_id):
        capture_link(p.razorpay_payment_link_id, *done)
    elif payload.get("again") and p.status == "pending":
        enqueue("check_link", {**payload, "again": payload["again"] - 1}, LINK_CHECK_EVERY)


def check_payment(p: Payment) -> bool:
    """False when there is nothing to ask: the page only shows the shop's own UPI."""
    if p.status == "pending" and p.provider_url:
        enqueue("check_link", {"payment_id": str(p.id)})
        return True
    return False


@gave_up("razorpay_link")
def _razorpay_down(payload: dict, error: str) -> None:
    db.add(
        Notification(
            kind="payment_link_failed",
            title="Razorpay is not answering",
            body="The customer's payment page shows your own UPI instead. Check the keys in Shop settings.",
        )
    )


def capture_link(link_id: str, payment_id: str, amount: Decimal) -> Job | None:
    """Idempotent: webhook retries change nothing. Money that arrived is recorded even if the link was retired."""
    p = db.scalar(select(Payment).where(Payment.razorpay_payment_link_id == link_id))
    if p is None:
        db.add(
            Notification(
                kind="unmatched_payment",
                title="A payment matched no job",
                body=f"{documents.inr(amount)}, Razorpay payment {payment_id}, link {link_id}",
            )
        )
        return None
    job = find(Job, p.job_id, "Job", lock=True)  # job before payment, as counter payments do
    p = find(Payment, p.id, "Payment", lock=True)
    if p.status == "captured":
        return None
    p.status, p.razorpay_payment_id, p.amount, p.paid_at = "captured", payment_id, amount, utcnow()
    recalc(job)
    retire_links(job)
    _receipt(job, p)
    excess = job.amount_paid if job.status == "cancelled" else job.amount_paid - job.total_amount
    if excess > 0:
        _refund_due(
            job,
            excess,
            "The job is cancelled but the customer paid"
            if job.status == "cancelled"
            else "The customer paid too much:",
        )
    customer = find(Customer, job.customer_id, "Customer")
    if job.status == "cancelled":
        whatsapp.send(
            customer.phone_whatsapp,
            f"We received {documents.inr(amount)} for {job.job_number}, but this job "
            "was cancelled. We will contact you to return it.",
        )
    else:
        tail = "Paid in full." if job.balance_due == 0 else f"Balance {documents.inr(job.balance_due)}."
        whatsapp.send(
            customer.phone_whatsapp,
            f"Received {documents.inr(amount)} for {job.job_number}. {tail} Thank you!",
            template="payment_received",
            params=[documents.inr(amount), job.job_number],
        )
    db.add(Notification(kind="payment", title=f"{documents.inr(amount)} received for {job.job_number}", job_id=job.id))
    finalize(job)
    return job


def _refund_due(job: Job, amount: Decimal, why: str) -> None:
    db.add(
        Notification(
            kind="refund_due",
            title=f"Refund due on {job.job_number}",
            job_id=job.id,
            body=f"{why} {documents.inr(amount)}. Return it to them.",
        )
    )


def latest_artwork(job_id) -> ArtworkVersion | None:
    return db.scalar(
        select(ArtworkVersion)
        .where(ArtworkVersion.job_id == job_id)
        .order_by(ArtworkVersion.version_number.desc())
        .limit(1)
    )


def move_job(job: Job, status: str, *, machine=None, settlement: dict | None = None, notify: bool = True) -> Job:
    if status not in JOB_STATUSES:
        raise AppError("Unknown stage")
    if job.status == "delivered" and status != "delivered":
        raise AppError("A delivered job cannot be moved back.", 409, "ALREADY_DELIVERED")
    if job.status == "cancelled" and status != "cancelled":
        raise AppError("A cancelled job cannot be reopened.", 409, "JOB_CLOSED")
    if status in ("approved_production", "ready_pickup", "delivered"):
        art = latest_artwork(job.id)
        if art and art.approval_status != "approved":
            raise AppError(
                f"The client has not approved v{art.version_number} yet. Machine work is locked.",
                409,
                "PROOF_NOT_APPROVED",
            )
    if status in ("ready_pickup", "delivered") and status != job.status and not job.total_amount:
        raise AppError("Add a price to this job before pickup.", 409, "NO_PRICE")
    if status == "cancelled" and job.invoice_number:
        raise AppError("This job has a bill. Cancel the bill with a credit note first.", 409, "HAS_BILL")
    if machine:
        job.machine_tag = machine_tag(machine)
    if status == job.status:
        return job
    if status == "delivered":
        return _deliver(job, settlement)
    job.status = status
    if status == "cancelled":
        retire_links(job)
        if job.amount_paid > 0:
            _refund_due(job, job.amount_paid, "The job was cancelled after the customer paid")
    if status == "ready_pickup" and notify and not job.ready_sent_at:  # moving back and forth sends it once
        _announce_ready(job)
        job.ready_sent_at = utcnow()
    return job


def ready_message(job: Job, link: str = "") -> str:
    tenant = whatsapp.current_tenant()
    customer = find(Customer, job.customer_id, "Customer")
    lines = [
        f"Hi {greet(job, customer)}, your order {job.job_number} ({job.title}) is ready for pickup at {tenant.name}."
    ]
    lines += [f"Map: {tenant.google_maps_url}"] if tenant.google_maps_url else []
    lines += [f"Hours: {tenant.shop_hours}"] if tenant.shop_hours else []
    if job.balance_due > 0:
        lines.append(f"Balance due: {documents.inr(job.balance_due)}. Pay by UPI: {link or '(payment link)'}")
    return "\n".join(lines)


def tell_ready(job: Job) -> None:
    if job.status != "ready_pickup" or job.ready_sent_at:
        raise AppError("The pickup message was already sent, or the job is not ready.", 409, "NOT_READY")
    _announce_ready(job)
    job.ready_sent_at = utcnow()


def _announce_ready(job: Job) -> None:
    customer = find(Customer, job.customer_id, "Customer")
    link = payment_link(job, job.balance_due, "balance").link_url if job.balance_due > 0 else ""
    whatsapp.send(
        customer.phone_whatsapp,
        ready_message(job, link),
        template="order_ready",
        params=[greet(job, customer), job.job_number, documents.inr(job.balance_due), link or "Paid in full"],
    )


def _deliver(job: Job, settlement: dict | None) -> Job:
    if job.balance_due > 0:
        mode = (settlement or {}).get("mode")
        if not mode:
            raise AppError(
                f"{documents.inr(job.balance_due)} is still due. Record how it was settled first.",
                409,
                "BALANCE_DUE",
                {"balance_due": str(job.balance_due)},
            )
        if mode == "credit":
            job.on_credit = True
        else:
            if mode not in COUNTER_MODES:
                raise AppError("Choose how the customer paid.")
            record_payment(job, job.balance_due, mode)
    job.status, job.delivered_at = "delivered", utcnow()
    issue_invoice(job)
    finalize(job)
    return job


def finalize(job: Job) -> None:
    """Once delivered and paid: a thank-you with the review link two hours later."""
    if job.status != "delivered" or job.balance_due > 0:
        return
    already = db.scalar(
        select(BackgroundTask.id).where(
            BackgroundTask.kind == "review_request", BackgroundTask.payload_json["job_id"].astext == str(job.id)
        )
    )
    if already:
        return
    issue_invoice(job)
    enqueue("review_request", {"job_id": str(job.id)}, REVIEW_DELAY)


def issue_invoice(job: Job) -> str:
    """Made once, when staff ask or at delivery. A bill the customer holds never changes; a credit note cancels it."""
    if job.invoice_number:
        return job.invoice_pdf_url
    tenant, customer = whatsapp.current_tenant(), find(Customer, job.customer_id, "Customer")
    lines = invoice_lines(job)
    job.invoice_number, job.invoiced_at = next_invoice_number(), utcnow()
    job.invoice_json = pricing.to_json(
        {
            "title": tax.document_title(tenant),
            "gstin": tenant.gstin,
            "place_of_supply": tax.place_of_supply(tenant, customer),
            "interstate": tax.is_interstate(tenant, customer),
            "lines": lines,
            "total": job.total_amount,
            "gst": job.gst_amount,
            "paid": job.amount_paid,
            "customer": {
                "name": customer.name,
                "company": customer.company_name,
                "gstin": customer.gstin,
                "address": customer.address,
            },
        }
    )
    job.invoice_pdf_url = storage.save(documents.invoice_pdf(tenant, customer, job, lines), "invoices", "pdf")
    return job.invoice_pdf_url


BIG_BILL = Decimal(50_000)  # from here on, a tax invoice must carry the customer's address


def bill_gaps(job: Job) -> list[str]:
    """What the tax rules want on this bill and is not there yet. Staff are asked, never stopped."""
    tenant = whatsapp.current_tenant()
    if job.invoice_number or not job.total_amount or not tax.charges_gst(tenant):
        return []
    customer, gaps = find(Customer, job.customer_id, "Customer"), []
    if job.total_amount >= BIG_BILL and not customer.address:
        gaps.append("Add the customer's address. Bills of ₹50,000 or more need it.")
    if customer.gstin and any(not l["hsn"] for l in invoice_lines(job)):
        gaps.append("Add the HSN or SAC code. This customer has a GSTIN and needs it on the bill.")
    return gaps


def _quote_of(job: Job) -> Quote | None:
    quote = db.scalar(select(Quote).where(Quote.id == job.quote_id)) if job.quote_id else None
    return quote if quote and quote.line_items_json else None


def credit_note(job: Job, reason: str, by: str) -> None:
    """Cancel a wrong bill. It stays on the job, and a fresh bill can then be made."""
    if not job.invoice_number:
        raise AppError("This job has no bill to cancel.", 409, "NO_BILL")
    tenant, customer = whatsapp.current_tenant(), find(Customer, job.customer_id, "Customer")
    number, now = next_credit_number(), utcnow()
    pdf = storage.save(documents.credit_note_pdf(tenant, customer, job, number, reason, now), "invoices", "pdf")
    job.cancelled_bills_json = [
        *job.cancelled_bills_json,
        {
            "number": job.invoice_number,
            "at": (job.invoiced_at or now).isoformat(),
            "pdf": job.invoice_pdf_url,
            "bill": job.invoice_json,
            "credit_number": number,
            "credit_at": now.isoformat(),
            "credit_pdf": pdf,
            "reason": reason,
            "by": by,
        },
    ]
    job.invoice_number, job.invoiced_at, job.invoice_pdf_url, job.invoice_json = None, None, "", {}


def invoice_lines(job: Job) -> list[dict]:
    """One line per quoted item when the job came from a quote whose amounts still match, else one line for the job."""
    D = pricing.money
    quote = _quote_of(job)
    if quote:
        codes = {
            str(i.id): i.hsn_code
            for i in db.scalars(
                select(RateCardItem).where(
                    RateCardItem.id.in_({uuid.UUID(l["item_id"]) for l in quote.line_items_json if l.get("item_id")})
                )
            )
        }
        lines = [
            {
                "name": l["name"],
                "detail": l.get("detail", ""),
                "hsn": l.get("hsn") or codes.get(l.get("item_id"), ""),
                "quantity": l["quantity"],
                "unit": l.get("unit", "pcs"),
                "taxable": D(l["taxable"]),
                "percent": D(l["gst_percent"]),
                "gst": D(l["gst"]),
            }
            for l in quote.line_items_json
        ]
        if len(lines) > 1 or lines[0]["quantity"] == job.quantity:
            if quote.total_amount != job.total_amount:  # the price was changed on the job
                lines = [
                    {**l, "percent": l["gst_percent"]}
                    for l in pricing.apportion([{**l, "gst_percent": l["percent"]} for l in lines], job.total_amount)
                ]
            if sum(l["gst"] for l in lines) == job.gst_amount:
                return lines
    taxable = job.total_amount - job.gst_amount
    percent = (job.gst_amount * 100 / taxable).quantize(Decimal(1)) if taxable and job.gst_amount else ZERO
    return [
        {
            "name": job.title,
            "detail": job.specifications_text,
            "hsn": job.hsn_code,
            "quantity": job.quantity,
            "unit": "pcs",
            "taxable": taxable,
            "percent": percent,
            "gst": job.gst_amount,
        }
    ]


@handler("review_request")
def _review(payload: dict) -> None:
    job = find(Job, payload["job_id"], "Job")
    customer = find(Customer, job.customer_id, "Customer")
    tenant = whatsapp.current_tenant()
    if not tenant.google_review_url:
        return
    whatsapp.send(
        customer.phone_whatsapp,
        f"Thank you for choosing {tenant.name}, {customer.name}! A short review helps us a lot: "
        f"{tenant.google_review_url}",
        template="review_request",
        params=[customer.name, tenant.name, tenant.google_review_url],
    )


def add_artwork(
    job: Job,
    data: bytes,
    filename: str,
    *,
    proof_source: bytes | None = None,
    print_pdf: bytes | None = None,
    print_svg: bytes | None = None,
    bulk_rows: int = 0,
    merge: dict | None = None,
    tell: bool = True,
) -> ArtworkVersion:
    """New version: stamp a proof, pull the job back to proof stage and message the client."""
    import hashlib

    if job.status in ("delivered", "cancelled"):
        raise AppError("This job is closed.", 409, "JOB_CLOSED")
    tenant = whatsapp.current_tenant()
    pages, proof_pdf = heavy(
        proof.build_proof, proof_source or data, "proof.pdf" if proof_source else filename, tenant.name
    )
    last = latest_artwork(job.id)
    source = storage.save(data, "artwork", storage.ext_of(filename))
    ready = source if print_pdf is data else storage.save(print_pdf, "print", "pdf") if print_pdf else ""
    art = ArtworkVersion(
        job_id=job.id,
        version_number=(last.version_number if last else 0) + 1,
        source_file_url=source,
        proof_watermarked_url=storage.save(proof_pdf, "proofs", "pdf"),
        proof_pages_json=[storage.save(p, "proofs", "jpg") for p in pages],
        print_ready_pdf_url=ready,
        print_ready_svg_url=storage.save(print_svg, "print", "svg") if print_svg else "",
        artwork_hash=hashlib.sha256(print_pdf or data).hexdigest(),
        is_bulk_merge=bool(bulk_rows),
        bulk_row_count=bulk_rows,
        approval_token=secrets.token_urlsafe(32),
        approval_status="pending",
        merge_json=merge or {},
    )
    db.add(art)
    job.status = "proof_sent"
    db.flush()
    if not tell:
        return art
    customer = find(Customer, job.customer_id, "Customer")
    url = proof_url(art)
    whatsapp.send(
        customer.phone_whatsapp,
        f"Hi {greet(job, customer)}, please check the proof (v{art.version_number}) for {job.title} and approve it: {url}",
        template="proof_ready",
        params=[greet(job, customer), job.title, url],
    )
    return art


EDITABLE = {
    "title": "Job title",
    "specifications_text": "Notes",
    "quantity": "Quantity",
    "due_at": "Delivery",
    "total_amount": "Total",
    "hsn_code": "HSN or SAC code",
}


def edit_job(job: Job, changes: dict, by: str, *, gst_percent=None, reason: str = "") -> None:
    """Apply checked values and keep what they were. Changing the total keeps the job's GST rate."""
    charges = tax.charges_gst(
        whatsapp.current_tenant()
    )  # read first: the row is not valid until the sums below are done
    log = []
    old_total, old_gst = job.total_amount, job.gst_amount
    for field, new in changes.items():
        old = getattr(job, field)
        if old == new:
            continue
        setattr(job, field, new)
        log.append({"what": EDITABLE[field], "from": _shown(old), "to": _shown(new)})
    if job.invoice_number and (
        job.total_amount != old_total
        or gst_percent is not None
        or "quantity" in changes
        and any(c["what"] == EDITABLE["quantity"] for c in log)
    ):
        raise AppError(
            "This job has a bill. Cancel the bill with a credit note before changing the price.", 409, "HAS_BILL"
        )
    if job.total_amount < job.amount_paid:
        raise AppError("Total cannot be less than what is already paid.")
    if job.total_amount != old_total or gst_percent is not None:
        if gst_percent is None and not old_total:
            gst_percent = 18  # the same default as a new job
        if gst_percent is None and (quote := _quote_of(job)):  # each item keeps its own rate
            job.gst_amount = sum((l["gst"] for l in pricing.apportion(quote.line_items_json, job.total_amount)), ZERO)
        elif gst_percent is None:
            job.gst_amount = pricing.money(job.total_amount * old_gst / old_total)
        else:
            job.gst_amount = pricing.gst_from_inclusive(job.total_amount, Decimal(gst_percent) if charges else ZERO)
        job.balance_due = max(job.total_amount - job.amount_paid, ZERO)
        recalc(job)
        retire_links(job)
    if reason and log:
        log[-1]["why"] = reason
    if log:
        db.add(ChangeLog(job_id=job.id, by_name=by, changes_json=log))


def _shown(value) -> str:
    if isinstance(value, Decimal):
        return documents.inr(value)
    if isinstance(value, datetime):
        return value.astimezone(tax.IST).strftime("%d %b %Y, %I:%M %p")
    return "" if value is None else str(value)


def change_phone(customer: Customer, phone: str, by: str) -> None:
    """Correct a mistyped number. Two customers cannot share one."""
    e164 = normalize_phone(phone)
    if not e164:
        raise AppError("Enter a valid WhatsApp number, such as 98470 12345.")
    if e164 == customer.phone_whatsapp:
        return
    other = db.scalar(select(Customer).where(Customer.phone_whatsapp == e164))
    if other:
        raise AppError(
            f"This number already belongs to {other.name}. To move one job to them, edit the job.", 409, "PHONE_TAKEN"
        )
    db.add(
        ChangeLog(
            customer_id=customer.id,
            by_name=by,
            changes_json=[{"what": "WhatsApp number", "from": customer.phone_whatsapp, "to": e164}],
        )
    )
    customer.phone_whatsapp = e164


def change_job_customer(job: Job, name: str, phone: str, by: str) -> None:
    """The number was typed wrong on this job. Fix the customer if this is their only job, else move the job."""
    e164 = normalize_phone(phone)
    if not e164:
        raise AppError("Enter a valid WhatsApp number, such as 98470 12345.")
    old = find(Customer, job.customer_id, "Customer")
    if e164 == old.phone_whatsapp:
        return
    if job.invoice_number:
        raise AppError("This job has a bill. Cancel the bill with a credit note first.", 409, "HAS_BILL")
    taken = db.scalar(select(Customer.id).where(Customer.phone_whatsapp == e164))
    others = db.scalar(select(func.count(Job.id)).where(Job.customer_id == old.id, Job.id != job.id))
    if not taken and not others:
        db.add(
            ChangeLog(
                job_id=job.id,
                by_name=by,
                changes_json=[{"what": "WhatsApp number", "from": old.phone_whatsapp, "to": e164}],
            )
        )
        change_phone(old, phone, by)
        return
    new = get_or_create_customer(name or old.name, phone)
    job.customer_id = new.id
    for row in sorted((old, new), key=lambda c: str(c.id)):  # one lock order, so two moves cannot block each other
        recount(find(Customer, row.id, "Customer", lock=True))
    db.add(
        ChangeLog(
            job_id=job.id,
            by_name=by,
            changes_json=[
                {
                    "what": "Customer",
                    "from": f"{old.name}, {old.phone_whatsapp}",
                    "to": f"{new.name}, {new.phone_whatsapp}",
                }
            ],
        )
    )


def proof_url(art: ArtworkVersion) -> str:
    return f"{base_url()}/proof/{art.approval_token}"


def convert_quote(
    quote: Quote, advance: bool = True, *, amount=None, title: str = "", due_at=None
) -> tuple[Job, Payment | None]:
    quote = find(Quote, quote.id, "Quote", lock=True)
    if quote.status == "converted":
        raise AppError("This quote is already a job.", 409, "ALREADY_CONVERTED")
    if not quote.line_items_json or quote.total_amount <= 0:
        raise AppError("This quote has no price yet.")
    first, more = quote.line_items_json[0], len(quote.line_items_json) - 1
    customer = find(Customer, quote.customer_id, "Customer")
    job = create_job(
        customer=customer,
        title=title or first["name"] + (f" + {more} more" if more else ""),
        category=first["category"],
        total=quote.total_amount,
        gst=quote.gst_amount,
        quantity=first["quantity"],
        quote_id=quote.id,
        due_at=due_at or parse_due(first.get("due_at")),
        specs="\n".join(f"{l['name']}: {l['detail']}" if more else l["detail"] for l in quote.line_items_json)
        + (f"\nCheck the date: customer wrote “{first['date_note']}”" if first.get("date_note") else ""),
    )
    quote.status = "converted"
    ask = (
        pricing.money(pricing.num(amount, "Advance", strict=True))
        if amount
        else pricing.whole_rupees(quote.total_amount / 2)
    )
    if ask > quote.total_amount:
        raise AppError("The advance cannot be more than the total.")
    return job, payment_link(job, ask, "advance") if advance and ask > 0 else None
