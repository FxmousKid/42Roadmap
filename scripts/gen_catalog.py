#!/usr/bin/env python3
"""Build data/catalog.json, the list of projects the builder can plan.

Inputs (all generic, all in data/):
  projects.json   outer-core projects: name, intra URL, base XP, estimated time, layer, team size
  gcc_raw.json    GCC capture: every project's RNCP tags, keyed by 42 project id
  graph_ids.json  Holy Graph slug -> 42 project id

Output entries: {slug, name, url, base_xp, hours, solo, members, tags, project_id, layer}.
Tags come from GCC only. A project GCC doesn't list gets no tags and counts toward no rule.
"""
import json
import os
import re
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

# Professional experience is not in the outer-core list. Base XP read from 42calculator.fr.
INTERNSHIPS = [
    ("work-experience-i", "Work Experience I", 42000),
    ("work-experience-ii", "Work Experience II", 63000),
    ("startup-experience", "Startup Experience", 63000),
]

# Hours per unit for the intra's "about N hours/days/weeks" estimates (a day is a working day).
UNIT_HOURS = {"hour": 1, "day": 8, "week": 40}


def load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


def hours(estimate):
    """'about 21 days' -> 168. None when the estimate can't be read."""
    m = re.search(r"about\s+(\d+)\s*(hour|day|week)", (estimate or "").lower())
    return int(m.group(1)) * UNIT_HOURS[m.group(2)] if m else None


def build():
    gcc = load("gcc_raw.json")
    tags_by_id = {pid: [gcc["tagNames"][i] for i in tix] for pid, _name, tix in gcc["projects"]}
    ids = load("graph_ids.json")["ids"]

    def entry(slug, name, url, base_xp, hours_, solo, members, layer):
        return {
            "slug": slug, "name": name, "url": url, "base_xp": base_xp, "hours": hours_,
            "solo": solo, "members": members,
            "tags": sorted(tags_by_id.get(ids.get(slug), [])),
            "project_id": ids.get(slug), "layer": layer,
        }

    catalog = []
    for p in load("projects.json"):
        mn = p.get("members_min")
        catalog.append(entry(
            p["slug"], p["name"], p["url"],
            p["xp"] if isinstance(p["xp"], int) else 0,
            hours(p["estimated_time"]),
            not (isinstance(mn, int) and mn >= 2),
            p.get("members_label", "Solo"),
            p["layer"],
        ))
    for slug, name, base_xp in INTERNSHIPS:
        catalog.append(entry(slug, name, f"https://projects.intra.42.fr/projects/{slug}",
                             base_xp, 0, True, "n/a", "Professional Experience"))

    catalog.sort(key=lambda c: (0 if c["tags"] else 1, c["name"].lower()))
    return catalog


def main():
    catalog = build()
    with open(os.path.join(DATA, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump(catalog, f, ensure_ascii=False, indent=0)
    print(f"catalog entries: {len(catalog)}")
    print("tag counts:", dict(Counter(t for c in catalog for t in c["tags"])))
    print("tagged but no hours:", [c["slug"] for c in catalog if c["tags"] and c["hours"] is None])


if __name__ == "__main__":
    main()
