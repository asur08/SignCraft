"""Commands for whoever runs the server. There is no email service yet, so a forgotten owner password is reset here.

    python -m app.admin reset-password owner@shop.example
    python -m app.admin set-trial shop-slug 30        # trial ends 30 days from now
    python -m app.admin set-trial shop-slug none      # no end date (pilot shops)
"""
import secrets
import sys
from datetime import timedelta

from sqlalchemy import select
from werkzeug.security import generate_password_hash

from . import create_app
from .db import db, system_scope
from .models import Tenant, User, utcnow


def reset_password(email: str) -> str:
    """Sets a random temporary password and logs the user out everywhere. Returns the new password."""
    with system_scope():
        user = db.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None:
            raise SystemExit(f"No login with the email {email}.")
        password = secrets.token_urlsafe(9)
        user.password_hash = generate_password_hash(password)
        user.session_version = user.session_version + 1
        db.commit()
    return password


def set_trial(slug: str, days: str) -> str:
    with system_scope():
        tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
        if tenant is None:
            raise SystemExit(f"No shop with the address name {slug}.")
        tenant.trial_ends_at = None if days == "none" else utcnow() + timedelta(days=int(days))
        db.commit()
        return tenant.trial_ends_at.isoformat() if tenant.trial_ends_at else "no end date"


def main(args: list[str]) -> None:
    if len(args) == 2 and args[0] == "reset-password":
        command = lambda: f"Temporary password: {reset_password(args[1])}  (ask them to change it after logging in)"
    elif len(args) == 3 and args[0] == "set-trial":
        command = lambda: f"Trial now ends: {set_trial(args[1], args[2])}"
    else:
        raise SystemExit(__doc__)
    app = create_app(run_worker=False)
    with app.app_context():
        print(command())


if __name__ == "__main__":
    main(sys.argv[1:])
