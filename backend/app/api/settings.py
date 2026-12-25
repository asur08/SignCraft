import re

from flask import Blueprint, g, session
from sqlalchemy import select
from werkzeug.security import generate_password_hash

from ..db import db, system_scope
from ..errors import AppError
from ..models import ROLES, User
from ..engines import photo
from ..engines.limits import heavy
from ..services import storage, templates, whatsapp
from ..services.security import base_url, encrypt
from ..services.jobs import find
from .auth import check_password
from .common import body, iso, ok, roles, shop_json, text, upload
from .customers import gstin

bp = Blueprint("settings", __name__)
PLAIN = {
    "name": 160,
    "tagline": 200,
    "owner_name": 120,
    "phone": 20,
    "email": 200,
    "address": 1000,
    "shop_hours": 160,
    "upi_id": 100,
    "whatsapp_phone_number_id": 60,
    "whatsapp_business_id": 60,
    "razorpay_key_id": 60,
}
URLS = ("google_maps_url", "google_review_url")
SECRETS = (
    "whatsapp_access_token",
    "whatsapp_app_secret",
    "whatsapp_verify_token",
    "razorpay_key_secret",
    "razorpay_webhook_secret",
)


def settings_json(t):
    base = base_url()
    return {
        **{
            k: getattr(t, k)
            for k in (
                *PLAIN,
                *URLS,
                "gstin",
                "gst_composition",
                "primary_color",
                "slug",
                "subscription_plan",
                "subscription_status",
            )
        },
        "logo": shop_json(t)["logo"],
        "trial_ends_at": iso(t.trial_ends_at) if t.subscription_plan == "trial" else None,
        # Secrets are write-only: the API only says whether one is saved.
        "secrets": {s: bool(getattr(t, f"{s}_encrypted")) for s in SECRETS},
        "webhooks": {
            "whatsapp": f"{base}/api/webhooks/whatsapp/{t.slug}",
            "razorpay": f"{base}/api/webhooks/razorpay/{t.slug}",
        },
    }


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
    if "gst_composition" in d:
        t.gst_composition = d["gst_composition"] is True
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


@bp.post("/settings/logo")
@roles()
def set_logo():
    """One upload, shown on customer pages, estimates and bills."""
    data, _ = upload("file", ("png", "jpg", "jpeg", "webp"))
    t = whatsapp.current_tenant()
    t.logo_key = storage.save(heavy(photo.logo_png, data), "logos", "png")
    db.commit()
    return ok(settings_json(t), 201)


@bp.delete("/settings/logo")
@roles()
def remove_logo():
    t = whatsapp.current_tenant()
    t.logo_key = ""
    db.commit()
    return ok(settings_json(t))


@bp.get("/settings/templates")
@roles()
def wording():
    return ok([{"name": n, "text": t} for n, t in templates.TEMPLATES.items()])


@bp.post("/settings/templates/check")
@roles()
def check_wording():
    return ok(templates.check(whatsapp.current_tenant()))


def user_json(u):
    return {
        "id": str(u.id),
        "name": u.name,
        "email": u.email,
        "role": u.role,
        "active": u.is_active,
        "you": u.id == g.user.id,
    }


@bp.get("/users")
@roles()
def users():
    return ok([user_json(u) for u in db.scalars(select(User).order_by(User.is_active.desc(), User.name))])


@bp.patch("/users/<user_id>")
@roles()
def update_user(user_id):
    """Owner only: switch a staff login off or back on, change its role, or set a new password."""
    d, user = body(), find(User, user_id, "Staff member")
    if user.id == g.user.id and ("active" in d or "role" in d):
        raise AppError("You cannot switch off or change your own login. Another owner can.")
    logout = False
    if "role" in d:
        if d["role"] not in ROLES:
            raise AppError("Choose a role.")
        user.role = d["role"]
    if "active" in d:
        if not isinstance(d["active"], bool):
            raise AppError("Say whether this login is on or off.")
        logout = user.is_active and not d["active"]
        user.is_active = d["active"]
    if d.get("password"):
        user.password_hash = generate_password_hash(check_password(d["password"]))
        logout = True
    if logout:  # their open sessions end now
        user.session_version = user.session_version + 1
    db.commit()
    if user.id == g.user.id:
        session["sv"] = user.session_version
    return ok(user_json(user))


@bp.post("/users")
@roles()
def add_user():
    d = body()
    email, password = text(d, "email", 200, "Enter an email.").lower(), str(d.get("password", ""))
    if d.get("role") not in ROLES:
        raise AppError("Choose a role.")
    check_password(password)
    with system_scope():
        if db.scalar(select(User.id).where(User.email == email)):
            raise AppError("This email is already in use.", 409, "EXISTS")
    user = User(
        name=text(d, "name", 120, "Enter a name."),
        email=email,
        role=d["role"],
        password_hash=generate_password_hash(password),
    )
    db.add(user)
    db.commit()
    return ok({"id": str(user.id)}, 201)
