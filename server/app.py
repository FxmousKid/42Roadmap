"""HTTP layer: routing, security headers, Host/Origin checks, JSON helpers, static files and the API.

Every response carries the security headers. Every state-changing request (POST, PUT, DELETE) needs the header
"X-Roadmap: 1" and, when the browser sends an Origin, the site's own origin. Errors are
{"error": code, "message": text}.
"""
import html
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from . import auth, config, ft_api, stats
from .storage import StorageError

log = logging.getLogger(__name__)

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self' https://api.intra.42.fr")
SECURITY_HEADERS = (
    ("Content-Security-Policy", CSP),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "same-origin"),
    ("X-Frame-Options", "DENY"),
)
JSON_TYPE = "application/json; charset=utf-8"
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".json": JSON_TYPE, ".svg": "image/svg+xml",
                 ".png": "image/png", ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8",
                 ".woff2": "font/woff2"}
PLAN_NAME_RE = re.compile(r"^(?=.*[A-Za-z0-9])[A-Za-z0-9 _.\-]{1,60}$")    # at least one letter or digit
SEGMENT_RE = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*$")     # no "..", no hidden files
DATA_RE = re.compile(r"^/data/([A-Za-z0-9_-]+\.json)$")
PAGES = {"/": "index.html", "/privacy": "privacy.html"}
ADMIN_ONLY = "admin.html"                                       # served through /admin only
CONTACT_PLACEHOLDER = b"{{ROADMAP_CONTACT}}"
FOOTER = ('<footer class="foot">Unofficial, not affiliated with 42 · '
          f'<a href="/privacy">Privacy</a> · <a href="{config.REPO_URL}" rel="noopener">GitHub</a></footer>')


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- requests and responses

class HttpError(Exception):
    def __init__(self, status, code, message, headers=()):
        super().__init__(message)
        self.status, self.code, self.message, self.headers = status, code, message, list(headers)


class Request:
    def __init__(self, method, path, query, headers, cookies, body, host):
        self.method, self.path, self.query, self.headers = method, path, query, headers
        self.cookies, self.body, self.host = cookies, body, host

    def json(self):
        """The body as a JSON object, or HttpError 400."""
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            raise HttpError(400, "bad_request", "Content-Type must be application/json")
        try:
            obj = json.loads(self.body or b"null")
        except ValueError:
            raise HttpError(400, "bad_request", "the body is not valid JSON") from None
        if not isinstance(obj, dict):
            raise HttpError(400, "bad_request", "expected a JSON object")
        return obj


class Response:
    def __init__(self, status=200, body=b"", content_type=JSON_TYPE, headers=(), cache="no-store"):
        self.status, self.body, self.content_type = status, body, content_type
        self.headers, self.cache = list(headers), cache


def json_response(obj, status=200, headers=()):
    return Response(status, json.dumps(obj, ensure_ascii=False).encode(), headers=headers)


def error_response(status, code, message, headers=()):
    return json_response({"error": code, "message": message}, status, headers)


def not_found():
    return error_response(404, "not_found", "not found")


def page_response(status, title, message, headers=()):
    """A short HTML page (login results), styled by /css/app.css like the privacy page."""
    body = ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{html.escape(title)} · 42Roadmap</title><link rel="stylesheet" href="/css/app.css"></head>\n'
            f'<body><div class="wrap"><main class="doc"><h1>{html.escape(title)}</h1><p>{html.escape(message)}</p>'
            f'<p><a href="/">Back to 42Roadmap</a></p></main>\n{FOOTER}</div></body></html>\n')
    return Response(status, body.encode(), "text/html; charset=utf-8", headers)


def redirect(location, cookies=()):
    return Response(302, headers=[("Location", location)] + [("Set-Cookie", c) for c in cookies])


def parse_cookies(header):
    cookies = {}
    for part in (header or "").split(";"):
        name, sep, value = part.strip().partition("=")
        if sep and name:
            cookies.setdefault(name, value.strip().strip('"'))
    return cookies


