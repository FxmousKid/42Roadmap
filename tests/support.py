"""Shared test helpers: a fake api.intra.42.fr, a fake clock, and a real server on a throwaway database.

Nothing here touches the network: the 42 client gets FakeIntra as its urllib opener.
"""
import copy
import email.message
import http.client
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import urllib.error
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from server import app as web  # noqa: E402
from server import config, crypto, ft_api, notify, storage  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures")
T0 = 1_800_000_000.0          # 2027-01-15, after every date in the fixtures
BASE_URL = "https://roadmap.example.test"
DEV_BASE_URL = "http://localhost:4242"


def fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return json.load(f)


def other_student():
    """A second fake 42 user, for owner-isolation tests."""
    user = fixture("ft_user.json")
    user.update(id=900043, login="other-student", email="other-student@example.invalid",
                first_name="Other", last_name="Student", displayname="Other Student", usual_full_name="Other Student")
    return user


class Clock:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


# ---------------------------------------------------------------- fake 42 API

def make_headers(values):
    msg = email.message.Message()
    for name, value in (values or {}).items():
        msg[name] = str(value)
    return msg


class FakeResponse:
    def __init__(self, status, body, headers):
        self.status, self._body, self.headers = status, body, make_headers(headers)

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeIntra:
    """Stands in for api.intra.42.fr behind urllib's opener interface and records every request.

    Codes are "code-<login>"; user tokens "user-<login>"; app tokens "app-<n>".
    """

    def __init__(self):
        self.users = {}
        self.requests = []          # (method, path, query, headers)
        self.events = 5
        self.token_error = None     # e.g. "invalid_client"
        self.me_has_projects = True
        self.failures = {}          # path -> [(status, body dict, headers)] served before the normal answer
        self.app_tokens = 0
        self.unreachable = False

    def add(self, user):
        self.users[user["login"]] = user

    def fail(self, path, status, body=None, headers=None, times=1):
        self.failures.setdefault(path, []).extend([(status, body or {}, headers or {})] * times)

    def paths(self):
        return [p for _, p, _, _ in self.requests]

    def __call__(self, req, timeout=None):
        url = urllib.parse.urlsplit(req.full_url)
        query = dict(urllib.parse.parse_qsl(url.query))
        self.requests.append((req.get_method(), url.path, query, dict(req.header_items())))
        if self.unreachable:
            raise urllib.error.URLError("no route to host")
        if self.failures.get(url.path):
            status, body, headers = self.failures[url.path].pop(0)
            return self._reply(req, status, body, headers)
        if url.path == "/oauth/token":
            return self._token(req)
        return self._api(req, url.path, query)

    def _reply(self, req, status, body, headers=None):
        raw = json.dumps(body).encode()
        hdrs = dict({"Content-Type": "application/json"}, **(headers or {}))
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "error", make_headers(hdrs), io.BytesIO(raw))
        return FakeResponse(status, raw, hdrs)

    def _token(self, req):
        form = dict(urllib.parse.parse_qsl(req.data.decode()))
        if self.token_error:
            return self._reply(req, 401, {"error": self.token_error, "error_description": "rejected"})
        if form.get("grant_type") == "client_credentials":
            self.app_tokens += 1
            return self._reply(req, 200, {"access_token": f"app-{self.app_tokens}", "token_type": "bearer",
                                          "expires_in": 7200, "scope": "public"})
        login = form.get("code", "").removeprefix("code-")
        if form.get("grant_type") != "authorization_code" or login not in self.users:
            return self._reply(req, 400, {"error": "invalid_grant"})
        return self._reply(req, 200, {"access_token": f"user-{login}", "token_type": "bearer", "expires_in": 7200})

    def _api(self, req, path, query):
        token = (req.get_header("Authorization") or "").removeprefix("Bearer ")
        if path == "/v2/me":
            user = self.users.get(token.removeprefix("user-")) if token.startswith("user-") else None
            if user is None:
                return self._reply(req, 401, {"error": "invalid_token"})
            user = copy.deepcopy(user)
            if not self.me_has_projects:
                user.pop("projects_users")
            for pu in user.get("projects_users", []):
                pu.pop("teams", None)            # like 42: /v2/me lists projects without their teams
            return self._reply(req, 200, user)
        if not token.startswith("app-"):
            return self._reply(req, 401, {"error": "invalid_token"})
        parts = path.split("/")          # ["", "v2", "users", login, ...]
        user = self.users.get(parts[3]) if len(parts) > 3 and parts[2] == "users" else None
        if user is None:
            return self._reply(req, 404, {})
        if len(parts) == 4:
            return self._reply(req, 200, user)
        if parts[4] == "projects_users":
            per_page, page = int(query.get("per_page", 30)), int(query.get("page", 1))
            items = user["projects_users"]
            return self._reply(req, 200, items[(page - 1) * per_page: page * per_page], {"X-Total": len(items)})
        if parts[4] == "events":       # self.events past meet-ups, plus one future and one uncounted kind
            items = [{"kind": "meet_up", "begin_at": "2026-01-10T18:00:00.000Z", "end_at": "2026-01-10T20:00:00.000Z"}
                     for _ in range(self.events)]
            items += [{"kind": "meet_up", "begin_at": "2099-01-01T18:00:00.000Z", "end_at": "2099-01-01T20:00:00.000Z"},
                      {"kind": "association", "begin_at": "2026-01-10T18:00:00.000Z", "end_at": "2026-01-10T20:00:00.000Z"}]
            per_page, page = int(query.get("per_page", 30)), int(query.get("page", 1))
            return self._reply(req, 200, items[(page - 1) * per_page: page * per_page], {"X-Total": len(items)})
        return self._reply(req, 404, {})


