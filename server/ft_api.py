"""The 42 API client: the only module that talks to api.intra.42.fr.

- OAuth: the authorize URL, the code exchange (user token, used once then dropped) and the app token
  (client credentials, cached in memory until 60 s before it expires).
- Reads: /v2/me, /v2/users/:login, its projects_users and its events (both paginated).
- One shared rate limiter for every outbound call; HTTP 429 honours Retry-After, at most two retries.
- Mapping of a 42 user to the profile the app keeps: level, blackhole, done, in_progress, history, events, campus.

The API is announced as reaching end of life: moving to its replacement should only touch this file.
"""
import http.client
import json
import logging
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime, timezone

from . import config

log = logging.getLogger(__name__)

PER_PAGE = 100
MAX_PAGES = 30
MAX_RETRIES = 2                 # after an HTTP 429
MAX_RETRY_WAIT = 10.0           # seconds; a longer Retry-After gives up instead of holding a request thread
TOKEN_MARGIN = 60               # refresh the app token this long before it expires
IN_PROGRESS = {"in_progress", "searching_a_group", "creating_group", "waiting_for_correction", "parent"}
LOGIN_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
# The event kinds GCC's "Has validated N events" rule counts (read on gcc.42.fr, 2026-12-10).
EVENT_KINDS = frozenset({"piscine", "meet_up", "conference", "exam", "challenge", "hackathon", "other", "pedago",
                         "event", "rush", "workshop", "partnership", "speed_working", "meet"})


class FtError(Exception):
    """42 didn't answer as expected."""


class InvalidClient(FtError):
    """42 refused the app's credentials (the secret rotates monthly)."""


class RateLimited(FtError):
    """The outbound budget is spent, or 42 keeps answering 429."""

    def __init__(self, retry_after):
        super().__init__("42 API rate limit reached")
        self.retry_after = retry_after


# ---------------------------------------------------------------- rate limiting

class RateLimiter:
    """Token bucket (per second) plus a rolling one-hour window, shared by every outbound call.

    A caller reserves its slot under the lock and sleeps outside it, so concurrent callers queue fairly.
    When the hourly budget is spent, acquire() raises RateLimited instead of blocking a request thread.
    """

    def __init__(self, per_second, per_hour, clock=time.monotonic, sleep=time.sleep):
        self._rate = float(per_second)
        self._capacity = max(1.0, self._rate)
        self._tokens = self._capacity
        self._per_hour = int(per_hour)
        self._clock = clock
        self._sleep = sleep
        self._last = clock()
        self._window = deque()
        self._lock = threading.Lock()

    def acquire(self):
        with self._lock:
            now = self._clock()
            while self._window and now - self._window[0] >= 3600:
                self._window.popleft()
            if len(self._window) >= self._per_hour:
                raise RateLimited(math.ceil(3600 - (now - self._window[0])))
            self._tokens = min(self._capacity, self._tokens + (now - self._last) * self._rate)
            self._last = now
            wait = 0.0 if self._tokens >= 1 else (1 - self._tokens) / self._rate
            self._tokens -= 1
            self._window.append(now + wait)
        if wait > 0:
            self._sleep(wait)


# ---------------------------------------------------------------- catalog mapping

def _read_json(path, default):
    if not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class Catalog:
    """Generic project data used to map 42's projects to the builder's slugs."""

    def __init__(self, projects, graph_ids, common_core):
        self.outer = {p["slug"]: p for p in projects}
        self.common = common_core
        self._by_id = {int(pid): slug for slug, pid in graph_ids.items() if pid is not None}
        self._by_id.update({int(p["project_id"]): p["slug"] for p in projects if p.get("project_id")})

    @classmethod
    def load(cls, data_dir):
        ids = _read_json(os.path.join(data_dir, "graph_ids.json"), {})
        return cls(_read_json(os.path.join(data_dir, "catalog.json"), []),
                   ids.get("ids", ids) if isinstance(ids, dict) else {},
                   _read_json(os.path.join(data_dir, "common_core.json"), {}))

    def resolve(self, project_id, slug):
        """Builder slug of a 42 project: by project id first, then by slug."""
        return self._by_id.get(project_id) or slug

    def base_xp(self, slug):
        entry = self.outer.get(slug) or self.common.get(slug) or {}
        return entry.get("base_xp")

    def name(self, slug, fallback):
        entry = self.outer.get(slug) or self.common.get(slug) or {}
        return entry.get("name") or fallback


# ---------------------------------------------------------------- mapping a 42 user

def _when(text):
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def cursus_entry(user):
    for entry in user.get("cursus_users") or []:
        cursus_id = entry.get("cursus_id") or (entry.get("cursus") or {}).get("id")
        if cursus_id == config.CURSUS_ID:
            return entry
    return None


