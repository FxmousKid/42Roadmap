# 42Roadmap: hosted version with a 42 login (spec)

Status: agreed 2026-12-07. This document is the reference for the hosted 42Roadmap: what it does, the rules it
follows, and how the code is laid out. If code and spec disagree, fix one of them in the same change.

## 1. What changes

The first version of 42Roadmap was a one-student, one-machine tool: a page generated locally for a single
student, served on 127.0.0.1 with no login. The hosted version replaces it with one public web app (address in
the README) for every 42cursus student:

1. A student agrees to let the app read their public 42 data, then logs in with their 42 account (OAuth).
2. On a first visit, a short wizard runs:
   - what we may keep;
   - which RNCP title;
   - their pace.

   Then they land in the builder, with every feature of the first version.
3. If they said yes to saving, their roadmap and a copy of their 42 data live on the server, encrypted. Returning
   visits make **no call to 42** while that copy is fresh. If they said no, the roadmap stays in their browser and
   nothing about them is kept on the server.

One public repo holds the code, the website, the hosting files and the generic data. Never in this repo:
- subject PDFs;
- any student's personal data;
- secrets.

## 2. Rules (from 42's terms; none of them is optional)

Sources:
- API terms: https://profile.intra.42.fr/legal/terms/33
- Intra terms: https://profile.intra.42.fr/legal/terms/6
- 42 Paris internal rules: https://profile.intra.42.fr/legal/terms/7

| Rule | Where it comes from | What the app does |
|---|---|---|
| Consent **before** any reading of 42 data | API terms 4.2 | The landing page has a required "Read my public 42 data to build my roadmap" box. The login button stays disabled until it's ticked, and the server only starts a login that comes from the site's own pages. The consent is recorded with the policy version once we know who the user is. |
| No keeping of 42 data without prior written consent, even in the browser | API terms 3.1, 4.1 | A separate "Save my data" choice. Without it, nothing about the student is written to disk on the server, and only their own plan, never their 42 data, is kept in `localStorage`. |
| Statistics need their own consent; anonymised data is still covered | API terms, definitions, 4.2 | A third, separate opt-in for statistics, unticked by default. Results are visible only to admins (`ROADMAP_ADMIN_LOGINS`). Never published outside the app. |
| Data stays inside the 42 network | API terms 3 | Every page except the landing and privacy pages requires a 42 login. No public statistics. |
| Encryption in transit and at rest, pseudonymisation, backups, access control | API terms 4.3 | TLS via Cloudflare and Traefik. Every stored record is encrypted with AES-256-GCM. Users are keyed by an HMAC of their 42 id. A daily verified backup. Admin routes are allow-listed. |
| Easy access and deletion | API terms 4.4 | Settings: download everything (JSON), delete everything, change either consent. |
| Delete when no longer needed | API terms 4.5 | Accounts with no login for 24 months are purged automatically. |
| Applicants and former non-alumni students may not use API apps | API terms 1 | At login, require a `cursus_users` entry for cursus 21 (42cursus) that is active, or `alumni?` true. Otherwise show a polite refusal. |
| No subjects or grading scales shared | 42 Paris rules, art. 16 | No PDFs in the repo or on the site. Projects link to their intra page. |
| 42 name and logo | intra terms, art. 9 | The owner asks 42 directly. Meanwhile there's no 42 logo, and the footer reads: "42Roadmap · for 42 students · unofficial, not affiliated with 42". |
| No commercial use | API terms 4.1; legal notice | No ads, no tracking, no third-party analytics. |
| No user tokens kept | API terms, definitions (tokens are data) | A user's access token is used during the login callback, then dropped. |

The privacy page (`/privacy`) states:
- what is read;
- what is kept, and only with consent;
- why;
- for how long (24 months of inactivity);
- the student's rights, and how to use them (Settings);
- how to withdraw each consent;
- a contact (`ROADMAP_CONTACT`; by default, the GitHub issues page).

Its version string is `POLICY_VERSION` in `server/config.py`, which every consent row records.

