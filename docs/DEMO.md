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
Open a terminal in the SignCraft folder and run:

```bash
docker compose -f compose.demo.yml up -d --build
```

The first start takes a few minutes. It fills in sample jobs, chats and estimates by itself.
Then open http://localhost:8000 and log in with `owner@mcskochi.in` / `Demo@1234`.

## Get the link for your customer
```bash
cloudflared tunnel --url http://localhost:8000
```

It prints a link ending in `trycloudflare.com`. Send that link to your customer.
**Open that link yourself too**, and use it for the demo, so every link you copy works on your customer's phone.
Keep this window open. Closing it (or Ctrl+C) switches the link off.

## What to show (5 minutes)
1. **Quotes & WhatsApp Inbox:** open Biju's chat. The bot understood "Star flex venam" and sent a price by itself, because Star Flex is marked "Bot sends this price by itself" on the rate card. For other items it collects the details and you press **Send this price**.
2. In the same screen, open **Test tools** and type a message as if you were a customer. Watch the bot answer.
3. **Shop Floor Board:** open "Arts festival trophies" and tap **Client page**. This is what a customer sees to approve a design. Approve it, and the job moves by itself.
4. Drag that job to **Ready for pickup**. The customer gets a message with a payment link for the balance.
5. **Bulk Print & Vector Tools:** paste a list of names to make many name plates at once.

## Stop
```bash
docker compose -f compose.demo.yml down
```

Add `-v` to also wipe the demo data.

## Before you share
- The login above is public in this repo. It only opens demo data, but do not put real customer data in it.
- The data is placeholders (GSTIN, UPI ID, customers).
