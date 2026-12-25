import re
from datetime import timedelta

from flask import Blueprint, current_app, g, session
from sqlalchemy import select
from werkzeug.security import check_password_hash, generate_password_hash

from ..db import db, system_scope
from ..errors import AppError
from ..models import Tenant, User, utcnow
from ..services import gst as tax
from ..services.health import check as health_check
from ..services.plan import locked, plans_on_sale, trial_over
from ..services.security import read_reset_token
from ..services.whatsapp import manual_mode
from .common import body, limiter, ok, text

bp = Blueprint("auth", __name__)
# Compare against a real hash when the email is unknown, so timing does not reveal accounts.
DUMMY_HASH = generate_password_hash("not-a-real-password")


@bp.get("/health")
def health():
    if wrong := health_check():
        raise AppError(f"Not working: {', '.join(wrong)}", 503, "UNHEALTHY")
    return ok({"status": "up"})


def me_json(user, tenant):
    cfg = current_app.config["SC"]
    ends = tenant.trial_ends_at if tenant.subscription_plan == "trial" and plans_on_sale() else None
    return {
        "user": {"id": str(user.id), "name": user.name, "email": user.email, "role": user.role},
        "tenant": {
            "id": str(tenant.id),
            "name": tenant.name,
            "slug": tenant.slug,
            "color": tenant.primary_color,
            "plan": tenant.subscription_plan,
            "charges_gst": tax.charges_gst(tenant),
            "trial_ends_at": ends.isoformat() if ends else None,
            "trial_over": trial_over(tenant),
            "locked": locked(tenant),
            "past_due": tenant.subscription_status == "past_due",
            "whatsapp_manual": manual_mode(tenant),
            "state_code": tax.shop_state(tenant),
        },
        "sandbox": cfg.is_sandbox and not cfg.is_prod,
    }


def reset_user(token: str, lock: bool = False) -> User:
    user_id, version = read_reset_token(token)
    query = select(User).where(User.id == user_id)
    user = db.scalar(query.with_for_update() if lock else query)
    if user is None or user.session_version != version or not user.is_active:
        raise AppError("This link was already used or is too old. Ask for a new one.", 404, "LINK_USED")
    return user


def _start(user):
    session.clear()
    session.permanent = True
    session["uid"] = str(user.id)
    session["sv"] = user.session_version


def check_password(value) -> str:
    password = str(value or "")
    if not 10 <= len(password) <= 200:
        raise AppError("Use a password of at least 10 characters.")
    return password


@bp.post("/auth/login")
@limiter.limit("10/minute")
def login():
    data = body()
    with system_scope():
        row = db.execute(
            select(User, Tenant)
            .join(Tenant, Tenant.id == User.tenant_id)
            .where(User.email == text(data, "email", 200).lower())
        ).first()
    valid = check_password_hash(row[0].password_hash if row else DUMMY_HASH, str(data.get("password", ""))[:200])
    if not row or not valid or not row[1].is_active:
        raise AppError("Email or password is wrong.", 401, "BAD_LOGIN")
    if not row[0].is_active:
        raise AppError("This account is switched off. Ask the shop owner to turn it back on.", 403, "ACCOUNT_OFF")
    _start(row[0])
    return ok(me_json(*row))


@bp.post("/auth/signup")
@limiter.limit("5/hour")
def signup():
    """Self-serve onboarding: a new agency and its owner."""
    data = body()
    name = text(data, "business", 160, "Enter your business name.")
    email = text(data, "email", 200, "Enter your email.").lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise AppError("Enter a valid email.")
    password = check_password(data.get("password"))
    stem = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "studio"
    with system_scope():
        if db.scalar(select(User.id).where(User.email == email)):
            raise AppError("An account with this email already exists.", 409, "EXISTS")
        taken = set(db.scalars(select(Tenant.slug).where(Tenant.slug.like(f"{stem}%"))))
        slug = next(s for s in (stem, *(f"{stem}-{i}" for i in range(2, 9999))) if s not in taken)
        tenant = Tenant(
            name=name,
            slug=slug,
            owner_name=text(data, "owner", 120),
            email=email,
            phone=text(data, "phone", 20),
            trial_ends_at=utcnow() + timedelta(days=current_app.config["SC"].trial_days) if plans_on_sale() else None,
        )
        db.add(tenant)
        db.flush()
        user = User(
            tenant_id=tenant.id,
            name=tenant.owner_name or name,
            email=email,
            role="owner",
            password_hash=generate_password_hash(password),
        )
        db.add(user)
        db.commit()
    _start(user)
    return ok(me_json(user, tenant), 201)


@bp.post("/auth/logout")
def logout():
    session.clear()
    return ok()


@bp.get("/auth/me")
def me():
    return ok(me_json(g.user, g.tenant))


@bp.get("/auth/reset/<token>")
@limiter.limit("20/hour")
def reset_page(token):
    with system_scope():
        return ok({"name": reset_user(token).name})


@bp.post("/auth/reset/<token>")
@limiter.limit("10/hour")
def reset(token):
    """A one-time link, made by whoever runs the server. Using it ends every open session and the link itself."""
    with system_scope():
        user = reset_user(token, lock=True)
        user.password_hash = generate_password_hash(check_password(body().get("password")))
        user.session_version = user.session_version + 1
        db.commit()
    return ok()


@bp.post("/auth/password")
@limiter.limit("10/hour")
def change_password():
    """Change your own password. Every other device you are logged in on is logged out."""
    data = body()
    if not check_password_hash(g.user.password_hash, str(data.get("current_password", ""))[:200]):
        raise AppError("Your current password is wrong.", 400, "BAD_PASSWORD")
    g.user.password_hash = generate_password_hash(check_password(data.get("new_password")))
    g.user.session_version = g.user.session_version + 1
    db.commit()
    session["sv"] = g.user.session_version
    return ok()