## 3. The 42 API

- **App:** registered on the intra by the owner. Type "Create statistics", scope `public` only. The redirect URI is
  `<ROADMAP_BASE_URL>/auth/callback`.
- **Login (authorization code):**
  - `GET https://api.intra.42.fr/oauth/authorize` with `client_id`, `redirect_uri`, `scope=public`, `state`,
    `response_type=code`;
  - then `POST /oauth/token` from the server with the client secret.
  - The token lives 7,200 s. It is used for `GET /v2/me`, then dropped.
- **App token (client credentials):** `POST /oauth/token` with `grant_type=client_credentials`. It is used for
  background refreshes of a consenting student's public data (`/v2/users/:id/...`), so no user token is ever kept.
  It is cached in memory until 60 s before it expires.
- **What we read:**
  - `/v2/me`: id, login, campus. From `cursus_users` (cursus 21): `level`, `begin_at`, `end_at`, `blackholed_at`, `alumni?`. Also its
    `projects_users` if present.
  - `/v2/users/:id/projects_users?per_page=100`, paginated with the `X-Total` header, unless `/v2/me` already gave
    them and none of them is a retry (`occurrence` > 0) that isn't validated now: `/v2/me` lists projects without
    their `teams`, and only the teams show that an earlier attempt was validated. For each one: project id, slug
    and name, `final_mark`, `status`, `validated?`, `marked_at` or `updated_at`, `cursus_ids`, and the teams'
    `final_mark`, `validated?` and `closed_at` (never their members).
  - `/v2/users/:id/events?per_page=100`, paginated: the events count is the events that have ended and whose
    `kind` is one GCC counts (piscine, meet_up, conference, exam, challenge, hackathon, other, pedago, event,
    rush, workshop, partnership, speed_working, meet). The API has no attendance field, so a registration for a
    past event counts. Only the count is kept.
  - `blackholed_at` becomes `blackhole` ("YYYY-MM" or null), the wizard's default deadline.
  - The level is never editable: it is always 42's.
  - **Never stored:** email, names, image, phone, or anything else.
- **Mapping to the catalog:** by project id first (`data/graph_ids.json`), then by slug.
  - `done[slug] = final_mark` for validated projects. While a validated project is retried, 42 describes the new
    attempt (no mark yet, or a failed one): the best validated team's mark and date are used, so the project
    stays validated and a resubmission isn't counted as a new project.
  - `in_progress` holds statuses like `in_progress`, `searching_a_group`, `creating_group`,
    `waiting_for_correction`.
  - `history` lists every validated cursus-21 project (Common Core included) as
    `{slug, name, date, base_xp, mark, core}`, where `core` is `"outer"` for catalog projects and `"common"`
    otherwise, and `base_xp` comes from `data/catalog.json`, then `data/common_core.json`, else `null`.
- **Rate limits:** 2 requests/s and 1,200/hour per app (configurable). One shared limiter (a token bucket plus an
  hourly window) for every outbound call. On HTTP 429, honour `Retry-After` and retry at most twice. A custom
  `User-Agent: 42Roadmap (+<ROADMAP_BASE_URL>)` is sent, because Cloudflare blocks default ones.
- **The app secret rotates monthly** (API terms 3.2). When `/oauth/token` answers `invalid_client`, log it and send
  one Gotify alert per hour, if `GOTIFY_URL` and `GOTIFY_TOKEN` are set. Login shows "temporarily unavailable".
- **Freshness** (decision L1):
  - Saved 42 data counts as fresh for 24 h.
  - When the page opens with a stale copy, it shows the copy at once, then calls `POST /api/me/refresh`, which uses
    the app token.
  - A "Refresh from 42" button does the same.
  - Per-user cooldown: 60 s.
- All 42 calls live in one module (`server/ft_api.py`). The API is announced as reaching end of life, so moving to
  its replacement should touch that file only.

## 4. Flow

