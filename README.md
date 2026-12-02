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
