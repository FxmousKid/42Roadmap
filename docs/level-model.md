# The 42 level model

`data/level_model.json` holds the level model used by 42calculator.fr, read from the site itself (its RSC
flight data and JS bundle, 2026-12-06). With it, every level in a plan is computed directly, with no need to
add projects one by one on 42calculator. 42calculator stays the way to confirm a figure.

`web/js/levels.js` implements it for the builder. The Python below is the same maths, handy for checks.

## The formula

For one project:

```
earned_xp = base_xp * (mark / 100) * (coalition_bonus ? 1.042 : 1)
```

- `base_xp` is the project's XP on the Holy Graph (its `difficulty` field, e.g. snow-crash = 9450).
- `mark` is the grade: 100 by default, up to 125 with the subject's bonus part.
- the **coalition bonus** multiplies by **1.042** (+4.2 %) when on.

Cursus **level ↔ cumulative XP** is **linear interpolation** over the `levels` table in the JSON
(`[level, cumulative_experience]`, levels 0–30):

```python
import json
M = json.load(open("data/level_model.json"))
LV = M["levels"]  # [[0,0],[1,462],...,[21,457632],...]

def xp_at(level):                      # level -> cumulative XP
    r = int(level)
    if r >= len(LV) - 1: return LV[-1][1]
    (l0, x0), (l1, x1) = LV[r], LV[r + 1]
    return x0 + (x1 - x0) * (level - r)

def level_at(xp):                      # cumulative XP -> level
    if xp <= 0: return 0.0
    for i in range(len(LV) - 1):
        x0, x1 = LV[i][1], LV[i + 1][1]
        if xp < x1:
            return LV[i][0] + (xp - x0) / (x1 - x0)
    return LV[-1][0]

def earned(base, mark=100, bonus=False):
    return base * (mark / 100) * (1.042 if bonus else 1)

# walk a plan from a start level:
xp = xp_at(12.5)
for base, mark, bonus in [(9450, 125, False), (2520, 100, True)]:   # snow-crash at 125, dr-quine with coalition
    xp += earned(base, mark, bonus)
    print(round(level_at(xp), 2))        # -> 13.05, 13.16
```

## Marks 101–125, the coalition bonus, and resubmissions

- **The mark is linear.** XP = base × mark/100, so each point above 100 is **+1 % of base XP**: 101 → ×1.01 …
  125 → ×1.25. The bonus part of a subject *is* the mark (101–125); there is no separate subject-bonus switch.
- **The coalition bonus is a different thing**: a flat ×1.042 on top of whatever the mark gives (42calculator's
  "Coalition Bonus" toggle).
- **Resubmitting a validated project only pays the difference.** The old mark's XP is already inside the
  current level, and the project already counts toward its RNCP categories, so a resubmission adds
  `base × (new − old)/100` (× coalition if on) and **no extra project** to any category count.
  Example: Work Experience I (base 42,000) validated at 110 and resubmitted at 125 adds **+6,300 XP**, not
  52,500. The builder reads each validated project's `final_mark` from the 42 API, so a validated project is
  never counted as new.

## Caveats

- Reproduces 42calculator to ±0.02 levels across a full plan.
- **Ecomesh** (and some professional-experience rows) are stored as **0 XP** by 42calculator even though GCC
  credits real XP (Ecomesh = 19,286). The builder uses the real GCC XP, which is closer to the level 42 will
  actually show.
- **Internships** aren't on the outer-core Holy Graph. Their base XP was read from 42calculator by adding them
  with a known mark and reading the jump in XP: Work Experience I ≈ **42,000**, Work Experience II and Startup
  Experience ≈ **63,000** (`internship_base_xp` in the JSON, and `INTERNSHIPS` in `scripts/gen_catalog.py`).
- The coalition flag of an earlier submission isn't known, so a resubmission assumes the old one had none.
- The table or the factor could change if 42 re-tunes the curve. Re-read them from 42calculator.fr if a figure
  ever drifts: the `levels` object is in the page's RSC flight data under the key `levels`.