```
open site ─► signed in? (session cookie, 30 days)
   │ yes ─► saved data fresh? ─ yes ─► roadmap            (0 calls to 42)
   │                          └ no ──► roadmap, refresh in background (app token)
   └ no ──► landing: tick "read my 42 data" ─► /auth/42 ─► 42 authorize ─► /auth/callback
            ─► token, /v2/me (1 call: who you are, level) ─► known user with fresh saved data? ─► roadmap
            ─► otherwise read projects_users + events (2–3 calls) ─► first visit? ─► wizard ─► roadmap
```

**Wizard (first visit only):**
1. **What we may keep:** two boxes, both unticked:
   - "Save my roadmap and my 42 data on this server";
   - "Let my roadmap count in anonymous statistics". This one can only be ticked when the first one is.
2. **Your RNCP title:** four cards, one per title (`data/rncp.json` order). Each shows what the student already
   counts: per-track projects and XP from their validated projects and the GCC tags, plus their level against the
   title's level. Picking a card sets `title` and, unless the student changed it, `target_level`.
3. **Your pace:**
   - hours per week (default 10);
   - pace factor (default 1.0; "your speed against the projects' nominal hours");
   - deadline month (optional);
   - target level;
   - events attended, pre-filled from the API (past events of the kinds GCC counts).

Then the builder opens with an **empty plan** (decision E1).

**Returning visit:** straight to the builder with the saved state. In browser-only mode, the plan comes from
`localStorage` and the 42 data is re-read at login.

## 5. Server

Python 3.12+, standard library plus one dependency, `cryptography` (pinned in `requirements.txt`). Package `server/`:

| Module | Job |
|---|---|
| `server/__main__.py` | `python -m server`: reads config, opens the DB and replays the deletion journal, starts the HTTP server and the daily maintenance thread. |
| `server/config.py` | Environment variables (below), `POLICY_VERSION`, constants. Fails fast on missing production secrets. |
| `server/app.py` | `ThreadingHTTPServer` handler, routing, security headers, Host/Origin checks, JSON helpers, static files. |
| `server/auth.py` | OAuth start and callback, `state` handling, signed session cookie, logout, the dev login. |
| `server/ft_api.py` | 42 API client: token exchange, app token, `/v2/me`, projects, events, the rate limiter, 429 handling, mapping to catalog slugs. |
| `server/crypto.py` | HKDF key derivation from `ROADMAP_SECRET`, AES-GCM `seal`/`open` with associated data, HMAC user ids, cookie signing. |
| `server/storage.py` | SQLite schema and migrations, every query, encryption at the boundary. Nothing outside this module touches SQL. |
| `server/stats.py` | Snapshot writing for statistics opt-ins, and the admin aggregates. |
| `server/maintenance.py` | Purge after 24 months of inactivity (and of deletion-journal entries after 8 days); `backup <dir>` (sqlite backup API + `PRAGMA integrity_check`, keeps 7). CLI: `python -m server.maintenance purge` and `python -m server.maintenance backup /backups`. |
| `server/notify.py` | Optional Gotify alert, rate-limited to one per hour per kind. |

**Configuration** (environment variables; in production, from Coolify):

| Variable | Meaning |
|---|---|
| `ROADMAP_BASE_URL` | e.g. `https://roadmap.example.org`. Gives the redirect URI, the allowed Host and Origin, and whether cookies are `Secure`. |
| `FT_CLIENT_ID` | the 42 app's UID |
| `FT_CLIENT_SECRET` | the 42 app's secret |
| `ROADMAP_SECRET` | ≥ 32 random bytes, base64. HKDF derives the session-signing key, the data key and the id key from it. |
| `ROADMAP_DB` | SQLite path (default `var/roadmap.sqlite`; `/data/roadmap.sqlite` in the container) |
| `ROADMAP_ADMIN_LOGINS` | comma-separated 42 logins allowed on `/admin` |
| `ROADMAP_CONTACT` | contact shown on the privacy page |
| `GOTIFY_URL`, `GOTIFY_TOKEN` | optional alerts |
| `FT_RATE_PER_SECOND` (2), `FT_RATE_PER_HOUR` (1200) | limiter |
| `ROADMAP_DEV_LOGIN` | `1` enables `/auth/dev`, and only when the request's Host is `localhost` or `127.0.0.1`. Refused at startup when `ROADMAP_BASE_URL` is not localhost. |
| `HOST` (0.0.0.0 in the container, 127.0.0.1 locally), `PORT` (4242) | |

