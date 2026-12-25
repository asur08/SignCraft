import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import select, text

URL = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://signcraft@127.0.0.1:54329/signcraft_test")
BACKEND = Path(__file__).resolve().parents[1] / "backend"
H = {"X-Requested-With": "signcraft"}


@pytest.fixture(scope="session")
def app(tmp_path_factory):
    from app import create_app, seed
    from app.db import db

    assert URL.endswith("_test"), "Refusing to wipe a non-test database"
    application = create_app(
        database_url=URL,
        storage_dir=tmp_path_factory.mktemp("storage"),
        run_worker=False,
        rate_limits=False,
        integration_mode="sandbox",
    )
    engine = db.get_bind()
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    cfg = AlembicConfig(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", URL)
    command.upgrade(cfg, "head")
    with application.app_context():
        seed.run()
        db.remove()
    return application


class Api:
    def __init__(self, client):
        self.client = client

    def call(self, method, path, status=200, json=None, **kw):
        r = getattr(self.client, method)("/api" + path, headers=H, json=json, **kw)
        assert r.status_code == status, (path, r.status_code, r.get_data(as_text=True)[:400])
        return r.get_json()["data"] if status < 400 else r.get_json()

    def get(self, path, status=200):
        return self.call("get", path, status)

    def post(self, path, json=None, status=200):
        return self.call("post", path, status, {} if json is None else json)

    def form(self, path, data, status=201):
        return self.call("post", path, status, data=data, content_type="multipart/form-data")


def login(app, email):
    api = Api(app.test_client())
    api.post("/auth/login", {"email": email, "password": "Demo@1234"})
    return api


@pytest.fixture
def mcs(app):
    return login(app, "owner@mcskochi.in")


@pytest.fixture
def hub(app):
    return login(app, "owner@kochiprinthub.in")


@pytest.fixture
def anon(app):
    return Api(app.test_client())


@pytest.fixture
def ctx(app):
    from app.db import db

    with app.app_context():
        yield
        db.rollback()
        db.remove()


@pytest.fixture
def tenants(ctx):
    from app.db import db
    from app.models import Tenant

    return {t.slug: t for t in db.scalars(select(Tenant))}


@pytest.fixture
def new_job(mcs):
    def make(**kw):
        return mcs.post(
            "/jobs",
            {
                "customer_name": "Test Client",
                "phone": "9895000001",
                "title": "Test plaque",
                "category": "trophies_mementos",
                "total_amount": "8500",
                "advance_paid": "3000",
                "payment_mode": "upi_qr",
                **kw,
            },
            201,
        )

    return make
