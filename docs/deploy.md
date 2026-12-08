# Deploying 42Roadmap

The hosted app runs as one Docker container on Coolify, behind Traefik and Cloudflare. This page is the
checklist; `roadmap.example.org` stands for the site's own domain. The rules it follows are in [`spec.md`](spec.md) §2, §5
and §8.

## 1. The 42 app

Register an app on the intra (`https://profile.intra.42.fr/oauth/applications/new`):

| Setting | Value |
|---|---|
| Name | 42Roadmap |
| Type | **Create statistics** |
| Scopes | **`public`** only |
| Redirect URI | `<ROADMAP_BASE_URL>/auth/callback`, e.g. `https://roadmap.example.org/auth/callback` |

Keep the app's **UID** (`FT_CLIENT_ID`) and **secret** (`FT_CLIENT_SECRET`) for step 3. The secret expires
every month (see §6).

## 2. The Coolify application

- **Project / environment:** Infra / production.
- **New resource:** Application, from the public GitHub repository `FxmousKid/42Roadmap`, branch `main`.
- **Build pack:** Dockerfile (the `Dockerfile` at the repository root).
- **Deploys:** manual. Turn off automatic deploys on push.
- **Domain:** the site's address, e.g. `https://roadmap.example.org`. Port exposed: **4242**.
- **DNS:** a Cloudflare record for that domain, proxied, pointing at the Coolify host. SSL mode
  **Full (strict)**: Cloudflare to Traefik is TLS too.
