"""End-to-end API tests: a real server on a free port, a temp database and a fake 42 API (tests/support.py)."""
import socket
import unittest
import urllib.parse

import support
from server import config

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self' https://api.intra.42.fr")
STATE = {"v": 3, "rncp": "37", "hoursPerWeek": 10, "deadline": "2028-06", "pace_factor": 1.0,
         "rows": [{"slug": "42cursus-ft_ssl_md5", "mark": 125, "bonus": False, "hours": 70, "submitBy": None},
                  {"slug": "42cursus-malloc", "mark": 100, "bonus": True, "hours": 80, "submitBy": "2027-03"}]}
ME_KEYS = {"login", "campus", "level", "blackhole", "done", "in_progress", "history", "events", "fetched_at", "stale", "consents",
           "first_visit", "is_admin", "dev"}


class ServerCase(unittest.TestCase):
    base_url = support.BASE_URL
    dev_login = False
    admins = ("other-student",)

    def setUp(self):
        self.h = support.Harness(self.base_url, self.dev_login, self.admins)
        self.addCleanup(self.h.close)
        self.b = self.h.browser()

    def signed_in(self, login="dev-student", save=False, stats=False):
        browser = self.b if login == "dev-student" else self.h.browser()
        self.assertEqual(browser.login(login).status, 302)
        if save:
            self.assertEqual(browser.save(stats).status, 200)
        return browser


class StaticAndHeadersTest(ServerCase):
    def test_healthz_skips_the_host_check(self):
        r = self.h.browser(host=f"127.0.0.1:{self.h.port}").get("/healthz")
        self.assertEqual((r.status, r.json), (200, {"ok": True}))

    def test_security_headers_everywhere(self):
        for r in (self.b.get("/"), self.b.get("/api/me"), self.b.get("/nope"), self.b.get("/auth/42"),
                  self.b.request("HEAD", "/"), self.h.browser(host="evil.example").get("/")):
            self.assertEqual(r.headers["Content-Security-Policy"], CSP)
            self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(r.headers["Referrer-Policy"], "same-origin")
            self.assertEqual(r.headers["Strict-Transport-Security"], "max-age=31536000")

    def test_static_files(self):
        cases = {"/": "text/html", "/index.html": "text/html", "/privacy": "text/html", "/css/app.css": "text/css",
                 "/js/main.js": "text/javascript", "/js/lib/chart.js": "text/javascript",
                 "/img/logo.svg": "image/svg+xml", "/data/catalog.json": "application/json"}
        for path, ctype in cases.items():
            r = self.b.get(path)
            self.assertEqual(r.status, 200, path)
            self.assertTrue(r.headers["Content-Type"].startswith(ctype), path)
            self.assertEqual(r.headers["Cache-Control"], "no-cache", path)
        self.assertIsInstance(self.b.get("/data/catalog.json").json, list)
        for path in ("/favicon.svg", "/notes.md", "/js/.hidden", "/admin.html"):
            self.assertEqual(self.b.get(path).status, 404, path)

    def test_privacy_page_shows_the_contact(self):
        for path in ("/privacy", "/privacy.html"):
            body = self.b.get(path).raw
            self.assertIn(config.DEFAULT_CONTACT.encode(), body)
            self.assertNotIn(b"{{ROADMAP_CONTACT}}", body)

    def test_no_path_traversal(self):
        for path in ("/data/../config/x.json", "/data/progression/private.json", "/data/%2e%2e/config/x.json",
                     "/data/..%2fconfig/x.json", "/js/../../config/x.json", "/css/..%2f..%2fconfig/x.json",
                     "/data/progression%2fprivate.json", "/data/.json", "/data/catalog.json/", "//config/x.json",
                     "/js/.hidden", "/admin.html", "/web/index.html", "/../config/x.json", "/data/x.py",
                     "/data//catalog.json", "/data/catalog.json%00.json"):
            r = self.b.get(path)
            self.assertEqual(r.status, 404, path)
            self.assertNotIn(b"private-", r.raw, path)

    def test_malformed_requests_get_an_answer(self):
        for raw in (b"GARBAGE\r\n\r\n", b"GET / HTTP/9.9\r\n\r\n", b"GET /" + b"a" * 70000 + b" HTTP/1.1\r\n\r\n",
                    b"GET http://evil.example/ HTTP/1.1\r\nHost: roadmap.example.test\r\n\r\n"):
            with socket.create_connection(("127.0.0.1", self.h.port), timeout=5) as sock:
                sock.sendall(raw)
                answer = b"".join(iter(lambda: sock.recv(65536), b""))
            self.assertIn(b'"error": "bad_request"', answer, raw[:20])

    def test_unknown_routes(self):
        self.assertEqual(self.b.get("/api/nope").json["error"], "not_found")
        self.assertEqual(self.b.request("PUT", "/api/me", {}).status, 405)
        self.assertEqual(self.b.request("POST", "/somewhere", {}).status, 404)