def is_eligible(user, now):
    """A 42cursus student: a cursus 21 entry that has started and is still running, or an alumnus."""
    entry = cursus_entry(user)
    if entry is None:
        return False
    begin, end = _when(entry.get("begin_at")), _when(entry.get("end_at"))
    if begin is not None and begin > now:
        return False
    return end is None or end > now or bool(user.get("alumni?") or entry.get("alumni?"))


def count_events(events, now):
    """Events of a kind GCC counts that have already ended. 42's API lists every event the student registered
    for; it has no attendance field, so a registration for a past event counts."""
    n = 0
    for ev in events:
        end = _when(ev.get("end_at")) or _when(ev.get("begin_at"))
        if ev.get("kind") in EVENT_KINDS and end is not None and end <= now:
            n += 1
    return n


def _campus(user):
    campuses = user.get("campus") or []
    primary = next((c.get("campus_id") for c in user.get("campus_users") or [] if c.get("is_primary")), None)
    chosen = next((c for c in campuses if c.get("id") == primary), campuses[0] if campuses else {})
    return chosen.get("name") or "", chosen.get("id")


def _in_cursus(pu):
    return config.CURSUS_ID in (pu.get("cursus_ids") or []) and not (pu.get("project") or {}).get("parent_id")


def _needs_teams(pu):
    """A retried cursus project that isn't validated now: only its teams can show an earlier validation.

    /v2/me lists projects without their teams; /v2/users/:id/projects_users includes them.
    """
    return (_in_cursus(pu) and (pu.get("occurrence") or 0) > 0 and pu.get("validated?") is not True
            and "teams" not in pu)


def _validation(pu):
    """(mark, date) of a validated project, or None.

    While a validated project is retried, 42 describes the new attempt (no mark yet, or a failed one) and the
    validation that 42 still counts lives in an earlier team: the best validated team is used then.
    """
    if pu.get("validated?") is True:
        return int(pu.get("final_mark") or 0), pu.get("marked_at") or pu.get("updated_at")
    teams = [t for t in pu.get("teams") or [] if t.get("validated?") is True]
    if not teams:
        return None
    best = max(teams, key=lambda t: int(t.get("final_mark") or 0))
    return int(best.get("final_mark") or 0), best.get("closed_at") or best.get("updated_at")


def build_profile(user, projects_users, events, catalog, now):
    """The 42 data the app keeps about a student. Nothing else (email, names, image, teammates...) is copied."""
    done, in_progress, history = {}, [], []
    for pu in projects_users:
        if not _in_cursus(pu):
            continue  # other cursus, or a sub-part of a project that is listed on its own
        project = pu.get("project") or {}
        slug = catalog.resolve(project.get("id"), project.get("slug") or "")
        outer = slug in catalog.outer
        validation = _validation(pu)
        if validation:
            mark, date = validation
            if outer:
                done[slug] = max(mark, done.get(slug, 0))
            history.append({
                "slug": slug,
                "name": catalog.name(slug, project.get("name") or slug),
                "date": (date or "")[:10],
                "base_xp": catalog.base_xp(slug),
                "mark": mark,
                "core": "outer" if outer else "common",
            })
        if pu.get("status") in IN_PROGRESS and outer and slug not in in_progress:
            in_progress.append(slug)
    history.sort(key=lambda h: (h["date"], h["slug"]))
    campus, campus_id = _campus(user)
    entry = cursus_entry(user) or {}
    return {
        "id": user["id"],
        "login": user["login"],
        "campus": campus,
        "campus_id": campus_id,
        "level": round(float(entry.get("level") or 0), 2),
        "blackhole": (entry.get("blackholed_at") or "")[:7] or None,
        "done": done,
        "in_progress": sorted(in_progress),
        "history": history,
        "events": int(events),
        "fetched_at": now,
    }


# ---------------------------------------------------------------- HTTP client

