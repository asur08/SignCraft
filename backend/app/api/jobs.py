import re

from flask import Blueprint, Response, g, request
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from ..db import db
from ..engines import pricing
from ..errors import AppError
from ..models import ArtworkVersion, ChangeLog, Customer, Job, Notification, Payment, ProofAuditEvent, User, utcnow
from ..services import jobs as svc
from ..services import nlp, storage
from ..services.gst import hsn_code
from ..services.gst import rate as gst_rate
from .common import artwork_json, body, change_json, job_json, ok, payment_json, roles, text, upload

bp = Blueprint("jobs", __name__)
PROOF_TYPES = ("pdf", "png", "jpg", "jpeg")


def serialize(jobs: list[Job]) -> list[dict]:
    """Three queries in total, however many jobs."""
    customers = {c.id: c for c in db.scalars(select(Customer).where(Customer.id.in_({j.customer_id for j in jobs})))}
    arts = {}
    for a in db.scalars(
        select(ArtworkVersion)
        .where(ArtworkVersion.job_id.in_([j.id for j in jobs]))
        .order_by(ArtworkVersion.version_number)
    ):
        arts[a.job_id] = a
    return [job_json(j, customers[j.customer_id], arts.get(j.id)) for j in jobs]


def _search(words: str) -> list[Job]:
    """Name, phone, job number or title, delivered and cancelled jobs included."""
    like = "%" + words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    matches = [
        Job.title.ilike(like),
        Job.job_number.ilike(like),
        Customer.name.ilike(like),
        Customer.company_name.ilike(like),
    ]
    digits = re.sub(r"\D", "", words)
    if len(digits) >= 4:
        matches.append(Customer.phone_whatsapp.like(f"%{digits}%"))
    return list(
        db.scalars(
            select(Job)
            .join(Customer, Customer.id == Job.customer_id)
            .where(or_(*matches))
            .order_by(Job.created_at.desc())
            .limit(30)
        )
    )


@bp.get("/jobs")
def list_jobs():
    if words := request.args.get("search", "").strip()[:80]:
        return ok(serialize(_search(words)))
    q = select(Job).where(Job.status != "cancelled")
    if request.args.get("owed") == "1":  # goods are out, money is not in
        q = q.where(Job.status == "delivered", Job.balance_due > 0)
    elif request.args.get("delivered") != "1":
        q = q.where(Job.status != "delivered")
    return ok(serialize(list(db.scalars(q.order_by(Job.due_at.asc().nulls_last(), Job.created_at).limit(500)))))


@bp.get("/jobs/<job_id>")
def get_job(job_id):
    job = svc.find(Job, job_id, "Job")
    arts = db.scalars(
        select(ArtworkVersion).where(ArtworkVersion.job_id == job.id).order_by(ArtworkVersion.version_number.desc())
    )
    pays = db.scalars(select(Payment).where(Payment.job_id == job.id).order_by(Payment.created_at.desc()))
    changes = db.scalars(select(ChangeLog).where(ChangeLog.job_id == job.id).order_by(ChangeLog.created_at.desc()))
    return ok(
        {
            **serialize([job])[0],
            "changes": [change_json(c) for c in changes],
            "versions": [artwork_json(a) for a in arts],
            "payments": [payment_json(p) for p in pays],
        }
    )


@bp.post("/jobs")
@roles("counter_staff", "designer")
def create():
    d = body()
    key = svc.request_key(d.get("request_key"))
    if done := _saved_job(key, d):
        return ok(serialize([done])[0])
    try:
        job = _create(d, key)
        db.commit()
    except IntegrityError:  # the same form arrived twice at once, and the other one won
        db.rollback()
        done = _saved_job(key, d)
        if done is None:
            raise
        return ok(serialize([done])[0])
    return ok(serialize([job])[0], 201)


def _saved_job(key: str | None, d: dict) -> Job | None:
    job = db.scalar(select(Job).where(Job.request_key == key)) if key else None
    if job and (
        job.title != text(d, "title", 200)
        or job.total_amount != pricing.money(pricing.num(d.get("total_amount") or 0, "Total"))
    ):
        raise AppError(
            f"This form was already saved as {job.job_number}. Open that job to change it.", 409, "ALREADY_SAVED"
        )
    return job