class HostAndCsrfTest(ServerCase):
    def test_host_must_be_the_base_url_host(self):
        for host in ("evil.example", f"127.0.0.1:{self.h.port}", "localhost", ""):
            r = self.h.browser(host=host).get("/api/me")
            self.assertEqual((r.status, r.json["error"]), (403, "forbidden"), host)
        self.assertEqual(self.h.browser(host="roadmap.example.test:443").get("/").status, 200)

    def test_writes_need_the_header_and_our_origin(self):
        b = self.signed_in(save=True)

        def put(**kw):
            return b.request("PUT", "/api/plans/main", {"state": STATE}, **kw)

        self.assertEqual(put(csrf=False).status, 403)
        self.assertEqual(put(headers={"X-Roadmap": "0"}).status, 403)
        for origin in ("https://evil.example", "null", "http://roadmap.example.test", "https://roadmap.example.test.evil"):
            self.assertEqual(put(headers={"Origin": origin}).status, 403, origin)
        self.assertEqual(put(headers={"Origin": "https://roadmap.example.test"}).status, 200)
        self.assertEqual(put().status, 200, "a request without Origin is fine once it carries X-Roadmap")
        self.assertEqual(b.request("POST", "/auth/logout", csrf=False).status, 403)
        self.assertEqual(b.request("DELETE", "/api/me", csrf=False).status, 403)
        self.assertEqual(b.get("/api/me").status, 200, "nothing was logged out or deleted")

    def test_json_body_rules(self):
        b = self.signed_in(save=True)
        r = b.request("PUT", "/api/plans/main", raw_body=b'{"state": {}}', headers={"Content-Type": "text/plain"})
        self.assertEqual(r.status, 400)
        r = b.request("PUT", "/api/plans/main", raw_body=b"{nope", headers={"Content-Type": "application/json"})
        self.assertEqual(r.status, 400)
        r = b.request("PUT", "/api/plans/main", raw_body=b"{}",
                      headers={"Content-Type": "application/json", "Content-Length": str(config.MAX_BODY_BYTES + 1)})
        self.assertEqual((r.status, r.json["message"]), (400, "request body too large"))


