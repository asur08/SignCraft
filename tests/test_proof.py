import io

from sqlalchemy import select

from app.db import db, tenant_scope
from app.models import ArtworkVersion, ProofAuditEvent
from tests.conftest import H


def pdf():
    import pymupdf

    d = pymupdf.open()
    d.new_page(width=300, height=200).insert_text((40, 90), "Plaque")
    return d.tobytes()


def upload(mcs, job):
    return mcs.form(f"/jobs/{job['id']}/artwork", {"file": (io.BytesIO(pdf()), "art.pdf")})


def token(art):
    return art["proof_link"].rsplit("/", 1)[-1]


def approve_new(mcs, anon, job):
    art = upload(mcs, job)
    anon.post(f"/public/proof/{token(art)}/approve", {"acknowledged": True})
    return art


def test_approval_writes_audit_and_moves_job(mcs, anon, new_job, tenants):
    job = new_job()
    art = upload(mcs, job)
    t = token(art)
    assert len(t) >= 40
    page = anon.get(f"/public/proof/{t}")
    assert page["status"] == "pending" and "balance" not in str(page)
    assert anon.client.get(f"/api/public/proof/{t}/page/0").mimetype == "image/jpeg"
    anon.get(f"/public/proof/{t}/page/9", 404)
    anon.post(f"/public/proof/{t}/approve", {}, 400)
    r = anon.client.post(
        f"/api/public/proof/{t}/approve",
        json={"acknowledged": True},
        headers={**H, "User-Agent": "Client Phone"},
        environ_base={"REMOTE_ADDR": "203.0.113.9"},
    )
    assert r.status_code == 200
    assert mcs.get(f"/jobs/{job['id']}")["status"] == "approved_production"
    with tenant_scope(tenants["mcs-kochi"].id):
        ev = db.scalars(select(ProofAuditEvent).where(ProofAuditEvent.artwork_version_id == art["id"])).one()
        row = db.scalar(select(ArtworkVersion).where(ArtworkVersion.id == art["id"]))
        assert (ev.action, ev.client_ip, ev.user_agent) == ("approved", "203.0.113.9", "Client Phone")
        assert ev.artwork_version_hash == row.artwork_hash and len(row.artwork_hash) == 64
        assert row.approved_at and row.approved_ip == "203.0.113.9"
    anon.post(f"/public/proof/{t}/approve", {"acknowledged": True}, 409)


def test_changes_block_machine_until_new_version_approved(mcs, anon, new_job):
    job = new_job()
    v1 = upload(mcs, job)
    path = f"/jobs/{job['id']}/move"
    assert mcs.post(path, {"status": "approved_production"}, 409)["code"] == "PROOF_NOT_APPROVED"
    anon.form(f"/public/proof/{token(v1)}/changes", {"note": ""}, 400)
    anon.form(
        f"/public/proof/{token(v1)}/changes",
        {"note": "Fix spelling", "attachment": (io.BytesIO(b"OggS123"), "voice.ogg")},
        200,
    )
    j = mcs.get(f"/jobs/{job['id']}")
    assert j["status"] == "designing" and j["artwork"]["feedback"] == "Fix spelling"
    mcs.post(path, {"status": "approved_production"}, 409)
    v2 = upload(mcs, job)
    assert v2["version"] == 2
    assert anon.post(f"/public/proof/{token(v1)}/approve", {"acknowledged": True}, 409)["code"] == "SUPERSEDED"
    anon.post(f"/public/proof/{token(v2)}/approve", {"acknowledged": True})


def test_new_upload_after_approval_locks_again(mcs, anon, new_job):
    job = new_job()
    approve_new(mcs, anon, job)
    upload(mcs, job)
    mcs.post(f"/jobs/{job['id']}/move", {"status": "ready_pickup"}, 409)


def test_bad_tokens_and_files(mcs, anon, new_job):
    anon.get("/public/proof/nope", 404)
    anon.get("/public/pay/nope", 404)
    anon.get("/public/files/nope", 404)
    mcs.form(f"/jobs/{new_job()['id']}/artwork", {"file": (io.BytesIO(b"MZ"), "a.pdf")}, 400)


def test_operator_cannot_upload(app, new_job):
    from tests.conftest import login

    op = login(app, "operator@mcskochi.in")
    op.form(f"/jobs/{new_job()['id']}/artwork", {"file": (io.BytesIO(pdf()), "a.pdf")}, 403)
    op.get("/settings", 403)
    op.get("/customers", 403)
