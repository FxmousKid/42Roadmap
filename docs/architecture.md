# Architecture

A short map of the code for contributors. [`spec.md`](spec.md) is the reference for behaviour; this page says
where things live and how a request moves through them.

## Overview

```
browser ──TLS──► Cloudflare ──TLS──► Traefik (Coolify) ──► python -m server (one container, port 4242)
                                                              │
                         web/ (static ES modules) ◄───────────┤
                         data/*.json (generic data) ◄─────────┤
                         SQLite /data/roadmap.sqlite ◄────────┤  (encrypted records)
                         api.intra.42.fr ◄────────────────────┘  (login and refreshes only)
```

One Python process serves the static front end, the generic data and a small JSON API. Python 3.12 standard
library plus `cryptography`. No framework, no build step, no external database.

## Server modules (`server/`)

| Module | Job |
|---|---|
| `__main__.py` | `python -m server`: reads config, opens the DB and replays the deletion journal, starts the HTTP server and the daily maintenance thread. |
| `config.py` | Environment variables, `POLICY_VERSION`, constants. Fails fast on missing production secrets. |
| `app.py` | `ThreadingHTTPServer` handler: routing, security headers, Host and Origin checks, JSON helpers, static files. |
| `auth.py` | OAuth start and callback, `state`, the signed session cookie, logout, the dev login. |
| `ft_api.py` | The only module that talks to 42: token exchange, app token, `/v2/me`, projects, events, rate limiter, 429 handling, mapping to catalog slugs. |
| `crypto.py` | HKDF keys from `ROADMAP_SECRET`, AES-GCM `seal`/`open` with associated data, HMAC user ids, cookie signing. |
| `storage.py` | SQLite schema and migrations, every query, encryption at the boundary, the deletion journal. The only module with SQL. |
| `stats.py` | Statistics snapshots for opted-in students, and the admin aggregates. |
| `maintenance.py` | Purge after 24 months of inactivity, verified backups. Also a CLI for Coolify's scheduled tasks. |
| `notify.py` | Optional Gotify alerts, at most one per hour per kind. |

## Front end (`web/`)

Plain ES modules served as files. `js/main.js` loads `data/*.json` and `/api/me`, then shows the landing page,
the wizard or the builder. `js/api.js` wraps `fetch` (the `X-Roadmap` header, error codes, 401 → landing).
`js/levels.js` and `js/coverage.js` are pure maths with no DOM, tested with `node --test`. `js/store.js` keeps
the plan: on the server when the student saves, otherwise in `localStorage`. The chart, plan table, catalog,
landing, wizard and settings each have their own module. `privacy.html` is a static page (the server fills in
`ROADMAP_CONTACT`), and `admin.html` with `js/admin.js` shows the statistics to admins.

## Request flow

**First login**

1. The landing page needs the "Read my public 42 data" box ticked, then goes to `/auth/42?read_consent=1`. The
   server only accepts it from the site's own pages (`Sec-Fetch-Site: same-origin`, or a same-origin `Referer`),
   so a login link posted elsewhere can't skip the box.
2. The server sets a 10-minute signed `rm_oauth` cookie (state, read consent, return path) and redirects to
   42's authorize page.
3. 42 redirects to `/auth/callback?code&state`. The server checks `state`, exchanges the code for a token,
   calls `/v2/me`, checks the student is in 42cursus (active or alumni), then drops the token.
4. If the student has saved data that is still fresh, nothing else is read. Otherwise the server reads their
   projects and events count with the app token.
5. It records the read consent, sets the 30-day signed `rm_session` cookie and redirects. On a first visit the
   front end runs the wizard, which sends the save and statistics choices to `PUT /api/consent`.

**Returning visit**

`GET /api/me` returns the cached 42 data. If it is older than 24 h, the front end shows it at once and calls
`POST /api/me/refresh`, which re-reads 42 with the app token (60 s cooldown per student). Plan edits are
debounced and sent to `PUT /api/plans/<name>` when saving is on, or kept in `localStorage` otherwise.

**Every request** goes through `app.py`: Host check, then for any non-GET request the `X-Roadmap: 1` header and
the Origin check, then the route, then the security headers on the response.

## Data model (SQLite, WAL)

`uid = HMAC(id_key, "user:" + 42 id)`. Every `*_enc` column is AES-256-GCM with associated data `table|uid`, so a
record copied to another row or user fails to decrypt.

| Table | Holds | Written when |
|---|---|---|
| `users` | login, campus, timestamps, save and stats consent | the student agrees to save |
| `consents` | uid, kind (`read`, `save`, `stats`), granted, policy version, time | every consent change, for every student |
| `intra_cache` | level, done, in progress, history, events, campus | saving is on |
| `plans` | one row per (uid, name), plan state | saving is on |
| `revisions` | plan history, at most 200 per plan | saving is on |
| `stats_snapshots` | title, planned slugs and marks, level, validated slugs, campus id of the lead plan (`main`, else the latest saved); keyed by a separate HMAC | statistics opt-in, then every save of the lead plan |
| `meta` | schema version | startup |

Every connection sets `PRAGMA secure_delete`, so deleted rows are zeroed in the file. Each account, consent or
snapshot deletion is also noted in `roadmap-deletions.sqlite`, a separate file kept 8 days: at startup the server
deletes those rows again, so restoring a backup can't bring deleted data back.

A student who doesn't save has their 42 data in process memory only, for the life of the session. Only their
plan, never their 42 data, goes to `localStorage`.

## Threat model in short

| Risk | What limits it |
|---|---|
| Database or backup leaks | Every record encrypted with keys derived from `ROADMAP_SECRET`, which lives only in the environment. Users are keyed by an HMAC of their 42 id, not their login. |
| One student reading another's data | Every query is scoped by the `uid` from the signed session. Another user's plan or revision id gives 404. |
| Cross-site request forgery | `SameSite=Lax` cookies, the `X-Roadmap: 1` header and an Origin check on every state-changing request. |
| Login forgery | OAuth `state` in a short-lived signed cookie. |
| Cross-site scripting | CSP `'self'` only: no inline scripts or styles, no third-party code. Text from 42 or from a plan is inserted as text or HTML-escaped. |
| DNS rebinding, wrong host | The Host header must match the base URL (or localhost in dev). |
| Stolen 42 tokens | User tokens are used once during the callback and dropped. The app token stays in memory. |
| Overloading the 42 API | One shared rate limiter for every outbound call, `Retry-After` on 429, a 60 s refresh cooldown per student. |
| Dev login left on | Refused at startup unless the base URL is localhost, and only answered for localhost requests. |
| Keeping data too long | Purge after 24 months of inactivity; Settings deletes everything on request; deleted rows are zeroed and stay deleted after a backup restore. |

Out of scope: someone with access to the host and its environment variables can read everything; Cloudflare
terminates TLS and sees traffic in clear.