- **Resource limits:** memory **512M**. The server starts one thread per open connection (30 s idle timeout); if
  traffic ever grows, cap concurrent requests at the proxy (Traefik's `inFlightReq` middleware).
- **Health check:** HTTP `GET /healthz` on port 4242, expecting 200 (the image also declares a Docker
  `HEALTHCHECK` on the same URL).
- **Don't rename the resource after creation.** Coolify derives container and volume names from it.

## 3. Environment variables

Set these in the application's Environment Variables (never in the repository). `.env.example` lists the names.

| Variable | Production value |
|---|---|
| `ROADMAP_BASE_URL` | the site's address, e.g. `https://roadmap.example.org` (no trailing slash) |
| `FT_CLIENT_ID` | the 42 app's UID |
| `FT_CLIENT_SECRET` | the 42 app's secret |
| `ROADMAP_SECRET` | 32 random bytes, base64 (see below). The server refuses to start without it. |
| `ROADMAP_ADMIN_LOGINS` | comma-separated 42 logins allowed on `/admin` |
| `ROADMAP_CONTACT` | optional; defaults to the GitHub issues page |
| `GOTIFY_URL`, `GOTIFY_TOKEN` | optional alerts |
| `FT_RATE_PER_SECOND`, `FT_RATE_PER_HOUR` | optional; defaults 2 and 1200 |

The image already sets `HOST=0.0.0.0`, `PORT=4242` and `ROADMAP_DB=/data/roadmap.sqlite`: leave them unset
(an empty `HOST` would make the server listen on 127.0.0.1 only). Never set `ROADMAP_DEV_LOGIN` in production:
the server refuses to start with it when the base URL isn't localhost.

Generate `ROADMAP_SECRET` once:

```bash
python3 -c "import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

Keep a copy somewhere safe, such as a password manager. Every stored record and every backup is encrypted with
keys derived from it: if it is lost, the data can't be read; if it changes, every user starts over. It is
**not** the secret that rotates monthly.

## 4. The volume

Add a persistent volume mounted at **`/data`**. It holds the database (`/data/roadmap.sqlite`, with its `-wal`
and `-shm` files), the deletion journal (`/data/roadmap-deletions.sqlite`, see §8) and the backups
(`/data/backups`). The container runs as uid 1000: a named volume inherits the right owner from the image; for a
bind mount, run `chown -R 1000:1000` on the host directory first.

## 5. Scheduled tasks

In the application's Scheduled Tasks, add two daily tasks:

| Name | Command | Schedule |
|---|---|---|
| backup | `python -m server.maintenance backup /data/backups` | `0 3 * * *` |
| purge | `python -m server.maintenance purge` | `30 3 * * *` |

- **backup** copies the database with SQLite's backup API, checks the copy with `PRAGMA integrity_check`, and
  keeps the 7 newest.
- **purge** deletes accounts with no login for 24 months (with their plans, cache and statistics snapshot), the
  consent rows of students who never saved, 24 months after their last consent, statistics snapshots not
  updated for 24 months, and deletion-journal entries older than 8 days. The server also runs it once a day on
  its own; the scheduled task is a second net.

The backups sit on the same volume as the database. To keep a copy off the host, **mirror** the folder, so the
copy holds the same 7 files and nothing older, for example with a daily host cron job:

```bash
rsync -a --delete /path/to/volume/backups/ backup-host:42roadmap-backups/
```

Never keep older copies anywhere else: the privacy page promises that deleted data leaves every backup within 7
days. The backups are encrypted like the database, so a copy holds no readable personal data without
`ROADMAP_SECRET`.

## 6. Monthly: rotate the 42 app secret

42 rotates app secrets every month (API terms 3.2). When the old one expires, logins show "temporarily
unavailable", the server logs `invalid_client`, and it sends one Gotify alert per hour if Gotify is set up.

1. On the intra, open the app and generate the new secret.
2. In Coolify, update `FT_CLIENT_SECRET`.
3. Redeploy (or restart) the application.
4. Log in once to check.

Sessions and saved data are unaffected: they depend on `ROADMAP_SECRET`, not on the 42 secret.

## 7. Deploying a new version

Merge to `main`, then press **Deploy** in Coolify. Watch the health check turn green, then open the site and log
in. Schema migrations run at startup (`server/storage.py`).

Or, from a clone on a machine that can reach Coolify (the Coolify server itself works best), run
`scripts/publish.sh` (or `make publish`). It pulls `main`, runs the tests, pushes, asks Coolify to deploy, follows
the deploy until it finishes, then checks `/healthz` on the live site. A Coolify webhook isn't needed: the script
talks to Coolify's API directly, so this also works when Coolify isn't reachable from GitHub.

One-time setup:

1. In Coolify, turn on API access (**Settings → Advanced**), then create a token under **Keys & Tokens → API
   tokens** with the **read** and **deploy** permissions.
2. On the machine that publishes, store the token, readable by you only:
   ```bash
   mkdir -p ~/.config/42roadmap
   (umask 077; cat > ~/.config/42roadmap/coolify-token)   # paste the token, then Ctrl-D
   ```
3. Write `~/.config/42roadmap/publish.env`:
   ```bash
   COOLIFY_URL=http://localhost:8000          # Coolify on this machine
   COOLIFY_APP_UUID=<the application's uuid>  # in its Coolify URL, after /application/
   SITE_URL=https://roadmap.example.org
   ```
4. Check it without pushing or deploying: `scripts/publish.sh --check`.

The script refuses to run with uncommitted changes or a token file others can read, and it never prints the
token. `--skip-tests` skips the tests (the front-end tests need Node; without it, only the Python tests run).

## 8. Restoring from a backup

1. Stop the application in Coolify.
2. In a shell on the volume (Coolify's terminal on a one-off container, or the host's volume directory):
   ```bash
   cd /data
   mv roadmap.sqlite roadmap.sqlite.broken
   rm -f roadmap.sqlite-wal roadmap.sqlite-shm
   cp backups/<newest backup file> roadmap.sqlite
   chown 1000:1000 roadmap.sqlite
   ```
   Leave `roadmap-deletions.sqlite` where it is.
3. Check that `ROADMAP_SECRET` is the one in use when the backup was taken.
4. Start the application and check `/healthz`, then log in. In the logs, a line "deleted again what a restored
   backup brought back" lists what was removed (see below).
5. Once it works, delete `roadmap.sqlite.broken`.

Anything saved after the backup was taken is lost. Students who saved in between see their previous version.

A restore doesn't undo deletions. The backup still holds the accounts, consents and statistics snapshots that
students deleted after it was taken (Delete everything, withdrawing a consent, the 24-month purge). Every such
deletion is also noted in `roadmap-deletions.sqlite`, a separate file that a restore doesn't touch (pseudonymous
keys and dates only, kept 8 days, longer than the oldest backup). At every start the server deletes those rows
again; a student who came back after deleting keeps the new account. The journal lives on the volume: if the
whole volume is lost and the off-host copy restored, deletions made after that copy can't be replayed.
