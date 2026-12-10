"""ft_api.py and notify.py: limiter, 429 handling, tokens, pagination, mapping to the catalog, cursus check."""
import copy
import os
import shutil
import tempfile
import unittest

import support
from server import config, ft_api, notify


class RecordingSleep:
    """sleep() that advances the fake clock and remembers each wait."""

    def __init__(self, clock):
        self.clock, self.waits = clock, []

    def __call__(self, seconds):
        self.waits.append(seconds)
        self.clock.advance(seconds)


class LimiterTest(unittest.TestCase):
    def setUp(self):
        self.clock = support.Clock()
        self.sleep = RecordingSleep(self.clock)

    def test_token_bucket_spaces_out_bursts(self):
        limiter = ft_api.RateLimiter(2, 1000, self.clock, self.sleep)
        limiter.acquire()
        limiter.acquire()
        self.assertEqual(self.sleep.waits, [])
        limiter.acquire()
        self.assertAlmostEqual(self.sleep.waits[0], 0.5)
        limiter.acquire()
        self.assertAlmostEqual(self.sleep.waits[1], 0.5)
        self.clock.advance(10)                    # the bucket refills, up to its capacity only
        limiter.acquire()
        limiter.acquire()
        self.assertEqual(len(self.sleep.waits), 2)

    def test_hourly_window(self):
        limiter = ft_api.RateLimiter(1000, 3, self.clock, self.sleep)
        for _ in range(3):
            limiter.acquire()
        with self.assertRaises(ft_api.RateLimited) as ctx:
            limiter.acquire()
        self.assertGreater(ctx.exception.retry_after, 3500)
        self.clock.advance(1800)
        with self.assertRaises(ft_api.RateLimited):
            limiter.acquire()
        self.clock.advance(1800)
        limiter.acquire()


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="42roadmap-test-")
        self.cfg = config.Config(base_url=support.BASE_URL, client_id="test-client", client_secret="test-secret",
                                 rate_per_second=1000, rate_per_hour=100000)
        self.catalog = ft_api.Catalog.load(support.make_data_dir(self.tmp))
        self.clock = support.Clock()
        self.sleep = RecordingSleep(self.clock)
        self.intra = support.FakeIntra()
        self.intra.add(support.fixture("ft_user.json"))
        self.gotify = support.FakeGotify()
        self.notifier = notify.Notifier("https://gotify.example.test", "t", opener=self.gotify, clock=self.clock)
        self.ft = ft_api.FtClient(self.cfg, self.catalog, self.notifier, opener=self.intra, clock=self.clock,
                                  sleep=self.sleep)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_authorize_url(self):
        url = self.ft.authorize_url("st4te")
        self.assertTrue(url.startswith("https://api.intra.42.fr/oauth/authorize?"))
        for part in ("client_id=test-client", "response_type=code", "scope=public", "state=st4te",
                     "redirect_uri=https%3A%2F%2Froadmap.example.test%2Fauth%2Fcallback"):
            self.assertIn(part, url)

    def test_custom_user_agent_on_every_call(self):
        self.ft.me(self.ft.exchange_code("code-dev-student"))
        self.ft.events_count("dev-student")
        user_agents = {h.get("User-agent") for _, _, _, h in self.intra.requests}
        self.assertEqual(user_agents, {"42Roadmap (+https://roadmap.example.test)"})

    def test_code_exchange_and_me(self):
        token = self.ft.exchange_code("code-dev-student")
        self.assertEqual(self.ft.me(token)["login"], "dev-student")
        method, path, _, _ = self.intra.requests[0]
        self.assertEqual((method, path), ("POST", "/oauth/token"))

    def test_rejected_code(self):
        with self.assertRaises(ft_api.FtError) as ctx:
            self.ft.exchange_code("code-nobody")
        self.assertNotIsInstance(ctx.exception, ft_api.InvalidClient)

    def test_app_token_is_cached_until_a_minute_before_expiry(self):
        self.ft.events_count("dev-student")
        self.ft.events_count("dev-student")
        self.assertEqual(self.intra.app_tokens, 1)
        self.clock.advance(7200 - 61)
        self.ft.events_count("dev-student")
        self.assertEqual(self.intra.app_tokens, 1)
        self.clock.advance(2)
        self.ft.events_count("dev-student")
        self.assertEqual(self.intra.app_tokens, 2)
        auth = [h.get("Authorization") for _, p, _, h in self.intra.requests if p.endswith("/events")]
        self.assertEqual(auth, ["Bearer app-1"] * 3 + ["Bearer app-2"])

    def test_revoked_app_token_is_dropped(self):
        self.intra.fail("/v2/users/dev-student", 401)
        with self.assertLogs("server.ft_api", "WARNING"), self.assertRaises(ft_api.FtError):
            self.ft.user("dev-student")
        self.assertEqual(self.ft.user("dev-student")["login"], "dev-student")
        self.assertEqual(self.intra.app_tokens, 2)

    def test_429_honours_retry_after(self):
        self.intra.fail("/v2/users/dev-student/events", 429, headers={"Retry-After": "3"}, times=2)
        self.assertEqual(self.ft.events_count("dev-student"), 5)
        self.assertEqual(self.sleep.waits, [3.0, 3.0])
        self.assertEqual(self.intra.paths().count("/v2/users/dev-student/events"), 3)

    def test_429_retries_at_most_twice(self):
        self.intra.fail("/v2/users/dev-student/events", 429, headers={"Retry-After": "1"}, times=3)
        with self.assertRaises(ft_api.RateLimited):
            self.ft.events_count("dev-student")
        self.assertEqual(self.intra.paths().count("/v2/users/dev-student/events"), 3)

    def test_long_retry_after_gives_up_at_once(self):
        self.intra.fail("/v2/users/dev-student/events", 429, headers={"Retry-After": "120"})
        with self.assertRaises(ft_api.RateLimited) as ctx:
            self.ft.events_count("dev-student")
        self.assertEqual(ctx.exception.retry_after, 120)
        self.assertEqual(self.sleep.waits, [])

    def test_absurd_retry_after(self):
        for value in ("nan", "-5", "Wed, 21 Oct 2026 07:28:00 GMT"):
            self.intra.fail("/v2/users/dev-student/events", 429, headers={"Retry-After": value})
            self.ft.events_count("dev-student")
        self.assertEqual(self.sleep.waits, [1.0, 0.0, 1.0])
        for value in ("inf", "1e400"):
            self.intra.fail("/v2/users/dev-student/events", 429, headers={"Retry-After": value})
            with self.assertRaises(ft_api.RateLimited) as ctx:
                self.ft.events_count("dev-student")
            self.assertEqual(ctx.exception.retry_after, 3600)

    def test_429_without_retry_after_waits_a_second(self):
        self.intra.fail("/v2/users/dev-student/events", 429)
        self.ft.events_count("dev-student")
        self.assertEqual(self.sleep.waits, [1.0])

    def test_invalid_client_alerts_once_per_hour(self):
        self.intra.token_error = "invalid_client"
        for _ in range(2):
            with self.assertLogs("server.notify", "ERROR"), self.assertRaises(ft_api.InvalidClient):
                self.ft.exchange_code("code-dev-student")
        self.assertEqual(len(self.gotify.sent), 1)
        url, headers, body = self.gotify.sent[0]
        self.assertEqual(url, "https://gotify.example.test/message")
        self.assertEqual(headers.get("X-gotify-key"), "t")
        self.assertIn("invalid_client", body["message"])
        self.clock.advance(3600)
        with self.assertLogs("server.notify", "ERROR"), self.assertRaises(ft_api.InvalidClient):
            self.ft.events_count("dev-student")
        self.assertEqual(len(self.gotify.sent), 2)

    def test_unreachable(self):
        self.intra.unreachable = True
        with self.assertRaises(ft_api.FtError):
            self.ft.exchange_code("code-dev-student")

    def test_bad_login_never_reaches_the_api(self):
        for login in ("../me", "a/b", "", "Dev"):
            with self.assertRaises(ft_api.FtError):
                self.ft.user(login)
        self.assertEqual(self.intra.requests, [])

    def test_projects_are_paginated_with_x_total(self):
        user = self.intra.users["dev-student"]
        extra = copy.deepcopy(user["projects_users"][0])
        extra["project"]["parent_id"] = 1           # sub-parts: skipped by the mapping, still paginated
        user["projects_users"] += [extra] * (150 - len(user["projects_users"]))
        self.intra.me_has_projects = False
        me = self.ft.me(self.ft.exchange_code("code-dev-student"))
        self.assertNotIn("projects_users", me)
        profile = self.ft.load_profile(me, support.T0)
        pages = [q for _, p, q, _ in self.intra.requests if p.endswith("/projects_users")]
        self.assertEqual(pages, [{"per_page": "100", "page": "1"}, {"per_page": "100", "page": "2"}])
        self.assertEqual(profile["done"], {"42cursus-ft_ls": 100, "42cursus-ft_select": 104})
        events = [q for _, p, q, _ in self.intra.requests if p.endswith("/events")]
        self.assertEqual(events, [{"per_page": "100", "page": "1"}])

    def test_projects_from_me_need_no_extra_call(self):
        me = self.ft.me(self.ft.exchange_code("code-dev-student"))
        self.ft.load_profile(me, support.T0)
        self.assertNotIn("/v2/users/dev-student/projects_users", self.intra.paths())

    def test_a_retry_in_progress_reads_the_teams(self):
        """/v2/me has no teams: a validated project being retried needs the projects_users endpoint."""
        user = self.intra.users["dev-student"]
        ft_ls = next(pu for pu in user["projects_users"] if pu["project"]["slug"] == "42cursus-ft_ls")
        ft_ls.update(RETRY)
        me = self.ft.me(self.ft.exchange_code("code-dev-student"))
        self.assertFalse(any("teams" in pu for pu in me["projects_users"]))
        profile = self.ft.load_profile(me, support.T0)
        self.assertIn("/v2/users/dev-student/projects_users", self.intra.paths())
        self.assertEqual(profile["done"]["42cursus-ft_ls"], 100, "still validated at its old mark")
        self.assertIn("42cursus-ft_ls", profile["in_progress"])
        self.assertIn({"slug": "42cursus-ft_ls", "name": "ft_ls", "date": "2026-04-17", "base_xp": 4200, "mark": 100,
                       "core": "outer"}, profile["history"])
        self.assertNotIn("other-login", str(profile), "nothing about teammates is kept")