**Storage** (SQLite, WAL). `uid` = `HMAC(id_key, "user:" + 42_id)` (hex). Every `*_enc` column is AES-GCM, with
associated data `table|uid`.
- `users(uid PK, login_enc, campus_enc, created_at, last_seen_at, save_consent INT, stats_consent INT)`. Written only
  once the student agrees to save.
- `consents(id PK, uid, kind TEXT ('read','save','stats'), granted INT, policy_version, at)`. This is the proof of
  consent (API terms 4.2), so it is written for every student, saving or not. It holds the pseudonymous `uid`
  only, never a login or any 42 data. Rows of a student with no `users` row are purged 24 months after their last
  consent.
- `intra_cache(uid PK, data_enc, fetched_at)`: level, blackhole, done, in_progress, history, events, campus.
- `plans(id PK, uid, name, state_enc, created_at, updated_at, UNIQUE(uid,name))`.
- `revisions(id PK, plan_id FK ON DELETE CASCADE, state_enc, saved_at)`, at most 200 per plan.
- `stats_snapshots(skey PK, data_enc, updated_at)`. `skey = HMAC(id_key, "stats:" + 42_id)`, so withdrawing can
  delete it without any link stored between the two tables. It describes the student's lead plan (`main`, else
  the most recently saved one): the title, planned slugs with target marks, level, validated slugs and campus id.
  No login. It is written in the same transaction that checks `users.stats_consent`, so a plan save already
  under way can't bring it back after a withdrawal.
- `meta(key PK, value)`: schema version.

Every connection sets `PRAGMA secure_delete = ON`, so deleted rows are overwritten with zeros instead of lingering
in free pages of the file and of the backups taken after.

**Deletion journal:** `deletions(at, what, key)` in its own SQLite file next to the database
(`roadmap.sqlite` → `roadmap-deletions.sqlite`), so that restoring a backup over the database leaves it alone.
Each deletion, asked by a student or done by the purge, is noted before it runs: `account` (uid: the `users` row, with its cache, plans
and revisions), `consents` (uid) or `stats` (skey). At every start the server deletes again the rows that
existed before each deletion was noted (`created_at`, `at` or `updated_at` earlier than it), so a restored backup
can't bring deleted data back, while a student who came back later keeps the new rows. Entries are kept 8 days,
longer than the oldest backup, and hold no login and no 42 data.

Students who said no to saving: their 42 data lives in a process-memory map keyed by `uid`, for the session's life
(lost on restart, in which case they log in again).

**Session:** cookie `rm_session` holding `{uid, login, exp}`, signed with HMAC-SHA256: `HttpOnly`, `SameSite=Lax`,
`Path=/`, 30 days, and `Secure` when the base URL is https. The OAuth `state` lives in a 10-minute signed cookie
`rm_oauth`, together with the read consent and the return path.

**Routes** (JSON unless stated). Every state-changing request must carry the header `X-Roadmap: 1`, and its `Origin`,
when present, must equal the base URL. Errors are `{"error": code, "message": text}`.

