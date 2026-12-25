"""No-login pages: proof approval, UPI payment, signed file links."""

from flask import Blueprint, Response, request
from sqlalchemy import select

from ..db import db, system_scope, tenant_scope
from ..errors import AppError
from ..models import ArtworkVersion, Customer, Job, Notification, Payment, ProofAuditEvent, Tenant, utcnow
from ..services import jobs as svc
from ..services import documents, plates, razorpay, storage, whatsapp
from ..services.security import public_file_url, read_file_token
from .common import body, iso, limiter, ok, payment_json, shop_json, text, upload

bp = Blueprint("public", __name__)
ATTACHMENTS = ("png", "jpg", "jpeg", "pdf", "webm", "ogg", "m4a", "mp3")


CORRECTED = "Corrected by the customer:"


def _artwork(token: str) -> ArtworkVersion:
    with system_scope():
        art = db.scalar(select(ArtworkVersion).where(ArtworkVersion.approval_token == token))
    if art is None:
        raise AppError("This proof link is not valid.", 404, "NOT_FOUND")
    return art


def _open_for_decision(art: ArtworkVersion) -> tuple[Job, ArtworkVersion]:
    """Lock the job first, so an approval cannot race a new upload."""
    job = svc.find(Job, art.job_id, "Job", lock=True)
    fresh = svc.find(ArtworkVersion, art.id, "Proof", lock=True)
    if fresh.approval_status == "approved":
        raise AppError("This proof is already approved.", 409, "ALREADY_APPROVED")
    if svc.latest_artwork(job.id).id != fresh.id:
        raise AppError("A newer version of this proof exists. Please use the latest link.", 409, "SUPERSEDED")
    if fresh.approval_status == "changes_requested":
        raise AppError("You already asked for changes. A new proof is on its way.", 409, "CHANGES_REQUESTED")
    if job.status in ("delivered", "cancelled"):
        raise AppError("This job is closed.", 409, "JOB_CLOSED")
    return job, fresh


def _audit(art, action, note=""):
    db.add(
        ProofAuditEvent(
            artwork_version_id=art.id,
            action=action,
            client_ip=request.remote_addr or "",
            user_agent=(request.user_agent.string or "")[:400],
            artwork_version_hash=art.artwork_hash,
            note=note,
        )
    )


@bp.get("/public/proof/<token>")
@limiter.limit("60/minute")
def view(token):
    art = _artwork(token)
    with tenant_scope(art.tenant_id):
        job, tenant = svc.find(Job, art.job_id, "Job"), whatsapp.current_tenant()
        latest = svc.latest_artwork(job.id)
        return ok(
            {
                "tenant": shop_json(tenant),
                "job": {
                    "number": job.job_number,
                    "title": job.title,
                    "specs": job.specifications_text,
                    "quantity": job.quantity,
                    "due_at": iso(job.due_at),
                },
                "version": art.version_number,
                "status": art.approval_status,
                "cancelled": job.status == "cancelled",
                "names": plates.names(art),
                "track": f"/track/{job.track_token}",
                "pages": len(art.proof_pages_json),
                "superseded": latest.id != art.id,
                # The customer corrected this one themselves, so the same link leads on to what they approved.
                "next": latest.approval_token
                if latest.id != art.id and art.client_feedback.startswith(CORRECTED)
                else "",
                "approved_at": iso(art.approved_at),
                "feedback": art.client_feedback,
            }
        )


@bp.get("/public/proof/<token>/page/<int:n>")
@limiter.limit("300/minute")
def page(token, n):
    art = _artwork(token)
    if not 0 <= n < len(art.proof_pages_json):
        raise AppError("Page not found", 404, "NOT_FOUND")
    return Response(
        storage.load(art.proof_pages_json[n], art.tenant_id),
        mimetype=storage.content_type(art.proof_pages_json[n]),
        headers={"Cache-Control": "private, max-age=3600"},
    )