# A validated project being retried, as /v2/users/:id/projects_users shows it: the current attempt has no mark
# yet, the validated one is an earlier team.
RETRY = {"occurrence": 1, "final_mark": None, "status": "in_progress", "validated?": None, "marked_at": None,
         "marked": False, "teams": [
             {"id": 1, "final_mark": 100, "validated?": True, "status": "finished",
              "closed_at": "2026-04-17T10:00:00.000Z", "users": [{"login": "dev-student"}, {"login": "other-login"}]},
             {"id": 2, "final_mark": None, "validated?": None, "status": "in_progress", "closed_at": None,
              "users": [{"login": "dev-student"}]}]}


class MappingTest(unittest.TestCase):
    def setUp(self):
        self.catalog = ft_api.Catalog(
            projects=[{"slug": "alpha", "name": "Alpha", "base_xp": 1000, "project_id": 11},
                      {"slug": "beta", "name": "Beta", "base_xp": 2000, "project_id": None}],
            graph_ids={"alpha": 11, "core-one": 22},
            common_core={"core-one": {"name": "Core One", "base_xp": 300}})
        self.user = {"id": 7, "login": "dev-student", "cursus_users": [{"cursus_id": 21, "level": 9.4}],
                     "campus": [{"id": 1, "name": "Paris"}, {"id": 9, "name": "Elsewhere"}],
                     "campus_users": [{"campus_id": 9, "is_primary": False}, {"campus_id": 1, "is_primary": True}]}

    def pu(self, pid, slug, name="X", status="finished", validated=True, mark=100, date="2026-01-02", cursus=(21,),
           parent=None):
        return {"final_mark": mark, "status": status, "validated?": validated, "cursus_ids": list(cursus),
                "project": {"id": pid, "slug": slug, "name": name, "parent_id": parent},
                "marked_at": f"{date}T10:00:00.000Z" if date else None, "updated_at": "2026-03-04T10:00:00.000Z"}

    def profile(self, projects, events=3):
        return ft_api.build_profile(self.user, projects, events, self.catalog, 123.0)

    def test_maps_by_id_then_slug(self):
        p = self.profile([self.pu(11, "alpha-renamed-by-42", mark=110), self.pu(999, "beta", mark=90)])
        self.assertEqual(p["done"], {"alpha": 110, "beta": 90})
        self.assertEqual([h["core"] for h in p["history"]], ["outer", "outer"])

    def test_history_xp_sources(self):
        p = self.profile([self.pu(11, "alpha", date="2026-02-01"), self.pu(22, "core-one", date="2026-01-01"),
                          self.pu(500, "mystery", name="Mystery", date="2026-03-01")])
        self.assertEqual(p["history"], [
            {"slug": "core-one", "name": "Core One", "date": "2026-01-01", "base_xp": 300, "mark": 100, "core": "common"},
            {"slug": "alpha", "name": "Alpha", "date": "2026-02-01", "base_xp": 1000, "mark": 100, "core": "outer"},
            {"slug": "mystery", "name": "Mystery", "date": "2026-03-01", "base_xp": None, "mark": 100, "core": "common"},
        ])
        self.assertEqual(p["done"], {"alpha": 100})

    def test_filters_and_statuses(self):
        p = self.profile([
            self.pu(11, "alpha", cursus=(9,)),                                   # another cursus
            self.pu(22, "core-one", parent=5),                                   # a sub-part
            self.pu(999, "beta", validated=False, mark=40),                      # failed
            self.pu(11, "alpha", status="waiting_for_correction", validated=None, mark=None, date=None),
            self.pu(500, "mystery", status="in_progress", validated=None, mark=None, date=None),  # not in catalog
        ])
        self.assertEqual((p["done"], p["history"]), ({}, []))
        self.assertEqual(p["in_progress"], ["alpha"])

    def test_a_validated_project_being_retried_stays_validated(self):
        retry = dict(self.pu(11, "alpha", status="in_progress", validated=None, mark=None, date=None), **RETRY)
        p = self.profile([retry])
        self.assertEqual((p["done"], p["in_progress"]), ({"alpha": 100}, ["alpha"]))
        self.assertEqual(p["history"], [{"slug": "alpha", "name": "Alpha", "date": "2026-04-17", "base_xp": 1000,
                                         "mark": 100, "core": "outer"}])
        retry["teams"][0]["final_mark"] = 112
        retry["teams"].append({"final_mark": 95, "validated?": True, "updated_at": "2025-01-01T10:00:00.000Z"})
        self.assertEqual(self.profile([retry])["done"], {"alpha": 112}, "the best validated attempt")
        failed = dict(retry, status="finished", final_mark=0, teams=[{"final_mark": 0, "validated?": False}])
        self.assertEqual((self.profile([failed])["done"], self.profile([failed])["history"]), ({}, []))

    def test_date_falls_back_to_updated_at(self):
        self.assertEqual(self.profile([self.pu(11, "alpha", date=None)])["history"][0]["date"], "2026-03-04")

    def test_identity_fields(self):
        p = self.profile([], events=12)
        self.assertEqual({k: p[k] for k in ("id", "login", "campus", "campus_id", "level", "events", "fetched_at")},
                         {"id": 7, "login": "dev-student", "campus": "Paris", "campus_id": 1, "level": 9.4,
                          "events": 12, "fetched_at": 123.0})

    def test_blackhole_month(self):
        self.user["cursus_users"][0]["blackholed_at"] = "2027-05-03T09:00:00.000Z"
        self.assertEqual(self.profile([])["blackhole"], "2027-05")
        self.user["cursus_users"][0]["blackholed_at"] = None
        self.assertIsNone(self.profile([])["blackhole"])

    def test_events_count_past_events_of_gcc_kinds_only(self):
        ev = lambda kind, end: {"kind": kind, "begin_at": end, "end_at": end}
        now = 1_800_000_000.0                                # 2027-01-15
        events = [ev("meet_up", "2026-03-01T10:00:00Z"), ev("conference", "2026-05-01T10:00:00Z"),
                  ev("hackathon", "2026-06-01T10:00:00Z"), ev("meet_up", "2027-02-01T10:00:00Z"),
                  ev("association", "2026-03-01T10:00:00Z"), {"kind": "meet_up", "begin_at": "2026-03-01T10:00:00Z"},
                  {"kind": "meet_up"}]
        self.assertEqual(ft_api.count_events(events, now), 4, "future, uncounted kind and undated are left out")

    def test_fixture_payload_gives_the_dev_student(self):
        """tests/fixtures/ft_user.json (a fake /v2/me) maps to exactly tests/fixtures/dev_student.json."""
        tmp = tempfile.mkdtemp(prefix="42roadmap-test-")
        try:
            catalog = ft_api.Catalog.load(support.make_data_dir(tmp))
        finally:
            shutil.rmtree(tmp)
        user = support.fixture("ft_user.json")
        profile = ft_api.build_profile(user, user["projects_users"], 5, catalog, support.T0)
        expected = support.fixture("dev_student.json")
        self.assertEqual({k: profile[k] for k in expected}, expected)
        self.assertNotIn("email", profile)
        self.assertNotIn("dev-student@example.invalid", str(profile))


