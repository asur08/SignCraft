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

## Design rules
- The five job-stage plates (`data-stage` + `.plate` in `styles.css`) are the only loud colour. Everything else stays plain.
- Solid red means act now: late, needs you, or unpaid at pickup. Other balances use the pale red strip.
- One filled button (`btn-main` or `btn-go`) per area. Others are plain `btn`; long dialog forms end in `.sheet-foot`.
- Colours, type sizes and corner sizes come from the tokens in `styles.css`. No emoji as icons, no blur, no gradients; shadows only on things that float.
- Text contrast is at least 4.5:1 in light and dark. Buttons and fields are at least 44px tall. Check phone, desktop and dark.
- One type family, Anek, covers English and Malayalam.

## Verify
```bash
scripts/dev-db.sh                                  # local Postgres on port 54329
cd backend && ../.venv/bin/alembic upgrade head && ../.venv/bin/python -m app.seed
.venv/bin/python -m pytest tests -q --cov=backend/app   # from repo root
cd frontend && npx tsc -b && npm run build
```
Run: `cd backend && ../.venv/bin/python -m app.wsgi` (port 5050), `cd frontend && npm run dev` (port 5173).
