"""Statistics for students who opted in, and the admin aggregates.

A snapshot holds the chosen title, the planned projects with their target marks, the level, the validated
projects and the campus id: no login, no name. It is stored under HMAC(id_key, "stats:" + 42 id), which can't
be linked to the account's uid without the secret.
"""
import statistics
from collections import Counter

MAX_PLANNED = 200
TOP_PROJECTS = 20


def _mark(value):
    try:
        return max(0, min(125, int(value)))
    except (TypeError, ValueError):
        return 100


def snapshot(state, profile, catalog_slugs, title_ids):
    """Snapshot of one plan state (opaque to the server: reads `rncp` or `title`, and `rows[].slug/.mark`)."""
    title = str(state.get("rncp") or state.get("title") or "")
    rows = state.get("rows") if isinstance(state.get("rows"), list) else []
    planned = [[r["slug"], _mark(r.get("mark", 100))] for r in rows
               if isinstance(r, dict) and r.get("slug") in catalog_slugs][:MAX_PLANNED]
    return {
        "title": title if title in title_ids else None,
        "planned": planned,
        "level": profile["level"],
        "validated": sorted(profile["done"]),
        "campus_id": profile.get("campus_id"),
    }


def record(store, keys, uid, profile, state, catalog_slugs, title_ids):
    """Write the snapshot of one plan; storage skips it unless the account `uid` has the statistics consent."""
    return store.put_stats(uid, keys.stats_key(profile["id"]), snapshot(state, profile, catalog_slugs, title_ids))


def forget(store, keys, ft_id):
    store.delete_stats(keys.stats_key(ft_id))


def aggregates(snapshots, users_saving, titles, names):
    """Admin view: counts, opt-ins per title, the 20 most planned projects and the median level per title.

    `titles` is an ordered list of (title id, title name); `names` maps a slug to its project name.
    """
    per_title = []
    for title_id, title_name in titles:
        group = [s for s in snapshots if s.get("title") == title_id]
        counts = Counter(slug for s in group for slug in {p[0] for p in s.get("planned", [])})
        per_title.append({
            "id": title_id,
            "name": title_name,
            "opt_ins": len(group),
            "median_level": round(statistics.median(s["level"] for s in group), 2) if group else None,
            "top_projects": [{"slug": slug, "name": names.get(slug, slug), "count": n}
                             for slug, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_PROJECTS]],
        })
    return {
        "users_saving": users_saving,
        "stats_opt_ins": len(snapshots),
        "without_title": sum(1 for s in snapshots if s.get("title") is None),
        "titles": per_title,
    }