class FakeGotify:
    def __init__(self):
        self.sent = []

    def __call__(self, req, timeout=None):
        self.sent.append((req.full_url, dict(req.header_items()), json.loads(req.data)))
        return FakeResponse(200, b"{}", {})


# ---------------------------------------------------------------- test data and web roots

def make_data_dir(root):
    """data/ with the real generic files, a Common Core table matching the fixtures, and private decoys."""
    data = os.path.join(root, "data")
    os.makedirs(os.path.join(data, "progression"))
    for name in ("catalog.json", "graph_ids.json", "rncp.json", "level_model.json"):
        shutil.copy(os.path.join(ROOT, "data", name), data)
    common = {h["slug"]: {"name": h["name"], "base_xp": h["base_xp"]}
              for h in fixture("dev_student.json")["history"] if h["core"] == "common" and h["base_xp"] is not None}
    with open(os.path.join(data, "common_core.json"), "w") as f:
        json.dump(common, f)
    with open(os.path.join(data, "progression", "private.json"), "w") as f:
        json.dump({"decoy": "private-progression"}, f)
    os.makedirs(os.path.join(root, "config"))
    with open(os.path.join(root, "config", "x.json"), "w") as f:
        json.dump({"decoy": "private-config"}, f)
    return data


def make_web_dir(root):
    web_dir = os.path.join(root, "web")
    files = {"index.html": "<!DOCTYPE html><title>42Roadmap</title>",
             "privacy.html": "<!DOCTYPE html><h1>Privacy</h1><p>Contact: {{ROADMAP_CONTACT}}</p>",
             "admin.html": "<!DOCTYPE html><h1>Admin</h1>", "css/app.css": "body{margin:0}",
             "js/main.js": "export const ok = true;\n", "js/lib/chart.js": "export {};\n",
             "img/logo.svg": "<svg xmlns='http://www.w3.org/2000/svg'/>", "js/.hidden": "private-hidden",
             "notes.md": "private-notes"}
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(web_dir, rel)), exist_ok=True)
        with open(os.path.join(web_dir, rel), "w") as f:
            f.write(text)
    return web_dir


# ---------------------------------------------------------------- a running server

class Result:
    def __init__(self, status, headers, raw):
        self.status, self.headers, self.raw = status, headers, raw

    @property
    def json(self):
        return json.loads(self.raw)

    def cookie(self, name):
        """The Set-Cookie header for `name`, or None."""
        return next((c for c in self.headers.get_all("Set-Cookie") or [] if c.startswith(name + "=")), None)


