# Put SignCraft online with Hostinger

You need a **Hostinger VPS** (a small server of your own). The normal web, WordPress and cloud website plans cannot run
SignCraft. Choose at least 4 GB memory (8 GB is safer), in India or Singapore. Button names may differ a little.

## 1. Make the server
1. In Hostinger, buy a VPS and choose the **Ubuntu 24.04 with Docker** template.
2. Set a strong root password or add an SSH key. Note the server's IP address.
3. In the VPS firewall, allow only ports **22, 80 and 443** (TCP).
4. Turn on Hostinger's automatic VPS backups.

## 2. Point your domain at it
In your domain's DNS settings, add an **A record**: name `app`, value = the server's IP address.
Do not add an AAAA record, and delete one if `app` already has it. Wait until this prints your IP:

```bash
dig +short app.example.com
```

## 3. Let the server read the code
Open the VPS **Browser terminal** and run:

```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519 && cat ~/.ssh/id_ed25519.pub
```

Copy the line it prints. On GitHub open the SignCraft repository, then **Settings > Deploy keys > Add deploy key**.
Paste it and leave "Allow write access" off. Then run:

```bash
git clone git@github.com:asur08/SignCraft.git /opt/signcraft
```

## 4. Start it
Use your real address. The first run takes about 5 to 10 minutes.

```bash
cd /opt/signcraft && scripts/deploy.sh app.example.com
```

It makes the secret keys, starts everything, gets the HTTPS certificate and turns on nightly backups.
When it finishes, open your address and sign up with your shop's details. Never run the demo seed here.

## 5. Save your keys
Copy `.env.production` to a password manager. Without it, saved WhatsApp and Razorpay keys cannot be read again.

```bash
cat /opt/signcraft/.env.production
```

## Later
Update to the newest code (it makes a backup first, and the site is down for a short moment):

```bash
cd /opt/signcraft && git pull && scripts/deploy.sh
```

To add AI or billing keys, put them in `.env.production` (names are in `.env.example`), then run `scripts/deploy.sh`.
The scripts set `DATABASE_URL`, `PUBLIC_BASE_URL`, `INTEGRATION_MODE` and `TRUSTED_PROXY_HOPS` themselves.

See errors:

```bash
cd /opt/signcraft && docker compose -f compose.prod.yml --env-file .env.production logs --tail 100 app
```

Backups run at 2:30 at night (server time) into `/var/backups/signcraft`. Each night the app also loads the new backup
into a spare database to prove it works. Databases are kept for 14 days; uploaded files are kept in one `files` folder.

A backup on the same server is lost with the server. To send it somewhere else:

1. Install rclone (`apt install rclone`) and run `rclone config` to add a place you already have, such as Google Drive.
   Add a `crypt` layer on top, because backups hold customer details.
2. Add `BACKUP_REMOTE=yourcryptname:signcraft` to `.env.production`.

Or copy it to your own computer:

```bash
scp -r root@YOUR_SERVER_IP:/var/backups/signcraft ./signcraft-backups
```

## Know when something breaks

All three are optional lines in `.env.production`, then run `scripts/deploy.sh`.

- `ALERT_URL`: a private address that receives a short note when the app hits an error. A free
  [ntfy.sh](https://ntfy.sh) topic with a long random name works, with the ntfy app on your phone.
- `BACKUP_PING_URL`: a free [healthchecks.io](https://healthchecks.io) check. It emails you if a nightly backup fails
  or never runs.
- A free uptime monitor pointed at `https://your-address/api/health` tells you when the whole server is down.

## Go back

Restore a backup. Anything entered after that backup leaves the live site; the replaced database is kept on the server:

```bash
cd /opt/signcraft && scripts/restore.sh /var/backups/signcraft/BACKUP_FOLDER
```

New server: do steps 1 to 3, put your saved `.env.production` and backup folder on it, run `scripts/deploy.sh`, then restore.