class LoginTest(ServerCase):
    def test_login_needs_the_read_consent(self):
        for path in ("/auth/42", "/auth/42?read_consent=0", "/auth/42?read_consent=yes"):
            r = self.b.get(path, headers={"Sec-Fetch-Site": "same-origin"})
            self.assertEqual(r.status, 400)
            self.assertIsNone(r.cookie("rm_oauth"))
            self.assertNotIn("Location", r.headers)
        self.assertEqual(self.h.intra.requests, [])

    def test_login_must_start_on_the_landing_page(self):
        """A login link posted on another site (or pasted in the address bar) can't skip the consent box."""
        refused = ({"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}, {"Sec-Fetch-Site": "none"},
                   {"Sec-Fetch-Site": "cross-site", "Referer": "https://roadmap.example.test/"},
                   {}, {"Referer": "https://evil.example/post"}, {"Referer": "https://roadmap.example.test.evil/"},
                   {"Referer": "http://roadmap.example.test/"})
        for headers in refused:
            r = self.b.start_login(headers=headers)
            self.assertEqual(r.status, 400, headers)
            self.assertIn(b"Consent needed", r.raw)
            self.assertIn(b'href="/"', r.raw, "the page links back to the landing page")
            self.assertIsNone(r.cookie("rm_oauth"))
            self.assertNotIn("Location", r.headers)
        self.assertEqual(self.h.intra.requests, [])
        r = self.b.start_login(headers={"Referer": "https://roadmap.example.test/"})
        self.assertEqual(r.status, 302, "a browser without Sec-Fetch-Site sends our own Referer")
        self.assertTrue(r.headers["Location"].startswith("https://api.intra.42.fr/oauth/authorize?"))

    def test_login_redirects_to_42_with_a_state_cookie(self):
        r = self.b.start_login("/")
        self.assertEqual(r.status, 302)
        url = urllib.parse.urlsplit(r.headers["Location"])
        query = urllib.parse.parse_qs(url.query)
        self.assertEqual((url.netloc, url.path), ("api.intra.42.fr", "/oauth/authorize"))
        self.assertEqual(query["redirect_uri"], ["https://roadmap.example.test/auth/callback"])
        self.assertEqual((query["scope"], query["response_type"]), (["public"], ["code"]))
        self.assertGreaterEqual(len(query["state"][0]), 43)
        cookie = r.cookie("rm_oauth")
        for flag in ("HttpOnly", "SameSite=Lax", "Secure", "Max-Age=600", "Path=/auth"):
            self.assertIn(flag, cookie)

    def test_full_login_sets_a_session(self):
        r = self.b.login(next_path="/#plan")
        self.assertEqual((r.status, r.headers["Location"]), (302, "/#plan"))
        cookie = r.cookie("rm_session")
        for flag in ("HttpOnly", "SameSite=Lax", "Secure", "Path=/", f"Max-Age={30 * 24 * 3600}"):
            self.assertIn(flag, cookie)
        self.assertIn("Max-Age=0", r.cookie("rm_oauth"), "the OAuth cookie is single use")
        self.assertEqual(self.b.get("/api/me").status, 200)
        consents = self.h.store.consents(self.h.uid())
        self.assertEqual([(c["kind"], c["policy_version"]) for c in consents], [("read", config.POLICY_VERSION)])

    def test_state_mismatch(self):
        self.b.start_login()
        r = self.b.get("/auth/callback?code=code-dev-student&state=forged")
        self.assertEqual(r.status, 400)
        self.assertIsNone(r.cookie("rm_session"))
        self.assertNotIn("/oauth/token", self.h.intra.paths())

    def test_callback_without_the_cookie(self):
        start = self.b.start_login()
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(start.headers["Location"]).query)["state"][0]
        r = self.h.browser().get(f"/auth/callback?code=code-dev-student&state={state}")
        self.assertEqual(r.status, 400)
        self.assertNotIn("/oauth/token", self.h.intra.paths())

    def test_state_expires_after_ten_minutes(self):
        start = self.b.start_login()
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(start.headers["Location"]).query)["state"][0]
        self.h.clock.advance(601)
        self.assertEqual(self.b.get(f"/auth/callback?code=code-dev-student&state={state}").status, 400)

    def test_login_cancelled_on_42(self):
        self.b.start_login()
        r = self.b.get("/auth/callback?error=access_denied&state=x")
        self.assertEqual(r.status, 400)
        self.assertIn(b"Login cancelled", r.raw)
        self.assertIn(b"/css/app.css", r.raw)
        self.assertEqual(self.h.intra.requests, [])

    def test_next_must_be_a_local_path(self):
        for bad in ("//evil.example/x", "/\\evil.example", "https://evil.example", "evil", "/a\r\nSet-Cookie: x=1",
                    "/\\/evil.example", " /x", "/a b", "/a\n"):
            self.b.cookies.clear()
            self.assertEqual(self.b.login(next_path=bad).headers["Location"], "/", repr(bad))
        self.b.cookies.clear()
        self.assertEqual(self.b.login(next_path="/settings?tab=data").headers["Location"], "/settings?tab=data")

    def test_cursus_check(self):
        user = self.h.intra.users["dev-student"]
        user["cursus_users"][1]["end_at"] = "2025-06-01T00:00:00.000Z"
        r = self.b.login()
        self.assertEqual(r.status, 403)
        self.assertIn(b"42cursus", r.raw)
        self.assertIsNone(r.cookie("rm_session"))
        self.assertEqual(self.h.store.consents(self.h.uid()), [], "nothing is kept about a refused student")
        self.assertEqual(self.h.intra.paths(), ["/oauth/token", "/v2/me"])
        user["alumni?"] = True
        self.assertEqual(self.b.login().status, 302)
        user["alumni?"] = False
        user["cursus_users"] = user["cursus_users"][:1]              # piscine only
        self.b.cookies.clear()
        self.assertEqual(self.b.login().status, 403)

    def test_invalid_client_shows_temporarily_unavailable(self):
        self.h.intra.token_error = "invalid_client"
        for _ in range(2):
            with self.assertLogs("server.notify", "ERROR"):
                r = self.b.login()
            self.assertEqual(r.status, 503)
            self.assertIn(b"temporarily unavailable", r.raw)
        self.assertEqual(len(self.h.gotify.sent), 1, "one alert per hour")

    def test_42_down(self):
        self.h.intra.unreachable = True
        self.assertEqual(self.b.login().status, 503)

    def test_logout(self):
        self.signed_in()
        r = self.b.request("POST", "/auth/logout")
        self.assertEqual(r.status, 200)
        self.assertIn("Max-Age=0", r.cookie("rm_session"))
        self.assertEqual(self.b.get("/api/me").json["error"], "not_signed_in")
        self.assertIsNone(self.h.app.memory.get(self.h.uid()), "memory data goes with the session")

    def test_dev_login_is_off(self):
        self.assertEqual(self.b.get("/auth/dev").status, 404)


