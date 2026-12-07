"""maintenance.py: the 24-month purge and verified, rotated backups."""
import contextlib
import os
import shutil
import sqlite3
import tempfile
import unittest

import support
from server import config, maintenance, stats, storage
from server.crypto import Keys

MONTHS_25 = 25 * 30.5 * 24 * 3600


def profile(ft_id):
    return {"id": ft_id, "login": f"student-{ft_id}", "campus": "Paris", "campus_id": 1, "level": 9.4,
            "done": {}, "in_progress": [], "history": [], "events": 5, "fetched_at": support.T0}


class PurgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="42roadmap-test-")
        self.clock = support.Clock()
        self.keys = Keys(os.urandom(32))
        self.store = storage.Storage(os.path.join(self.tmp, "roadmap.sqlite"), self.keys, self.clock)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def saver(self, ft_id):
        uid = self.keys.uid(ft_id)
        self.store.add_consent(uid, "read", True)
        self.store.save_user(uid, f"student-{ft_id}", "Paris", stats=True)
        self.store.put_cache(uid, profile(ft_id))
        self.store.save_plan(uid, "main", {"rows": []}, force_revision=True)
        self.assertTrue(stats.record(self.store, self.keys, uid, profile(ft_id), {"rows": []}, set(), set()))
        return uid

    def test_purge(self):
        old_saver = self.saver(1)
        old_reader = self.keys.uid(3)
        self.store.add_consent(old_reader, "read", True)
        self.clock.advance(MONTHS_25)
        recent_saver = self.saver(2)
        recent_reader = self.keys.uid(4)
        self.store.add_consent(recent_reader, "read", True)

        counts = maintenance.purge(self.store, self.keys, self.clock())

        self.assertEqual(counts, {"users": 1, "consent_rows": 2, "stale_snapshots": 0, "journal_entries": 0})
        self.assertIsNone(self.store.get_user(old_saver))
        self.assertIsNone(self.store.get_stats(self.keys.stats_key(1)))
        self.assertEqual(self.store.consents(old_saver), [])
        self.assertEqual(self.store.consents(old_reader), [])
        self.assertIsNotNone(self.store.get_user(recent_saver))
        self.assertIsNotNone(self.store.get_stats(self.keys.stats_key(2)))
        self.assertEqual(len(self.store.list_plans(recent_saver)), 1)
        self.assertEqual(len(self.store.consents(recent_reader)), 1)

    def test_activity_keeps_an_account(self):
        uid = self.saver(1)
        self.clock.advance(config.INACTIVITY_PURGE - 3600)
        self.store.touch_user(uid)
        self.clock.advance(7200)
        self.assertEqual(maintenance.purge(self.store, self.keys, self.clock())["users"], 0)
        self.assertEqual(len(self.store.consents(uid)), 1, "an account keeps its consent proof")

    def test_orphan_snapshots_expire(self):
        conn = sqlite3.connect(self.store.path)
        with conn:
            conn.execute("INSERT INTO stats_snapshots (skey, data_enc, updated_at) VALUES ('orphan', x'00', ?)",
                         (self.clock(),))
        conn.close()
        self.clock.advance(MONTHS_25)
        self.assertEqual(maintenance.purge(self.store, self.keys, self.clock())["stale_snapshots"], 1)

    def test_the_deletion_journal_is_pruned(self):
        self.store.delete_user(self.saver(1))
        self.clock.advance(config.JOURNAL_KEEP - 60)
        self.store.delete_stats(self.keys.stats_key(2))
        self.clock.advance(120)
        self.assertEqual(maintenance.purge(self.store, self.keys, self.clock())["journal_entries"], 1)
        self.assertEqual(maintenance.purge(self.store, self.keys, self.clock())["journal_entries"], 0)


