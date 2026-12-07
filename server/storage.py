"""SQLite storage: schema, migrations and every query. Nothing outside this module runs SQL.

Every *_enc column is sealed with crypto.Keys using the associated data "table|uid", so a value copied into
another row or table fails to decrypt. Rows are keyed by the pseudonymous uid, never by a login.

Tables (docs/spec.md, section 5):
- consents: proof of consent for every student (uid, kind, granted, policy version, time).
- users, intra_cache, plans, revisions: only for students who agreed to save.
- stats_snapshots: only for students who also opted in to statistics, keyed by a separate HMAC.

Deleted rows are overwritten with zeros (PRAGMA secure_delete), so they don't linger in free pages of the file or
of its backups. Every account, consent or snapshot deletion is also noted in a small journal kept in its own file
next to the database (pseudonymous keys and times only, for config.JOURNAL_KEEP): restoring a backup over the
database leaves the journal alone, and replay_deletions() then deletes again what the backup brought back.
"""
import json
import os
import sqlite3
import threading
import time
import urllib.request
from contextlib import contextmanager

from . import config

SCHEMA_VERSION = 1

MIGRATIONS = {
    1: """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE users (
  uid           TEXT PRIMARY KEY,
  login_enc     BLOB NOT NULL,
  campus_enc    BLOB NOT NULL,
  created_at    REAL NOT NULL,
  last_seen_at  REAL NOT NULL,
  save_consent  INTEGER NOT NULL,
  stats_consent INTEGER NOT NULL
);
CREATE TABLE consents (
  id             INTEGER PRIMARY KEY,
  uid            TEXT NOT NULL,
  kind           TEXT NOT NULL CHECK (kind IN ('read', 'save', 'stats')),
  granted        INTEGER NOT NULL,
  policy_version TEXT NOT NULL,
  at             REAL NOT NULL
);
CREATE INDEX consents_uid ON consents(uid, at);
CREATE TABLE intra_cache (
  uid        TEXT PRIMARY KEY REFERENCES users(uid) ON DELETE CASCADE,
  data_enc   BLOB NOT NULL,
  fetched_at REAL NOT NULL
);
CREATE TABLE plans (
  id         INTEGER PRIMARY KEY,
  uid        TEXT NOT NULL REFERENCES users(uid) ON DELETE CASCADE,
  name       TEXT NOT NULL,
  state_enc  BLOB NOT NULL,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  UNIQUE (uid, name)
);
CREATE TABLE revisions (
  id        INTEGER PRIMARY KEY,
  plan_id   INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
  state_enc BLOB NOT NULL,
  saved_at  REAL NOT NULL
);
CREATE INDEX revisions_plan ON revisions(plan_id, saved_at DESC);
CREATE TABLE stats_snapshots (
  skey       TEXT PRIMARY KEY,
  data_enc   BLOB NOT NULL,
  updated_at REAL NOT NULL
);
""",
}


JOURNAL_SCHEMA = "CREATE TABLE IF NOT EXISTS deletions (at REAL NOT NULL, what TEXT NOT NULL, key TEXT NOT NULL)"

# Replaying a journal entry deletes only rows that existed before the deletion was noted: a student who came back
# afterwards keeps the new account, consents or snapshot.
REPLAY = {
    "account": "DELETE FROM users WHERE uid = ? AND created_at < ?",        # cache, plans, revisions cascade
    "consents": "DELETE FROM consents WHERE uid = ? AND at < ?",
    "stats": "DELETE FROM stats_snapshots WHERE skey = ? AND updated_at < ?",
}


class StorageError(Exception):
    """The database can't be used (unknown schema, newer version, quota reached...)."""


def _dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


def journal_path(db_path):
    """The deletion journal's file: roadmap.sqlite -> roadmap-deletions.sqlite, in the same folder."""
    root, ext = os.path.splitext(db_path)
    return f"{root}-deletions{ext or '.sqlite'}"


def _open_db(path):
    conn = sqlite3.connect(path, timeout=10)
    conn.execute("PRAGMA secure_delete = ON")       # per connection: zero what a DELETE frees
    return conn


