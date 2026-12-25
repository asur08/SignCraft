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
- Money is `Decimal`, rounded half-up to 2 places. `amount_paid` is always captured payments less captured refunds.
- Never delete or edit a payment. Void it with a reason (`void_payment`) or record a refund. Forms that save money or a job send a `request_key`, so a retry cannot save twice.
- A job has one live bill, made at delivery or earlier on request. It is never changed or deleted: `credit_note` cancels it and a fresh one can be made. Money that comes later gets a receipt.
- A job with no price cannot reach pickup or delivery.
- The pickup message goes once (`jobs.ready_sent_at`). Staff see the words before anything is sent to a customer.
- A yes taken by phone or at the counter is saved with the staff name (`approved_by`), apart from a yes on the client's page.
- The bot quotes nothing until a shop has active rates, and confirms no estimate older than 7 days (`intake.STALE`).
- Template wording in `services/templates.py` must match the `params` sent with each `template=`.
- Words that staff send with one tap come from `services/messages.py`, and staff see them before they go. Add new kinds there.
- A message WhatsApp never answered about is `unsure`: a person says if it arrived. Never send it again by itself.
- A total is rounded to whole rupees with its own rounding line, on estimates and bills alike.
- A bill that lacks something the law asks for lists it in `bill_gaps`; staff see the list before the bill is made.
- An operator sees no prices, balances or payments, and can only move a job between on machine and ready.
- Customers follow an order through `jobs.track_token`. It is a different secret from the proof link, and gives no way to approve.
- A name a customer corrects on the proof page makes a new version, which is what gets approved. The old version stays as it was.
- Alerts are read per person, not per shop.
- `artwork_versions.merge_json` keeps the names and settings of a bulk run. Correcting a name and ordering again both redo the run from it.
- There is one plan. Payment for it is recorded by hand (`python -m app.admin`).
- Bulk runs refuse rather than cut a blank name, a letter no font can draw, or a tag the drawing has broken.
- Editing a job or a customer's number goes through `edit_job`, `change_job_customer` or `change_phone`, which keep the history.
- A job with artwork cannot go on machine unless the newest version is approved.
- Approval records are append-only (a Postgres trigger enforces it).
- `delivered` with a balance needs a recorded settlement mode.
- GST rates live in `services/gst.py` (`RATES`): 0, 5 and 18. The 12% rate ended in September 2025; do not add it back.
- The WhatsApp bot never prices laser work: staff enter the cutting minutes.
- The bot sends a price by itself only for items with `instant_price`, for a visible phone number, up to `INSTANT_LIMIT`. Otherwise staff send the draft.
- Only a clear yes (`is_yes`) or the estimate's own button makes an order. After a price, an order or a staff reply, anything unclear sets `needs_reply` and goes to a person; it never restarts the menu.
- A chat address (`customer_phone` on sessions and messages) is a phone number or Meta's user ID. Check `is_phone` before treating it as a number, and never send a chat's messages to a number the customer only typed.
- Webhooks verify signatures and are idempotent.
- A trial that ran out or an unpaid plan only stops new work (`require_open`, `locked` in `services/plan.py`). Never block work in hand.
- A live shop without WhatsApp keys is in `manual_mode`: messages wait as `manual` for staff to send. Do not tell staff a message was sent.
- Calls to outside services run as background tasks, never inside a request that holds a row lock.
- Rendering of uploaded artwork runs through `heavy()` (own process, time and memory limits).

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
cd frontend && BASE_URL=http://localhost:5050 npm run test:screens   # real browser, needs a freshly seeded demo
```
Run: `cd backend && ../.venv/bin/python -m app.wsgi` (port 5050), `cd frontend && npm run dev` (port 5173).