def plan_summary(state):
    rows = state.get("rows") if isinstance(state.get("rows"), list) else []
    parts = [f"{len(rows)} projects"]
    hours = state.get("hoursPerWeek", state.get("hours_per_week"))
    if hours is not None:
        parts.append(f"{hours} h/wk")
    if state.get("deadline"):
        parts.append(f"deadline {state['deadline']}")
    return " · ".join(parts)


# ---------------------------------------------------------------- application state

def _load_titles(data_dir):
    """[(title id, title name)] in data/rncp.json order."""
    path = os.path.join(data_dir, "rncp.json")
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        rncp = json.load(f)
    return [(t, rncp["titles"][t]["name"]) for t in rncp.get("order", [])]


class MemoryStore:
    """42 data of students who don't save, keyed by uid, until their session expires (lost on restart)."""

    def __init__(self, clock):
        self._clock = clock
        self._items = {}
        self._lock = threading.Lock()
        self._swept = clock()

    def put(self, uid, profile, until):
        with self._lock:
            now = self._clock()
            if now - self._swept > 3600:
                self._items = {k: v for k, v in self._items.items() if v[0] > now}
                self._swept = now
            self._items[uid] = (until, profile)

    def get(self, uid):
        with self._lock:
            item = self._items.get(uid)
            if item is None or item[0] <= self._clock():
                self._items.pop(uid, None)
                return None
            return item[1]

    def pop(self, uid):
        with self._lock:
            self._items.pop(uid, None)


class App:
    """What every request needs: configuration, storage, keys, the 42 client and in-process state."""

    def __init__(self, cfg, store, keys, ft, catalog, clock=time.time):
        self.cfg, self.store, self.keys, self.ft, self.catalog, self.clock = cfg, store, keys, ft, catalog, clock
        self.memory = MemoryStore(clock)
        self._refreshed = {}
        self._refresh_lock = threading.Lock()
        self.titles = _load_titles(cfg.data_dir)
        self.title_ids = {t for t, _ in self.titles}
        self.project_names = {slug: p.get("name", slug) for slug, p in catalog.outer.items()}

    def is_stale(self, profile):
        return self.clock() - profile["fetched_at"] > config.FRESH_FOR

    def session(self, req):
        sess = auth.read_session(self, req.cookies)
        if sess is None:
            raise HttpError(401, "not_signed_in", "Sign in with 42 first.")
        return sess

    def load(self, sess):
        """(account row or None, 42 profile). 401 reauth when a non-saving student's data left memory."""
        user = self.store.get_user(sess["uid"])
        profile = self.store.get_cache(sess["uid"]) if user else self.memory.get(sess["uid"])
        if profile is None:
            raise HttpError(401, "reauth", "Your 42 data is no longer in memory: please log in again.")
        return user, profile

    def keep(self, sess, user, profile):
        if user:
            self.store.put_cache(sess["uid"], profile)
        else:
            self.memory.put(sess["uid"], profile, sess["exp"])

    def saving_user(self, sess):
        user = self.store.get_user(sess["uid"])
        if user is None:
            raise HttpError(403, "consent_required", "Saving is off: turn it on in Settings to keep plans here.")
        return user

    def is_admin(self, sess):
        return sess["login"].lower() in self.cfg.admin_logins

    def sync_stats(self, uid):
        """Point the statistics snapshot at the student's lead plan ("main", else the latest saved), or drop it
        when no plan is left. Storage writes it only while the statistics consent holds."""
        profile = self.store.get_cache(uid)
        if profile is None:
            return
        plan = self.store.lead_plan(uid)
        if plan is None:
            stats.forget(self.store, self.keys, profile["id"])
        else:
            stats.record(self.store, self.keys, uid, profile, plan["state"], self.catalog.outer, self.title_ids)

    def refresh_wait(self, uid):
        """Seconds left before this user may refresh again; 0 means go (and starts a new cooldown)."""
        with self._refresh_lock:
            now = self.clock()
            last = self._refreshed.get(uid)
            if last is not None and now - last < config.REFRESH_COOLDOWN:
                return config.REFRESH_COOLDOWN - (now - last)
            if len(self._refreshed) > 1000:
                self._refreshed = {k: t for k, t in self._refreshed.items() if now - t < config.REFRESH_COOLDOWN}
            self._refreshed[uid] = now
            return 0

    def forget_refresh(self, uid):
        with self._refresh_lock:
            self._refreshed.pop(uid, None)

    def me_payload(self, sess, user, profile):
        return {
            "login": profile["login"],
            "campus": profile["campus"],
            "level": profile["level"],
            "blackhole": profile.get("blackhole"),
            "done": profile["done"],
            "in_progress": profile["in_progress"],
            "history": profile["history"],
            "events": profile["events"],
            "fetched_at": iso(profile["fetched_at"]),
            "stale": self.is_stale(profile),
            "consents": {"save": user is not None, "stats": bool(user and user["stats_consent"])},
            "first_visit": user is None or not self.store.has_plans(sess["uid"]),
            "is_admin": self.is_admin(sess),
            "dev": self.cfg.dev_login,
        }


