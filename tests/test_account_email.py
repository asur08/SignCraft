"""Forgot password, reset by emailed link, and the sign-up email check."""
import re

import pytest
from sqlalchemy import select

from app.db import db, system_scope
from app.models import BackgroundTask, User
from app.services import mail, tasks

from .conftest import Api


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(mail, "deliver", lambda to, subject, body, key: sent.append((to, subject, body)) or "sent")
    return sent


def run_emails(app):
    with app.app_context():
        with system_scope():
            tids = set(db.scalars(select(BackgroundTask.tenant_id).where(
                BackgroundTask.kind == "account_email", BackgroundTask.status == "queued")))
        db.remove()
        for tid in tids:
            tasks.run_due(tenant_id=tid, include_future=True)
        db.remove()


def link(sent, path):
    return re.search(rf"/{path}/(\S+)", sent[-1][2]).group(1)


def signup(app, email):
    api = Api(app.test_client())
    me = api.call("post", "/auth/signup", 201, {"business": "Mail Test Studio", "owner": "Asha", "email": email,
                                                 "password": "Long-enough-1"})
    return api, me


def test_signup_sends_an_email_check(app, outbox):
    api, me = signup(app, "check-me@example.test")
    assert me["user"]["email_checked"] is False
    run_emails(app)
    assert outbox[-1][0] == "check-me@example.test" and "Confirm your email" in outbox[-1][1]
    token = link(outbox, "check-email")
    assert Api(app.test_client()).post("/auth/check-email", {"token": token})["email"] == "check-me@example.test"
    assert api.get("/auth/me")["user"]["email_checked"] is True
    Api(app.test_client()).post("/auth/check-email", {"token": token[:-3] + "abc"}, status=400)


def test_forgot_password_gives_the_same_answer_for_unknown_emails(app, outbox):
    anon = Api(app.test_client())
    known = anon.post("/auth/forgot-password", {"email": "reset-me@example.test"})
    signup(app, "reset-me@example.test")
    run_emails(app)
    before = len(outbox)
    unknown = anon.post("/auth/forgot-password", {"email": "nobody@example.test"})
    run_emails(app)
    assert unknown == known and len(outbox) == before


def test_reset_link_sets_a_new_password_once(app, outbox):
    old, _ = signup(app, "forgetful@example.test")
    run_emails(app)
    Api(app.test_client()).post("/auth/forgot-password", {"email": "forgetful@example.test"})
    run_emails(app)
    assert "Reset your SignCraft password" in outbox[-1][1]
    token = link(outbox, "reset-password")
    anon = Api(app.test_client())
    anon.post("/auth/reset-password", {"token": token, "password": "short"}, status=400)
    me = anon.post("/auth/reset-password", {"token": token, "password": "Brand-new-pass-2"})
    assert me["user"]["email"] == "forgetful@example.test" and me["user"]["email_checked"] is True
    # The link works once, and the other device is logged out.
    Api(app.test_client()).post("/auth/reset-password", {"token": token, "password": "Another-pass-3"}, status=400)
    old.get("/auth/me", status=401)
    Api(app.test_client()).post("/auth/login", {"email": "forgetful@example.test", "password": "Brand-new-pass-2"})


def test_switched_off_users_get_no_reset_email(app, outbox):
    signup(app, "off@example.test")
    run_emails(app)
    with app.app_context():
        with system_scope():
            db.scalar(select(User).where(User.email == "off@example.test")).is_active = False
            db.commit()
        db.remove()
    before = len(outbox)
    Api(app.test_client()).post("/auth/forgot-password", {"email": "off@example.test"})
    run_emails(app)
    assert len(outbox) == before


def test_live_mode_without_a_key_refuses_to_pretend(app):
    from dataclasses import replace
    with app.app_context():
        saved = app.config["SC"]
        app.config["SC"] = replace(saved, integration_mode="live", resend_api_key="", mail_from="")
        try:
            with pytest.raises(RuntimeError, match="RESEND_API_KEY"):
                mail.deliver("a@example.test", "s", "b", "k")
        finally:
            app.config["SC"] = saved
