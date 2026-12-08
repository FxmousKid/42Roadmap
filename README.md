<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-dark.svg">
  <img src="docs/brand/logo.svg" alt="42Roadmap" height="48">
</picture>

A drag-and-drop **roadmap builder** for 42cursus students aiming at an RNCP title. Log in with your 42 account,
pick the projects you'll do, order them, say how long each will take, what mark you're aiming for and (when
you've decided) the month you'll submit it, and watch your **level curve** and every **RNCP requirement**
recompute live, using 42calculator.fr's exact level formula. No date is ever guessed for you.

Hosted at **https://42roadmap.iyan.nz**. Unofficial, not affiliated with 42.

All four titles are supported: RNCP 7 · Option 1 / 2 and RNCP 6 · Option 1 / 2. Their rules and every
project's categories come straight from **GCC** (the Grand Cursus Checker).

---

## What it does

| | |
|---|---|
| **42 login** | Tick "Read my public 42 data to build my roadmap", then log in with your 42 account. The app reads your level, validated projects and marks, projects in progress and events count. Only 42cursus students (active or alumni) can use it. |
| **First-visit wizard** | Three short steps: what the app may keep, which RNCP title (each card shows what you already count for it), and your pace (hours per week, pace factor, deadline, target level, events). Then the builder opens with an empty plan. |
| **Consents** | Three separate choices: reading your 42 data (needed to log in), saving your data on the server, and counting in anonymous statistics. Saving and statistics are off by default, and you can change either one later in **Settings**. |
| **Server or browser-only storage** | With saving on, your plans and a copy of your 42 data are stored on the server, encrypted, and returning visits make no call to 42 while that copy is less than a day old. With saving off, nothing about you is kept on the server: your plan lives in your browser's storage and your 42 data is read again at each login. |
| **RNCP title** (top) | Switch between the four titles. Coverage, chips, filters and the catalog tabs follow; the target level follows too unless you changed it. The choice is saved with the plan. |
| **Level trajectory** (top) | Your level over calendar months. One dot per project at the **submit-by month you set**; projects without a month wait in a shaded **not scheduled** lane on the right (hollow dots, dashed line, in table order). Levels add up in submit-month order, so the line always moves forward in time. **Hover a dot** for the project, its submit month, level before → after, XP, mark and whether the **coalition bonus** is on (gold ring = on). **Click a dot** to jump to its row. **History** unfolds every project you've already validated, Common Core included, as a grey line up to today. **Zoom**: pinch, or ctrl/⌘ + scroll, around the pointer; drag sideways to pan; double-click or *Reset zoom* shows everything again. |
| **Effort · deadline · target** | Hours per week, pace factor, deadline month, target level and events attended. Effort never dates a project. It only drives two stats: **Pace needed** (hours/week the plan needs to fit before the deadline) and **At your pace** (≈ when you'd finish the whole plan back to back, an estimate). |
| **Pace factor** | Your speed against the projects' nominal hours (1.0 = as estimated by 42, 0.5 = twice as fast). It sets the default hours of every project you add; you can still edit each row. |
| **Category filter pills** | Above the plan: one per rule of the chosen title, plus "Counts for nothing". Click one or several to filter the plan rows. The chart dims the rest; totals still count the whole plan. |
| **Your plan** | **Drag rows** (⠿) to reorder. Edit each project's **mark** (100 = pass, 101–125 = subject bonus; a new row starts at 125 for a resubmission or a Security project, else 100), **coalition** toggle (×1.042) and **hours**. **+ set month** gives a project a submit-by month (× clears it). **Sort by submit month** lines the table up with the chart. Project names link to their **intra page**. Categories are read-only: they're facts about the project, not plan settings. |
| **Remove impact** | **Hover ✕** to see your exact end level without that project, and whether removing it would push any of its categories under quota (projects or XP). |
| **Already-validated projects** | A project you finished at 125 can't be added. One you finished lower can be added as a **resubmission**, which pays **only the XP above your old mark** and doesn't add a second project to any category. The catalog shows the exact gain. |
| **Requirement coverage** | Live meters for every rule of the chosen title (project counts, XP walls, events, level), starting from what your validated projects already count. |
| **Add a project** | A searchable card grid of the outer-core projects, with one tab per rule of the chosen title. |
| **Plans and history** | Every edit autosaves within half a second. With saving on, keep several **named plans**, each with a **History** of versions (automatic, or on demand with **Snapshot**). **Clear plan** starts over from an empty plan. |
| **Settings** | Change either consent, **Refresh from 42**, **Download my data** (everything stored about you, as JSON), **Import / Export** a plan as JSON, **Delete everything**, **Log out**. |

## The math (exact)

```
earned_xp = base_xp × (mark / 100) × (coalition ? 1.042 : 1)
level     = linear interpolation over 42's cumulative level→XP table (levels 0–30)
resubmit  = earned(new mark) − earned(old mark)        # only the difference, no extra project
```

The level table and the coalition factor come from **42calculator.fr** and reproduce it to ±0.02 levels. Marks
are linear: each point above 100 is +1 % of base XP. The coalition bonus is a separate ×1.042, not a mark. See
[`docs/level-model.md`](docs/level-model.md).

## Local development

You need Python 3.12 and Node 22.7 or later (for the front-end tests only).

```bash
pip install -r requirements.txt   # one dependency: cryptography
make                              # http://localhost:4242 with the dev login on
make test                         # Python tests + node --test 'web/js/*.test.js'
make data                         # regenerate data/catalog.json and data/rncp.json
make docker                       # build the container image
```

`make` starts the server with `ROADMAP_DEV_LOGIN=1`, `ROADMAP_BASE_URL=http://localhost:4242` and the database
`var/dev.sqlite` (git-ignored; `DB=... make` picks another file). The landing
page then shows a **Dev login** link that signs you in as a fake student (`tests/fixtures/dev_student.json`)
without calling 42. With no `ROADMAP_SECRET` set, the dev server derives a fixed development secret and logs a
warning. `PORT=5000 make` uses another port.

To try the real 42 login locally, create an app on the intra with the redirect URI
`http://localhost:4242/auth/callback`, then export `FT_CLIENT_ID` and `FT_CLIENT_SECRET` before `make`.

## Repository layout

```
server/                 the web app (python -m server): config, routes, 42 login, 42 API client,
                        encryption, SQLite storage, statistics, maintenance (purge, backup)
web/                    the front end: index.html, privacy.html, admin.html, favicon.svg, logo.svg, css/app.css,
                        js/*.js (ES modules, no build) and their tests js/*.test.js
data/projects.json      outer-core projects: name, intra URL, base XP, estimated time, layer, team size
data/graph_ids.json     Holy Graph slug → 42 project id
data/gcc_raw.json       GCC capture: the four RNCP rule trees and every project's tags
data/catalog.json       built by scripts/gen_catalog.py: what the builder lists
data/rncp.json          built by scripts/gen_rncp.py: level, events and tracks per title
data/level_model.json   the 42calculator level table and coalition factor
data/common_core.json   Common Core projects (name, base XP) for the History line
scripts/                gen_catalog.py, gen_rncp.py
tests/                  Python tests (unittest) and the fake dev student; the 42 API is always mocked
docs/                   spec, architecture, deploy, RNCP rules, level model, data sources, brand (logo)
```

## Configuration

Environment variables, listed in [`.env.example`](.env.example) and described in
[`docs/spec.md`](docs/spec.md) §5:

| Variable | Meaning |
|---|---|
| `ROADMAP_BASE_URL` | Public address, e.g. `https://roadmap.example.org`. Gives the redirect URI, the allowed Host and Origin, and `Secure` cookies when https. |
| `FT_CLIENT_ID`, `FT_CLIENT_SECRET` | The 42 app's UID and secret. |
| `ROADMAP_SECRET` | At least 32 random bytes, base64. Session, data and id keys are derived from it. Required in production. |
| `ROADMAP_DB` | SQLite path (default `var/roadmap.sqlite`; `/data/roadmap.sqlite` in the container). |
| `ROADMAP_ADMIN_LOGINS` | Comma-separated 42 logins allowed on `/admin`. |
| `ROADMAP_CONTACT` | Contact shown on the privacy page (default: the GitHub issues page). |
| `GOTIFY_URL`, `GOTIFY_TOKEN` | Optional alerts, e.g. when the 42 app secret has expired. |
| `FT_RATE_PER_SECOND`, `FT_RATE_PER_HOUR` | Outbound limit toward the 42 API (default 2 and 1200). |
| `ROADMAP_DEV_LOGIN` | `1` enables `/auth/dev`. Refused unless `ROADMAP_BASE_URL` is localhost. |
| `HOST`, `PORT` | Listen address (default `127.0.0.1`, `0.0.0.0` in the container) and port (`4242`). |

Hosting with Docker and Coolify: [`docs/deploy.md`](docs/deploy.md). How the code fits together:
[`docs/architecture.md`](docs/architecture.md).

## Privacy in short

- Nothing is read from 42 before you tick the consent box, and only your public 42 data is read.
- Nothing about you is kept on the server unless you choose to save. Saved data is encrypted at rest and never
  shared or published. Statistics are a separate opt-in and visible to the admins only.
- Settings lets you download or delete everything, and change either consent at any time.
- Accounts unused for 24 months are deleted automatically.

The full text is on the site's `/privacy` page ([`web/privacy.html`](web/privacy.html)); the rules behind it
are in [`docs/spec.md`](docs/spec.md) §2.

## Where the categories come from

From **GCC**, nowhere else. `data/gcc_raw.json` holds the four rule trees and every project's tags exactly as
GCC's compile responses return them. `scripts/gen_catalog.py` gives each project the tags GCC lists for its id,
and `scripts/gen_rncp.py` builds the rules. A project GCC doesn't list (dr-quine, Ecomesh, ft_ssl_des,
ft_ssl_rsa) counts toward no rule, only level. When 42 changes something, re-capture `gcc_raw.json` (see
[`docs/rncp-rules.md`](docs/rncp-rules.md)) and run `make data`. Never hand-edit a project's categories.

## Caveats

- The coalition flag of a previous submission isn't known, so a resubmission assumes the old one had none.
- Ecomesh is credited with its real GCC XP (19,286); 42calculator stores it as 0.
- Events need attendance, and the 42 API only counts the events you registered for, so the count is pre-filled
  and editable. No project can fill that gate.
- Read-only toward 42: the app never submits, subscribes or changes anything on the intra.

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md).

## License

MIT, see [`LICENSE`](LICENSE).

## Credits

- The level table and coalition factor come from [42calculator.fr](https://42calculator.fr) by lucas-ht.
- RNCP rules and project tags come from GCC, the Grand Cursus Checker.

42Roadmap is a student project for 42 students. It is unofficial and not affiliated with 42.