class MeTest(ServerCase):
    def test_not_signed_in(self):
        r = self.b.get("/api/me")
        self.assertEqual((r.status, r.json["error"]), (401, "not_signed_in"))
        self.b.cookies["rm_session"] = "forged.value"
        self.assertEqual(self.b.get("/api/me").status, 401)

    def test_me_for_a_student_who_does_not_save(self):
        self.signed_in()
        me = self.b.get("/api/me").json
        self.assertEqual(set(me), ME_KEYS)
        expected = support.fixture("dev_student.json")
        self.assertEqual({k: me[k] for k in expected}, expected)
        self.assertEqual(me["consents"], {"save": False, "stats": False})
        self.assertEqual((me["stale"], me["first_visit"], me["is_admin"], me["dev"]), (False, True, False, False))
        self.assertEqual(me["fetched_at"], "2027-01-15T08:00:00Z")
        self.assertEqual((self.h.rows("users"), self.h.rows("intra_cache")), (0, 0))

    def test_reauth_when_memory_data_is_gone(self):
        self.signed_in()
        self.h.app.memory.pop(self.h.uid())          # what a restart does
        r = self.b.get("/api/me")
        self.assertEqual((r.status, r.json["error"]), (401, "reauth"))

    def test_first_visit_follows_saved_plans(self):
        self.signed_in(save=True)
        self.assertTrue(self.b.get("/api/me").json["first_visit"])
        self.b.request("PUT", "/api/plans/main", {"state": STATE})
        me = self.b.get("/api/me").json
        self.assertEqual((me["first_visit"], me["consents"]), (False, {"save": True, "stats": False}))

    def test_cache_first_login(self):
        self.signed_in(save=True)
        self.b.request("POST", "/auth/logout")
        self.h.intra.requests.clear()
        self.signed_in()
        self.assertEqual(self.h.intra.paths(), ["/oauth/token", "/v2/me"], "fresh copy: no other call to 42")
        self.h.intra.requests.clear()
        self.h.clock.advance(config.FRESH_FOR + 1)
        self.signed_in()
        self.assertIn("/v2/users/dev-student/events", self.h.intra.paths(), "stale copy: re-read")
        self.assertFalse(self.b.get("/api/me").json["stale"])

    def test_tokens_are_never_stored(self):
        self.signed_in(save=True, stats=True)
        self.b.request("PUT", "/api/plans/main", {"state": STATE})
        raw = self.h.raw_db_bytes()
        for secret in (b"user-dev-student", b"app-1", b"test-secret", b"code-dev-student"):
            self.assertNotIn(secret, raw)