@bp.post("/public/proof/<token>/plate")
@limiter.limit("20/minute;200/hour")
def plate(token):
    """How one plate looks with the customer's correction. Nothing is saved."""
    art = _artwork(token)
    with tenant_scope(art.tenant_id):
        if art.approval_status != "pending" or not art.merge_json:
            raise AppError("This proof can no longer be changed.", 409, "CLOSED")
        return Response(plates.one(art, body()), mimetype="image/jpeg")


@bp.post("/public/proof/<token>/approve")
@limiter.limit("10/minute")
def approve(token):
    d = body()
    if d.get("acknowledged") is not True:
        raise AppError("Tick the box to confirm you checked everything.")
    art = _artwork(token)
    with tenant_scope(art.tenant_id):
        job, art = _open_for_decision(art)
        fixes = []
        if d.get("fixes") and art.merge_json:
            art, fixes = _with_fixes(job, art, d["fixes"])
        art.approval_status, art.approved_at = "approved", utcnow()
        art.approved_ip = request.remote_addr or ""
        art.approved_user_agent = (request.user_agent.string or "")[:400]
        _audit(art, "approved", "\n".join(fixes))
        svc.move_job(job, "approved_production")
        customer = svc.find(Customer, job.customer_id, "Customer")
        whatsapp.send(
            customer.phone_whatsapp,
            f"Approved: {job.title} v{art.version_number}. We will start work on {job.job_number} soon. Thank you!",
            template="proof_approved",
            params=[job.title, job.job_number],
        )
        db.add(
            Notification(
                kind="approved",
                job_id=job.id,
                title=f"{job.job_number} approved, ready for machine"
                + (". No advance yet" if job.total_amount and not job.amount_paid else ""),
                body=("The customer corrected: " + "; ".join(fixes))[:500] if fixes else "",
            )
        )
        db.commit()
        return ok({"status": "approved", "approved_at": iso(art.approved_at), "token": art.approval_token})


def _with_fixes(job: Job, art: ArtworkVersion, fixes) -> tuple[ArtworkVersion, list[str]]:
    """The customer corrected names on their own page: a new version is made and approved in one go."""
    new, said = plates.remake(job, art, fixes)
    if said:
        art.approval_status, art.client_feedback = "changes_requested", f"{CORRECTED}\n" + "\n".join(said)
        _audit(art, "corrected", "\n".join(said))
    return new, said


@bp.post("/public/proof/<token>/changes")
@limiter.limit("10/minute")
def changes(token):
    note = text(request.form, "note", 3000, "Tell us what to change.")
    art = _artwork(token)
    with tenant_scope(art.tenant_id):
        job, art = _open_for_decision(art)
        file = upload("attachment", ATTACHMENTS, required=False)
        art.approval_status, art.client_feedback = "changes_requested", note
        if file:
            art.feedback_attachment_url = storage.save(file[0], "feedback", storage.ext_of(file[1]))
        _audit(art, "changes_requested", note)
        job.status = "designing"
        db.add(
            Notification(
                kind="changes",
                title=f"{job.job_number}: client wants changes to v{art.version_number}",
                body=note[:500],
                job_id=job.id,
            )
        )
        db.commit()
        return ok({"status": "changes_requested"})


CLAIMED = "Customer says they have paid"


def _payment(link_id: str) -> Payment:
    with system_scope():
        # Our page keeps its address when Razorpay's own id replaces the token.
        p = db.scalar(
            select(Payment).where(
                (Payment.razorpay_payment_link_id == link_id)
                | Payment.link_url.endswith("/pay/" + link_id, autoescape=True)
            )
        )
    if p is None:
        raise AppError("This payment link is not valid.", 404, "NOT_FOUND")
    return p


