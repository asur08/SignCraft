# SignCraft: rules for engineers and agents

Multi-tenant B2B SaaS for Indian print, signage, trophy, UV and laser studios.

## Stack
- `backend/`: Python 3.11, Flask blueprints, SQLAlchemy 2, Alembic, Postgres 14+
- `frontend/`: React, Vite, TypeScript, Tailwind, dnd-kit, TanStack Query
- Background work: DB-backed task table plus a worker thread (no Redis)

## Tenant isolation laws
1. Every table except `tenants` inherits `TenantScoped` (`tenant_id`, indexed FK).
2. Queries run inside `tenant_scope(tenant_id)`. The ORM hook adds the filter and raises
   `TenantContextMissing` when there is no scope. Cross-tenant access needs `system_scope()`
   and is allowed only for login, webhook and order-form slug lookup, proof-token lookup and the worker.
3. Parent links use composite foreign keys `(tenant_id, parent_id)`; Postgres itself rejects
   a row that points at another tenant.
4. Never use `session.get`, raw SQL or bulk update/delete on tenant tables in request code.
5. Storage keys start with the tenant id and downloads check it.
6. No tenant name, GSTIN, UPI ID, address or rate in code. Only `seed.py` may name a tenant.

## Business laws
- Money is `Decimal`, rounded half-up to 2 places. `amount_paid` is always the sum of captured payments.
- A job with artwork cannot go on machine unless the newest version is approved.
- Approval records are append-only (a Postgres trigger enforces it).
- `delivered` with a balance needs a recorded settlement mode.
- GST rates live in `services/gst.py` (`RATES`): 0, 5 and 18. The 12% rate ended in September 2025; do not add it back.
- The WhatsApp bot never prices laser work: staff enter the cutting minutes.
- Webhooks verify signatures and are idempotent.

## Verify
```bash
scripts/dev-db.sh                                  # local Postgres on port 54329
cd backend && ../.venv/bin/alembic upgrade head && ../.venv/bin/python -m app.seed
.venv/bin/python -m pytest tests -q --cov=backend/app   # from repo root
cd frontend && npx tsc -b && npm run build
```
Run: `cd backend && ../.venv/bin/python -m app.wsgi` (port 5050), `cd frontend && npm run dev` (port 5173).
