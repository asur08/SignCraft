from flask import Flask


def register(app: Flask) -> None:
    from . import auth, bulk, customers, enquiries, jobs, public, quotes, ratecard, reports, sandbox, settings, webhooks
    from .common import limiter

    limiter.init_app(app)
    for module in (auth, bulk, customers, enquiries, jobs, public, quotes, ratecard, reports, settings, webhooks):
        app.register_blueprint(module.bp, url_prefix="/api")
    cfg = app.config["SC"]
    if cfg.is_sandbox and not cfg.is_prod:  # simulators never exist in production
        app.register_blueprint(sandbox.bp, url_prefix="/api/sandbox")
