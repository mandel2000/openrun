# Self-hosting OpenRun

OpenRun is a single process (FastAPI API + the built React app) with a SQLite database. You can run it on your own computer or on a server; everything stays under your control.

- [On your own computer](#on-your-own-computer)
- [With Docker Compose](#with-docker-compose)
- [On a server with HTTPS](#on-a-server-with-https)
- [Users and invitations](#users-and-invitations)
- [Notifications](#notifications)
- [Monitoring](#monitoring)
- [Data, backups and upgrades](#data-backups-and-upgrades)
- [Security](#security)

Every setting is an environment variable: see [configuration.md](configuration.md).

## On your own computer

Requirements: Python ≥ 3.12 and Node ≥ 20.

```bash
cp .env.example .env    # optional: AI provider key, etc.
./run.sh                # http://localhost:8000
```

`run.sh` creates the Python virtualenv, builds the web app when its sources change and starts the server. Requests from the same machine are trusted (no password); data goes to `~/.openrun/`.

The **daily routine** (Garmin sync, analysis, pace adjustments, readiness, pushing the next 7 days to the watch) only runs while the server is up, at 06:30 by default or as soon as it starts if that time has passed.

### Start automatically (macOS)

```bash
scripts/install-autostart.sh                          # this computer only
OPENRUN_PIN=<pin> scripts/install-autostart.sh --lan  # also from your phone on the same wifi
```

It registers a `launchd` agent (`~/Library/LaunchAgents/com.openrun.server.plist`, mode 600) that starts OpenRun at login and restarts it if it crashes; the log goes to `~/.openrun/server.log`. Run it again after changing settings. To remove it: `launchctl unload ~/Library/LaunchAgents/com.openrun.server.plist` and delete that file. On Linux, a systemd user service running `./run.sh` does the same.

### From your phone on the same network

```bash
OPENRUN_HOST=0.0.0.0 OPENRUN_PIN=<pin> ./run.sh
```

Open `http://<computer-ip>:8000` on the phone (shown in *Settings › OpenRun on your phone*), sign in as `admin` with the PIN and add it to the Home Screen. `run.sh` refuses to listen on the network without a PIN. To reach it away from home use a VPN such as Tailscale; do not open ports on your router.

## With Docker Compose

```bash
cp .env.example .env    # set OPENRUN_PASSWORD (12+ characters)
docker compose up -d    # http://localhost:8000
```

The image is built on your machine from this checkout, so the first start takes a few minutes; there is no public image to download. It runs on amd64 and arm64. To stay on a release instead of the latest code, run `git checkout v0.3.0` first and start with `docker compose up -d --build`. `OPENRUN_PORT` changes the host port.

Plain HTTP is fine on a trusted network. Anywhere else, put it behind HTTPS (next section): passwords and session cookies must not travel in clear text.

## On a server with HTTPS

On a server OpenRun runs 24/7, so the daily routine never misses a day, and it is reachable from anywhere. Any VPS with 512 MB of free RAM is enough.

1. Run the container (Docker Compose as above, or your platform's equivalent) with at least `OPENRUN_PASSWORD` and `OPENRUN_PUBLIC_URL=https://run.example.com`.
2. Point a DNS **A** record (`run.example.com → <server IP>`) at the server.
3. Put a reverse proxy with automatic certificates in front of port 8000.

Caddy, for example (`Caddyfile`):

```
run.example.com {
    reverse_proxy localhost:8000
}
```

**Coolify**: new resource → this Git repository (or the image) → *Dockerfile* build pack → port 8000 → environment variables → domain (Let's Encrypt is automatic) → persistent storage mounted at `/data`. Redeploy after a push with the *Redeploy* button, a GitHub webhook or the Coolify API.

The image already sets `OPENRUN_TRUST_LOCAL=0` (behind a proxy nothing counts as local) and `OPENRUN_TRUST_PROXY=1` (real client IP and HTTPS from the proxy headers). It runs as a non-root user (uid 1000) with a healthcheck on `/api/health`.

### Changing the domain

Add the new domain to the proxy, update `OPENRUN_PUBLIC_URL`, redeploy, and on each phone open the new address, sign in, add it to the Home Screen again and re-enable notifications (they are tied to the domain).

### Moving from your computer to a server

1. Stop OpenRun on the computer so nothing writes while you copy (`launchctl unload ~/Library/LaunchAgents/com.openrun.server.plist`).
2. Copy `~/.openrun/openrun.db` and `~/.openrun/garmin/` into the container's `/data` (owner uid 1000).
3. Start the container. Garmin stays connected with the copied tokens, which is better than logging in from a datacenter IP that Garmin may challenge.

Run **only one instance**: two would both run the daily routine and push every workout twice.

## Users and invitations

- The first start creates the admin account (`OPENRUN_ADMIN_USER`, default `admin`) with `OPENRUN_PASSWORD`. Change the password later in *Settings › Your account*.
- **Invite someone**: *Settings › Users › Create invitation*, then send the link (`https://…/#invitacion=…`). It works once and expires after 14 days. With `OPENRUN_OPEN_SIGNUP=1` anyone can sign up without a link.
- Each user has their own plan, workouts, activities, health data, races, coach chat, settings, Garmin account and MCP token. Every data table carries `user_id` and the filter is applied in the ORM ([architecture.md](architecture.md#multi-user)).
- New users get a guided setup (profile → Garmin or files → goal and plan).
- The AI provider and its key are shared; each user has a daily request limit (`OPENRUN_AI_DAILY_LIMIT`, editable per user in *Settings › Users*). Admins are unlimited unless you set a limit.
- Admins can delete accounts together with all their data.

## Notifications

Browser push (Web Push with VAPID keys generated into `/data/vapid.pem`), no third-party app. Each user enables them per device in *Settings › Notifications*:

- **iPhone**: iOS 16.4 or later, with the app added to the Home Screen from Safari and opened from its icon.
- **Android and desktop**: Chrome, Edge or Firefox.

They cover today's session, post-run analysis (the server checks Garmin every ~2 h between 9:00 and 22:00), missed key sessions, the Monday weekly review and "Garmin disconnected". Each kind can be turned off. Admins also get a push if the daily database backup fails.

## Monitoring

- `GET /api/health` always answers `{"ok": true}` while the process is up (used by the container healthcheck).
- `GET /api/health?deep=1` also checks the database, that the background scheduler is still ticking and that the last backup succeeded. Any problem answers **503** with a list.
- The repository includes `.github/workflows/uptime.yml`, which calls the deep check every hour. In your fork, set the repository secret `OPENRUN_URL` to your address; a failed run makes GitHub email you. For a phone alert, install the **ntfy** app, subscribe to a long random topic name and store it as the secret `NTFY_TOPIC`. Without `OPENRUN_URL` the workflow does nothing.

## Data, backups and upgrades

Everything lives in the data folder (`/data` in the container, `~/.openrun/` locally):

| Path | Content |
|---|---|
| `openrun.db` | SQLite database (WAL mode) |
| `backups/` | Daily snapshot of the database, last 14 days |
| `garmin/` | Garmin session tokens of the admin; `garmin/users/<id>/` for other users |
| `secret.key` | Key that signs sessions (generated) |
| `vapid.pem` | Push notification key (generated; if deleted, every device has to re-enable notifications) |

The daily snapshots protect against mistakes, not against losing the disk. For that, turn on **encrypted off-site copies**.

### Garmin session storage troubleshooting

If Garmin asks to reconnect after every restart, or OpenRun says it could not save the session:

- `/data` must be a persistent volume or folder; without one, the tokens go away with the container.
- The container runs as uid 1000, which must be able to write there: `docker exec <container> sh -c 'id -u; ls -ld /data /data/garmin; touch /data/garmin/.t && rm /data/garmin/.t && echo writable'`. For a folder of the host, `chown -R 1000:1000 <folder>`.
- Check the free space (`df -h`).
- The log says `Garmin session restoration failed` or `Garmin token persistence failed` with the kind of error. It never contains tokens or your email.

What each state in Settings means: [integrations.md](integrations.md#saved-sessions-and-reconnect-recovery).

### Off-site copies (Backblaze B2)

Each daily snapshot is gzipped, encrypted with AES-256-GCM (key derived with scrypt from your passphrase) and uploaded to a Backblaze B2 bucket. The provider only ever sees ciphertext. The last 30 copies are kept.

1. In Backblaze, create a **private** bucket and an application key restricted to that bucket (read and write).
2. Set these variables and restart:

| Variable | Value |
|---|---|
| `OPENRUN_BACKUP_B2_KEY_ID` | keyID of the application key |
| `OPENRUN_BACKUP_B2_KEY` | applicationKey |
| `OPENRUN_BACKUP_B2_BUCKET` | bucket name |
| `OPENRUN_BACKUP_PASSPHRASE` | long passphrase. **Keep a copy outside the server**: without it the copies can't be decrypted |
| `OPENRUN_BACKUP_B2_KEEP` | copies to keep (default `30`) |

*Settings › Users* shows the last local and off-site backup. A failed upload sends a push to admins and makes `/api/health?deep=1` answer 503.

**Restore** (with the same variables set, e.g. inside the container):

```bash
python -m app.offsite list
python -m app.offsite download latest /data/restored.db
```

Stop the app, replace `openrun.db` with the restored file (and delete `openrun.db-wal` / `openrun.db-shm`), and start it again. `python -m app.offsite decrypt <file> <out.db>` decrypts a copy you downloaded from the B2 web UI.

**Upgrading**: `git pull && docker compose up -d --build` (or `git pull` and restart `run.sh`). Database migrations run automatically on start, and the first start after a structural migration keeps a full copy of the old database next to it.

**SQLite or Postgres?** SQLite in the volume is enough for a household or a group of friends: zero maintenance and no extra RAM. For more, set `OPENRUN_DATABASE_URL` (e.g. `postgresql+psycopg://…`); the driver is included. Use a UTF-8 database.

**Which version is running?** At the bottom of *Settings*, or `curl https://your-server/api/health`. What changed in each one, with upgrade notes: [CHANGELOG.md](../CHANGELOG.md) and [releases](https://github.com/mandel2000/openrun/releases).

## Sharing the server with friends

- **Invite**: *Settings › Users › Create invitation* and send the link (single use, expires in 14 days). On a phone, *Send* opens the share sheet.
- **Forgotten password**: the key icon next to a user creates a one-time reset link (`/#restablecer=…`, expires in 3 days). No email server needed.
- **Privacy**: sign-up requires accepting a plain-language privacy notice. Each user can download all their data (JSON) or delete their account from *Settings › Your account*.
- **Admin overview**: last seen, Garmin connection and last sync per user, AI usage, and backup status.
- **Garmin rate limits**: every user shares the server's IP. The daily routine and intraday sync handle at most 2 users per minute, and pause for 30 minutes after a 429. Token folders are `0700` (files `0600`).
- **First run**: a guided welcome, then a one-minute tour (replayable from *Settings › Your account*) that ends with install-on-phone instructions for the device in hand.

## Security

- The whole API requires a session (username and password) or an API token; only `/api/health`, login, invitation sign-up and password-reset links are public.
- Passwords are hashed with scrypt (OWASP's settings) and the usual easy ones are refused. Sessions are HMAC-signed and expire after 90 days. Changing the password or *Settings › Your account › Sign out on my other devices* ends all the others; a reset link also cancels the personal token.
- The owner gets a push notification when the password changes or a personal token is created.
- Personal API tokens are random 256-bit values stored as SHA-256 hashes; regenerating or revoking one invalidates the old one.
- At most 10 failed attempts (login, invitation or reset codes) per client address, and 50 per account from all addresses, every 10 minutes. While an account is locked, devices that are already signed in keep working. The client address is the last one in `X-Forwarded-For`, so there must be exactly one proxy in front.
- On a public server (`OPENRUN_TRUST_LOCAL=0`) every user has a limit of 600 requests per minute, lower for costly ones (imports, exports, new plans), and bodies are limited to 10 MB (`OPENRUN_MAX_UPLOAD_MB` for history imports). The interactive API pages are off.
- Changes requested by pages of other sites are refused, and a strict Content-Security-Policy only lets the app's own code run.
- Uploaded archives are read with limits, so a small file can't unpack into gigabytes.
- Invitation and reset codes can't be used for each other.
- Importing a course by URL only fetches `https://` from public addresses, at most 8 MB, and connects to the same address it checked. Push notifications are only sent to the Google, Mozilla, Apple and Microsoft push services.
- `Secure` + `HttpOnly` cookies, HSTS and anti-clickjacking headers.
- Sign-ins, failures and account changes are logged by `openrun.security`, with the address.

On the server itself: allow SSH only with keys, open only the ports you use (Docker publishes its ports past `ufw`, so use your provider's firewall), install security updates and restart when they ask for it, and keep encrypted copies somewhere else ([off-site copies](#off-site-copies-backblaze-b2)).

Found a vulnerability? See [SECURITY.md](../SECURITY.md).
