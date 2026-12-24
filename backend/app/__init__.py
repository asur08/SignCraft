"""SignCraft application factory."""
import logging
import os

from flask import Flask, g, jsonify, request, session
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import load_config
from .db import db, init_engine, pop_tenant, push_tenant, system_scope
from .errors import AppError

log = logging.getLogger(__name__)
MAX_UPLOAD = 25 * 1024 * 1024
WRITE = ("POST", "PUT", "PATCH", "DELETE")
# Public by design: own tokens or signatures protect these.
OPEN_PREFIXES = ("/api/public/", "/api/webhooks/", "/api/auth/login", "/api/auth/signup",
                 "/api/auth/forgot-password", "/api/auth/reset-password", "/api/auth/check-email", "/api/health")
CSRF_EXEMPT = ("/api/webhooks/",)


def create_app(**overrides) -> Flask:
    cfg = load_config(**overrides)
    app = Flask(__name__)
    app.config.update(
        SC=cfg, SECRET_KEY=cfg.secret_key, MAX_CONTENT_LENGTH=MAX_UPLOAD, MAX_FORM_MEMORY_SIZE=2 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=cfg.is_prod,
        PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 7, RATELIMIT_ENABLED=cfg.rate_limits)
    app.json.ensure_ascii = False
    if hops := int(os.environ.get("TRUSTED_PROXY_HOPS", "0")):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops)
    init_engine(cfg.database_url)

    from .api import register
    from .web import register_web
    register(app)
    register_web(app)
    _hooks(app)
    _errors(app)
    if cfg.run_worker:
        from .services.tasks import start_worker
        start_worker(app)
    return app


def _hooks(app: Flask) -> None:
    from .api.auth import trial_over
    from .models import Tenant, User

    @app.before_request
    def authenticate():
        g.tenant_token = None
        path = request.path
        if request.method in WRITE and not path.startswith(CSRF_EXEMPT) and request.headers.get("X-Requested-With") != "signcraft":
            raise AppError("Request blocked", 403, "CSRF")
        if not path.startswith("/api/") or path.startswith(OPEN_PREFIXES):
            return
        with system_scope():
            row = db.execute(select(User, Tenant).join(Tenant, Tenant.id == User.tenant_id).where(
                User.id == session.get("uid"))).first() if session.get("uid") else None
        # A removed user, or a session from before a password change, is logged out at once.
        if (row is None or not row[1].is_active or not row[0].is_active
                or session.get("sv", 1) != row[0].session_version):
            session.clear()
            raise AppError("Log in to continue.", 401, "UNAUTHENTICATED")
        g.user, g.tenant = row
        g.tenant_token = push_tenant(g.tenant.id)
        if request.method not in WRITE or path.startswith(("/api/billing", "/api/auth")):
            return
        if g.tenant.subscription_status in ("past_due", "cancelled"):
            raise AppError("Your subscription is not active. Renew it in Agency settings.", 402, "SUBSCRIPTION")
        if trial_over(g.tenant):
            raise AppError("Your free trial has ended. Your data is safe: choose a plan in Agency settings to keep "
                           "working.", 402, "TRIAL_ENDED")

    @app.teardown_request
    def cleanup(_exc):
        if getattr(g, "tenant_token", None):
            pop_tenant(g.tenant_token)
            g.tenant_token = None
        db.remove()

    @app.after_request
    def headers(resp):
        if app.config["SC"].is_prod:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"  # proof tokens live in URLs
        resp.headers.setdefault("Cache-Control", "no-store")
        resp.headers.setdefault("Content-Security-Policy", "default-src 'none'; sandbox")
        return resp


def _errors(app: Flask) -> None:
    def fail(message, status, code, data=None):
        db.rollback()
        return jsonify(success=False, error=message, code=code, data=data), status

    @app.errorhandler(AppError)
    def app_error(e):
        return fail(e.message, e.status, e.code, e.data)

    @app.errorhandler(IntegrityError)
    def conflict(e):
        log.warning("Integrity error: %s", e.orig)
        return fail("This conflicts with an existing record.", 409, "CONFLICT")

    @app.errorhandler(HTTPException)
    def http_error(e):
        message = {413: "File is too large. The limit is 25 MB.", 429: "Too many attempts. Wait a minute and try again."}
        return fail(message.get(e.code, e.name), e.code, e.name.upper().replace(" ", "_"))

    @app.errorhandler(Exception)
    def crash(e):
        log.exception("Unhandled error")
        return fail("Something broke on our side. Try again.", 500, "SERVER_ERROR")
