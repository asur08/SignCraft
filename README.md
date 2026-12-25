# SignCraft

Runs a print or signage studio from WhatsApp inquiry to paid delivery. Rules for contributors: [AGENTS.md](AGENTS.md).

```bash
scripts/dev-db.sh
uv venv -p python3.11 .venv && uv pip install -p .venv -r backend/requirements.txt   # needs the cairo library
(cd backend && ../.venv/bin/alembic upgrade head && ../.venv/bin/python -m app.seed)
(cd backend && ../.venv/bin/python -m app.wsgi)      # terminal 1
(cd frontend && npm install && npm run dev)          # terminal 2, then open http://localhost:5173
```

Demo login: owner@mcskochi.in / Demo@1234. Without live keys, messages and payments are simulated.
The demo GSTIN, UPI ID, customers and review link are placeholders.

## Hosting

**Hostinger VPS:** follow [docs/HOSTINGER.md](docs/HOSTINGER.md). For any other host:

`docker build -t signcraft .` makes one image that serves the website and the API on `$PORT` (8000).
It runs database migrations, then starts. Put HTTPS in front of it and set these values (all are listed in `.env.example`):

- `SECRET_KEY`, `ENCRYPTION_KEY`, `PLATFORM_RAZORPAY_WEBHOOK_SECRET`: the app will not start without them.
  Back up `ENCRYPTION_KEY`; without it, saved WhatsApp and Razorpay keys cannot be read.
- `DATABASE_URL` (`postgresql+psycopg://...`), `PUBLIC_BASE_URL` (the https address), `INTEGRATION_MODE=live`.
- `TRUSTED_PROXY_HOPS`: usually 1 behind one HTTPS proxy.
- Files: `STORAGE_BACKEND=s3`, or mount a lasting disk at `/app/storage`.

Run one copy only. Back up both the database and the files; `scripts/backup.sh` does both and tests the result.
`/api/health` answers 503 when the database or the background worker is not working. Set `ALERT_URL` to hear about errors.
