# RNCP rule trees (42cursus, cursus id 21)

**Source of truth: GCC** (`gcc.42.fr`, the Grand Cursus Checker). The trees below and every project's tags were
captured from GCC's own compile responses on **2026-12-07** into `data/gcc_raw.json`. `scripts/gen_rncp.py`
turns that into `data/rncp.json` (what the builder uses), and `scripts/gen_catalog.py` reads each project's
tags from it. Don't hand-edit tags or thresholds: when 42 changes a rule, re-capture `gcc_raw.json` and run
`make data`.

## Shared structure

Every title is "validate **all** child rules":
- **Common projects** (all four titles): **1 Suite**, **2 Work**, **2 Group**.
- **Events**: attendance only, no project can fill it.
- **Level** in cursus 21.
- **Option tracks**: each is a **project count** on one tag AND an **XP threshold** on a (sometimes different) XP tag.

A project counts toward every rule its tags match, all at once.

## The four titles (from GCC)

| Title (GCC id) | Level | Events | Option tracks: projects tag ≥ N · XP tag ≥ X |
|---|---|---|---|
| **RNCP 7 · Option 1** (37) | 21 | 15 | System Administration: `System Administration` ≥ 3 · ≥ 50,000 — Unix/Kernel: `Unix & Kernel` ≥ 2 · ≥ 30,000 — Security: `Security` ≥ 3 · `Security XP` ≥ 50,000 |
| **RNCP 7 · Option 2** (44) | 21 | 15 | Web - Database: ≥ 2 · `Web - Database XP` ≥ 50,000 — Artificial Intelligence: ≥ 3 · `Artificial Intelligence XP` ≥ 70,000 |
| **RNCP 6 · Option 1** (14) | 17 | 10 | Web: ≥ 2 · `Web XP` ≥ 15,000 — Mobile: ≥ 2 · `Mobile XP` ≥ 10,000 |
| **RNCP 6 · Option 2** (24) | 17 | 10 | Object Oriented Programming: ≥ 2 · ≥ 10,000 — Functional programming: ≥ 2 · ≥ 10,000 — Imperative programming: ≥ 2 · ≥ 10,000 |

The option numbers do **not** mean the same domains across RNCP 6 and RNCP 7.

An **XP-only tag** (e.g. `Security XP` without `Security`) adds XP to that track but not a project. The
Cybersecurity modules are like that. The builder draws those chips dashed and labelled "· XP".

## Some tags worth knowing

GCC tags differ in places from what a project's Skills/Keywords suggest. A few that often surprise:

| Project | GCC tags |
|---|---|
| snow-crash, rainfall, boot2root, famine, woody-woodpacker, ft_shield | Group · Imperative · Security · Security XP |
| override | same + **Suite** |
| ft_ssl_md5 | Imperative · Security · Security XP |
| ft_ssl_des, ft_ssl_rsa | *(not in GCC: count for no rule)* |
| ft_ping, ft_traceroute | System Administration |
| ft_nmap, cloud-1 | Group · System Administration |
| Inception-of-Things, BGP | Group · Suite · System Administration |
| taskmaster | Group · Imperative · **System Administration + Unix & Kernel** |
| nm, libasm, malloc, strace | Imperative · Unix & Kernel |
| matt-daemon | Group · Imperative · Unix & Kernel (not System Administration) |
| kfs-1 / kfs-2 / kfs-3 | Group · (Imperative) · Unix & Kernel; kfs-2 also Suite |
| n-puzzle | Group only |
| dr-quine, Ecomesh | *(no tags: level XP only)* |

The Security trilogy (snow-crash, rainfall, override) is **not** Unix & Kernel.

## Re-capturing `gcc_raw.json` (read-only)

1. Log in to `gcc.42.fr` with your own 42 account and open the browser's developer tools (Network tab).
2. Click each title's tab, then **Compile**. Compile only runs the checker; it changes nothing.
3. Each compile answers `/api/v1/student/me/<id>` (`<id>` = 37, 44, 14, 24). From each response keep only:
   - the rule tree: leaves of type `projects_validate`, `xp_validate`, `events_validate`, `level_validate`
     with their `id`, `group`, `name`, thresholds and `tags`;
   - the `target_project` list: `{id, name, tags}` for every project GCC counts.
4. **Drop everything about you**: your level, your validated projects, your events, your login. The file holds
   rules and project tags only.
5. Write `data/gcc_raw.json` in this shape, then run `make data` and review the diff:

```json
{
  "captured_at": "YYYY-MM-DD",
  "captured_from": "gcc.42.fr, Compile of each RNCP tab (read-only)",
  "titles": { "37": { "name": "RNCP 7 - Option 1", "leaves": [ { "id": 1, "group": "...", "name": "...",
              "type": "projects_validate", "projects": 1, "tags": ["Suite"] } ] } },
  "tagNames": ["Artificial Intelligence", "..."],
  "projects": [[24, "RT", [4, 13]]]
}
```

`projects` rows are `[project_id, name, [indexes into tagNames]]`. Project ids join to Holy Graph slugs through
`data/graph_ids.json`. No token is read or reused at any step.

## Events

The intra's event **Kind** filter has fifteen kinds: **Association, Challenge, Conference, Event, Extern,
Hackathon, Meet, Meet Up, Other, Partnership, Pedago, Piscine, Rush, Speed Working, Workshop.** GCC's events
rule counts 14 of these 15: in practice every genuine gathering.
- **Exams are not an event kind.** The `Exam Stud` rows on the calendar don't count.
- Events are validated by **attendance** (logged automatically), so they're easy to leave too late. A normal
  campus calendar offers more than enough.
- The 42 API gives the number of events a student registered for, not whether they attended, so the builder
  pre-fills the count and lets the student correct it against GCC.