# ---------------------------------------------------------------- routes: health and login

def healthz(app, req):
    return json_response({"ok": True})


def auth_start(app, req):
    try:
        location, oauth_cookie = auth.begin_login(app, req.query, req.headers)
    except auth.LoginError as e:
        return page_response(e.status, e.title, e.message)
    return redirect(location, [oauth_cookie])


def auth_callback(app, req):
    clear = auth.clear_oauth_cookie(app.cfg)
    try:
        next_path, session = auth.finish_login(app, req.query, req.cookies)
    except auth.LoginError as e:
        return page_response(e.status, e.title, e.message, [("Set-Cookie", clear)])
    return redirect(next_path, [session, clear])


def auth_logout(app, req):
    sess = auth.read_session(app, req.cookies)
    if sess:
        app.memory.pop(sess["uid"])
    return json_response({"ok": True}, headers=[("Set-Cookie", auth.clear_session_cookie(app.cfg))])


def auth_dev(app, req):
    if not app.cfg.dev_login or req.host not in config.LOCAL_HOSTS:
        return not_found()
    try:
        next_path, session = auth.dev_login(app, req.query)
    except auth.LoginError as e:
        return page_response(e.status, e.title, e.message)
    return redirect(next_path, [session])


# ---------------------------------------------------------------- routes: the student

def api_me(app, req):
    sess = app.session(req)
    user, profile = app.load(sess)
    if user:
        app.store.touch_user(sess["uid"])
    return json_response(app.me_payload(sess, user, profile))


def api_refresh(app, req):
    sess = app.session(req)
    user, _ = app.load(sess)
    wait = app.refresh_wait(sess["uid"])
    if wait:
        raise HttpError(429, "cooldown", "Refreshed less than a minute ago.", [("Retry-After", str(int(wait) + 1))])
    if sess.get("dev") and app.cfg.dev_login:
        profile = auth.dev_profile(app, sess["login"])
    else:
        try:
            ft_user = app.ft.user(sess["login"])
            if app.keys.uid(ft_user.get("id")) != sess["uid"]:
                raise HttpError(401, "reauth", "This 42 login now belongs to another account: log in again.")
            profile = app.ft.load_profile(ft_user, app.clock())
        except ft_api.FtError:
            raise HttpError(503, "unavailable", "42 didn't answer. Try again in a few minutes.") from None
    app.keep(sess, user, profile)
    return json_response(app.me_payload(sess, user, profile))


