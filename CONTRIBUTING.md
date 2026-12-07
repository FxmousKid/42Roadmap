# Contributing to 42Roadmap

Thanks for helping. 42Roadmap is small on purpose: a Python standard-library server with one dependency
(`cryptography`) and a front end made of plain ES modules, with no build step and no npm. Read
[`docs/spec.md`](docs/spec.md) first: it is the reference, and [`docs/architecture.md`](docs/architecture.md)
shows how the modules fit together.

## Run it

You need Python 3.12 and Node 22.7 or later (earlier versions don't load the ES modules in the tests).

```bash
pip install -r requirements.txt
make            # http://localhost:4242, with the dev login on
```

On the landing page, **Dev login** signs you in as a fake student from `tests/fixtures/dev_student.json`, so
you never need a 42 app or real credentials to work on the app. The dev login only exists when
`ROADMAP_DEV_LOGIN=1` and the base URL is localhost.

## Test it

```bash
make test       # python3 -m unittest discover -s tests -v, then node --test on web/js/*.test.js
```

- Python tests live in `tests/`. They use a throwaway database and mock every call to 42. A test must never
  reach the network.
- Front-end tests sit next to the code as `web/js/*.test.js` and cover the pure modules (`levels.js`,
  `coverage.js`) and the plan state in `store.js`. Keep DOM code out of those modules so they stay testable.
  Run them with `node --test 'web/js/*.test.js'` (quoted, so Node expands the pattern itself; a bare directory
  argument doesn't work on Node 22 and later).
- CI runs both suites on every push and pull request, and checks that `data/catalog.json` and
  `data/rncp.json` match what `make data` generates.

## The rules

- **No subject PDFs and no 42 descriptions.** Don't add subjects, project descriptions, rules or grading
  scales, in the repo or on the site. Projects link to their intra page instead.
- **No personal data.** Fixtures use fake students (like `dev-student`). Never commit a real login, level,
  mark, plan, export or database. `.env` stays local; `.env.example` lists variable names only.
- **All 42 API calls go through `server/ft_api.py`.** The 42 API is announced as reaching end of life, so
  moving to its replacement should only touch that file.
- **SQL stays in `server/storage.py`**, and every stored record is encrypted there.
- **Categories come from GCC.** Don't hand-edit tags or thresholds in `data/catalog.json` or `data/rncp.json`.
  Change the inputs (`data/projects.json`, `data/gcc_raw.json`, `data/graph_ids.json`) and run `make data`.
- **No third-party scripts, fonts, analytics or trackers.** The Content-Security-Policy allows `'self'` only,
  so no inline scripts or styles either.
- **Small pull requests.** One change per PR, with tests when behaviour changes. If code and spec disagree, fix
  one of them in the same PR.

## Style

- Python: standard library first, small modules, short docstrings where they help the next reader.
- JavaScript: ES modules, no framework, no bundler.
- Keep the UI text short and plain.

## Reporting a problem

Open an issue on https://github.com/FxmousKid/42Roadmap/issues. For a security problem, don't put details in a
public issue: open one asking for a private contact and we'll follow up.