class EligibilityTest(unittest.TestCase):
    NOW = support.T0

    def user(self, **entry):
        base = {"cursus_id": 21, "begin_at": "2024-11-04T08:42:00.000Z", "end_at": None}
        return {"alumni?": entry.pop("alumni", False), "cursus_users": [{"cursus_id": 9, "end_at": None}, dict(base, **entry)]}

    def test_active_student(self):
        self.assertTrue(ft_api.is_eligible(self.user(), self.NOW))
        self.assertTrue(ft_api.is_eligible(self.user(end_at="2030-01-01T00:00:00.000Z"), self.NOW))

    def test_former_student(self):
        self.assertFalse(ft_api.is_eligible(self.user(end_at="2025-06-01T00:00:00.000Z"), self.NOW))

    def test_alumni(self):
        self.assertTrue(ft_api.is_eligible(self.user(end_at="2025-06-01T00:00:00.000Z", alumni=True), self.NOW))

    def test_not_started_yet(self):
        self.assertFalse(ft_api.is_eligible(self.user(begin_at="2031-01-01T00:00:00.000Z"), self.NOW))

    def test_no_42cursus(self):
        self.assertFalse(ft_api.is_eligible({"cursus_users": [{"cursus_id": 9, "end_at": None}]}, self.NOW))
        self.assertFalse(ft_api.is_eligible({}, self.NOW))
        nested = {"cursus_users": [{"cursus": {"id": 21}, "end_at": None}]}
        self.assertTrue(ft_api.is_eligible(nested, self.NOW))