def api_consent(app, req):
    sess = app.session(req)
    body = req.json()
    save, want_stats = body.get("save"), body.get("stats")
    if not isinstance(save, bool) or not isinstance(want_stats, bool):
        raise HttpError(400, "bad_request", 'expected {"save": true|false, "stats": true|false}')
    if want_stats and not save:
        raise HttpError(400, "bad_request", "statistics need saving to be on")
    user, profile = app.load(sess)
    uid = sess["uid"]
    app.store.add_consent(uid, "save", save)
    app.store.add_consent(uid, "stats", want_stats)
    if save:
        app.store.save_user(uid, profile["login"], profile["campus"], want_stats)
        if user is None:
            app.store.put_cache(uid, profile)
            app.memory.pop(uid)
    elif user is not None:
        app.memory.put(uid, profile, sess["exp"])
        app.store.delete_user(uid)
    if want_stats:
        app.sync_stats(uid)             # counted from now on, without waiting for the next save
    else:
        stats.forget(app.store, app.keys, profile["id"])
    return json_response({"consents": {"save": save, "stats": want_stats}})


def api_export(app, req):
    sess = app.session(req)
    uid = sess["uid"]
    user = app.store.get_user(uid)
    profile = app.store.get_cache(uid) if user else app.memory.get(uid)
    snapshot = app.store.get_stats(app.keys.stats_key(profile["id"])) if profile else None
    data = {
        "exported_at": iso(app.clock()),
        "policy_version": config.POLICY_VERSION,
        "account": None if user is None else {
            "login": user["login"], "campus": user["campus"], "created_at": iso(user["created_at"]),
            "last_seen_at": iso(user["last_seen_at"]), "save_consent": user["save_consent"],
            "stats_consent": user["stats_consent"]},
        "consents": [dict(c, at=iso(c["at"])) for c in app.store.consents(uid)],
        "intra_data": None if profile is None else dict(profile, fetched_at=iso(profile["fetched_at"])),
        "intra_data_kept": "on the server, encrypted" if user else "in server memory for this session only",
        "plans": [dict(p, created_at=iso(p["created_at"]), updated_at=iso(p["updated_at"]),
                       revisions=[dict(r, saved_at=iso(r["saved_at"])) for r in p["revisions"]])
                  for p in (app.store.export_plans(uid) if user else [])],
        "stats_snapshot": snapshot,
    }
    body = json.dumps(data, ensure_ascii=False, indent=2).encode()
    return Response(200, body, headers=[("Content-Disposition", 'attachment; filename="42roadmap-export.json"')])


def api_delete_me(app, req):
    sess = app.session(req)
    uid = sess["uid"]
    profile = app.store.get_cache(uid) or app.memory.get(uid)
    if profile:
        stats.forget(app.store, app.keys, profile["id"])
    app.store.delete_user(uid)
    app.store.delete_consents(uid)
    app.memory.pop(uid)
    app.forget_refresh(uid)
    return json_response({"deleted": True}, headers=[("Set-Cookie", auth.clear_session_cookie(app.cfg))])


# ---------------------------------------------------------------- routes: plans and revisions

def _plan_name(raw):
    name = unquote(raw)
    if not PLAN_NAME_RE.fullmatch(name):
        raise HttpError(400, "bad_request", "plan names: letters, digits, space, _ . - (max 60, one letter or digit)")
    return name


def api_list_plans(app, req):
    sess = app.session(req)
    app.saving_user(sess)
    return json_response([{"name": p["name"], "updated_at": iso(p["updated_at"]), "summary": plan_summary(p["state"]),
                           "revisions": p["revisions"]} for p in app.store.list_plans(sess["uid"])])


def api_get_plan(app, req, raw_name):
    sess = app.session(req)
    app.saving_user(sess)
    name = _plan_name(raw_name)
    plan = app.store.get_plan(sess["uid"], name)
    if plan is None:
        raise HttpError(404, "not_found", "no such plan")
    return json_response({"name": name, "state": plan["state"], "updated_at": iso(plan["updated_at"])})


def api_put_plan(app, req, raw_name):
    sess = app.session(req)
    user = app.saving_user(sess)
    name = _plan_name(raw_name)
    state = req.json().get("state")
    if not isinstance(state, dict):
        raise HttpError(400, "bad_request", 'body must be {"state": {...}}')
    if len(json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode()) > config.MAX_STATE_BYTES:
        raise HttpError(400, "bad_request", "plan too large (256 KB at most)")
    try:
        updated_at, revision = app.store.save_plan(sess["uid"], name, state, req.query.get("snapshot") == "1")
    except StorageError as e:
        raise HttpError(400, "bad_request", str(e)) from None
    if user["stats_consent"]:
        app.sync_stats(sess["uid"])
    return json_response({"name": name, "updated_at": iso(updated_at), "revision": revision})


