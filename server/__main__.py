"""python -m server: read the config, open the database, serve HTTP, and purge once a day."""
import logging
import signal
import sys
import threading

from . import app as web
from . import config, crypto, ft_api, maintenance, notify, storage

log = logging.getLogger("server")

FIRST_PURGE_AFTER = 60
PURGE_EVERY = 24 * 3600


def purge_daily(store, keys, stop):
    delay = FIRST_PURGE_AFTER
    while not stop.wait(delay):
        try:
            log.info("daily purge: %s", maintenance.purge(store, keys))
        except Exception:
            log.exception("daily purge failed")
        delay = PURGE_EVERY


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        cfg = config.load()
        keys = crypto.Keys(cfg.secret)
        store = storage.Storage(cfg.db_path, keys)
    except (config.ConfigError, storage.StorageError, OSError) as e:
        log.error("cannot start: %s", e)
        return 1
    replayed = store.replay_deletions()          # a no-op, unless a restored backup brought deleted rows back
    if any(replayed.values()):
        log.warning("deleted again what a restored backup brought back: %s", replayed)
    catalog = ft_api.Catalog.load(cfg.data_dir)
    notifier = notify.Notifier(cfg.gotify_url, cfg.gotify_token, user_agent=f"42Roadmap (+{cfg.base_url})")
    application = web.App(cfg, store, keys, ft_api.FtClient(cfg, catalog, notifier), catalog)
    server = web.make_server(application, cfg.host, cfg.port)
    stop = threading.Event()
    threading.Thread(target=purge_daily, args=(store, keys, stop), name="purge", daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    log.info("42Roadmap at %s, listening on %s:%d%s", cfg.base_url, cfg.host, cfg.port,
             " (dev login on)" if cfg.dev_login else "")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