class RefreshTest(ServerCase):
    def test_stale_then_refresh_then_cooldown(self):
        self.signed_in(save=True)
        self.h.clock.advance(config.FRESH_FOR + 1)
        self.assertTrue(self.b.get("/api/me").json["stale"])
        self.h.intra.users["dev-student"]["cursus_users"][1]["level"] = 9.61
        self.h.intra.events = 6
        self.h.intra.requests.clear()
        r = self.b.request("POST", "/api/me/refresh")
        self.assertEqual(r.status, 200)
        self.assertEqual((r.json["stale"], r.json["level"], r.json["events"]), (False, 9.61, 6))
        self.assertIn("/v2/users/dev-student", self.h.intra.paths())
        self.assertNotIn("/v2/me", self.h.intra.paths(), "refresh uses the app token, not a user token")
        self.assertEqual(self.b.get("/api/me").json["level"], 9.61, "the saved copy was updated")
        r = self.b.request("POST", "/api/me/refresh")
        self.assertEqual((r.status, r.json["error"]), (429, "cooldown"))
        self.assertEqual(r.headers["Retry-After"], "61")
        self.h.clock.advance(config.REFRESH_COOLDOWN)
        self.assertEqual(self.b.request("POST", "/api/me/refresh").status, 200)

    def test_refresh_without_saving_updates_memory(self):
        self.signed_in()
        self.h.intra.events = 9
        self.assertEqual(self.b.request("POST", "/api/me/refresh").json["events"], 9)
        self.assertEqual(self.b.get("/api/me").json["events"], 9)
        self.assertEqual(self.h.rows("intra_cache"), 0)

    def test_refresh_when_42_fails(self):
        self.signed_in()
        self.h.intra.unreachable = True
        r = self.b.request("POST", "/api/me/refresh")
        self.assertEqual((r.status, r.json["error"]), (503, "unavailable"))

    def test_refresh_refuses_a_login_now_owned_by_someone_else(self):
        self.signed_in()
        self.h.intra.users["dev-student"]["id"] = 123
        self.assertEqual(self.b.request("POST", "/api/me/refresh").json["error"], "reauth")

    def test_refresh_needs_a_session(self):
        self.assertEqual(self.b.request("POST", "/api/me/refresh").status, 401)


class PlansTest(ServerCase):
    def test_plans_need_the_save_consent(self):
        self.signed_in()
        for method, path in (("GET", "/api/plans"), ("GET", "/api/plans/main"), ("PUT", "/api/plans/main"),
                             ("DELETE", "/api/plans/main"), ("GET", "/api/plans/main/revisions"),
                             ("GET", "/api/revisions/1")):
            r = self.b.request(method, path, {"state": STATE} if method == "PUT" else None)
            self.assertEqual((r.status, r.json["error"]), (403, "consent_required"), path)

    def test_crud_and_revisions(self):
        self.signed_in(save=True)
        self.assertEqual(self.b.get("/api/plans/main").status, 404)
        r = self.b.request("PUT", "/api/plans/main", {"state": STATE})
        self.assertEqual(r.status, 200)
        self.assertEqual(set(r.json), {"name", "updated_at", "revision"})
        self.assertIsNotNone(r.json["revision"], "the first save starts the history")
        got = self.b.get("/api/plans/main").json
        self.assertEqual((got["name"], got["state"]), ("main", STATE))

        second = dict(STATE, hoursPerWeek=12)
        self.assertIsNone(self.b.request("PUT", "/api/plans/main", {"state": second}).json["revision"])
        self.assertEqual(self.b.get("/api/plans/main").json["state"]["hoursPerWeek"], 12)
        self.assertIsNotNone(self.b.request("PUT", "/api/plans/main?snapshot=1", {"state": second}).json["revision"])
        self.h.clock.advance(config.REVISION_EVERY)
        third = dict(STATE, hoursPerWeek=14)
        self.assertIsNotNone(self.b.request("PUT", "/api/plans/main", {"state": third}).json["revision"],
                             "10 minutes later a revision is due")
        self.assertEqual(self.b.request("POST", "/api/plans/main", {"state": third}).status, 405)

        revisions = self.b.get("/api/plans/main/revisions").json
        self.assertEqual(len(revisions), 3)
        self.assertEqual(set(revisions[0]), {"id", "saved_at", "summary"})
        oldest = self.b.get(f"/api/revisions/{revisions[-1]['id']}").json
        self.assertEqual((oldest["plan"], oldest["state"]), ("main", STATE))
        self.assertEqual(set(oldest), {"id", "plan", "saved_at", "state"})

        self.b.request("PUT", "/api/plans/what-if%2012h", {"state": STATE})
        plans = self.b.get("/api/plans").json
        self.assertEqual([p["name"] for p in plans], ["main", "what-if 12h"])
        self.assertEqual(plans[0]["revisions"], 3)
        self.assertEqual(plans[0]["summary"], "2 projects · 14 h/wk · deadline 2028-06")

        self.assertEqual(self.b.request("DELETE", "/api/plans/main").json, {"deleted": True})
        self.assertEqual(self.b.get("/api/plans/main").status, 404)
        self.assertEqual(self.b.get("/api/plans/main/revisions").json, [])
        self.assertEqual(self.b.get(f"/api/revisions/{revisions[0]['id']}").status, 404)
        self.assertEqual(self.h.rows("revisions"), 1, "only what-if 12h's first revision is left")

    def test_validation(self):
        self.signed_in(save=True)
        for path in ("/api/plans/bad%2Fname", "/api/plans/%3Cx%3E", "/api/plans/" + "a" * 61, "/api/plans/%00",
                     "/api/plans/main%0A", "/api/plans/..", "/api/plans/.%20.", "/api/plans/%20"):
            self.assertEqual(self.b.request("PUT", path, {"state": STATE}).status, 400, path)
        for body in ({"nope": 1}, {"state": [1]}, {"state": "x"}):
            self.assertEqual(self.b.request("PUT", "/api/plans/main", body).status, 400, body)
        big = {"state": {"blob": "x" * config.MAX_STATE_BYTES}}
        self.assertEqual(self.b.request("PUT", "/api/plans/main", big).status, 400)
        self.assertEqual(self.b.get("/api/revisions/abc").status, 404)

    def test_owner_isolation(self):
        self.signed_in(save=True)
        rev = self.b.request("PUT", "/api/plans/main?snapshot=1", {"state": STATE}).json["revision"]
        other = self.signed_in("other-student", save=True)
        self.assertEqual(other.get(f"/api/revisions/{rev}").status, 404)
        self.assertEqual(other.get("/api/plans/main").status, 404)
        self.assertEqual(other.get("/api/plans").json, [])
        self.assertEqual(other.get("/api/plans/main/revisions").json, [])
        self.assertEqual(other.request("DELETE", "/api/plans/main").json, {"deleted": False})
        other.request("PUT", "/api/plans/main", {"state": {"rows": []}})
        self.assertEqual(self.b.get("/api/plans/main").json["state"], STATE)
        self.assertEqual(self.b.get(f"/api/revisions/{rev}").status, 200)


