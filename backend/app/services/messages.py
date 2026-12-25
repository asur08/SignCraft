"""The messages staff send with one tap. They always see the words first, so each one can be written without sending."""

from sqlalchemy import func, select

from ..db import db
from ..errors import AppError
from ..models import Customer, Job, Quote, WhatsAppMessage
from . import documents, jobs, whatsapp
from .security import base_url, public_file_url

KINDS = ("track", "payment", "bill", "proof", "late")


def track_url(job: Job) -> str:
    return f"{base_url()}/track/{job.track_token}"


def for_job(job: Job, kind: str, *, make_link: bool = False) -> dict:
    """{text, template, params, ...} ready for whatsapp.send. A payment link is only made when it is really sent."""
    if kind not in KINDS:
        raise AppError("Unknown message.")
    customer = jobs.find(Customer, job.customer_id, "Customer")
    name = jobs.greet(job, customer)
    if kind == "track":
        url = track_url(job)
        return _words(
            f"Hi {name}, follow your order {job.job_number} here: {url}", "order_link", name, job.job_number, url
        )
    if kind == "payment":
        if job.balance_due <= 0 or job.status == "cancelled":
            raise AppError("Nothing is due on this job.", 409, "NOTHING_DUE")
        due = documents.inr(job.balance_due)
        url = jobs.payment_link(job, job.balance_due, "balance").link_url if make_link else "(payment link)"
        text = f"Hi {name}, {due} is due for order {job.job_number} ({job.title}). Pay by UPI here: {url}"
        return _words(text, "balance_due", name, due, job.job_number, url)
    if kind == "bill":
        if not job.invoice_number:
            raise AppError("Make the bill first.", 409, "NO_BILL")
        total = documents.inr(job.total_amount)
        text = f"Hi {name}, here is your bill {job.invoice_number} for {total}. Thank you!"
        params = (name, job.invoice_number, total, public_file_url(job.invoice_pdf_url))
        filename = f"{job.invoice_number.replace('/', '-')}.pdf"
        return {**_words(text, "bill_ready", *params), "document": job.invoice_pdf_url, "filename": filename}
    if kind == "proof":
        art = jobs.latest_artwork(job.id)
        if art is None or art.approval_status != "pending":
            raise AppError("No proof is waiting for this customer.", 409, "NO_PROOF")
        url = jobs.proof_url(art)
        text = f"Hi {name}, we are waiting for your yes on the proof for {job.title}. Please check it here: {url}"
        return _words(text, "proof_ready", name, job.title, url)
    text = (
        f"Hi {name}, your order {job.job_number} ({job.title}) is taking a little longer. "
        "We will message you when it is ready. Sorry for the wait."
    )
    return _words(text, "order_late", name, job.job_number)


def for_quote(quote: Quote) -> dict:
    customer = jobs.find(Customer, quote.customer_id, "Customer")
    if quote.status != "sent":
        raise AppError("Only an estimate that was sent can be followed up.", 409, "NOT_SENT")
    total = documents.inr(quote.total_amount)
    text = (
        f"Hi {customer.name}, did you see our estimate {quote.quote_number} for {total}? "
        "Reply yes to confirm, or tell us what to change."
    )
    params = (customer.name, quote.quote_number, total, public_file_url(quote.pdf_url))
    return {
        **_words(text, "estimate_ready", *params),
        "document": quote.pdf_url,
        "filename": f"{quote.quote_number}.pdf",
    }


def _words(text: str, template: str, *params: str) -> dict:
    return {"text": text, "template": template, "params": list(params)}


def send(phone: str, message: dict, about: str) -> WhatsAppMessage:
    return whatsapp.send(
        phone,
        message["text"],
        template=message["template"],
        params=message["params"],
        document=message.get("document", ""),
        filename=message.get("filename", ""),
        about=about,
    )


def last_sent(abouts: list[str]) -> dict:
    """When each reminder last went out, so nobody is reminded twice by accident."""
    key = WhatsAppMessage.payload_json["about"].astext
    rows = db.execute(select(key, func.max(WhatsAppMessage.created_at)).where(key.in_(abouts)).group_by(key))
    return dict(rows.all())