| Method + path | Does |
|---|---|
| `GET /`, `/index.html`, `/js/*`, `/css/*`, `/data/*.json`, `/privacy`, `/favicon.svg` | static files from `web/` and `data/` |
| `GET /healthz` | `{"ok": true}`, with no DB write |
| `GET /auth/42?read_consent=1&next=/` | 400 without `read_consent=1`, or when the browser didn't start it from this site (`Sec-Fetch-Site: same-origin`; without that header, a `Referer` on the site's origin): the consent is the landing page's box, so a link posted elsewhere can't skip it. Sets `rm_oauth` and redirects to 42. |
| `GET /auth/callback?code&state` | Checks state, exchanges the code, `/v2/me`, the cursus check, import (cache-first). Records consents per §5, sets the session, redirects to `next`. |
| `POST /auth/logout` | clears the session |
| `GET /auth/dev?login=...` | dev only (see config). Logs in a fake student from `tests/fixtures/dev_student.json`. |
| `GET /api/me` | `{login, campus, level, blackhole, done, in_progress, history, events, fetched_at, stale, consents:{save,stats}, first_visit, is_admin, dev}`. `first_visit` is true when the server holds no plan (always, for a student who doesn't save: the client then checks `localStorage`). 401 `not_signed_in`; 401 `reauth` when memory data is gone. |
| `POST /api/me/refresh` | re-reads 42 with the app token and returns the `/api/me` payload. 429 `cooldown` within 60 s. |
| `PUT /api/consent` `{save, stats}` | Records consent rows. `save: false` deletes plans, revisions, the cache and stats; the client keeps its plan in `localStorage`. `stats: false` deletes the snapshot. `stats: true` needs `save: true` and writes the snapshot at once. |
| `GET /api/plans` | list `[{name, updated_at, summary, revisions}]`, `main` first (save consent required, else 403 `consent_required`) |
| `GET /api/plans/<name>`, `PUT /api/plans/<name>` `{state}` (`?snapshot=1` forces a revision), `DELETE /api/plans/<name>` | one plan |
| `GET /api/plans/<name>/revisions`, `GET /api/revisions/<id>` | history. Every query is scoped by `uid`, so another user's revision id gives 404. |
| `GET /api/export` | everything stored about the user, decrypted, as one JSON download |
| `DELETE /api/me` | deletes every row for the user, including consents and the stats snapshot, then logs out |
| `GET /admin`, `GET /api/admin/stats` | allow-listed admins only (404 to everyone else). Returns aggregates only: users with saving, statistics opt-ins, opt-ins per title, the top 20 planned projects per title, and the median level per title. |

**Security headers on every response:**
- `Content-Security-Policy: default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self' https://api.intra.42.fr`
- `X-Content-Type-Options: nosniff`
- `Referrer-Policy: same-origin`

No inline scripts or inline styles. Host header must match the base URL host, or localhost in dev.

## 6. Front end

No build step, no npm: ES modules served as files, which anyone can read and change. `web/`:

| File | Job |
|---|---|
| `index.html` | the shell: header, landing, wizard, app and settings sections, footer with the unofficial line |
| `privacy.html` | the privacy page |
| `admin.html` | the statistics page, served at `/admin` to admins only |
| `favicon.svg`, `logo.svg` | the site icon and the header logo, copies of `docs/brand/icon.svg` and `logo-dark.svg` |
| `css/app.css` | the styling, plus the static document pages (`<main class="doc">`) |
| `js/main.js` | boot: loads `data/*.json` and `/api/me`, then routes to landing, wizard or app |
| `js/api.js` | `fetch` wrappers: the `X-Roadmap` header, error codes, 401 → landing |
| `js/levels.js` | pure level maths: earned XP, linear interpolation, resubmission delta, coalition ×1.042. No DOM. |
| `js/coverage.js` | pure RNCP coverage: tracks, project counts, XP walls, events, level, remove impact. No DOM. |
| `js/store.js` | plan state. Autosave (500 ms debounce) to `/api/plans` when saving is on, otherwise to `localStorage`. Named plans, revisions and snapshots (server mode). Import/export JSON. |
| `js/chart.js` | the level trajectory: months axis, dots, hover cards, click to row, the "not scheduled" lane, the History fold-out, pinch / ctrl-scroll zoom and drag to pan |
| `js/plan.js` | the plan table: drag rows, mark / coalition / hours / submit month, sort by month, the category filter pills, the remove-impact tooltip, intra links |
| `js/catalog.js` | the card grid with one tab per rule, search, add, and resubmission gains |
| `js/summary.js` | the header, level gauge, KPIs, coverage meters and the effort fields |
| `js/landing.js`, `js/wizard.js`, `js/settings.js` | the new screens. Settings has: consents, Refresh from 42, Download my data, Delete everything, Log out (Import / Export sit above the plan). |
| `js/admin.js` | the statistics tables of `admin.html` |
| `js/util.js` | shared DOM, date and formatting helpers |
| `js/*.test.js` | `node --test 'web/js/*.test.js'` tests for `levels.js`, `coverage.js` and `store.js` |

Every feature of the first version stays, including:
- the RNCP title selector;
- the target level following the title;
- the effort and deadline stats;
- "never invent submit dates".

Two things change:
- The old per-student speed multiplier becomes `pace_factor`, applied to every project. The `manual` flag and its note are removed.
- "Reset to recommended" becomes "Clear plan", since a new plan starts empty.

`localStorage` keys: `42roadmap:plan:<login>` (browser-only mode) and `42roadmap:ui` (theme, folds). No 42 data
is ever written to `localStorage`.

## 7. Data (generic, in the repo)

| File | From |
|---|---|
| `data/projects.json` | Outer-core projects: slug, name, intra URL, base XP, estimated time, layer, team size. No student state, descriptions or rules. Produced once from the intra's project pages. |
| `data/graph_ids.json` | slug → 42 project id |
| `data/gcc_raw.json` | GCC capture: the four rule trees and each project's tags |
| `data/catalog.json` | `scripts/gen_catalog.py` (projects + GCC tags + ids). No `state` field. |
| `data/rncp.json` | `scripts/gen_rncp.py` |
| `data/level_model.json` | the level table and coalition factor, read from 42calculator.fr (credit in the README) |
| `data/common_core.json` | Common Core projects: slug → name and base XP, for the History line. A project missing here is drawn with no XP step. |

`make data` regenerates the catalog and the rules. When 42 changes a rule, re-capture `gcc_raw.json`
(`docs/rncp-rules.md`).

## 8. Repo, hosting, contributors

- **Layout:**
  - `server/`, `web/`, `data/`, `scripts/`, `tests/`;
  - `docs/` (`spec.md`, `deploy.md`, `architecture.md`, `rncp-rules.md`, `level-model.md`, `data-sources.md`);
  - `Dockerfile`, `.dockerignore`, `requirements.txt`, `Makefile`;
  - `README.md`, `CONTRIBUTING.md`, `.github/workflows/ci.yml` (Python unittest + `node --test`);
  - `.env.example` (variable names only).
- **`make`** runs the server locally with the dev login (database `var/dev.sqlite`), and `make test` runs both test
  suites. `make data` and `make docker` do what they say.
- **Dockerfile** (`python:3.12-alpine`):
  - installs `requirements.txt`;
  - copies `server/ web/ data/`;
  - runs as uid 1000;
  - `EXPOSE 4242`;
  - `HEALTHCHECK` with `wget -qO- http://127.0.0.1:4242/healthz`;
  - `VOLUME /data`;
  - `CMD ["python", "-m", "server"]`.
- **Coolify** (`docs/deploy.md`):
  - an Application in project Infra / production, Dockerfile build pack, from the public GitHub repo, manual deploys;
  - the site's domain (the one in `ROADMAP_BASE_URL`);
  - environment variables from §5;
  - a persistent volume at `/data`;
  - a memory cap of 512 MB;
  - health check `/healthz`;
  - two scheduled tasks: `python -m server.maintenance backup /data/backups` daily, and
    `python -m server.maintenance purge` daily;
  - don't rename the resource after creation.

## 9. Not in this version

- A suggested cheapest plan (a solver).
- API project tags replacing the GCC file: checked once the 42 app exists.
- Attendance: the API has none, so a no-show at a past event still counts. Compare with GCC.
- Confirming on the live API how a validated project being retried looks (the mapping above handles both a reset
  and a kept `validated?`).
- The wizard's final look: it ships plain, reusing the builder's styles.