class FtClient:
    def __init__(self, cfg, catalog, notifier, opener=urllib.request.urlopen, clock=time.monotonic,
                 sleep=time.sleep):
        self._cfg = cfg
        self._catalog = catalog
        self._notifier = notifier
        self._opener = opener
        self._clock = clock
        self._sleep = sleep
        self._limiter = RateLimiter(cfg.rate_per_second, cfg.rate_per_hour, clock, sleep)
        self._user_agent = f"42Roadmap (+{cfg.base_url})"
        self._app_token = None          # (token, monotonic expiry)
        self._token_lock = threading.Lock()

    @property
    def configured(self):
        return self._cfg.ft_configured

    def authorize_url(self, state):
        query = urllib.parse.urlencode({"client_id": self._cfg.client_id, "redirect_uri": self._cfg.redirect_uri,
                                        "response_type": "code", "scope": "public", "state": state})
        return f"{config.FT_API_URL}/oauth/authorize?{query}"

    # ---- transport ----
    def _send(self, req):
        try:
            with self._opener(req, timeout=15) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.headers, e.read()
        except (urllib.error.URLError, http.client.HTTPException, OSError):
            raise FtError("42 API unreachable") from None

    def _call(self, method, path, token=None, form=None):
        """One API call through the limiter, retrying 429s. Returns (status, headers, decoded JSON or None)."""
        headers = {"User-Agent": self._user_agent, "Accept": "application/json"}
        data = None
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        for attempt in range(MAX_RETRIES + 1):
            self._limiter.acquire()
            req = urllib.request.Request(config.FT_API_URL + path, data=data, method=method, headers=headers)
            status, resp_headers, body = self._send(req)
            if status != 429:
                break
            wait = _retry_after(resp_headers)
            if attempt == MAX_RETRIES or wait > MAX_RETRY_WAIT:
                raise RateLimited(math.ceil(wait))
            self._sleep(wait)
        try:
            payload = json.loads(body) if body else None
        except ValueError:
            payload = None
        return status, resp_headers, payload

    # ---- tokens ----
    def _token_request(self, form):
        status, _, payload = self._call("POST", "/oauth/token", form=form)
        payload = payload if isinstance(payload, dict) else {}
        if payload.get("error") == "invalid_client":
            self._notifier.alert("invalid_client", "42Roadmap: 42 rejected the app credentials",
                                 "The 42 API answered invalid_client: the app secret probably rotated. "
                                 "Update FT_CLIENT_SECRET and redeploy.")
            raise InvalidClient("42 rejected the app credentials")
        if status != 200 or not payload.get("access_token"):
            raise FtError(f"token request failed ({status}, {payload.get('error', 'no error code')})")
        return payload

    def exchange_code(self, code):
        """Trade the authorization code for the user's access token (kept by the caller for one request)."""
        payload = self._token_request({
            "grant_type": "authorization_code", "client_id": self._cfg.client_id,
            "client_secret": self._cfg.client_secret, "code": code, "redirect_uri": self._cfg.redirect_uri})
        return payload["access_token"]

    def _app_access_token(self):
        with self._token_lock:
            now = self._clock()
            if self._app_token and now < self._app_token[1]:
                return self._app_token[0]
            payload = self._token_request({"grant_type": "client_credentials", "client_id": self._cfg.client_id,
                                           "client_secret": self._cfg.client_secret})
            lifetime = int(payload.get("expires_in") or 7200)
            self._app_token = (payload["access_token"], now + lifetime - TOKEN_MARGIN)
            return self._app_token[0]

    def _get(self, path, token=None):
        """GET with the given user token, or with the app token. Returns (headers, payload)."""
        status, headers, payload = self._call("GET", path, token=token or self._app_access_token())
        if status == 401 and token is None:
            log.warning("42 rejected the app token; a new one will be requested")
            self._app_token = None
        if status != 200:
            raise FtError(f"GET {path.split('?')[0]} answered {status}")
        return headers, payload

    # ---- reads ----
    def me(self, user_token):
        return self._get("/v2/me", token=user_token)[1]

    def user(self, login):
        return self._get(f"/v2/users/{_login_path(login)}")[1]

    def _paged(self, login, what):
        items, page, pages = [], 1, 1
        while page <= min(pages, MAX_PAGES):
            headers, payload = self._get(f"/v2/users/{_login_path(login)}/{what}?per_page={PER_PAGE}&page={page}")
            batch = payload if isinstance(payload, list) else []
            items.extend(batch)
            total = _int_header(headers, "X-Total")
            pages = math.ceil(total / PER_PAGE) if total is not None else (page + 1 if len(batch) == PER_PAGE else page)
            page += 1
        return items

    def projects_users(self, login):
        return self._paged(login, "projects_users")

    def events_count(self, login, now=None):
        """Past events of a kind GCC counts (see count_events)."""
        return count_events(self._paged(login, "events"), time.time() if now is None else now)

    def load_profile(self, user, now):
        """Full profile of a user payload from /v2/me or /v2/users/:login (app token for the extra reads).

        The projects listed by /v2/me are enough, unless one is a retry that needs its teams (_needs_teams).
        """
        projects = user.get("projects_users")
        if projects is None or any(_needs_teams(pu) for pu in projects):
            projects = self.projects_users(user["login"])
        return build_profile(user, projects, self.events_count(user["login"], now), self._catalog, now)


def _login_path(login):
    if not LOGIN_RE.fullmatch(login or ""):
        raise FtError("unexpected login format")
    return urllib.parse.quote(login, safe="")


def _int_header(headers, name):
    try:
        return int(headers.get(name))
    except (TypeError, ValueError, AttributeError):
        return None


def _retry_after(headers):
    """Seconds to wait after a 429: the Retry-After header in seconds (at most an hour), 1 if absent or a date."""
    try:
        wait = float(headers.get("Retry-After"))
    except (TypeError, ValueError, AttributeError):
        return 1.0
    return min(max(wait, 0.0), 3600.0) if wait == wait else 1.0