class Storage:
    def __init__(self, path, keys, clock=time.time):
        self.path = path
        self.journal_path = journal_path(path)
        self._keys = keys
        self._clock = clock
        self._write_lock = threading.Lock()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._migrate()
        with self._journal() as conn:
            conn.execute(JOURNAL_SCHEMA)

    # ---------------------------------------------------------------- plumbing
    def _connect(self):
        conn = _open_db(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def _read(self):
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _tx(self):
        """One write transaction at a time: commit on success, roll back on error."""
        with self._write_lock:
            conn = self._connect()
            try:
                with conn:
                    yield conn
            finally:
                conn.close()

    @contextmanager
    def _journal(self):
        """A write transaction on the deletion journal (its own file, shared with the maintenance commands)."""
        conn = _open_db(self.journal_path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _note_deletion(self, what, key):
        """Journal a deletion before doing it, so that a failure in between errs on the side of deleting."""
        with self._journal() as conn:
            conn.execute("INSERT INTO deletions (at, what, key) VALUES (?, ?, ?)", (self._clock(), what, key))

    def _existing_version(self):
        """Schema version of an existing file, read through a read-only connection so that a database from
        another program is refused without being modified (not even checkpointed)."""
        uri = "file:" + urllib.request.pathname2url(os.path.abspath(self.path)) + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=10)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if tables and "meta" not in tables:
                raise StorageError(f"{self.path} was not created by this server; set ROADMAP_DB to a new file")
            row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone() if tables else None
            return int(row[0]) if row else 0
        finally:
            conn.close()

    def _migrate(self):
        with self._write_lock:
            version = self._existing_version() if os.path.exists(self.path) else 0
            if version > SCHEMA_VERSION:
                raise StorageError(f"{self.path} has schema {version}, newer than this server ({SCHEMA_VERSION})")
            conn = _open_db(self.path)
            try:
                conn.execute("PRAGMA journal_mode = WAL")
                for v in range(version + 1, SCHEMA_VERSION + 1):
                    conn.executescript(f"BEGIN;\n{MIGRATIONS[v]}\n"
                                       f"INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', '{v}');\n"
                                       "COMMIT;")
            finally:
                conn.close()

    def _seal(self, table, uid, obj):
        return self._keys.seal(_dumps(obj), f"{table}|{uid}")

    def _open(self, table, uid, blob):
        return json.loads(self._keys.open(blob, f"{table}|{uid}"))

    # ---------------------------------------------------------------- consents
    def add_consent(self, uid, kind, granted):
        with self._tx() as conn:
            conn.execute("INSERT INTO consents (uid, kind, granted, policy_version, at) VALUES (?, ?, ?, ?, ?)",
                         (uid, kind, int(bool(granted)), config.POLICY_VERSION, self._clock()))

    def consents(self, uid):
        with self._read() as conn:
            rows = conn.execute("SELECT kind, granted, policy_version, at FROM consents WHERE uid = ? ORDER BY at, id",
                                (uid,)).fetchall()
        return [{"kind": r["kind"], "granted": bool(r["granted"]), "policy_version": r["policy_version"],
                 "at": r["at"]} for r in rows]

    def delete_consents(self, uid):
        self._note_deletion("consents", uid)
        with self._tx() as conn:
            conn.execute("DELETE FROM consents WHERE uid = ?", (uid,))

    # ---------------------------------------------------------------- users (saving students only)
    def get_user(self, uid):
        with self._read() as conn:
            r = conn.execute("SELECT * FROM users WHERE uid = ?", (uid,)).fetchone()
        if r is None:
            return None
        return {"login": self._open("users", uid, r["login_enc"]), "campus": self._open("users", uid, r["campus_enc"]),
                "created_at": r["created_at"], "last_seen_at": r["last_seen_at"],
                "save_consent": bool(r["save_consent"]), "stats_consent": bool(r["stats_consent"])}

    def save_user(self, uid, login, campus, stats):
        """Create or update the account row of a student who agreed to save."""
        now = self._clock()
        with self._tx() as conn:
            conn.execute("""INSERT INTO users (uid, login_enc, campus_enc, created_at, last_seen_at, save_consent,
                                               stats_consent)
                            VALUES (?, ?, ?, ?, ?, 1, ?)
                            ON CONFLICT (uid) DO UPDATE SET login_enc = excluded.login_enc,
                              campus_enc = excluded.campus_enc, last_seen_at = excluded.last_seen_at,
                              save_consent = 1, stats_consent = excluded.stats_consent""",
                         (uid, self._seal("users", uid, login), self._seal("users", uid, campus), now, now, int(stats)))

    def touch_user(self, uid, every=3600):
        """Record activity, at most once per `every` seconds (drives the inactivity purge)."""
        now = self._clock()
        with self._tx() as conn:
            conn.execute("UPDATE users SET last_seen_at = ? WHERE uid = ? AND last_seen_at <= ?", (now, uid, now - every))

    def delete_user(self, uid):
        """Delete the account row; the cache, plans and revisions go with it (ON DELETE CASCADE)."""
        self._note_deletion("account", uid)
        with self._tx() as conn:
            conn.execute("DELETE FROM users WHERE uid = ?", (uid,))

    def count_users(self):
        """(students saving, students who opted in to statistics)"""
        with self._read() as conn:
            r = conn.execute("SELECT COUNT(*), COALESCE(SUM(stats_consent), 0) FROM users").fetchone()
        return r[0], r[1]

    def inactive_users(self, before):
        with self._read() as conn:
            return [r[0] for r in conn.execute("SELECT uid FROM users WHERE last_seen_at < ?", (before,))]

    # ---------------------------------------------------------------- cached 42 data
    def get_cache(self, uid):
        with self._read() as conn:
            r = conn.execute("SELECT data_enc FROM intra_cache WHERE uid = ?", (uid,)).fetchone()
        return None if r is None else self._open("intra_cache", uid, r["data_enc"])

    def put_cache(self, uid, data):
        with self._tx() as conn:
            conn.execute("""INSERT INTO intra_cache (uid, data_enc, fetched_at) VALUES (?, ?, ?)
                            ON CONFLICT (uid) DO UPDATE SET data_enc = excluded.data_enc,
                              fetched_at = excluded.fetched_at""",
                         (uid, self._seal("intra_cache", uid, data), data["fetched_at"]))

    # ---------------------------------------------------------------- plans and revisions
    def list_plans(self, uid):
        with self._read() as conn:
            rows = conn.execute("""SELECT p.name, p.state_enc, p.updated_at,
                                          (SELECT COUNT(*) FROM revisions r WHERE r.plan_id = p.id) AS revisions
                                   FROM plans p WHERE p.uid = ?
                                   ORDER BY p.name = 'main' DESC, p.updated_at DESC""", (uid,)).fetchall()
        return [{"name": r["name"], "state": self._open("plans", uid, r["state_enc"]), "updated_at": r["updated_at"],
                 "revisions": r["revisions"]} for r in rows]

    def has_plans(self, uid):
        with self._read() as conn:
            return conn.execute("SELECT 1 FROM plans WHERE uid = ? LIMIT 1", (uid,)).fetchone() is not None

    def get_plan(self, uid, name):
        with self._read() as conn:
            r = conn.execute("SELECT state_enc, updated_at FROM plans WHERE uid = ? AND name = ?",
                             (uid, name)).fetchone()
        return None if r is None else {"state": self._open("plans", uid, r["state_enc"]), "updated_at": r["updated_at"]}

    def lead_plan(self, uid):
        """The plan that stands for the student: "main", else the most recently saved one. {name, state} or None."""
        with self._read() as conn:
            r = conn.execute("SELECT name, state_enc FROM plans WHERE uid = ? "
                             "ORDER BY name = 'main' DESC, updated_at DESC, id DESC LIMIT 1", (uid,)).fetchone()
        return None if r is None else {"name": r["name"], "state": self._open("plans", uid, r["state_enc"])}

    def save_plan(self, uid, name, state, force_revision=False):
        """Upsert a plan; add a revision when forced, on the first save, or when the last revision is older
        than REVISION_EVERY and differs. Returns (updated_at, revision id or None)."""
        now = self._clock()
        raw = _dumps(state)
        sealed = self._keys.seal(raw, f"plans|{uid}")
        with self._tx() as conn:
            pid = conn.execute("SELECT id FROM plans WHERE uid = ? AND name = ?", (uid, name)).fetchone()
            if pid is None:
                if conn.execute("SELECT COUNT(*) FROM plans WHERE uid = ?", (uid,)).fetchone()[0] >= config.MAX_PLANS:
                    raise StorageError(f"at most {config.MAX_PLANS} plans per student")
            used = conn.execute("""SELECT COALESCE(SUM(LENGTH(p.state_enc)), 0)
                                          + COALESCE((SELECT SUM(LENGTH(r.state_enc)) FROM revisions r
                                                      JOIN plans q ON q.id = r.plan_id WHERE q.uid = ?), 0)
                                   FROM plans p WHERE p.uid = ?""", (uid, uid)).fetchone()[0]
            if used + 2 * len(sealed) > config.MAX_USER_BYTES:
                raise StorageError("storage limit reached: delete some plans first")
            conn.execute("""INSERT INTO plans (uid, name, state_enc, created_at, updated_at) VALUES (?, ?, ?, ?, ?)
                            ON CONFLICT (uid, name) DO UPDATE SET state_enc = excluded.state_enc,
                              updated_at = excluded.updated_at""", (uid, name, sealed, now, now))
            plan_id = conn.execute("SELECT id FROM plans WHERE uid = ? AND name = ?", (uid, name)).fetchone()[0]
            last = conn.execute("SELECT state_enc, saved_at FROM revisions WHERE plan_id = ? ORDER BY saved_at DESC, id DESC "
                                "LIMIT 1", (plan_id,)).fetchone()
            due = last is None or (now - last["saved_at"] >= config.REVISION_EVERY
                                   and self._keys.open(last["state_enc"], f"revisions|{uid}") != raw)
            revision = None
            if force_revision or due:
                revision = conn.execute("INSERT INTO revisions (plan_id, state_enc, saved_at) VALUES (?, ?, ?)",
                                        (plan_id, self._keys.seal(raw, f"revisions|{uid}"), now)).lastrowid
                conn.execute("""DELETE FROM revisions WHERE plan_id = ? AND id NOT IN
                                (SELECT id FROM revisions WHERE plan_id = ? ORDER BY saved_at DESC, id DESC LIMIT ?)""",
                             (plan_id, plan_id, config.MAX_REVISIONS))
        return now, revision

    def delete_plan(self, uid, name):
        with self._tx() as conn:
            return conn.execute("DELETE FROM plans WHERE uid = ? AND name = ?", (uid, name)).rowcount

    def list_revisions(self, uid, name):
        """Revisions of one of the user's plans, newest first."""
        with self._read() as conn:
            rows = conn.execute("""SELECT r.id, r.state_enc, r.saved_at FROM revisions r JOIN plans p ON p.id = r.plan_id
                                   WHERE p.uid = ? AND p.name = ? ORDER BY r.saved_at DESC, r.id DESC""",
                                (uid, name)).fetchall()
        return [{"id": r["id"], "state": self._open("revisions", uid, r["state_enc"]), "saved_at": r["saved_at"]}
                for r in rows]

    def get_revision(self, uid, revision_id):
        """One revision, only if it belongs to one of this user's plans."""
        with self._read() as conn:
            r = conn.execute("""SELECT r.id, r.state_enc, r.saved_at, p.name FROM revisions r
                                JOIN plans p ON p.id = r.plan_id WHERE r.id = ? AND p.uid = ?""",
                             (revision_id, uid)).fetchone()
        if r is None:
            return None
        return {"id": r["id"], "plan": r["name"], "saved_at": r["saved_at"],
                "state": self._open("revisions", uid, r["state_enc"])}

    def export_plans(self, uid):
        """Every plan of the user with its revisions, decrypted."""
        with self._read() as conn:
            plans = conn.execute("SELECT id, name, state_enc, created_at, updated_at FROM plans WHERE uid = ? "
                                 "ORDER BY name", (uid,)).fetchall()
            out = []
            for p in plans:
                revs = conn.execute("SELECT id, state_enc, saved_at FROM revisions WHERE plan_id = ? "
                                    "ORDER BY saved_at, id", (p["id"],)).fetchall()
                out.append({"name": p["name"], "created_at": p["created_at"], "updated_at": p["updated_at"],
                            "state": self._open("plans", uid, p["state_enc"]),
                            "revisions": [{"id": r["id"], "saved_at": r["saved_at"],
                                           "state": self._open("revisions", uid, r["state_enc"])} for r in revs]})
        return out

    # ---------------------------------------------------------------- statistics snapshots
    def put_stats(self, uid, skey, data):
        """Write a statistics snapshot if the account `uid` has the statistics consent at this very moment.

        The check runs in the same transaction as the write, so a save that was already under way can't bring a
        snapshot back after the student withdrew. Returns True when the snapshot was written.
        """
        with self._tx() as conn:
            return conn.execute("""INSERT INTO stats_snapshots (skey, data_enc, updated_at)
                                   SELECT ?, ?, ? WHERE EXISTS (SELECT 1 FROM users WHERE uid = ? AND stats_consent = 1)
                                   ON CONFLICT (skey) DO UPDATE SET data_enc = excluded.data_enc,
                                     updated_at = excluded.updated_at""",
                                (skey, self._seal("stats_snapshots", skey, data), self._clock(), uid)).rowcount > 0

    def get_stats(self, skey):
        with self._read() as conn:
            r = conn.execute("SELECT data_enc FROM stats_snapshots WHERE skey = ?", (skey,)).fetchone()
        return None if r is None else self._open("stats_snapshots", skey, r["data_enc"])

    def delete_stats(self, skey):
        self._note_deletion("stats", skey)
        with self._tx() as conn:
            conn.execute("DELETE FROM stats_snapshots WHERE skey = ?", (skey,))

    def all_stats(self):
        with self._read() as conn:
            rows = conn.execute("SELECT skey, data_enc FROM stats_snapshots").fetchall()
        return [self._open("stats_snapshots", r["skey"], r["data_enc"]) for r in rows]

    # ---------------------------------------------------------------- purge
    def purge_consent_only(self, before):
        """Delete the consent rows of students with no account whose last consent is older than `before`."""
        with self._tx() as conn:
            return conn.execute("""DELETE FROM consents WHERE uid IN (
                                     SELECT c.uid FROM consents c LEFT JOIN users u ON u.uid = c.uid
                                     WHERE u.uid IS NULL GROUP BY c.uid HAVING MAX(c.at) < ?)""", (before,)).rowcount

    def purge_stats_before(self, before):
        """Drop statistics snapshots not updated since `before` (catches any orphan)."""
        with self._tx() as conn:
            return conn.execute("DELETE FROM stats_snapshots WHERE updated_at < ?", (before,)).rowcount

    # ---------------------------------------------------------------- deletion journal
    def replay_deletions(self):
        """Delete again what students deleted since the journal's oldest entry: after a backup was restored,
        this removes the accounts, consents and snapshots it brought back. Safe to run at any time."""
        with self._journal() as journal:
            entries = journal.execute("SELECT at, what, key FROM deletions ORDER BY at").fetchall()
        counts = dict.fromkeys(REPLAY, 0)
        with self._tx() as conn:
            for at, what, key in entries:
                if what in REPLAY:
                    counts[what] += conn.execute(REPLAY[what], (key, at)).rowcount
        return counts

    def prune_deletions(self, before):
        """Forget journal entries older than `before`: no backup that old is kept."""
        with self._journal() as conn:
            return conn.execute("DELETE FROM deletions WHERE at < ?", (before,)).rowcount


def backup(source_path, dest_path):
    """Consistent copy of a live database with SQLite's backup API, then PRAGMA integrity_check.

    Raises StorageError (and removes the copy) when the check fails.
    """
    src = sqlite3.connect(source_path, timeout=30)
    dst = sqlite3.connect(dest_path)
    try:
        src.backup(dst)
        result = dst.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        dst.close()
        src.close()
    if result != "ok":
        os.remove(dest_path)
        raise StorageError(f"backup failed its integrity check: {result}")
