"""Retention and backups.

    python -m server.maintenance purge          delete what 24 months of inactivity no longer justify
    python -m server.maintenance backup DIR     verified copy of the database into DIR, keeping the 7 newest
"""
import logging
import os
import re
import sys
import time

from . import config, crypto, stats, storage

log = logging.getLogger("server.maintenance")

KEEP_BACKUPS = 7
BACKUP_RE = re.compile(r"^roadmap-\d{8}-\d{6}\.sqlite$")


def purge(store, keys, now=None):
    """Delete accounts with no login for 24 months (with their cache, plans, revisions and statistics),
    consent rows of students without an account 24 months after their last consent, stale snapshots, and
    deletion-journal entries older than any backup."""
    now = time.time() if now is None else now
    cutoff = now - config.INACTIVITY_PURGE
    users = store.inactive_users(cutoff)
    for uid in users:
        try:
            profile = store.get_cache(uid)
        except crypto.CryptoError:
            profile = None          # unreadable: the stale-snapshot sweep below still catches its statistics
        if profile:
            stats.forget(store, keys, profile["id"])
        store.delete_user(uid)
    return {"users": len(users), "consent_rows": store.purge_consent_only(cutoff),
            "stale_snapshots": store.purge_stats_before(cutoff),
            "journal_entries": store.prune_deletions(now - config.JOURNAL_KEEP)}


def backup(db_path, dest_dir, keep=KEEP_BACKUPS, now=None):
    """Write roadmap-YYYYmmdd-HHMMSS.sqlite into dest_dir, check it, and delete all but the `keep` newest."""
    if not os.path.isfile(db_path):
        raise storage.StorageError(f"no database at {db_path}")
    os.makedirs(dest_dir, exist_ok=True)
    name = time.strftime("roadmap-%Y%m%d-%H%M%S.sqlite", time.gmtime(time.time() if now is None else now))
    path = os.path.join(dest_dir, name)
    storage.backup(db_path, path)
    for old in sorted(f for f in os.listdir(dest_dir) if BACKUP_RE.match(f))[:-keep]:
        os.remove(os.path.join(dest_dir, old))
    return path


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv != ["purge"] and not (len(argv) == 2 and argv[0] == "backup"):
        print(__doc__, file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        cfg = config.load()
        if argv[0] == "purge":
            keys = crypto.Keys(cfg.secret)
            log.info("purged: %s", purge(storage.Storage(cfg.db_path, keys), keys))
        else:
            log.info("backup written: %s", backup(cfg.db_path, argv[1]))
    except (config.ConfigError, storage.StorageError) as e:
        log.error("%s", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
