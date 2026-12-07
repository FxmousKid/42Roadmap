"""storage.py: schema guard, encryption at the boundary, revisions, limits and owner scoping."""
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

import support
from server import config, storage
from server.crypto import CryptoError, Keys

def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


PROFILE = {"id": 900042, "login": "dev-student", "campus": "Paris", "campus_id": 1, "level": 9.4,
           "done": {"42cursus-ft_ls": 100}, "in_progress": [], "history": [], "events": 5, "fetched_at": support.T0}


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="42roadmap-test-")
        self.path = os.path.join(self.tmp, "db", "roadmap.sqlite")
        self.clock = support.Clock()
        self.keys = Keys(os.urandom(32))
        self.store = storage.Storage(self.path, self.keys, self.clock)
        self.uid = self.keys.uid(900042)
        self.store.save_user(self.uid, "dev-student", "Paris", stats=False)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sql(self, query, args=()):
        conn = sqlite3.connect(self.path)
        try:
            with conn:
                return conn.execute(query, args).fetchall()
        finally:
            conn.close()

    def test_schema_version_and_wal(self):
        self.assertEqual(self.sql("SELECT value FROM meta WHERE key = 'schema_version'"), [("1",)])
        self.assertEqual(self.sql("PRAGMA journal_mode"), [("wal",)])
        storage.Storage(self.path, self.keys, self.clock)       # reopening is a no-op

    def test_refuses_a_database_from_another_program_without_touching_it(self):
        other = os.path.join(self.tmp, "other dir", "other.sqlite")
        os.makedirs(os.path.dirname(other))
        # another program's WAL database, left with frames not yet checkpointed (its process died)
        script = ("import os, sqlite3, sys; c = sqlite3.connect(sys.argv[1]); c.execute('PRAGMA journal_mode=WAL');"
                  "c.execute('PRAGMA wal_autocheckpoint=0');"
                  "c.execute('CREATE TABLE plans (id INTEGER PRIMARY KEY, login TEXT, state_json TEXT)');"
                  "c.execute(\"INSERT INTO plans (login, state_json) VALUES ('someone', '{}')\"); c.commit(); os._exit(0)")
        subprocess.run([sys.executable, "-c", script, other], check=True)
        before = {suffix: digest(other + suffix) for suffix in ("", "-wal")}
        self.assertGreater(os.path.getsize(other + "-wal"), 0)
        with self.assertRaises(storage.StorageError):
            storage.Storage(other, self.keys)
        self.assertEqual({suffix: digest(other + suffix) for suffix in ("", "-wal")}, before,
                         "neither the database nor its WAL was modified")

    def test_refuses_a_newer_schema(self):
        self.sql("UPDATE meta SET value = '99' WHERE key = 'schema_version'")
        with self.assertRaises(storage.StorageError):
            storage.Storage(self.path, self.keys)

    def test_values_are_sealed_with_table_and_uid(self):
        self.store.put_cache(self.uid, PROFILE)
        self.assertEqual(self.store.get_cache(self.uid), PROFILE)
        self.assertEqual(self.store.get_user(self.uid)["login"], "dev-student")
        blob = self.sql("SELECT data_enc FROM intra_cache")[0][0]
        self.assertNotIn(b"dev-student", blob)
        # a row copied under another uid can't be read
        other = self.keys.uid(900043)
        self.store.save_user(other, "other-student", "Paris", stats=False)
        self.sql("INSERT INTO intra_cache (uid, data_enc, fetched_at) VALUES (?, ?, 0)", (other, blob))
        with self.assertRaises(CryptoError):
            self.store.get_cache(other)

    def test_tampered_plan_is_refused(self):
        self.store.save_plan(self.uid, "main", {"rows": []})
        blob = bytearray(self.sql("SELECT state_enc FROM plans")[0][0])
        blob[20] ^= 0xFF
        self.sql("UPDATE plans SET state_enc = ?", (bytes(blob),))
        with self.assertRaises(CryptoError):
            self.store.get_plan(self.uid, "main")

    def test_revisions_are_capped(self):
        for i in range(config.MAX_REVISIONS + 5):
            self.clock.advance(1)
            self.store.save_plan(self.uid, "main", {"i": i}, force_revision=True)
        revisions = self.store.list_revisions(self.uid, "main")
        self.assertEqual(len(revisions), config.MAX_REVISIONS)
        self.assertEqual(revisions[0]["state"], {"i": config.MAX_REVISIONS + 4})
        self.assertEqual(revisions[-1]["state"], {"i": 5})

    def test_automatic_revisions(self):
        _, first = self.store.save_plan(self.uid, "main", {"v": 1})
        self.assertIsNotNone(first, "the first save starts the history")
        self.clock.advance(60)
        self.assertIsNone(self.store.save_plan(self.uid, "main", {"v": 2})[1])
        self.clock.advance(config.REVISION_EVERY)
        self.assertIsNotNone(self.store.save_plan(self.uid, "main", {"v": 3})[1])
        self.clock.advance(config.REVISION_EVERY)
        self.assertIsNone(self.store.save_plan(self.uid, "main", {"v": 3})[1], "unchanged: no new revision")

    def test_plan_count_limit(self):
        for i in range(config.MAX_PLANS):
            self.store.save_plan(self.uid, f"p{i}", {})
        with self.assertRaises(storage.StorageError):
            self.store.save_plan(self.uid, "one-too-many", {})
        self.store.save_plan(self.uid, "p0", {"still": "updatable"})

    def test_revision_lookup_is_scoped_to_its_owner(self):
        _, rev = self.store.save_plan(self.uid, "main", {"v": 1})
        other = self.keys.uid(900043)
        self.store.save_user(other, "other-student", "Paris", stats=False)
        self.assertIsNone(self.store.get_revision(other, rev))
        self.assertEqual(self.store.list_revisions(other, "main"), [])
        self.assertEqual(self.store.get_revision(self.uid, rev)["plan"], "main")

    def test_deleting_the_account_cascades(self):
        self.store.put_cache(self.uid, PROFILE)
        self.store.save_plan(self.uid, "main", {"v": 1}, force_revision=True)
        self.store.add_consent(self.uid, "save", True)
        self.store.delete_user(self.uid)
        for table in ("users", "intra_cache", "plans", "revisions"):
            self.assertEqual(self.sql(f"SELECT COUNT(*) FROM {table}"), [(0,)], table)
        self.assertEqual(len(self.store.consents(self.uid)), 1, "consent proof stays until asked otherwise")

    def test_deleted_rows_leave_no_bytes_behind(self):
        """secure_delete: what a student deletes is zeroed in the file, so new backups don't carry it either."""
        self.store.put_cache(self.uid, PROFILE)
        self.store.save_plan(self.uid, "main", {"rows": ["x" * 6000]}, force_revision=True)   # spans pages
        blobs = [r[0] for r in self.sql(
            "SELECT state_enc FROM plans UNION ALL SELECT state_enc FROM revisions UNION ALL "
            "SELECT data_enc FROM intra_cache UNION ALL SELECT login_enc FROM users")]
        self.store.delete_user(self.uid)
        self.sql("PRAGMA wal_checkpoint(TRUNCATE)")
        backup = os.path.join(self.tmp, "backup.sqlite")
        storage.backup(self.path, backup)
        for path in (self.path, self.path + "-wal", backup):
            if not os.path.exists(path):
                continue
            with open(path, "rb") as f:
                raw = f.read()
            for blob in blobs:
                chunks = [blob[i:i + 48] for i in range(0, len(blob) - 48, 48)]
                self.assertFalse(any(c in raw for c in chunks), f"deleted bytes left in {os.path.basename(path)}")

    def test_statistics_need_the_consent_when_written(self):
        skey = self.keys.stats_key(900042)
        self.assertFalse(self.store.put_stats(self.uid, skey, {"v": 1}), "this account didn't opt in")
        self.store.save_user(self.uid, "dev-student", "Paris", stats=True)
        self.assertTrue(self.store.put_stats(self.uid, skey, {"v": 1}))
        self.assertTrue(self.store.put_stats(self.uid, skey, {"v": 2}))
        self.assertEqual(self.store.get_stats(skey), {"v": 2})
        # a plan save that read the consent before the student withdrew it writes nothing
        self.store.save_user(self.uid, "dev-student", "Paris", stats=False)
        self.store.delete_stats(skey)
        self.assertFalse(self.store.put_stats(self.uid, skey, {"v": 3}))
        self.store.delete_user(self.uid)
        self.assertFalse(self.store.put_stats(self.uid, skey, {"v": 4}))
        self.assertIsNone(self.store.get_stats(skey))

    def test_lead_plan(self):
        self.assertIsNone(self.store.lead_plan(self.uid))
        self.store.save_plan(self.uid, "b", {"v": "b"})
        self.clock.advance(1)
        self.store.save_plan(self.uid, "c", {"v": "c"})
        self.assertEqual(self.store.lead_plan(self.uid), {"name": "c", "state": {"v": "c"}}, "the latest saved")
        self.clock.advance(1)
        self.store.save_plan(self.uid, "main", {"v": "m"})
        self.clock.advance(1)
        self.store.save_plan(self.uid, "b", {"v": "b2"})
        self.assertEqual(self.store.lead_plan(self.uid), {"name": "main", "state": {"v": "m"}}, "main comes first")

    def test_plans_need_an_account(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.save_plan(self.keys.uid(1), "main", {})

    def test_consents_record_the_policy_version(self):
        self.store.add_consent(self.uid, "stats", False)
        self.assertEqual(self.store.consents(self.uid), [
            {"kind": "stats", "granted": False, "policy_version": config.POLICY_VERSION, "at": support.T0}])
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.add_consent(self.uid, "email", True)

    def test_touch_is_throttled(self):
        self.clock.advance(600)
        self.store.touch_user(self.uid)
        self.assertEqual(self.store.get_user(self.uid)["last_seen_at"], support.T0)
        self.clock.advance(3000)
        self.store.touch_user(self.uid)
        self.assertEqual(self.store.get_user(self.uid)["last_seen_at"], support.T0 + 3600)


if __name__ == "__main__":
    unittest.main()
