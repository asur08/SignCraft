import re

from flask import Blueprint, current_app, g
from sqlalchemy import select
from werkzeug.security import generate_password_hash

from ..db import db, system_scope
from ..errors import AppError
from ..models import ROLES, User
from ..services import razorpay, whatsapp
from ..services.security import encrypt
from .common import body, ok, roles, text
from .customers import gstin

bp = Blueprint("settings", __name__)
PLAIN = {"name": 160, "tagline": 200, "owner_name": 120, "phone": 20, "email": 200, "address": 1000, "shop_hours": 160,
         "upi_id": 100, "whatsapp_phone_number_id": 60, "razorpay_key_id": 60}
URLS = ("google_maps_url", "google_review_url", "logo_url")
SECRETS = ("whatsapp_access_token", "whatsapp_app_secret", "whatsapp_verify_token", "razorpay_key_secret",
           "razorpay_webhook_secret")


def settings_json(t):
    base = current_app.config["SC"].public_base_url
    return {**{k: getattr(t, k) for k in (*PLAIN, *URLS, "gstin", "primary_color", "slug", "subscription_plan",
                                          "subscription_status")},
            # Secrets are write-only: the API only says whether one is saved.
            "secrets": {s: bool(getattr(t, f"{s}_encrypted")) for s in SECRETS},
            "webhooks": {"whatsapp": f"{base}/api/webhooks/whatsapp/{t.slug}",
                         "razorpay": f"{base}/api/webhooks/razorpay/{t.slug}"}}


@bp.get("/settings")
@roles()
def show():
    return ok(settings_json(whatsapp.current_tenant()))


@bp.put("/settings")
@roles()
def save():
    d, t = body(), whatsapp.current_tenant()
    if "name" in d:
        text(d, "name", 160, "Enter your business name.")
    for key, limit in PLAIN.items():
        if key in d:
            setattr(t, key, text(d, key, limit))
    for key in URLS:
        if key in d:
            url = text(d, key, 500)
            if url and not url.startswith("https://"):
                raise AppError("Links must start with https://")
            setattr(t, key, url)
    if "gstin" in d:
        t.gstin = gstin(d)
    if "primary_color" in d:
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(d["primary_color"])):
            raise AppError("Pick a colour like #0B6E99.")
        t.primary_color = d["primary_color"]
    if t.upi_id and not re.fullmatch(r"[\w.\-]{2,}@[A-Za-z][\w]{1,}", t.upi_id):
        raise AppError("UPI ID should look like shop@bank.")
    for key in SECRETS:
        if value := text(d, key, 1000):
            setattr(t, f"{key}_encrypted", encrypt(value))
    db.commit()
    return ok(settings_json(t))


@bp.get("/users")
@roles()
def users():
    return ok([{"id": str(u.id), "name": u.name, "email": u.email, "role": u.role}
               for u in db.scalars(select(User).order_by(User.name))])


@bp.post("/users")
@roles()
def add_user():
    d = body()
    email, password = text(d, "email", 200, "Enter an email.").lower(), str(d.get("password", ""))
    if d.get("role") not in ROLES:
        raise AppError("Choose a role.")
    if not 10 <= len(password) <= 200:
        raise AppError("Use a password of at least 10 characters.")
    with system_scope():
        if db.scalar(select(User.id).where(User.email == email)):
            raise AppError("This email is already in use.", 409, "EXISTS")
    user = User(name=text(d, "name", 120, "Enter a name."), email=email, role=d["role"],
                password_hash=generate_password_hash(password))
    db.add(user)
    db.commit()
    return ok({"id": str(user.id)}, 201)


@bp.post("/billing/subscribe")
@roles()
def subscribe():
    plan = body().get("plan")
    if plan not in ("starter", "pro"):
        raise AppError("Choose a plan.")
    t = whatsapp.current_tenant()
    t.razorpay_subscription_id, url = razorpay.create_subscription(t, plan)
    db.commit()  # the plan changes only when Razorpay's webhook confirms payment
    return ok({"url": url, "subscription_id": t.razorpay_subscription_id})
