# Data sources

42Roadmap uses two kinds of data:

- **Generic data**, the same for every student, in `data/*.json`. It is committed, and this page says where
  each file comes from and how to refresh it.
- **A student's own data** (level, validated projects and marks, projects in progress, events count), read from
  the 42 API at login by `server/ft_api.py`, with the student's consent. It is never committed and never part of
  `data/`. See [`spec.md`](spec.md) §3.

Every source below is read-only: reading it never submits, registers or changes anything on 42's side.

## The files

| File | What it holds | Where it comes from |
|---|---|---|
| `data/projects.json` | Outer-core projects: slug, name, intra URL, base XP, estimated time, layer, team size | Holy Graph and project pages (below) |
| `data/graph_ids.json` | Holy Graph slug → 42 project id | Holy Graph (`project_id`) |
| `data/gcc_raw.json` | The four RNCP rule trees and every project's GCC tags | GCC, see [`rncp-rules.md`](rncp-rules.md) |
| `data/level_model.json` | Cumulative level → XP table and coalition factor | 42calculator.fr, see [`level-model.md`](level-model.md) |
| `data/common_core.json` | Common Core projects: slug → name and base XP | Holy Graph |
| `data/catalog.json` | What the builder lists | **generated**: `scripts/gen_catalog.py` |
| `data/rncp.json` | Level, events and tracks per title | **generated**: `scripts/gen_rncp.py` |

`make data` regenerates the two generated files. CI fails if they don't match their inputs.

## `data/projects.json`

One object per outer-core project:

```json
{"slug": "42cursus-42sh", "name": "42sh", "url": "https://projects.intra.42.fr/projects/42cursus-42sh",
 "xp": 15750, "estimated_time": "about 294 hours", "layer": "System & Kernel", "group_type": "Group",
 "members_min": 4, "members_max": 5, "members_label": "4-5"}
```

- `xp` is the base XP: the Holy Graph's `difficulty` field (not a 1–5 rating).
- `estimated_time` is the intra's own estimate. `gen_catalog.py` turns it into hours: `N hours` as is,
  `N days` × 8, `N weeks` × 40 (working time, not calendar time).
- `layer` is one of nine Holy Graph layers (Security, System & Kernel, Devops & Network, Algo & AI & Data,
  Graphics & Gaming, Cryptography & Maths, Web & Mobile, Development, Professional Experience). It was chosen
  from the project's Skills, with a judgment call for a few projects. It only groups cards; RNCP rules use the
  GCC tags, never the layer.
- Team size (`members_min`, `members_max`, `members_label`) comes from the project page. A project counts as
  solo when its minimum team size is 1.

The file was produced once, on 2026-12-04, from a snapshot of the Holy Graph and every outer-core project page,
keeping these generic fields only (no descriptions, rules, Skills or any student's state). Internships are not
outer-core projects: `gen_catalog.py` adds Work Experience I / II and Startup Experience itself.

To update a project, edit its line by hand, or re-read the Holy Graph as below, then run `make data`.

## Holy Graph: `projects.intra.42.fr`

On `projects.intra.42.fr/projects/graph?login=<your login>`, the page exposes a global `window.Graph`. In the
browser's developer console:

```js
(() => {
  const P = (window.Graph && window.Graph.data && window.Graph.data.projects) || [];
  return JSON.stringify(P.map(p => ({
    slug: p.slug, name: p.name, kind: p.kind, project_id: p.project_id,
    xp: p.difficulty,            // difficulty == base XP
    duration: p.duration         // e.g. "about 98 hours" / "about 14 days"
  })));
})();
```

- `kind == "project"` is the outer core; `inner_*` kinds are the Common Core. Piscines, rushes and placeholders
  (far from the centre of the graph) are left out.
- `project_id` feeds `data/graph_ids.json`; `difficulty` feeds `xp` in `projects.json` and `base_xp` in
  `common_core.json`.
- Leave out `state` and `final_mark`: they describe you, not the project.
- The graph page reloads itself now and then. Read everything in one call.

A project's Skills, Keywords and team size are on its page, `projects.intra.42.fr/projects/<slug>`. Skills are
only hints about RNCP categories; GCC's tags are what count.

## `data/common_core.json`

Common Core projects are not plannable, but the History line on the chart shows them. Each entry is
`slug → {name, base_xp}`, from the Holy Graph. Projects that are alternatives within one Common Core choice carry
the same base XP (so_long / FdF / fract-ol, minitalk / pipex, cub3d / miniRT, webserv / ft_irc). CPP modules
other than 04 and 09, and the exam ranks, carry 0 XP. A validated project missing from this file and from the
catalog is drawn on the History line with no XP step.

## 42calculator.fr

`42calculator.fr/calculator` turns a start level and a list of (project, mark, coalition bonus) into an end
level, using the real 42 level curve. The builder doesn't need it, since `data/level_model.json` holds the same
model, but it is the way to check a figure:

1. Set **Start level**.
2. **Add a project** (a fuzzy search by name; Enter adds the highlighted match).
3. Each row has a **Mark** (default 100) and a **Coalition Bonus** toggle. Read the row's **Level** and the
   overall **End level**.

Not every project is in its list, and it stores 0 XP for a few (Ecomesh, some internships).

## Events

See [`rncp-rules.md`](rncp-rules.md#events): which kinds count, and why the count is pre-filled but editable.
