from flask import Blueprint, Response, request
from sqlalchemy import select

from ..db import db
from ..engines import pricing
from ..errors import AppError
from ..models import ArtworkVersion, Customer, Job, Notification, Payment, User
from ..services import jobs as svc
from ..services import nlp, storage
from ..services.gst import rate as gst_rate
from .common import artwork_json, body, job_json, ok, payment_json, roles, text, upload

bp = Blueprint("jobs", __name__)
PROOF_TYPES = ("pdf", "png", "jpg", "jpeg")


def serialize(jobs: list[Job]) -> list[dict]:
    """Three queries in total, however many jobs."""
    customers = {c.id: c for c in db.scalars(select(Customer).where(Customer.id.in_({j.customer_id for j in jobs})))}
    arts = {}
    for a in db.scalars(select(ArtworkVersion).where(ArtworkVersion.job_id.in_([j.id for j in jobs]))
                        .order_by(ArtworkVersion.version_number)):
        arts[a.job_id] = a
    return [job_json(j, customers[j.customer_id], arts.get(j.id)) for j in jobs]


@bp.get("/jobs")
def list_jobs():
    q = select(Job).where(Job.status != "cancelled")
    if request.args.get("delivered") != "1":
        q = q.where(Job.status != "delivered")
    return ok(serialize(list(db.scalars(q.order_by(Job.due_at.asc().nulls_last(), Job.created_at).limit(500)))))


@bp.get("/jobs/<job_id>")
def get_job(job_id):
    job = svc.find(Job, job_id, "Job")
    arts = db.scalars(select(ArtworkVersion).where(ArtworkVersion.job_id == job.id)
                      .order_by(ArtworkVersion.version_number.desc()))
    pays = db.scalars(select(Payment).where(Payment.job_id == job.id).order_by(Payment.created_at.desc()))
    return ok({**serialize([job])[0], "versions": [artwork_json(a) for a in arts],
               "payments": [payment_json(p) for p in pays]})


@bp.post("/jobs")
@roles("counter_staff", "designer")
def create():
    d = body()
    customer = svc.get_or_create_customer(text(d, "customer_name", 160, "Enter the customer's name."),
                                          text(d, "phone", 30, "Enter a WhatsApp number."))
    job = svc.create_job(
        customer=customer, title=text(d, "title", 200, "Give the job a title."), category=text(d, "category", 40),
        total=d.get("total_amount") or 0, quantity=d.get("quantity") or 1, specs=text(d, "specifications", 5000),
        due_at=svc.parse_due(d.get("due_at")), machine=d.get("machine"), gst_percent=gst_rate(d.get("gst_percent", 18)),
        hsn=d.get("hsn_code"))
    advance = pricing.num(d.get("advance_paid") or 0, "Advance")
    if advance > 0:
        svc.record_payment(job, advance, text(d, "payment_mode", 20))
    db.commit()
    return ok(serialize([job])[0], 201)


@bp.post("/jobs/smart-paste")
@roles("counter_staff", "designer")
def smart_paste():
    return ok(nlp.parse_job(text(body(), "text", 4000, "Paste or say the order first.")))


@bp.patch("/jobs/<job_id>")
@roles("counter_staff", "designer")
def update(job_id):
    d, job = body(), svc.find(Job, job_id, "Job", lock=True)
    if job.status == "delivered":
        raise AppError("A delivered job cannot be edited.", 409, "ALREADY_DELIVERED")
    if "title" in d:
        job.title = text(d, "title", 200, "Give the job a title.")
    if "specifications" in d:
        job.specifications_text = text(d, "specifications", 5000)
    if "machine" in d:
        job.machine_tag = svc.machine_tag(d["machine"])
    if "due_at" in d:
        job.due_at = svc.parse_due(d["due_at"])
    if "assigned_to" in d:
        job.assigned_to_user_id = svc.find(User, d["assigned_to"], "User").id if d["assigned_to"] else None
    if "total_amount" in d:
        total = pricing.money(pricing.num(d["total_amount"], "Total"))
        if total < job.amount_paid:
            raise AppError("Total cannot be less than what is already paid.")
        ratio = job.gst_amount / job.total_amount if job.total_amount else 0
        job.total_amount, job.gst_amount = total, pricing.money(total * ratio)
        job.balance_due = total - job.amount_paid
        svc.recalc(job)
        svc.retire_links(job)
    db.commit()
    return ok(serialize([job])[0])


@bp.post("/jobs/<job_id>/move")
def move(job_id):
    d = body()
    job = svc.find(Job, job_id, "Job", lock=True)
    settlement = d.get("settlement") if isinstance(d.get("settlement"), dict) else None
    if (d.get("status") in ("delivered", "cancelled")) or settlement:
        _require_counter()
    svc.move_job(job, d.get("status"), machine=d.get("machine"), settlement=settlement)
    db.commit()
    return ok(serialize([job])[0])


@roles("counter_staff")
def _require_counter():
    """Only counter staff and the owner may take money or close a job."""


@bp.post("/jobs/<job_id>/payments")
@roles("counter_staff")
def pay(job_id):
    d, job = body(), svc.find(Job, job_id, "Job", lock=True)
    svc.record_payment(job, d.get("amount"), text(d, "mode", 20))
    db.commit()
    return ok(serialize([job])[0], 201)


@bp.post("/jobs/<job_id>/payment-link")
@roles("counter_staff")
def link(job_id):
    job = svc.find(Job, job_id, "Job", lock=True)
    if job.balance_due <= 0:
        raise AppError("This job is already paid.")
    p = svc.payment_link(job, job.balance_due, "balance")
    db.commit()
    return ok(payment_json(p), 201)


@bp.post("/jobs/<job_id>/artwork")
@roles("designer", "counter_staff")
def artwork(job_id):
    job = svc.find(Job, job_id, "Job", lock=True)
    data, name = upload("file", PROOF_TYPES)
    art = svc.add_artwork(job, data, name, print_pdf=data if storage.ext_of(name) == "pdf" else None)
    db.commit()
    return ok(artwork_json(art), 201)


@bp.post("/jobs/<job_id>/invoice")
@roles("counter_staff")
def invoice(job_id):
    job = svc.find(Job, job_id, "Job", lock=True)
    if job.status != "delivered":
        raise AppError("An invoice can be made after delivery.")
    svc.issue_invoice(job)
    db.commit()
    return ok(serialize([job])[0])


@bp.get("/files/<path:key>")
def download(key):
    data = storage.load(key)
    inline = storage.ext_of(key) in ("pdf", "png", "jpg", "jpeg")  # never render SVG from our own origin
    return Response(data, mimetype=storage.content_type(key), headers={
        "Content-Disposition": f"{'inline' if inline else 'attachment'}; filename=\"{key.rsplit('/', 1)[-1]}\""})


@bp.get("/notifications")
def notifications():
    rows = db.scalars(select(Notification).order_by(Notification.created_at.desc()).limit(40))
    return ok([{"id": str(n.id), "kind": n.kind, "title": n.title, "body": n.body, "read": n.is_read,
                "job_id": str(n.job_id) if n.job_id else None, "at": n.created_at.isoformat()} for n in rows])


@bp.post("/notifications/read")
def mark_read():
    for n in db.scalars(select(Notification).where(Notification.is_read.is_(False))):
        n.is_read = True
    db.commit()
    return ok()
