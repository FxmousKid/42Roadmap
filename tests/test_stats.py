"""stats.py: what a snapshot keeps, and the admin aggregates."""
import unittest

import support  # noqa: F401
from server import stats

CATALOG = {"42cursus-ft_ping", "42cursus-malloc", "42cursus-snow-crash"}
TITLES = {"37", "44"}
PROFILE = {"id": 900042, "login": "dev-student", "campus": "Paris", "campus_id": 1, "level": 9.4,
           "done": {"42cursus-ft_ls": 100, "42cursus-ft_select": 104}}


class SnapshotTest(unittest.TestCase):
    def test_keeps_only_known_projects_and_no_identity(self):
        state = {"rncp": "37", "rows": [{"slug": "42cursus-malloc", "mark": 125}, {"slug": "made-up", "mark": 100},
                                        {"slug": "42cursus-ft_ping", "mark": "x"}, "junk",
                                        {"slug": "42cursus-snow-crash", "mark": 999}]}
        snap = stats.snapshot(state, PROFILE, CATALOG, TITLES)
        self.assertEqual(snap, {"title": "37", "planned": [["42cursus-malloc", 125], ["42cursus-ft_ping", 100],
                                                           ["42cursus-snow-crash", 125]],
                                "level": 9.4, "validated": ["42cursus-ft_ls", "42cursus-ft_select"], "campus_id": 1})
        self.assertNotIn("dev-student", str(snap))
        self.assertNotIn("Paris", str(snap))

    def test_title_key_and_unknown_title(self):
        self.assertEqual(stats.snapshot({"title": "44"}, PROFILE, CATALOG, TITLES)["title"], "44")
        self.assertIsNone(stats.snapshot({"rncp": "99", "rows": "nope"}, PROFILE, CATALOG, TITLES)["title"])


class AggregatesTest(unittest.TestCase):
    def test_counts_tops_and_medians(self):
        snaps = [
            {"title": "37", "planned": [["a", 100], ["b", 100]], "level": 9.0},
            {"title": "37", "planned": [["a", 125], ["a", 100]], "level": 11.0},
            {"title": "37", "planned": [["c", 100]], "level": 13.0},
            {"title": "44", "planned": [], "level": 8.0},
            {"title": None, "planned": [["a", 100]], "level": 5.0},
        ]
        out = stats.aggregates(snaps, 7, [("37", "RNCP 7 · Option 1"), ("44", "RNCP 7 · Option 2"), ("14", "RNCP 6")],
                               {"a": "Alpha"})
        self.assertEqual((out["users_saving"], out["stats_opt_ins"], out["without_title"]), (7, 5, 1))
        t37, t44, t14 = out["titles"]
        self.assertEqual((t37["opt_ins"], t37["median_level"]), (3, 11.0))
        self.assertEqual(t37["top_projects"][0], {"slug": "a", "name": "Alpha", "count": 2})
        self.assertEqual([p["slug"] for p in t37["top_projects"]], ["a", "b", "c"])
        self.assertEqual((t44["opt_ins"], t44["median_level"], t44["top_projects"]), (1, 8.0, []))
        self.assertEqual((t14["opt_ins"], t14["median_level"]), (0, None))

    def test_top_is_capped(self):
        snaps = [{"title": "37", "planned": [[f"p{i:02}", 100] for i in range(30)], "level": 10}]
        out = stats.aggregates(snaps, 1, [("37", "t")], {})
        self.assertEqual(len(out["titles"][0]["top_projects"]), stats.TOP_PROJECTS)


if __name__ == "__main__":
    unittest.main()