def api_delete_plan(app, req, raw_name):
    sess = app.session(req)
    user = app.saving_user(sess)
    deleted = bool(app.store.delete_plan(sess["uid"], _plan_name(raw_name)))
    if deleted and user["stats_consent"]:
        app.sync_stats(sess["uid"])
    return json_response({"deleted": deleted})


def api_list_revisions(app, req, raw_name):
    sess = app.session(req)
    app.saving_user(sess)
    revisions = app.store.list_revisions(sess["uid"], _plan_name(raw_name))
    return json_response([{"id": r["id"], "saved_at": iso(r["saved_at"]), "summary": plan_summary(r["state"])}
                          for r in revisions])


def api_get_revision(app, req, raw_id):
    sess = app.session(req)
    app.saving_user(sess)
    rev = app.store.get_revision(sess["uid"], int(raw_id))
    if rev is None:
        raise HttpError(404, "not_found", "no such revision")
    return json_response({"id": rev["id"], "plan": rev["plan"], "saved_at": iso(rev["saved_at"]), "state": rev["state"]})


# ---------------------------------------------------------------- routes: admin

def _admin(app, req):
    sess = auth.read_session(app, req.cookies)
    return sess is not None and app.is_admin(sess)


def api_admin_stats(app, req):
    if not _admin(app, req):
        return not_found()
    saving, _ = app.store.count_users()
    return json_response(stats.aggregates(app.store.all_stats(), saving, app.titles, app.project_names))


def admin_page(app, req):
    if not _admin(app, req):
        return not_found()
    return serve_file(app.cfg.web_dir, ADMIN_ONLY, cache="no-store")


# ---------------------------------------------------------------- static files

def serve_file(root, rel, cache="no-cache"):
    """A regular file under `root` (symlinks resolved, never escaping it), with a known type."""
    base = os.path.realpath(root)
    path = os.path.realpath(os.path.join(base, rel))
    ctype = CONTENT_TYPES.get(os.path.splitext(path)[1])
    if not path.startswith(base + os.sep) or not ctype or not os.path.isfile(path):
        return not_found()
    with open(path, "rb") as f:
        return Response(200, f.read(), ctype, cache=cache)


def static(app, req):
    """web/ at "/" (index.html at "/", privacy.html at "/privacy"), and top-level data/*.json at "/data/"."""
    m = DATA_RE.match(req.path)
    if m:
        return serve_file(app.cfg.data_dir, m.group(1))
    rel = PAGES.get(req.path)
    if rel is None:
        parts = req.path[1:].split("/")
        if parts[0] == "data" or parts == [ADMIN_ONLY] or not all(SEGMENT_RE.match(p) for p in parts):
            return not_found()
        rel = os.path.join(*parts)
    resp = serve_file(app.cfg.web_dir, rel)
    if rel == "privacy.html" and resp.status == 200:
        resp.body = resp.body.replace(CONTACT_PLACEHOLDER, html.escape(app.cfg.contact).encode())
    return resp


# ---------------------------------------------------------------- routing

ROUTES = [(method, re.compile(pattern), handler) for method, pattern, handler in (
    ("GET", r"/healthz", healthz),
    ("GET", r"/auth/42", auth_start),
    ("GET", r"/auth/callback", auth_callback),
    ("POST", r"/auth/logout", auth_logout),
    ("GET", r"/auth/dev", auth_dev),
    ("GET", r"/api/me", api_me),
    ("DELETE", r"/api/me", api_delete_me),
    ("POST", r"/api/me/refresh", api_refresh),
    ("PUT", r"/api/consent", api_consent),
    ("GET", r"/api/export", api_export),
    ("GET", r"/api/plans", api_list_plans),
    ("GET", r"/api/plans/([^/]+)", api_get_plan),
    ("PUT", r"/api/plans/([^/]+)", api_put_plan),
    ("DELETE", r"/api/plans/([^/]+)", api_delete_plan),
    ("GET", r"/api/plans/([^/]+)/revisions", api_list_revisions),
    ("GET", r"/api/revisions/([0-9]{1,18})", api_get_revision),
    ("GET", r"/api/admin/stats", api_admin_stats),
    ("GET", r"/admin", admin_page),
)]