def _create(d: dict, key: str | None) -> Job:
    customer = svc.get_or_create_customer(
        text(d, "customer_name", 160, "Enter the customer's name."), text(d, "phone", 30, "Enter a WhatsApp number.")
    )
    job = svc.create_job(
        customer=customer,
        title=text(d, "title", 200, "Give the job a title."),
        category=text(d, "category", 40),
        total=d.get("total_amount") or 0,
        quantity=d.get("quantity") or 1,
        specs=text(d, "specifications", 5000),
        due_at=svc.parse_due(d.get("due_at")),
        machine=d.get("machine"),
        gst_percent=gst_rate(d.get("gst_percent", 18)),
        hsn=d.get("hsn_code"),
        request_key=key,
    )
    advance = pricing.num(d.get("advance_paid") or 0, "Advance")
    if advance > 0:
        svc.record_payment(job, advance, text(d, "payment_mode", 20), by=g.user.name)
    return job


@bp.post("/jobs/smart-paste")
@roles("counter_staff", "designer")
def smart_paste():
    return ok(nlp.parse_job(text(body(), "text", 4000, "Paste or say the order first.")))


@bp.patch("/jobs/<job_id>")
@roles("counter_staff", "designer")
def update(job_id):
    d, job = body(), svc.find(Job, job_id, "Job", lock=True)
    if job.status in ("delivered", "cancelled"):
        raise AppError(
            f"A {job.status} job cannot be edited.",
            409,
            "ALREADY_DELIVERED" if job.status == "delivered" else "JOB_CLOSED",
        )
    changes = {}
    if "title" in d:
        changes["title"] = text(d, "title", 200, "Give the job a title.")
    if "specifications" in d:
        changes["specifications_text"] = text(d, "specifications", 5000)
    if "quantity" in d:
        changes["quantity"] = pricing.quantity(d["quantity"])
    if "due_at" in d:
        changes["due_at"] = svc.parse_due(d["due_at"])
    if "hsn_code" in d:
        changes["hsn_code"] = hsn_code(d["hsn_code"])
    if "total_amount" in d:
        changes["total_amount"] = pricing.money(pricing.num(d["total_amount"], "Total"))
    svc.edit_job(
        job,
        changes,
        g.user.name,
        reason=text(d, "reason", 300),
        gst_percent=gst_rate(d["gst_percent"]) if d.get("gst_percent") not in (None, "") else None,
    )
    if d.get("phone"):
        svc.change_job_customer(job, text(d, "customer_name", 160), text(d, "phone", 30), g.user.name)
    if "machine" in d:
        job.machine_tag = svc.machine_tag(d["machine"])
    if "assigned_to" in d:
        job.assigned_to_user_id = svc.find(User, d["assigned_to"], "User").id if d["assigned_to"] else None
    db.commit()
    return ok(serialize([job])[0])


@bp.post("/jobs/<job_id>/move")
def move(job_id):
    d = body()
    job = svc.find(Job, job_id, "Job", lock=True)
    settlement = d.get("settlement") if isinstance(d.get("settlement"), dict) else None
    if (d.get("status") in ("delivered", "cancelled")) or settlement:
        _require_counter()
    svc.move_job(
        job, d.get("status"), machine=d.get("machine"), settlement=settlement, notify=d.get("notify") is not False
    )
    db.commit()
    return ok(serialize([job])[0])


@roles("counter_staff")
def _require_counter():
    """Only counter staff and the owner may take money or close a job."""


@bp.get("/jobs/<job_id>/ready-message")
def ready_preview(job_id):
    """What "Ready" will send, so staff see it before it goes."""
    job = svc.find(Job, job_id, "Job")
    return ok({"send": not job.ready_sent_at, "text": svc.ready_message(job)})


@bp.post("/jobs/<job_id>/artwork/approve")
@roles("designer", "counter_staff")
def approve_by_staff(job_id):
    """The customer said yes on the phone or at the counter. Kept apart from a yes given on their own page."""
    d, job = body(), svc.find(Job, job_id, "Job", lock=True)
    how = {"phone": "By phone", "in_person": "In person"}.get(d.get("how"))
    if not how:
        raise AppError("Say how the customer approved: by phone or in person.")
    if job.status in ("delivered", "cancelled"):
        raise AppError("This job is closed.", 409, "JOB_CLOSED")
    art = svc.latest_artwork(job.id)
    if art is None:
        raise AppError("There is no proof to approve.", 409, "NO_PROOF")
    if art.approval_status != "pending":
        raise AppError("Only a proof that is waiting for the customer can be marked approved.", 409, "NOT_PENDING")
    note = text(d, "note", 300)
    art.approval_status, art.approved_at, art.approved_by = "approved", utcnow(), g.user.name
    art.approved_note = f"{how}. {note}" if note else how
    db.add(
        ProofAuditEvent(
            artwork_version_id=art.id,
            action="approved_by_staff",
            client_ip=request.remote_addr or "",
            user_agent=(request.user_agent.string or "")[:400],
            artwork_version_hash=art.artwork_hash,
            note=f"{g.user.name}: {art.approved_note}",
        )
    )
    svc.move_job(job, "approved_production")
    db.commit()
    return ok(serialize([job])[0])


