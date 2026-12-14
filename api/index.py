"""Vercel entry point for the SignCraft demo: the Flask API as one Python function.

Demo only (branch demo/vercel). Practice mode: WhatsApp and Razorpay are simulated, nothing is sent.
"""
import logging
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("STORAGE_DIR", "/tmp/signcraft-storage")  # the only writable folder on Vercel
os.environ.setdefault("INTEGRATION_MODE", "sandbox")
# Vercel's database add-ons (Neon, Supabase) hand out postgres:// addresses; SQLAlchemy needs the psycopg driver named.
for _name in ("DATABASE_URL", "POSTGRES_URL"):
    _url = os.environ.get(_name, "")
    if _url.startswith(("postgres://", "postgresql://")):
        os.environ["DATABASE_URL"] = "postgresql+psycopg://" + _url.split("://", 1)[1]
        break

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("signcraft.demo")


def _setup_demo_database() -> None:
    """Bring the tables up to date and load the demo shop once. A lock stops two cold starts racing."""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    from app.config import load_config

    url = load_config().database_url
    with create_engine(url).connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(782364)"))
        try:
            cfg = Config(str(BACKEND / "alembic.ini"))
            cfg.set_main_option("script_location", str(BACKEND / "migrations"))
            cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
            command.upgrade(cfg, "head")
            from app import seed
            from app import create_app as _create
            with _create(run_worker=False).app_context():
                seed.run()
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(782364)"))
            conn.commit()


if os.environ.get("DEMO_AUTO_SETUP") == "1":
    try:
        _setup_demo_database()
    except Exception:  # keep the API up so the logs show what went wrong
        log.exception("Demo database setup failed")

from app import create_app  # noqa: E402

app = create_app(run_worker=False)
