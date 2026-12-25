"""Job lifecycle: create, move, pay, deliver, invoice."""
import secrets
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from ..db import current_tenant_id, db
from ..engines import pricing, proof
from ..errors import AppError
from ..models import (
    CATEGORIES, JOB_STATUSES, MACHINE_TAGS, ArtworkVersion, BackgroundTask, Customer, Job, Notification, Payment, Quote,
    RateCardItem, Tenant,
    utcnow,
)
from . import documents, razorpay, storage, whatsapp
from . import gst as tax
from .nlp import normalize_phone
from .security import base_url
from .tasks import enqueue, handler

REVIEW_DELAY = timedelta(hours=2)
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
    return db.scalar(select(Tenant).where(Tenant.id == current_tenant_id()).with_for_update(key_share=True)
                     .execution_options(populate_existing=True))


def next_number(field: str) -> int:
    tenant = _locked_tenant()
    value = getattr(tenant, field)
    setattr(tenant, field, value + 1)
    return value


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
    db.execute(insert(Customer).values(
        tenant_id=current_tenant_id(), name=(name or "").strip()[:160] or e164, phone_whatsapp=e164,
        company_name=company.strip()[:160]).on_conflict_do_nothing())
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
    return d


def machine_tag(value):
    if value and value not in MACHINE_TAGS:
        raise AppError("Unknown machine")
    return value or None


def create_job(*, customer: Customer, title: str, category: str, total, gst=None, quantity=1, specs="", due_at=None,
               machine=None, quote_id=None, gst_percent=18, hsn="") -> Job:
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
        job_number=f"JOB-{next_number('next_job_number')}", customer_id=customer.id, quote_id=quote_id,
        title=title.strip()[:200], category=category, machine_tag=machine_tag(machine), specifications_text=specs or "",
        hsn_code=tax.hsn_code(hsn),
        quantity=pricing.quantity(quantity), status="new", due_at=due_at, total_amount=total,
        gst_amount=gst if gst is not None else pricing.gst_from_inclusive(total, percent),
        amount_paid=ZERO, balance_due=total, payment_status="unpaid" if total else "paid", on_credit=False)
    db.add(job)
    db.flush()
    db.refresh(customer, ["total_orders"])
    return job


def recalc(job: Job) -> None:
    """amount_paid is always the sum of captured payments."""
    db.flush()
    paid = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(
        Payment.job_id == job.id, Payment.status == "captured"))
    job.amount_paid = pricing.money(paid)
    job.balance_due = max(job.total_amount - job.amount_paid, ZERO)
    job.payment_status = "paid" if job.balance_due == 0 else "partial" if job.amount_paid else "unpaid"
    db.flush()
    customer = find(Customer, job.customer_id, "Customer", lock=True)
    customer.total_spend = pricing.money(db.scalar(
        select(func.coalesce(func.sum(Job.amount_paid), 0)).where(Job.customer_id == customer.id)))


def _payment_type(job: Job, amount: Decimal) -> str:
    if amount >= job.total_amount:
        return "full"
    return "balance" if amount >= job.balance_due else "advance"


def record_payment(job: Job, amount, mode: str) -> Payment:
    if mode not in COUNTER_MODES:
        raise AppError("Choose how the customer paid.")
    _not_cancelled(job)
    amount = pricing.money(pricing.num(amount, "Amount", strict=True))
    if amount > job.balance_due:
        raise AppError(f"That is more than the balance of {documents.inr(job.balance_due)}.")
    p = Payment(job_id=job.id, amount=amount, payment_type=_payment_type(job, amount), payment_mode=mode,
                status="captured", paid_at=utcnow())
    db.add(p)
    recalc(job)
    retire_links(job)
    finalize(job)
    return p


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
    enqueue("cancel_link", {"link_id": p.razorpay_payment_link_id})


@handler("cancel_link")
def _cancel_at_provider(payload: dict) -> None:
    razorpay.cancel_link(whatsapp.current_tenant(), payload["link_id"])


def payment_link(job: Job, amount: Decimal, kind: str) -> Payment:
    """Reuse a pending link for the same amount so a re-drag does not create duplicates."""
    _not_cancelled(job)
    existing = db.scalar(select(Payment).where(
        Payment.job_id == job.id, Payment.status == "pending", Payment.amount == amount))
    if existing:
        return existing
    for old in db.scalars(select(Payment).where(Payment.job_id == job.id, Payment.status == "pending")):
        _cancel(old)  # one live link per job, so nobody pays twice
    customer = find(Customer, job.customer_id, "Customer")
    link_id, url = razorpay.create_link(whatsapp.current_tenant(), job, customer, amount,
                                        f"{job.job_number}-{secrets.token_hex(4)}")
    p = Payment(job_id=job.id, amount=amount, payment_type=kind, payment_mode="upi_link", status="pending",
                razorpay_payment_link_id=link_id, link_url=url)
    db.add(p)
    db.flush()
    return p