class Browser:
    """An HTTP client that keeps cookies, sends the site's Host and adds X-Roadmap to writes."""

    def __init__(self, harness, host=None):
        self.harness = harness
        self.host = urllib.parse.urlsplit(harness.cfg.base_url).netloc if host is None else host
        self.cookies = {}

    def request(self, method, path, body=None, headers=None, csrf=True, raw_body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.harness.port, timeout=10)
        hdrs = {"Host": self.host}
        if self.cookies:
            hdrs["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        data = raw_body
        if body is not None:
            data = json.dumps(body).encode()
            hdrs["Content-Type"] = "application/json"
        if csrf and method != "GET":
            hdrs["X-Roadmap"] = "1"
        hdrs.update(headers or {})
        conn.request(method, path, body=data, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        for header in resp.headers.get_all("Set-Cookie") or []:
            name, _, rest = header.partition("=")
            value = rest.split(";")[0]
            if "Max-Age=0" in header:
                self.cookies.pop(name, None)
            else:
                self.cookies[name] = value
        return Result(resp.status, resp.headers, raw)

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def start_login(self, next_path="/", headers=None):
        """GET /auth/42 as the landing page's button does it: a same-origin navigation."""
        return self.get("/auth/42?read_consent=1&next=" + urllib.parse.quote(next_path, safe=""),
                        headers={"Sec-Fetch-Site": "same-origin"} if headers is None else headers)

    def login(self, login="dev-student", next_path="/"):
        """The whole OAuth round trip against FakeIntra. Returns the callback's response."""
        start = self.start_login(next_path)
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(start.headers["Location"]).query)["state"][0]
        return self.get(f"/auth/callback?code=code-{login}&state={urllib.parse.quote(state)}")

    def save(self, stats=False):
        return self.request("PUT", "/api/consent", {"save": True, "stats": stats})


class Harness:
    """A real server (ThreadingHTTPServer on a free port) with a temp database, FakeIntra and a fake clock."""

    def __init__(self, base_url=BASE_URL, dev_login=False, admins=()):
        self.tmp = tempfile.mkdtemp(prefix="42roadmap-test-")
        self.cfg = config.Config(
            base_url=base_url, client_id="test-client", client_secret="test-secret", secret=os.urandom(32),
            db_path=os.path.join(self.tmp, "var", "test.sqlite"), admin_logins=frozenset(admins),
            dev_login=dev_login, web_dir=make_web_dir(self.tmp), data_dir=make_data_dir(self.tmp),
            dev_fixture=os.path.join(FIXTURES, "dev_student.json"), rate_per_second=1000, rate_per_hour=100000)
        self.clock = Clock()
        self.keys = crypto.Keys(self.cfg.secret)
        self.store = storage.Storage(self.cfg.db_path, self.keys, self.clock)
        self.intra = FakeIntra()
        self.intra.add(fixture("ft_user.json"))
        self.intra.add(other_student())
        self.gotify = FakeGotify()
        notifier = notify.Notifier("https://gotify.example.test", "gotify-token", opener=self.gotify, clock=self.clock)
        self.catalog = ft_api.Catalog.load(self.cfg.data_dir)
        self.ft = ft_api.FtClient(self.cfg, self.catalog, notifier, opener=self.intra, clock=self.clock,
                                  sleep=lambda s: None)
        self.app = web.App(self.cfg, self.store, self.keys, self.ft, self.catalog, self.clock)
        self.server = web.make_server(self.app, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def browser(self, host=None):
        return Browser(self, host)

    def uid(self, ft_id=900042):
        return self.keys.uid(ft_id)

    def rows(self, table, where="", args=()):
        """Row count of a table, read straight from the database file."""
        conn = sqlite3.connect(self.cfg.db_path)
        try:
            return conn.execute(f"SELECT COUNT(*) FROM {table} {where}", args).fetchone()[0]
        finally:
            conn.close()

    def raw_db_bytes(self):
        data = b""
        for suffix in ("", "-wal"):
            path = self.cfg.db_path + suffix
            if os.path.exists(path):
                with open(path, "rb") as f:
                    data += f.read()
        return data

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)