@bp.post("/jobs/<job_id>/payments")
@roles("counter_staff")
def pay(job_id):
    d, job = body(), svc.find(Job, job_id, "Job", lock=True)
    svc.record_payment(
        job, d.get("amount"), text(d, "mode", 20), key=svc.request_key(d.get("request_key")), by=g.user.name
    )
    db.commit()
    return ok(serialize([job])[0], 201)


@bp.post("/jobs/<job_id>/refunds")
@roles("counter_staff")
def refund(job_id):
    d, job = body(), svc.find(Job, job_id, "Job", lock=True)
    svc.record_refund(
        job,
        d.get("amount"),
        text(d, "mode", 20),
        text(d, "reason", 300, "Say why you returned the money."),
        key=svc.request_key(d.get("request_key")),
        by=g.user.name,
    )
    db.commit()
    return ok(serialize([job])[0], 201)


@bp.post("/jobs/<job_id>/payments/<payment_id>/correct")
@roles("counter_staff")
def correct(job_id, payment_id):
    """Void a wrong entry and, when the right amount is given, record that in the same step."""
    d, job = body(), svc.find(Job, job_id, "Job", lock=True)
    reason = text(d, "reason", 300, "Say what was wrong.")
    old = svc.void_payment(job, payment_id, reason, g.user.name)
    if pricing.num(d.get("amount") or 0, "Amount") > 0:
        again = {"key": None, "by": g.user.name}
        if old.payment_type == "refund":
            svc.record_refund(job, d["amount"], text(d, "mode", 20), old.note, **again)
        else:
            svc.record_payment(job, d["amount"], text(d, "mode", 20), **again)
    db.commit()
    return ok(serialize([job])[0])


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


@bp.post("/jobs/<job_id>/files")
@roles("designer", "counter_staff")
def keep_file(job_id):
    job = svc.find(Job, job_id, "Job", lock=True)
    data, name = upload("file", PROOF_TYPES)
    if len(job.files_json) >= 30:
        raise AppError("This job already has 30 files.")
    job.files_json = [
        *job.files_json,
        {
            "key": storage.save(data, "artwork", storage.ext_of(name)),
            "name": name[-120:],
            "at": utcnow().isoformat(),
            "by": g.user.name,
        },
    ]
    db.commit()
    return ok(serialize([job])[0], 201)


@bp.post("/jobs/<job_id>/invoice")
@roles("counter_staff")
def invoice(job_id):
    job = svc.find(Job, job_id, "Job", lock=True)
    if job.status == "cancelled" or not job.total_amount:
        raise AppError("A bill needs a priced job that is not cancelled.")
    svc.issue_invoice(job)
    db.commit()
    return ok(serialize([job])[0])


@bp.post("/jobs/<job_id>/credit-note")
@roles("counter_staff")
def credit(job_id):
    job = svc.find(Job, job_id, "Job", lock=True)
    svc.credit_note(job, text(body(), "reason", 300, "Say why the bill is wrong."), g.user.name)
    db.commit()
    return ok(serialize([job])[0])


@bp.get("/files/<path:key>")
def download(key):
    data = storage.load(key)
    inline = storage.ext_of(key) in ("pdf", "png", "jpg", "jpeg")  # never render SVG from our own origin
    return Response(
        data,
        mimetype=storage.content_type(key),
        headers={"Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{key.rsplit("/", 1)[-1]}"'},
    )


@bp.get("/notifications")
def notifications():
    rows = db.scalars(select(Notification).order_by(Notification.created_at.desc()).limit(40))
    return ok(
        [
            {
                "id": str(n.id),
                "kind": n.kind,
                "title": n.title,
                "body": n.body,
                "read": n.is_read,
                "job_id": str(n.job_id) if n.job_id else None,
                "at": n.created_at.isoformat(),
            }
            for n in rows
        ]
    )


@bp.post("/notifications/read")
def mark_read():
    for n in db.scalars(select(Notification).where(Notification.is_read.is_(False))):
        n.is_read = True
    db.commit()
    return ok()
