import re

from flask import Blueprint, Response, g, request
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from ..clean import clean
from ..db import db
from ..engines import pricing
from ..errors import AppError
from ..models import ArtworkVersion, ChangeLog, Customer, Job, Notification, Payment, ProofAuditEvent, User, utcnow
from ..services import jobs as svc
from ..services import messages, nlp, razorpay, storage
from ..services.gst import hsn_code
from ..services.gst import rate as gst_rate
from .common import (
    artwork_json,
    body,
    change_json,
    file_url,
    job_json,
    like,
    ok,
    page_of,
    payment_json,
    roles,
    text,
    upload,
)

bp = Blueprint("jobs", __name__)
PROOF_TYPES = ("pdf", "png", "jpg", "jpeg")
KEEP_TYPES = (*PROOF_TYPES, "webp", "ogg", "m4a", "mp3", "webm")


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
    pattern = like(words)
    matches = [
        Job.title.ilike(pattern),
        Job.job_number.ilike(pattern),
        Job.contact_name.ilike(pattern),
        Customer.name.ilike(pattern),
        Customer.company_name.ilike(pattern),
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
    if words := clean(request.args.get("search", "")).strip()[:80]:
        return ok(serialize(_search(words)))
    if request.args.get("list") == "delivered":
        done = select(Job).where(Job.status == "delivered").order_by(Job.delivered_at.desc(), Job.id)
        return ok(serialize(list(db.scalars(page_of(done)))))
    q = select(Job).where(Job.status != "cancelled")
    if request.args.get("owed") == "1":  # goods are out, money is not in
        q = q.where(Job.status == "delivered", Job.balance_due > 0)
    else:
        q = q.where(Job.status != "delivered")
    return ok(serialize(list(db.scalars(q.order_by(Job.due_at.asc().nulls_last(), Job.created_at).limit(1000)))))


@bp.get("/jobs/<job_id>")
def get_job(job_id):
    job = svc.find(Job, job_id, "Job")
    if g.user.role == "machine_operator":
        art = svc.latest_artwork(job.id)
        return ok({**serialize([job])[0], "versions": [artwork_json(art)] if art else [], "payments": []})
    arts = db.scalars(
        select(ArtworkVersion).where(ArtworkVersion.job_id == job.id).order_by(ArtworkVersion.version_number.desc())
    )
    pays = db.scalars(select(Payment).where(Payment.job_id == job.id).order_by(Payment.created_at.desc()))
    changes = db.scalars(select(ChangeLog).where(ChangeLog.job_id == job.id).order_by(ChangeLog.created_at.desc()))
    return ok(
        {
            **serialize([job])[0],
            "bill_gaps": svc.bill_gaps(job),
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
    name = text(d, "customer_name", 160, "Enter the customer's name.")
    customer = svc.get_or_create_customer(name, text(d, "phone", 30, "Enter a WhatsApp number."))
    old = svc.find(Job, d["copy_of"], "Job") if d.get("copy_of") else None
    same_price = old and old.total_amount == pricing.money(pricing.num(d.get("total_amount") or 0, "Total"))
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
        contact=svc.other_name(customer, name),
        # An order made again at the same price keeps each item's own tax, so its bill reads like the last one.
        gst=old.gst_amount if same_price else None,
        quote_id=old.quote_id if same_price and old.customer_id == customer.id else None,
    )
    if old:
        job.files_json = _last_files(old)
    advance = pricing.num(d.get("advance_paid") or 0, "Advance")
    if advance > 0:
        svc.record_payment(job, advance, text(d, "payment_mode", 20), by=g.user.name)
    return job


def _last_files(old: Job) -> list[dict]:
    """The design of the last order travels with the new one. Name plates are made again from their list instead."""
    art, files = svc.latest_artwork(old.id), list(old.files_json)
    if art and not art.merge_json and art.source_file_url:
        name = f"Last design from {old.job_number}.{storage.ext_of(art.source_file_url)}"
        files.append({"key": art.source_file_url, "name": name, "at": utcnow().isoformat(), "by": g.user.name})
    return files[-30:]


@bp.get("/jobs/<job_id>/design")
@roles("designer", "counter_staff")
def design(job_id):
    """The drawing and the list a set of name plates was made from, to start the next set with."""
    job = svc.find(Job, job_id, "Job")
    art = svc.latest_artwork(job.id)
    if art is None or not art.merge_json:
        raise AppError("This job has no name plates to copy.", 404, "NO_DESIGN")
    m = art.merge_json
    return ok(
        {
            "job": job.job_number,
            "file": file_url(art.source_file_url),
            "name": m["file"],
            "rows": m["rows"],
            "options": m["options"],
        }
    )


@bp.get("/jobs/<job_id>/message/<kind>")
@roles("counter_staff", "designer")
def message_words(job_id, kind):
    """What a one-tap message will say, so staff see it before it goes."""
    return ok({"text": messages.for_job(svc.find(Job, job_id, "Job"), kind)["text"]})


@bp.post("/jobs/<job_id>/message/<kind>")
@roles("counter_staff", "designer")
def message_send(job_id, kind):
    job = svc.find(Job, job_id, "Job", lock=True)
    words = messages.for_job(job, kind, make_link=True)
    messages.send(svc.find(Customer, job.customer_id, "Customer").phone_whatsapp, words, f"{kind}:{job.id}")
    db.commit()
    return ok()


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
    if g.user.role == "designer" and ({"total_amount", "gst_percent"} & set(d)):
        raise AppError("Only the owner or counter staff can change a price.", 403, "FORBIDDEN")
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
    notify = d.get("notify") is not False
    if g.user.role == "machine_operator":
        if {job.status, d.get("status")} != {"approved_production", "ready_pickup"}:
            raise AppError("Your role cannot do this.", 403, "FORBIDDEN")
        notify = False  # counter staff tell the customer, after they have looked at the money
        if d["status"] == "ready_pickup":
            db.add(
                Notification(
                    kind="finished",
                    title=f"{job.job_number} is finished",
                    body=f"{job.title}. Check it, then tell the customer.",
                    job_id=job.id,
                )
            )
    svc.move_job(job, d.get("status"), machine=d.get("machine"), settlement=settlement, notify=notify)
    db.commit()
    return ok(serialize([job])[0])


@roles("counter_staff")
def _require_counter():
    """Only counter staff and the owner may take money or close a job."""


@bp.get("/jobs/<job_id>/ready-message")
@roles("counter_staff", "designer")
def ready_preview(job_id):
    """What "Ready" will send, so staff see it before it goes."""
    job = svc.find(Job, job_id, "Job")
    return ok({"send": not job.ready_sent_at, "text": svc.ready_message(job)})


@bp.post("/jobs/<job_id>/ready-message")
@roles("counter_staff", "designer")
def ready_send(job_id):
    """For a job that reached Ready without its message, such as one finished on the machine screen."""
    job = svc.find(Job, job_id, "Job", lock=True)
    svc.tell_ready(job)
    db.commit()
    return ok(serialize([job])[0])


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


def _payment(job_id, payment_id) -> Payment:
    p = svc.find(Payment, payment_id, "Payment")
    if p.job_id != svc.find(Job, job_id, "Job").id or not p.razorpay_payment_link_id:
        raise AppError("Payment link not found", 404, "NOT_FOUND")
    return p


@bp.get("/jobs/<job_id>/payments/<payment_id>/qr")
@roles("counter_staff")
def link_qr(job_id, payment_id):
    """For a customer at the counter: their phone opens the payment page."""
    return ok({"qr_svg": razorpay.qr_svg(payment_json(_payment(job_id, payment_id))["link"])})


@bp.post("/jobs/<job_id>/payments/<payment_id>/check")
@roles("counter_staff")
def check_link(job_id, payment_id):
    asked = svc.check_payment(_payment(job_id, payment_id))
    db.commit()
    return ok({"asked": asked})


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
    data, name = upload("file", KEEP_TYPES)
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


def _alerts():
    q = select(Notification).order_by(Notification.created_at.desc()).limit(40)
    if g.user.role == "machine_operator":
        q = q.where(Notification.kind.in_(("approved", "changes")))
    return db.scalars(q)


@bp.get("/notifications")
def notifications():
    me = str(g.user.id)
    return ok(
        [
            {
                "id": str(n.id),
                "kind": n.kind,
                "title": n.title,
                "body": n.body,
                "read": me in n.read_by_json,
                "job_id": str(n.job_id) if n.job_id else None,
                "chat": n.chat,
                "at": n.created_at.isoformat(),
            }
            for n in _alerts()
        ]
    )


@bp.post("/notifications/read")
def mark_read():
    """Each person has their own read marks. With an id, only that one."""
    me, only = str(g.user.id), body().get("id")
    for n in _alerts():
        if me not in n.read_by_json and (not only or str(n.id) == only):
            n.read_by_json = [*n.read_by_json, me]
    db.commit()
    return ok()
