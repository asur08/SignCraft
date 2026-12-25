import uuid

import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db import Base, TenantContextMissing, TenantMismatch, db, tenant_scope
from app.models import Customer, Job, TenantScoped


def test_every_table_except_tenants_has_indexed_tenant_fk(app):
    for name, table in Base.metadata.tables.items():
        if name == "tenants":
            continue
        col = table.c.tenant_id
        assert not col.nullable and col.index
        assert any(fk.column.table.name == "tenants" for fk in col.foreign_keys)


@pytest.mark.parametrize(
    "stmt",
    [
        select(Job),
        select(Job.id),
        select(func.count()).select_from(Job),
        select(func.count(Job.id)),
        select(1).where(select(Job.id).exists()),
        update(Job).values(title="x"),
        delete(Job),
    ],
)
def test_queries_without_scope_fail_closed(ctx, stmt):
    with pytest.raises(TenantContextMissing):
        db.execute(stmt)


def test_scoped_queries_see_only_own_rows(tenants):
    with tenant_scope(tenants["kochi-print-hub"].id):
        assert db.scalars(select(Job)).all() == []
        assert db.scalar(select(func.count()).select_from(Job)) == 0
        assert db.scalar(select(func.count(Job.id))) == 0
        assert db.execute(select(Job.id, Customer.name).join(Customer, Customer.id == Job.customer_id)).all() == []
        assert db.execute(update(Job).values(title="hacked")).rowcount == 0
        assert db.execute(delete(Job)).rowcount == 0
    with tenant_scope(tenants["mcs-kochi"].id):
        assert db.scalar(select(func.count()).select_from(Job)) >= 6


def test_scope_is_not_cached_between_tenants(tenants):
    stmt = select(func.count(Job.id))
    seen = []
    for slug in ("mcs-kochi", "kochi-print-hub", "mcs-kochi"):
        with tenant_scope(tenants[slug].id):
            seen.append(db.scalar(stmt))
    assert seen[0] == seen[2] > 0 == seen[1]


def test_cannot_write_into_another_tenant(tenants):
    with tenant_scope(tenants["kochi-print-hub"].id):
        db.add(Customer(tenant_id=tenants["mcs-kochi"].id, name="x", phone_whatsapp="+919999999999"))
        with pytest.raises(TenantMismatch):
            db.flush()


def test_database_rejects_cross_tenant_parent(tenants):
    with tenant_scope(tenants["mcs-kochi"].id):
        cid = db.scalar(select(Customer.id).limit(1))
    with pytest.raises(IntegrityError):
        db.execute(
            text(
                "INSERT INTO jobs (id,tenant_id,job_number,customer_id,title,category,specifications_text,quantity,"
                "status,total_amount,gst_amount,amount_paid,balance_due,payment_status,on_credit,invoice_pdf_url) "
                "VALUES (:i,:t,'X',:c,'x','uv_gifts','',1,'new',0,0,0,0,'paid',false,'')"
            ),
            {"i": uuid.uuid4(), "t": tenants["kochi-print-hub"].id, "c": cid},
        )


def test_row_level_security_on_every_table(ctx):
    off = db.execute(
        text(
            "SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE "
            "n.nspname='public' AND relkind='r' AND NOT relrowsecurity AND relname<>'alembic_version'"
        )
    ).all()
    assert off == []


def test_api_hides_other_tenants_rows_and_files(mcs, hub):
    job = mcs.get("/jobs")[0]
    art = next(j for j in mcs.get("/jobs") if j["artwork"])["artwork"]
    assert hub.get("/jobs") == [] and hub.get("/customers") == [] and hub.get("/rate-card") == []
    assert hub.get("/inbox") == [] and hub.get("/quotes") == [] and hub.get("/notifications") == []
    hub.get(f"/jobs/{job['id']}", 404)
    hub.post(f"/jobs/{job['id']}/move", {"status": "designing"}, 404)
    hub.post(f"/jobs/{job['id']}/payments", {"amount": 1, "mode": "cash"}, 404)
    path = art["source"].removeprefix("/api")
    assert mcs.client.get("/api" + path).status_code == 200
    hub.get(path, 404)
    mcs.get("/files/" + art["source"].split("/")[3] + "/../../../etc/passwd", 404)


def test_login_and_csrf_required(anon, app):
    anon.get("/jobs", 401)
    assert app.test_client().post("/api/auth/login", json={}).status_code == 403


def test_audit_rows_cannot_change(tenants, mcs, anon, new_job):
    from tests.test_proof import approve_new

    approve_new(mcs, anon, new_job())
    for sql in ("UPDATE proof_audit_events SET client_ip='x'", "DELETE FROM proof_audit_events"):
        with pytest.raises(DBAPIError, match="append-only"):
            db.execute(text(sql))
        db.rollback()


def test_signup_creates_separate_agency(anon):
    d = {"business": "Thrissur Signs", "email": "owner@thrissur.example", "password": "long-enough-1", "owner": "A"}
    assert anon.post("/auth/signup", d, 201)["tenant"]["slug"] == "thrissur-signs"
    assert anon.get("/jobs") == []
    anon.post("/auth/signup", d, 409)


def test_all_models_are_tenant_scoped():
    scoped = {m.class_ for m in Base.registry.mappers if issubclass(m.class_, TenantScoped)}
    assert len(scoped) == len(Base.registry.mappers) - 1
