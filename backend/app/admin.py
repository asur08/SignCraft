"""Commands for whoever runs the server. There is no email service yet, so an owner who forgot the password gets a
one-time link from here.

python -m app.admin login-link owner@shop.example
python -m app.admin set-plan shop-slug paid|unpaid|stopped
python -m app.admin set-trial shop-slug 30        # trial ends 30 days from now
python -m app.admin set-trial shop-slug none      # no end date (pilot shops)
"""

import sys
from datetime import timedelta

from sqlalchemy import select

from . import create_app
from .db import db, system_scope
from .models import Tenant, User, utcnow
from .services.security import reset_url


def login_link(email: str) -> str:
    """A one-time address where this person sets a new password themselves."""
    with system_scope():
        user = db.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None:
            raise SystemExit(f"No login with the email {email}.")
        return reset_url(user)


PLANS = {"paid": "active", "unpaid": "past_due", "stopped": "cancelled"}


def set_plan(slug: str, state: str) -> str:
    """There is one plan and it is paid by hand. After "unpaid", a shop has seven days before new jobs pause."""
    if state not in PLANS:
        raise SystemExit(f"Say one of: {', '.join(PLANS)}")
    with system_scope():
        tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
        if tenant is None:
            raise SystemExit(f"No shop with the address name {slug}.")
        tenant.subscription_plan, tenant.subscription_status = "paid", PLANS[state]
        tenant.past_due_since = utcnow() if state == "unpaid" else None
        db.commit()
    return state


def set_trial(slug: str, days: str) -> str:
    with system_scope():
        tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
        if tenant is None:
            raise SystemExit(f"No shop with the address name {slug}.")
        tenant.trial_ends_at = None if days == "none" else utcnow() + timedelta(days=int(days))
        db.commit()
        return tenant.trial_ends_at.isoformat() if tenant.trial_ends_at else "no end date"


def main(args: list[str]) -> None:
    if len(args) == 2 and args[0] == "login-link":
        command = lambda: f"Send this to them. It works once, for one day:\n{login_link(args[1])}"
    elif len(args) == 3 and args[0] == "set-plan":
        command = lambda: f"The shop is now: {set_plan(args[1], args[2])}"
    elif len(args) == 3 and args[0] == "set-trial":
        command = lambda: f"Trial now ends: {set_trial(args[1], args[2])}"
    else:
        raise SystemExit(__doc__)
    app = create_app(run_worker=False)
    with app.app_context():
        print(command())


if __name__ == "__main__":
    main(sys.argv[1:])
