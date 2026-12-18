# Show SignCraft to a customer for free

Runs on your own computer. Your customer opens a temporary web link on their phone.
Nothing real is sent: WhatsApp messages and payments are practice only.
Your computer must stay on while they look. The link changes each time you start it.

## One-time setup
1. Install **Docker Desktop** (docker.com) and start it.
2. Install **cloudflared** (Cloudflare's free tunnel tool):
   - Mac: `brew install cloudflared`
   - Windows: `winget install --id Cloudflare.cloudflared`

## Start the demo
Open a terminal in the SignCraft folder and run these one at a time:

```bash
docker compose -f compose.demo.yml up -d --build
```

```bash
docker compose -f compose.demo.yml exec app python -m app.seed
```

Check it at http://localhost:8000 . Log in with `owner@mcskochi.in` / `Demo@1234`.

## Get the link for your customer
```bash
cloudflared tunnel --url http://localhost:8000
```

It prints a link ending in `trycloudflare.com`. Send that link to your customer.
Keep this window open. Closing it (or Ctrl+C) switches the link off.

## Stop
```bash
docker compose -f compose.demo.yml down
```

Add `-v` to also wipe the demo data.

## Before you share
- The login above is public in this repo. It only opens demo data, but do not put real customer data in it.
- The data is placeholders (GSTIN, UPI ID, customers).