class ConsentTest(ServerCase):
    def test_consent_rules(self):
        self.signed_in()
        for body in ({"save": False, "stats": True}, {"save": "yes", "stats": False}, {"save": True}, {}):
            r = self.b.request("PUT", "/api/consent", body)
            self.assertEqual((r.status, r.json["error"]), (400, "bad_request"), body)
        self.assertEqual(self.h.rows("consents", "WHERE kind != 'read'"), 0)

    def test_saving_moves_memory_data_to_the_database(self):
        self.signed_in()
        r = self.b.save(stats=True)
        self.assertEqual(r.json, {"consents": {"save": True, "stats": True}})
        self.assertEqual((self.h.rows("users"), self.h.rows("intra_cache")), (1, 1))
        self.assertIsNone(self.h.app.memory.get(self.h.uid()))
        kinds = [(c["kind"], c["granted"]) for c in self.h.store.consents(self.h.uid())]
        self.assertEqual(kinds, [("read", True), ("save", True), ("stats", True)])

    def test_saving_after_a_restart_needs_a_new_login(self):
        self.signed_in()
        self.h.app.memory.pop(self.h.uid())
        self.assertEqual(self.b.save().json["error"], "reauth")

    def test_withdrawing_save_deletes_everything_but_the_proof(self):
        self.signed_in(save=True, stats=True)
        self.b.request("PUT", "/api/plans/main?snapshot=1", {"state": STATE})
        self.b.request("PUT", "/api/plans/other", {"state": STATE})
        self.assertEqual(self.h.rows("stats_snapshots"), 1)
        r = self.b.request("PUT", "/api/consent", {"save": False, "stats": False})
        self.assertEqual(r.json, {"consents": {"save": False, "stats": False}})
        for table in ("users", "intra_cache", "plans", "revisions", "stats_snapshots"):
            self.assertEqual(self.h.rows(table), 0, table)
        self.assertEqual(self.h.rows("consents"), 5)
        me = self.b.get("/api/me").json
        self.assertEqual((me["consents"], me["level"], me["first_visit"]), ({"save": False, "stats": False}, 9.4, True))
        self.assertEqual(self.b.get("/api/plans").json["error"], "consent_required")

    def test_withdrawing_stats_keeps_the_plans(self):
        self.signed_in(save=True, stats=True)
        self.b.request("PUT", "/api/plans/main", {"state": STATE})
        snapshot = self.h.store.get_stats(self.h.keys.stats_key(900042))
        self.assertEqual(snapshot["title"], "37")
        self.assertEqual(snapshot["planned"], [["42cursus-ft_ssl_md5", 125], ["42cursus-malloc", 100]])
        self.b.save(stats=False)
        self.assertEqual(self.h.rows("stats_snapshots"), 0)
        self.assertEqual(self.h.rows("plans"), 1)
        self.b.request("PUT", "/api/plans/main", {"state": STATE})
        self.assertEqual(self.h.rows("stats_snapshots"), 0, "no snapshot without the statistics consent")

    def test_statistics_follow_the_main_plan(self):
        def snapshot():
            return self.h.store.get_stats(self.h.keys.stats_key(900042))

        self.signed_in(save=True)
        self.b.request("PUT", "/api/plans/main", {"state": STATE})
        self.assertIsNone(snapshot())
        self.b.save(stats=True)
        self.assertEqual(snapshot()["title"], "37", "opting in counts the saved plan at once")
        what_if = {"rncp": "14", "rows": [{"slug": "42cursus-malloc", "mark": 110}]}
        self.b.request("PUT", "/api/plans/what-if", {"state": what_if})
        self.assertEqual(snapshot()["title"], "37", "saving another plan leaves the main plan's snapshot")
        self.b.request("DELETE", "/api/plans/main")
        self.assertEqual((snapshot()["title"], snapshot()["planned"]), ("14", [["42cursus-malloc", 110]]),
                         "without a main plan, the latest saved one counts")
        self.b.request("DELETE", "/api/plans/what-if")
        self.assertIsNone(snapshot(), "no plan left: nothing to count")

    def test_a_save_under_way_cannot_undo_a_withdrawal(self):
        self.signed_in(save=True, stats=True)
        self.b.request("PUT", "/api/plans/main", {"state": STATE})
        self.assertEqual(self.h.rows("stats_snapshots"), 1)
        # the plan save read stats_consent = 1, then the withdrawal ran, then the save reaches its snapshot
        self.b.save(stats=False)
        self.h.app.sync_stats(self.h.uid())
        self.assertEqual(self.h.rows("stats_snapshots"), 0)
        self.b.request("PUT", "/api/consent", {"save": False, "stats": False})
        self.h.app.sync_stats(self.h.uid())
        self.assertEqual(self.h.rows("stats_snapshots"), 0)

    def test_encryption_at_rest(self):
        self.signed_in(save=True, stats=True)
        self.b.request("PUT", "/api/plans/main?snapshot=1", {"state": STATE})
        raw = self.h.raw_db_bytes()
        self.assertGreater(len(raw), 0)
        for plain in (b"dev-student", b"42cursus-ft_ssl_md5", b"42cursus-ft_ls", b"42cursus-malloc", b"Paris",
                      b"Libft", b"dev-student@example.invalid", b"Dev Student", b"900042", b"hoursPerWeek"):
            self.assertNotIn(plain, raw, plain)