class RestoreTest(unittest.TestCase):
    """A restored backup brings back what students deleted after it was taken; the deletion journal, kept in
    its own file, deletes it again."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="42roadmap-test-")
        self.db = os.path.join(self.tmp, "roadmap.sqlite")
        self.clock = support.Clock()
        self.keys = Keys(os.urandom(32))
        self.store = storage.Storage(self.db, self.keys, self.clock)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def saver(self, ft_id):
        uid = self.keys.uid(ft_id)
        self.store.add_consent(uid, "read", True)
        self.store.save_user(uid, f"student-{ft_id}", "Paris", stats=True)
        self.store.put_cache(uid, profile(ft_id))
        self.store.save_plan(uid, "main", {"rows": []})
        stats.record(self.store, self.keys, uid, profile(ft_id), {"rows": []}, set(), set())
        return uid

    def test_deletions_survive_a_restore(self):
        gone, back, kept = self.saver(1), self.saver(2), self.saver(3)
        backup = maintenance.backup(self.db, os.path.join(self.tmp, "backups"), now=self.clock())
        self.clock.advance(3600)
        # student 1 deletes everything; student 2 stops saving, then comes back and saves again
        stats.forget(self.store, self.keys, 1)
        self.store.delete_user(gone)
        self.store.delete_consents(gone)
        stats.forget(self.store, self.keys, 2)
        self.store.delete_user(back)
        self.clock.advance(3600)
        self.store.save_user(back, "student-2", "Paris", stats=False)
        nothing = {"account": 0, "consents": 0, "stats": 0}
        self.assertEqual(self.store.replay_deletions(), nothing, "on a live database, replaying changes nothing")
        self.assertIsNotNone(self.store.get_user(back), "a student who came back keeps the new account")

        # the database is lost: the backup is copied over it, the journal stays
        for suffix in ("", "-wal", "-shm"):
            with contextlib.suppress(FileNotFoundError):
                os.remove(self.db + suffix)
        shutil.copy(backup, self.db)
        restored = storage.Storage(self.db, self.keys, self.clock)
        self.assertIsNotNone(restored.get_user(gone), "the backup brought the deleted account back")
        self.assertEqual(restored.replay_deletions(), {"account": 2, "consents": 1, "stats": 2})
        self.assertIsNone(restored.get_user(gone))
        self.assertEqual(restored.consents(gone), [])
        self.assertIsNone(restored.get_user(back))
        self.assertEqual(len(restored.consents(back)), 1, "withdrawing saving keeps the consent proof")
        for ft_id in (1, 2):
            self.assertIsNone(restored.get_stats(self.keys.stats_key(ft_id)))
        self.assertIsNotNone(restored.get_user(kept))
        self.assertIsNotNone(restored.get_stats(self.keys.stats_key(3)))
        self.assertEqual(restored.replay_deletions(), nothing)


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="42roadmap-test-")
        self.db = os.path.join(self.tmp, "roadmap.sqlite")
        self.keys = Keys(os.urandom(32))
        store = storage.Storage(self.db, self.keys)
        uid = self.keys.uid(1)
        store.save_user(uid, "student-1", "Paris", stats=False)
        store.save_plan(uid, "main", {"rows": [1, 2, 3]})

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_backup_is_verified_readable_and_rotated(self):
        dest = os.path.join(self.tmp, "backups")
        paths = [maintenance.backup(self.db, dest, now=support.T0 + 86400 * i) for i in range(9)]
        kept = sorted(os.listdir(dest))
        self.assertEqual(len(kept), maintenance.KEEP_BACKUPS)
        self.assertEqual(kept, sorted(os.path.basename(p) for p in paths[2:]))
        conn = sqlite3.connect(paths[-1])
        self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        conn.close()
        restored = storage.Storage(paths[-1], self.keys)
        self.assertEqual(restored.get_plan(self.keys.uid(1), "main")["state"], {"rows": [1, 2, 3]})

    def test_other_files_are_left_alone(self):
        dest = os.path.join(self.tmp, "backups")
        os.makedirs(dest)
        open(os.path.join(dest, "notes.txt"), "w").close()
        for i in range(8):
            maintenance.backup(self.db, dest, now=support.T0 + i)
        self.assertIn("notes.txt", os.listdir(dest))

    def test_missing_database(self):
        with self.assertRaises(storage.StorageError):
            maintenance.backup(os.path.join(self.tmp, "nope.sqlite"), os.path.join(self.tmp, "b"))

    def test_cli_usage(self):
        with open(os.devnull, "w") as null:
            with contextlib.redirect_stderr(null):
                self.assertEqual(maintenance.main([]), 2)
                self.assertEqual(maintenance.main(["backup"]), 2)
                self.assertEqual(maintenance.main(["purge", "extra"]), 2)


if __name__ == "__main__":
    unittest.main()