@bp.post("/public/pay/<link_id>/claim")
@limiter.limit("10/minute")
def claim(link_id):
    """The customer says they paid by UPI. Staff check the bank app; nothing is marked paid here."""
    p = _payment(link_id)
    with tenant_scope(p.tenant_id):
        job = svc.find(Job, p.job_id, "Job", lock=True)
        p = svc.find(Payment, p.id, "Payment", lock=True)
        if p.status == "pending" and p.note != CLAIMED and job.balance_due > 0:
            p.note = CLAIMED
            customer = svc.find(Customer, job.customer_id, "Customer")
            db.add(
                Notification(
                    kind="payment_claimed",
                    title=f"Check {job.job_number}: {customer.name} says they paid",
                    body=f"{documents.inr(p.amount)}. Look in your bank app, then tap Received on the job.",
                    job_id=job.id,
                )
            )
            db.commit()
        return ok()


@bp.get("/public/pay/<link_id>")
@limiter.limit("60/minute")
def pay_page(link_id):
    p = _payment(link_id)
    with tenant_scope(p.tenant_id):
        job, tenant = svc.find(Job, p.job_id, "Job"), whatsapp.current_tenant()
        live = p.status == "pending" and job.balance_due > 0
        uri = razorpay.upi_uri(tenant, p.amount, job.job_number) if live else ""
        return ok(
            {
                "tenant": shop_json(tenant),
                "job": {"number": job.job_number, "title": job.title},
                "amount": p.amount,
                "status": p.status,
                "payable": live,
                "cancelled": job.status == "cancelled",
                "claimed": p.note == CLAIMED,
                "online_url": p.provider_url if live else "",
                "upi_uri": uri,
                "upi_id": tenant.upi_id if live else "",
                "qr": razorpay.qr_svg(uri),
            }
        )


def _tracked(token: str) -> Job:
    with system_scope():
        job = db.scalar(select(Job).where(Job.track_token == token))
    if job is None:
        raise AppError("This order link is not valid. Ask the shop for a new link.", 404, "NOT_FOUND")
    return job


@bp.get("/public/track/<token>")
@limiter.limit("60/minute")
def track(token):
    """One page for the customer: stage, proof, balance, bill and where to come."""
    found = _tracked(token)
    with tenant_scope(found.tenant_id):
        job, tenant = svc.find(Job, found.id, "Job"), whatsapp.current_tenant()
        art, live = svc.latest_artwork(job.id), job.status != "cancelled"
        return ok(
            {
                "tenant": {
                    **shop_json(tenant),
                    "address": tenant.address,
                    "hours": tenant.shop_hours,
                    "map": tenant.google_maps_url,
                },
                "job": {
                    "number": job.job_number,
                    "title": job.title,
                    "quantity": job.quantity,
                    "status": job.status,
                    "due_at": iso(job.due_at),
                },
                "proof": {"status": art.approval_status, "link": f"/proof/{art.approval_token}"}
                if art and live
                else None,
                "money": {"total": job.total_amount, "paid": job.amount_paid, "balance": job.balance_due}
                if job.total_amount and live
                else None,
                "bill": public_file_url(job.invoice_pdf_url) if job.invoice_number else "",
            }
        )


@bp.post("/public/track/<token>/pay")
@limiter.limit("10/minute")
def track_pay(token):
    """Opens the live payment page, or makes one for what is still due."""
    found = _tracked(token)
    with tenant_scope(found.tenant_id):
        job = svc.find(Job, found.id, "Job", lock=True)
        if job.balance_due <= 0 or job.status == "cancelled":
            raise AppError("Nothing is due on this order.", 409, "NOTHING_DUE")
        live = db.scalar(select(Payment).where(Payment.job_id == job.id, Payment.status == "pending").limit(1))
        link = live or svc.payment_link(job, job.balance_due, "balance")
        db.commit()
        return ok({"link": payment_json(link)["link"]})


@bp.get("/public/logo/<slug>")
@limiter.limit("300/minute")
def logo(slug):
    with system_scope():
        tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
    if tenant is None or not tenant.logo_key:
        raise AppError("No logo", 404, "NOT_FOUND")
    return Response(
        storage.load(tenant.logo_key, tenant.id),
        mimetype="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@bp.get("/public/files/<token>")
@limiter.limit("60/minute")
def file(token):
    key = read_file_token(token)
    return Response(storage.load(key, key.split("/", 1)[0]), mimetype=storage.content_type(key))