class ExportAndDeleteTest(ServerCase):
    def test_export(self):
        self.signed_in(save=True, stats=True)
        self.b.request("PUT", "/api/plans/main?snapshot=1", {"state": STATE})
        r = self.b.get("/api/export")
        self.assertEqual(r.status, 200)
        self.assertEqual(r.headers["Content-Disposition"], 'attachment; filename="42roadmap-export.json"')
        data = r.json
        self.assertEqual(data["account"]["login"], "dev-student")
        self.assertEqual([c["kind"] for c in data["consents"]], ["read", "save", "stats"])
        self.assertEqual(data["intra_data"]["done"], {"42cursus-ft_ls": 100, "42cursus-ft_select": 104})
        self.assertEqual(data["plans"][0]["state"], STATE)
        self.assertEqual(len(data["plans"][0]["revisions"]), 1)
        self.assertEqual(data["stats_snapshot"]["title"], "37")
        self.assertEqual(data["policy_version"], config.POLICY_VERSION)
        self.assertNotIn(b"example.invalid", r.raw, "no email was ever kept")

    def test_export_without_saving(self):
        self.signed_in()
        data = self.b.get("/api/export").json
        self.assertIsNone(data["account"])
        self.assertEqual(data["plans"], [])
        self.assertEqual(data["intra_data"]["login"], "dev-student")
        self.assertEqual([c["kind"] for c in data["consents"]], ["read"])

    def test_delete_everything(self):
        self.signed_in(save=True, stats=True)
        self.b.request("PUT", "/api/plans/main?snapshot=1", {"state": STATE})
        other = self.signed_in("other-student", save=True)
        r = self.b.request("DELETE", "/api/me")
        self.assertEqual((r.status, r.json), (200, {"deleted": True}))
        self.assertIn("Max-Age=0", r.cookie("rm_session"))
        uid = self.h.uid()
        for table in ("users", "consents", "intra_cache", "plans"):
            self.assertEqual(self.h.rows(table, "WHERE uid = ?", (uid,)), 0, table)
        self.assertEqual((self.h.rows("revisions"), self.h.rows("stats_snapshots")), (0, 0))
        self.assertEqual(self.h.rows("users"), 1, "other students are untouched")
        self.assertEqual(self.b.get("/api/me").json["error"], "not_signed_in")
        self.assertEqual(other.get("/api/me").status, 200)