def capture_link(link_id: str, payment_id: str, amount: Decimal) -> Job | None:
    """Idempotent: webhook retries change nothing. Money that arrived is recorded even if the link was retired."""
    p = db.scalar(select(Payment).where(Payment.razorpay_payment_link_id == link_id))
    if p is None:
        db.add(Notification(kind="unmatched_payment", title="A payment matched no job",
                            body=f"{documents.inr(amount)}, Razorpay payment {payment_id}, link {link_id}"))
        return None
    job = find(Job, p.job_id, "Job", lock=True)  # job before payment, as counter payments do
    p = find(Payment, p.id, "Payment", lock=True)
    if p.status == "captured":
        return None
    p.status, p.razorpay_payment_id, p.amount, p.paid_at = "captured", payment_id, amount, utcnow()
    recalc(job)
    retire_links(job)
    excess = job.amount_paid if job.status == "cancelled" else job.amount_paid - job.total_amount
    if excess > 0:
        _refund_due(job, excess, "The job is cancelled but the customer paid" if job.status == "cancelled"
                    else "The customer paid too much:")
    customer = find(Customer, job.customer_id, "Customer")
    tail = "Paid in full." if job.balance_due == 0 else f"Balance {documents.inr(job.balance_due)}."
    whatsapp.send(customer.phone_whatsapp, f"Received {documents.inr(amount)} for {job.job_number}. {tail} Thank you!",
                  template="payment_received", params=[documents.inr(amount), job.job_number])
    db.add(Notification(kind="payment", title=f"{documents.inr(amount)} received for {job.job_number}", job_id=job.id))
    finalize(job)
    return job


def _refund_due(job: Job, amount: Decimal, why: str) -> None:
    db.add(Notification(kind="refund_due", title=f"Refund due on {job.job_number}", job_id=job.id,
                        body=f"{why} {documents.inr(amount)}. Return it to them."))


def latest_artwork(job_id) -> ArtworkVersion | None:
    return db.scalar(select(ArtworkVersion).where(ArtworkVersion.job_id == job_id)
                     .order_by(ArtworkVersion.version_number.desc()).limit(1))


def move_job(job: Job, status: str, *, machine=None, settlement: dict | None = None) -> Job:
    if status not in JOB_STATUSES:
        raise AppError("Unknown stage")
    if job.status == "delivered" and status != "delivered":
        raise AppError("A delivered job cannot be moved back.", 409, "ALREADY_DELIVERED")
    if job.status == "cancelled" and status != "cancelled":
        raise AppError("A cancelled job cannot be reopened.", 409, "JOB_CLOSED")
    if status in ("approved_production", "ready_pickup", "delivered"):
        art = latest_artwork(job.id)
        if art and art.approval_status != "approved":
            raise AppError(f"The client has not approved v{art.version_number} yet. Machine work is locked.", 409,
                           "PROOF_NOT_APPROVED")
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
    if status == "ready_pickup":
        _announce_ready(job)
    return job


def _announce_ready(job: Job) -> None:
    tenant = whatsapp.current_tenant()
    customer = find(Customer, job.customer_id, "Customer")
    lines = [f"Hi {customer.name}, your order {job.job_number} ({job.title}) is ready for pickup at {tenant.name}."]
    lines += [f"Map: {tenant.google_maps_url}"] if tenant.google_maps_url else []
    lines += [f"Hours: {tenant.shop_hours}"] if tenant.shop_hours else []
    link = ""
    if job.balance_due > 0:
        link = payment_link(job, job.balance_due, "balance").link_url
        lines.append(f"Balance due: {documents.inr(job.balance_due)}. Pay by UPI: {link}")
    whatsapp.send(customer.phone_whatsapp, "\n".join(lines), template="order_ready",
                  params=[customer.name, job.job_number, documents.inr(job.balance_due), link or "Paid in full"])


def _deliver(job: Job, settlement: dict | None) -> Job:
    if job.balance_due > 0:
        mode = (settlement or {}).get("mode")
        if not mode:
            raise AppError(f"{documents.inr(job.balance_due)} is still due. Record how it was settled first.", 409,
                           "BALANCE_DUE", {"balance_due": str(job.balance_due)})
        if mode == "credit":
            job.on_credit = True
        else:
            if mode not in COUNTER_MODES:
                raise AppError("Choose how the customer paid.")
            record_payment(job, job.balance_due, mode)
    job.status, job.delivered_at = "delivered", utcnow()
    finalize(job)
    return job


def finalize(job: Job) -> None:
    """Once delivered and paid: invoice, then a thank-you with the review link two hours later."""
    if job.status != "delivered" or job.balance_due > 0:
        return
    already = db.scalar(select(BackgroundTask.id).where(
        BackgroundTask.kind == "review_request", BackgroundTask.payload_json["job_id"].astext == str(job.id)))
    if already:
        return
    issue_invoice(job)
    enqueue("review_request", {"job_id": str(job.id)}, REVIEW_DELAY)


def issue_invoice(job: Job) -> str:
    """A credit sale is invoiced on delivery day with the balance shown, so this can run before payment."""
    if not job.invoice_number:
        job.invoice_number = next_invoice_number()
    customer = find(Customer, job.customer_id, "Customer")
    job.invoice_pdf_url = storage.save(
        documents.invoice_pdf(whatsapp.current_tenant(), customer, job, invoice_lines(job)), "invoices", "pdf")
    return job.invoice_pdf_url