class NotifierTest(unittest.TestCase):
    def test_not_configured_only_logs(self):
        gotify = support.FakeGotify()
        with self.assertLogs("server.notify", "ERROR"):
            self.assertFalse(notify.Notifier("", "", opener=gotify).alert("k", "t", "m"))
        self.assertEqual(gotify.sent, [])

    def test_one_alert_per_hour_per_kind(self):
        clock, gotify = support.Clock(), support.FakeGotify()
        n = notify.Notifier("https://gotify.example.test/", "tok", opener=gotify, clock=clock)
        with self.assertLogs("server.notify", "ERROR"):
            self.assertTrue(n.alert("a", "title", "message"))
            self.assertFalse(n.alert("a", "title", "message"))
            self.assertTrue(n.alert("b", "title", "message"))
            clock.advance(3600)
            self.assertTrue(n.alert("a", "title", "message"))
        self.assertEqual(len(gotify.sent), 3)
        self.assertEqual(gotify.sent[0][2], {"title": "title", "message": "message", "priority": 8})

    def test_delivery_failure_is_not_fatal(self):
        def broken(req, timeout=None):
            raise OSError("down")
        with self.assertLogs("server.notify", "WARNING"):
            self.assertFalse(notify.Notifier("https://gotify.example.test", "tok", opener=broken).alert("k", "t", "m"))


if __name__ == "__main__":
    unittest.main()