class AdminTest(ServerCase):
    def test_admin_is_404_for_everyone_else(self):
        for b in (self.h.browser(), self.signed_in()):
            self.assertEqual(b.get("/admin").status, 404)
            r = b.get("/api/admin/stats")
            self.assertEqual((r.status, r.json["error"]), (404, "not_found"))
        self.assertFalse(self.b.get("/api/me").json["is_admin"])

    def test_admin_sees_aggregates_only(self):
        self.signed_in(save=True, stats=True)
        self.b.request("PUT", "/api/plans/main", {"state": STATE})
        admin = self.signed_in("other-student", save=True)
        self.assertTrue(admin.get("/api/me").json["is_admin"])
        page = admin.get("/admin")
        self.assertEqual((page.status, page.headers["Cache-Control"]), (200, "no-store"))
        r = admin.get("/api/admin/stats")
        self.assertEqual(r.status, 200)
        data = r.json
        self.assertEqual((data["users_saving"], data["stats_opt_ins"]), (2, 1))
        rncp7 = next(t for t in data["titles"] if t["id"] == "37")
        self.assertEqual((rncp7["opt_ins"], rncp7["median_level"]), (1, 9.4))
        self.assertEqual({p["slug"] for p in rncp7["top_projects"]}, {"42cursus-ft_ssl_md5", "42cursus-malloc"})
        self.assertNotIn(b"dev-student", r.raw)


class DevLoginTest(ServerCase):
    base_url = support.DEV_BASE_URL
    dev_login = True
    admins = ()

    def test_dev_login(self):
        r = self.b.get("/auth/dev")
        self.assertEqual((r.status, r.headers["Location"]), (302, "/"))
        self.assertNotIn("Secure", r.cookie("rm_session"))
        me = self.b.get("/api/me").json
        expected = support.fixture("dev_student.json")
        self.assertEqual({k: me[k] for k in expected}, expected)
        self.assertTrue(me["dev"])
        self.assertEqual(self.h.intra.requests, [], "the dev login never calls 42")

    def test_dev_login_as_another_fake_student(self):
        self.b.get("/auth/dev?login=second-dev&next=/settings")
        self.assertEqual(self.b.get("/api/me").json["login"], "second-dev")
        self.assertEqual(self.h.browser().get("/auth/dev?login=Bad%20Login").status, 400)

    def test_local_hosts_and_origins(self):
        b = self.h.browser(host=f"127.0.0.1:{self.h.port}")
        self.assertEqual(b.get("/auth/dev").status, 302)
        b.save()
        r = b.request("PUT", "/api/plans/main", {"state": STATE}, headers={"Origin": "http://127.0.0.1:4242"})
        self.assertEqual(r.status, 200)
        r = b.request("PUT", "/api/plans/main", {"state": STATE}, headers={"Origin": "http://localhost:5173"})
        self.assertEqual(r.status, 403)
        self.assertEqual(self.h.browser(host="evil.example").get("/auth/dev").status, 403)

    def test_dev_refresh_reloads_the_fixture(self):
        self.b.get("/auth/dev")
        r = self.b.request("POST", "/api/me/refresh")
        self.assertEqual((r.status, r.json["level"]), (200, 9.4))
        self.assertEqual(self.h.intra.requests, [])

    def test_no_hsts_over_plain_http(self):
        r = self.b.get("/")
        self.assertEqual(r.headers["Content-Security-Policy"], CSP)
        self.assertNotIn("Strict-Transport-Security", r.headers)


if __name__ == "__main__":
    unittest.main()
