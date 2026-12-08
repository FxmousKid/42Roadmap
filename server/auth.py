"""42 login (OAuth authorization code), signed cookies, logout and the local dev login.

Cookies:
- rm_oauth: 10 minutes, signed {state, next, read, exp}. Holds the OAuth state, the read consent and the
  page to return to.
- rm_session: 30 days, signed {uid, login, exp}. HttpOnly, SameSite=Lax, Secure when the site is https.

The user's 42 access token only lives inside finish_login(): it reads /v2/me once and is dropped.
"""
import copy
import hashlib
import json
import re
import secrets
from urllib.parse import urlsplit

from . import config, ft_api

SESSION_COOKIE = "rm_session"
OAUTH_COOKIE = "rm_oauth"
NEXT_RE = re.compile(r"^/[\x21-\x7e]{0,500}$")   # printable ASCII, no spaces or control characters


class LoginError(Exception):
    """A login that can't go on; shown to the student as a short page."""

    def __init__(self, status, title, message):
        super().__init__(message)
        self.status, self.title, self.message = status, title, message


def safe_next(value):
    """A same-site relative path to return to after login, or "/"."""
    if not value or not NEXT_RE.fullmatch(value) or value.startswith(("//", "/\\")) or "\\" in value:
        return "/"
    return value


def cookie(cfg, name, value, max_age, path="/"):
    """Set-Cookie header value."""
    parts = [f"{name}={value}", f"Path={path}", f"Max-Age={max_age}", "HttpOnly", "SameSite=Lax"]
    if cfg.secure:
        parts.append("Secure")
    return "; ".join(parts)


def session_cookie(app, uid, login, dev=False):
    payload = {"uid": uid, "login": login, "exp": int(app.clock()) + config.SESSION_TTL}
    if dev:
        payload["dev"] = True
    return cookie(app.cfg, SESSION_COOKIE, app.keys.sign("session", payload), config.SESSION_TTL)


def clear_session_cookie(cfg):
    return cookie(cfg, SESSION_COOKIE, "", 0)


def clear_oauth_cookie(cfg):
    return cookie(cfg, OAUTH_COOKIE, "", 0, path="/auth")


def read_session(app, cookies):
    """The signed session payload {uid, login, exp[, dev]}, or None."""
    payload = app.keys.verify("session", cookies.get(SESSION_COOKIE), app.clock())
    if payload and isinstance(payload.get("uid"), str) and isinstance(payload.get("login"), str):
        return payload
    return None


# ---------------------------------------------------------------- 42 login

def started_here(cfg, headers):
    """True when the browser says the request comes from one of this site's pages.

    The read consent is the landing page's box, so a login link posted elsewhere must not skip it. Browsers send
    Sec-Fetch-Site; older ones only a Referer, which Referrer-Policy: same-origin keeps on our own navigations.
    """
    site = headers.get("Sec-Fetch-Site")
    if site is not None:
        return site == "same-origin"
    referer = urlsplit(headers.get("Referer") or "")
    return f"{referer.scheme}://{referer.netloc}" in cfg.allowed_origins


def begin_login(app, query, headers):
    """GET /auth/42: needs the read consent, given on the landing page; returns (42 authorize URL, rm_oauth cookie)."""
    if query.get("read_consent") != "1" or not started_here(app.cfg, headers):
        raise LoginError(400, "Consent needed", "Logging in starts on the home page: tick the box that lets "
                                                 "42Roadmap read your public 42 data, then press Sign in with 42.")
    if not app.ft.configured:
        raise LoginError(503, "Temporarily unavailable", "Logging in with 42 is not configured on this server.")
    state = secrets.token_urlsafe(32)
    payload = {"state": state, "next": safe_next(query.get("next")), "read": True,
               "exp": int(app.clock()) + config.OAUTH_TTL}
    oauth = cookie(app.cfg, OAUTH_COOKIE, app.keys.sign("oauth", payload), config.OAUTH_TTL, path="/auth")
    return app.ft.authorize_url(state), oauth


def finish_login(app, query, cookies):
    """GET /auth/callback: check the state, read /v2/me, check the cursus, import. Returns (next, session cookie)."""
    if query.get("error"):
        raise LoginError(400, "Login cancelled", "You didn't authorize 42Roadmap on 42, so nothing was read.")
    pending = app.keys.verify("oauth", cookies.get(OAUTH_COOKIE), app.clock())
    state = query.get("state") or ""
    if (not pending or not pending.get("read") or not query.get("code")
            or not secrets.compare_digest(state.encode(), str(pending.get("state", "")).encode())):
        raise LoginError(400, "Login expired", "This login attempt expired or didn't start here. "
                                               "Please start again from the home page.")
    try:
        token = app.ft.exchange_code(query["code"])
        user = app.ft.me(token)
        del token
        if not ft_api.is_eligible(user, app.clock()):
            raise LoginError(403, "Only for 42cursus students",
                             "42Roadmap is for students and alumni of the 42cursus. Your 42 account has no active "
                             "42cursus, so nothing about you was kept. If you think this is a mistake, open an "
                             "issue on the project's GitHub page.")
        session = sign_in(app, user["id"], user["login"], lambda: app.ft.load_profile(user, app.clock()))
    except ft_api.FtError:
        raise LoginError(503, "Temporarily unavailable", "Logging in with 42 is temporarily unavailable. "
                                                         "Please try again in a few minutes.") from None
    return pending["next"], session


def sign_in(app, ft_id, login, load_profile, dev=False):
    """Record the read consent and import the student's 42 data, cache first. Returns the session cookie.

    A student who saves keeps an encrypted copy; while it is fresh, no further call to 42 is made.
    Anyone else gets their data in process memory for the session's life.
    """
    uid = app.keys.uid(ft_id)
    app.store.add_consent(uid, "read", True)
    if app.store.get_user(uid):
        cached = app.store.get_cache(uid)
        if cached is None or app.is_stale(cached):
            app.store.put_cache(uid, load_profile())
        app.store.touch_user(uid, every=0)
    else:
        app.memory.put(uid, load_profile(), app.clock() + config.SESSION_TTL)
    return session_cookie(app, uid, login, dev)


# ---------------------------------------------------------------- dev login

def dev_profile(app, login):
    """The fake student of tests/fixtures/dev_student.json under the given login, with a fake negative 42 id."""
    with open(app.cfg.dev_fixture, encoding="utf-8") as f:
        profile = copy.deepcopy(json.load(f))
    fake_id = -(int.from_bytes(hashlib.sha256(login.encode()).digest()[:6], "big") + 1)
    profile.update(id=fake_id, login=login, fetched_at=app.clock())
    profile.setdefault("campus_id", None)
    return profile


def dev_login(app, query):
    """GET /auth/dev: dev mode only. Returns (next, session cookie)."""
    login = query.get("login") or "dev-student"
    if not ft_api.LOGIN_RE.fullmatch(login):
        raise LoginError(400, "Bad login", "Dev logins use lowercase letters, digits, '-' and '_'.")
    profile = dev_profile(app, login)
    return safe_next(query.get("next")), sign_in(app, profile["id"], login, lambda: profile, dev=True)