def invoice_lines(job: Job) -> list[dict]:
    """One line per quoted item when the job came from a quote whose amounts still match, else one line for the job."""
    D = pricing.money
    quote = db.scalar(select(Quote).where(Quote.id == job.quote_id)) if job.quote_id else None
    if quote and quote.line_items_json:
        codes = {str(i.id): i.hsn_code for i in db.scalars(select(RateCardItem).where(
            RateCardItem.id.in_({uuid.UUID(l["item_id"]) for l in quote.line_items_json if l.get("item_id")})))}
        lines = [{"name": l["name"], "detail": l.get("detail", ""), "hsn": l.get("hsn") or codes.get(l.get("item_id"), ""),
                  "quantity": l["quantity"], "taxable": D(l["taxable"]), "percent": D(l["gst_percent"]), "gst": D(l["gst"])}
                 for l in quote.line_items_json]
        if (sum(l["taxable"] + l["gst"] for l in lines) == job.total_amount
                and sum(l["gst"] for l in lines) == job.gst_amount):
            return lines
    taxable = job.total_amount - job.gst_amount
    percent = (job.gst_amount * 100 / taxable).quantize(Decimal(1)) if taxable and job.gst_amount else ZERO
    return [{"name": job.title, "detail": job.specifications_text, "hsn": job.hsn_code, "quantity": job.quantity,
             "taxable": taxable, "percent": percent, "gst": job.gst_amount}]


@handler("review_request")
def _review(payload: dict) -> None:
    job = find(Job, payload["job_id"], "Job")
    customer = find(Customer, job.customer_id, "Customer")
    tenant = whatsapp.current_tenant()
    if not tenant.google_review_url:
        return
    whatsapp.send(customer.phone_whatsapp,
                  f"Thank you for choosing {tenant.name}, {customer.name}! A short review helps us a lot: "
                  f"{tenant.google_review_url}", template="review_request",
                  params=[customer.name, tenant.name, tenant.google_review_url])


def add_artwork(job: Job, data: bytes, filename: str, *, proof_source: bytes | None = None, print_pdf: bytes | None = None,
                print_svg: bytes | None = None, bulk_rows: int = 0) -> ArtworkVersion:
    """New version: stamp a proof, pull the job back to proof stage and message the client."""
    import hashlib
    if job.status in ("delivered", "cancelled"):
        raise AppError("This job is closed.", 409, "JOB_CLOSED")
    tenant = whatsapp.current_tenant()
    pages, proof_pdf = proof.build_proof(proof_source or data, "proof.pdf" if proof_source else filename, tenant.name)
    last = latest_artwork(job.id)
    art = ArtworkVersion(
        job_id=job.id, version_number=(last.version_number if last else 0) + 1,
        source_file_url=storage.save(data, "artwork", storage.ext_of(filename)),
        proof_watermarked_url=storage.save(proof_pdf, "proofs", "pdf"),
        proof_pages_json=[storage.save(p, "proofs", "png") for p in pages],
        print_ready_pdf_url=storage.save(print_pdf, "print", "pdf") if print_pdf else "",
        print_ready_svg_url=storage.save(print_svg, "print", "svg") if print_svg else "",
        artwork_hash=hashlib.sha256(print_pdf or data).hexdigest(), is_bulk_merge=bool(bulk_rows),
        bulk_row_count=bulk_rows, approval_token=secrets.token_urlsafe(32), approval_status="pending")
    db.add(art)
    job.status = "proof_sent"
    db.flush()
    customer = find(Customer, job.customer_id, "Customer")
    url = proof_url(art)
    whatsapp.send(customer.phone_whatsapp,
                  f"Hi {customer.name}, please check the proof (v{art.version_number}) for {job.title} and approve it: {url}",
                  template="proof_ready", params=[customer.name, job.title, url])
    return art


def proof_url(art: ArtworkVersion) -> str:
    return f"{base_url()}/proof/{art.approval_token}"


def convert_quote(quote: Quote, advance: bool = True) -> tuple[Job, Payment | None]:
    quote = find(Quote, quote.id, "Quote", lock=True)
    if quote.status == "converted":
        raise AppError("This quote is already a job.", 409, "ALREADY_CONVERTED")
    if not quote.line_items_json or quote.total_amount <= 0:
        raise AppError("This quote has no price yet.")
    first = quote.line_items_json[0]
    customer = find(Customer, quote.customer_id, "Customer")
    job = create_job(
        customer=customer, title=first["name"], category=first["category"], total=quote.total_amount,
        gst=quote.gst_amount, quantity=first["quantity"], quote_id=quote.id,
        due_at=parse_due(first.get("due_at")), specs="\n".join(l["detail"] for l in quote.line_items_json))
    quote.status = "converted"
    half = pricing.money(quote.total_amount / 2)
    return job, payment_link(job, half, "advance") if advance and half > 0 else None
