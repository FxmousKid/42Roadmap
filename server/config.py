"""Configuration from environment variables, plus the app's fixed constants.

`load()` fails fast: outside dev mode a missing 42 credential or ROADMAP_SECRET stops the server at startup.
"""
import base64
import binascii
import hashlib
import logging
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

# Version of the privacy page; every consent row records it.
POLICY_VERSION = "2026-12-07"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_URL = "https://github.com/FxmousKid/42Roadmap"
DEFAULT_CONTACT = REPO_URL + "/issues"
LOCAL_HOSTS = ("localhost", "127.0.0.1")

FT_API_URL = "https://api.intra.42.fr"
CURSUS_ID = 21                       # 42cursus

SESSION_TTL = 30 * 24 * 3600         # rm_session lifetime
OAUTH_TTL = 10 * 60                  # rm_oauth lifetime
FRESH_FOR = 24 * 3600                # saved 42 data counts as fresh this long
REFRESH_COOLDOWN = 60                # per user, for POST /api/me/refresh
INACTIVITY_PURGE = 730 * 24 * 3600   # 24 months without a login
JOURNAL_KEEP = 8 * 24 * 3600         # deletion journal; longer than the oldest backup (7 daily copies)
REVISION_EVERY = 600                 # automatic revision when the last one is older than this
MAX_REVISIONS = 200                  # per plan
MAX_PLANS = 20                       # per user
MAX_STATE_BYTES = 256 * 1024         # one plan state, serialized
MAX_USER_BYTES = 32 * 1024 * 1024    # all plans and revisions of one user, encrypted
MAX_BODY_BYTES = 512 * 1024          # any request body


class ConfigError(Exception):
    """The environment can't run the server."""


@dataclass(frozen=True)
class Config:
    base_url: str = "http://localhost:4242"
    client_id: str = ""
    client_secret: str = ""
    secret: bytes = b""
    db_path: str = os.path.join(ROOT, "var", "roadmap.sqlite")
    admin_logins: frozenset = field(default_factory=frozenset)
    contact: str = DEFAULT_CONTACT
    gotify_url: str = ""
    gotify_token: str = ""
    rate_per_second: float = 2.0
    rate_per_hour: int = 1200
    dev_login: bool = False
    host: str = "127.0.0.1"
    port: int = 4242
    web_dir: str = os.path.join(ROOT, "web")
    data_dir: str = os.path.join(ROOT, "data")
    dev_fixture: str = os.path.join(ROOT, "tests", "fixtures", "dev_student.json")

    @property
    def base_host(self):
        return urlsplit(self.base_url).hostname or ""

    @property
    def base_origin(self):
        u = urlsplit(self.base_url)
        return f"{u.scheme}://{u.netloc}"

    @property
    def secure(self):
        """Cookies get the Secure flag when the site is served over https."""
        return self.base_url.startswith("https://")

    @property
    def redirect_uri(self):
        return self.base_url + "/auth/callback"

    @property
    def ft_configured(self):
        return bool(self.client_id and self.client_secret)

    @property
    def allowed_hosts(self):
        return {self.base_host, *LOCAL_HOSTS} if self.dev_login else {self.base_host}

    @property
    def allowed_origins(self):
        origins = {self.base_origin}
        if self.dev_login:
            port = urlsplit(self.base_url).port
            suffix = f":{port}" if port else ""
            origins |= {f"http://{h}{suffix}" for h in LOCAL_HOSTS}
        return origins


def dev_secret():
    """Fixed secret for local development only (never valid in production)."""
    return hashlib.sha256(b"42roadmap local development secret").digest()


def _decode_secret(value):
    padded = value.strip() + "=" * (-len(value.strip()) % 4)
    try:
        raw = base64.b64decode(padded.replace("-", "+").replace("_", "/"), validate=True)
    except (binascii.Error, ValueError):
        raise ConfigError("ROADMAP_SECRET must be base64") from None
    if len(raw) < 32:
        raise ConfigError("ROADMAP_SECRET must hold at least 32 random bytes")
    return raw


def _number(env, name, default, kind):
    value = env.get(name, "").strip()
    if not value:
        return default
    try:
        number = kind(value)
    except ValueError:
        raise ConfigError(f"{name} must be a number") from None
    if number <= 0:
        raise ConfigError(f"{name} must be positive")
    return number


def load(env=None):
    """Build the Config from the environment (os.environ by default)."""
    env = os.environ if env is None else env
    base_url = (env.get("ROADMAP_BASE_URL") or Config.base_url).strip().rstrip("/")
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.path:
        raise ConfigError("ROADMAP_BASE_URL must look like https://example.org (no path)")

    dev_login = env.get("ROADMAP_DEV_LOGIN", "").strip() == "1"
    if dev_login and parts.hostname not in LOCAL_HOSTS:
        raise ConfigError("ROADMAP_DEV_LOGIN=1 is only allowed with a localhost ROADMAP_BASE_URL")

    client_id = env.get("FT_CLIENT_ID", "").strip()
    client_secret = env.get("FT_CLIENT_SECRET", "").strip()
    raw_secret = env.get("ROADMAP_SECRET", "").strip()
    if not dev_login:
        missing = [n for n, v in (("FT_CLIENT_ID", client_id), ("FT_CLIENT_SECRET", client_secret),
                                  ("ROADMAP_SECRET", raw_secret)) if not v]
        if missing:
            raise ConfigError("missing " + ", ".join(missing))
    if raw_secret:
        secret = _decode_secret(raw_secret)
    else:
        log.warning("ROADMAP_SECRET is not set: using the fixed development secret")
        secret = dev_secret()

    admins = frozenset(x.strip().lower() for x in env.get("ROADMAP_ADMIN_LOGINS", "").split(",") if x.strip())
    return Config(
        base_url=base_url,
        client_id=client_id,
        client_secret=client_secret,
        secret=secret,
        db_path=os.path.abspath(env.get("ROADMAP_DB") or Config.db_path),
        admin_logins=admins,
        contact=env.get("ROADMAP_CONTACT", "").strip() or DEFAULT_CONTACT,
        gotify_url=env.get("GOTIFY_URL", "").strip(),
        gotify_token=env.get("GOTIFY_TOKEN", "").strip(),
        rate_per_second=_number(env, "FT_RATE_PER_SECOND", 2.0, float),
        rate_per_hour=_number(env, "FT_RATE_PER_HOUR", 1200, int),
        dev_login=dev_login,
        host=env.get("HOST", "").strip() or "127.0.0.1",
        port=_number(env, "PORT", 4242, int),
    )
