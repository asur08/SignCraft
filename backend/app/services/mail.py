"""Account emails (password reset and the sign-up email check), sent with Resend.

Emails go through the task queue, so a slow or failing mail service never holds up a request and a
failed send is retried. The queued task holds only the user id: the link is made when it is sent,
so no working link sits in the database.
"""
import logging
import uuid

import httpx
from flask import current_app
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import select

from ..db import db
from ..errors import AppError
from ..models import User
from . import tasks

log = logging.getLogger(__name__)
RESEND_URL = "https://api.resend.com/emails"
RESET_MAX_AGE = 60 * 60  # one hour
CHECK_MAX_AGE = 60 * 60 * 24 * 7  # one week
SALTS = {"reset": "password-reset", "check": "email-check"}


def cfg():
    return current_app.config["SC"]


def _signer(kind: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(cfg().secret_key, salt=SALTS[kind])


def make_token(kind: str, user: User) -> str:
    # A reset link dies once the password changes (session_version goes up), so it works once.
    # An email-check link names the address, so it stops working if the address changes.
    extra = user.session_version if kind == "reset" else user.email
    return _signer(kind).dumps({"u": str(user.id), "x": extra})


def read_token(kind: str, token: str) -> tuple[str, object]:
    try:
        data = _signer(kind).loads(str(token or "")[:500], max_age=RESET_MAX_AGE if kind == "reset" else CHECK_MAX_AGE)
        return str(data["u"]), data["x"]
    except (BadSignature, KeyError, TypeError):
        message = ("This reset link has expired or was already used. Ask for a new one."
                   if kind == "reset" else "This link has expired. Log in and send a new one.")
        raise AppError(message, 400, "BAD_LINK")


def queue(kind: str, user: User) -> None:
    """Queue an account email for this user. The caller commits."""
    task = tasks.enqueue("account_email", {"user_id": str(user.id), "kind": kind, "key": str(uuid.uuid4())})
    task.tenant_id = user.tenant_id  # set here, as sign-up and forgot-password run outside a tenant scope


def _message(kind: str, user: User) -> tuple[str, str]:
    base = cfg().public_base_url
    if kind == "reset":
        link = f"{base}/reset-password/{make_token('reset', user)}"
        return ("Reset your SignCraft password",
                f"Hi {user.name},\n\nSomeone asked to reset the password for your SignCraft account. "
                f"To choose a new password, open this link within the next hour:\n\n{link}\n\n"
                "If you did not ask for this, you can ignore this email. Your password stays the same.\n\nSignCraft")
    link = f"{base}/check-email/{make_token('check', user)}"
    return ("Confirm your email for SignCraft",
            f"Hi {user.name},\n\nWelcome to SignCraft. Please confirm that this is your email address, so you can "
            f"reset your password if you ever forget it:\n\n{link}\n\n"
            "If you did not create a SignCraft account, you can ignore this email.\n\nSignCraft")


def deliver(to: str, subject: str, body: str, key: str) -> str:
    """Send one plain-text email. In sandbox mode nothing leaves the server."""
    c = cfg()
    if c.is_sandbox:
        log.info("Sandbox email to %s: %s", to, subject)
        return "simulated"
    if not c.resend_api_key or not c.mail_from:
        raise RuntimeError("Email is not set up: set RESEND_API_KEY and MAIL_FROM")
    resp = httpx.post(RESEND_URL, timeout=15, json={"from": c.mail_from, "to": [to], "subject": subject, "text": body},
                      headers={"Authorization": f"Bearer {c.resend_api_key}", "Idempotency-Key": key})
    if resp.status_code >= 400:
        raise RuntimeError(f"Resend answered {resp.status_code}: {resp.text[:200]}")
    return "sent"


@tasks.handler("account_email")
def send_account_email(payload: dict) -> None:
    user = db.scalar(select(User).where(User.id == payload["user_id"]))
    if user is None or not user.is_active:
        return
    if payload["kind"] == "check" and user.email_checked_at is not None:
        return
    subject, body = _message(payload["kind"], user)
    deliver(user.email, subject, body, f"{payload['kind']}-{payload['key']}")
