#!/usr/bin/env python3
"""Build data/rncp.json (what the builder uses) from data/gcc_raw.json (GCC's rule trees).

Each RNCP title becomes: required level, required events, and a list of tracks. A track is one coverage
meter: the projects tag it counts (and how many) plus, for option tracks, the XP tag it sums (and how much).
GCC is the source of truth: re-capture gcc_raw.json when 42 changes a rule, then run `make data`.
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

ORDER = ["37", "44", "14", "24"]          # RNCP 7 · Opt 1, RNCP 7 · Opt 2, RNCP 6 · Opt 1, RNCP 6 · Opt 2


def label_of(group, leaf):
    """Track label: the tag for common rules, the option name otherwise."""
    if group == "Common Projects":
        return leaf["tags"][0]
    return re.sub(r"^RNCP \d+\s*-?\s*Option \d+\s*-\s*", "", group).strip()


def build_title(tid, t):
    level = events = None
    tracks = {}
    for leaf in t["leaves"]:
        if leaf["type"] == "level_validate":
            level = leaf["level"]
        elif leaf["type"] == "events_validate":
            events = leaf["events"]
        else:
            lab = label_of(leaf["group"], leaf)
            tr = tracks.setdefault(lab, {"label": lab, "common": leaf["group"] == "Common Projects"})
            if leaf["type"] == "projects_validate":
                tr["proj_tag"], tr["proj"] = leaf["tags"][0], leaf["projects"]
            elif leaf["type"] == "xp_validate":
                tr["xp_tag"], tr["xp"] = leaf["tags"][0], leaf["experiences"]
    m = re.match(r"RNCP (\d+) - Option (\d+)", t["name"])
    options = [tr for tr in tracks.values() if not tr["common"]]
    common = [tr for tr in tracks.values() if tr["common"]]
    return {"id": tid, "name": f"RNCP {m.group(1)} · Option {m.group(2)}",
            "tracks_label": " · ".join(tr["label"] for tr in options),
            "level": level, "events": events, "tracks": options + common}


def main():
    with open(os.path.join(DATA, "gcc_raw.json"), encoding="utf-8") as f:
        raw = json.load(f)
    titles = {tid: build_title(tid, raw["titles"][tid]) for tid in ORDER}
    out = {"captured_at": raw["captured_at"], "source": "gcc.42.fr", "order": ORDER, "titles": titles}
    with open(os.path.join(DATA, "rncp.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    for t in titles.values():
        print(f'{t["name"]}: level {t["level"]}, {t["events"]} events: ' +
              "; ".join(f'{x["label"]} {x.get("proj")}p' + (f' {x["xp"]:,}xp[{x["xp_tag"]}]' if "xp" in x else "")
                        for x in t["tracks"]))


if __name__ == "__main__":
    main()