def dispatch(app, req):
    path_known = False
    for method, pattern, handler in ROUTES:
        m = pattern.fullmatch(req.path)
        if m:
            path_known = True
            if method == req.method:
                return handler(app, req, *m.groups())
    if path_known:
        return error_response(405, "bad_request", "method not allowed")
    if req.method == "GET":
        return static(app, req)
    return not_found()


def guard(app, req):
    """Host check (except /healthz, used by the container's health check) and CSRF checks on writes."""
    if req.path == "/healthz":
        return None
    if req.host not in app.cfg.allowed_hosts:
        return error_response(403, "forbidden", "unexpected Host header")
    if req.method != "GET":
        if req.headers.get("X-Roadmap") != "1":
            return error_response(403, "forbidden", "missing X-Roadmap header")
        origin = req.headers.get("Origin")
        if origin is not None and origin not in app.cfg.allowed_origins:
            return error_response(403, "forbidden", "cross-site request refused")
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = "42Roadmap"
    sys_version = ""
    timeout = 30

    def _serve(self):
        app = self.server.app
        try:
            req = self._request()
            resp = guard(app, req) or dispatch(app, req)
        except HttpError as e:
            resp = error_response(e.status, e.code, e.message, e.headers)
        except Exception:
            log.exception("unhandled error on %s %s", self.command, self.path.partition("?")[0])
            resp = error_response(500, "internal", "internal error")
        self._send(resp)

    do_GET = do_POST = do_PUT = do_DELETE = _serve

    def _request(self):
        path, _, query = self.path.partition("?")
        if not path.startswith("/"):
            raise HttpError(400, "bad_request", "bad request target")
        body = b""
        if self.command != "GET":
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise HttpError(400, "bad_request", "bad Content-Length") from None
            if length < 0 or length > config.MAX_BODY_BYTES:
                raise HttpError(400, "bad_request", "request body too large")
            body = self.rfile.read(length)
        host = urlsplit("//" + (self.headers.get("Host") or "")).hostname or ""
        return Request(self.command, path, {k: v[0] for k, v in parse_qs(query, keep_blank_values=True).items()},
                       self.headers, parse_cookies(self.headers.get("Cookie")), body, host)

    def _send(self, resp):
        self.send_response(resp.status)
        if resp.body:
            self.send_header("Content-Type", resp.content_type)
        self.send_header("Content-Length", str(len(resp.body)))
        self.send_header("Cache-Control", resp.cache)
        for name, value in resp.headers:
            self.send_header(name, value)
        self.end_headers()
        if resp.body and self.command != "HEAD":
            self.wfile.write(resp.body)

    def end_headers(self):
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)
        if self.server.app.cfg.secure:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        super().end_headers()

    def send_error(self, code, message=None, explain=None):
        """Requests http.server itself refuses (malformed, too long, unsupported method), as JSON too."""
        self.close_connection = True
        try:
            phrase = HTTPStatus(code).phrase
        except ValueError:
            phrase = "error"
        self._send(error_response(code, "bad_request", message or phrase))

    def log_request(self, code="-", size="-"):
        # never the query string: it carries OAuth codes
        log.info("%s %s %s", self.command or "-", getattr(self, "path", "").partition("?")[0], code)

    def log_message(self, fmt, *args):
        log.info(fmt, *args)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, app):
        self.app = app
        super().__init__(address, Handler)


def make_server(app, host, port):
    return Server((host, port), app)
