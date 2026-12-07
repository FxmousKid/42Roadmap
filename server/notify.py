"""Optional Gotify alerts for the operator, at most one per hour per kind."""
import json
import logging
import threading
import time
import urllib.request

log = logging.getLogger(__name__)

ALERT_EVERY = 3600


class Notifier:
    def __init__(self, url="", token="", user_agent="42Roadmap", opener=urllib.request.urlopen, clock=time.monotonic):
        self._url = url.rstrip("/")
        self._token = token
        self._user_agent = user_agent
        self._opener = opener
        self._clock = clock
        self._last = {}
        self._lock = threading.Lock()

    @property
    def configured(self):
        return bool(self._url and self._token)

    def alert(self, kind, title, message):
        """Log the problem; push it to Gotify unless the same kind was sent within the hour. True if sent."""
        log.error("%s: %s", title, message)
        if not self.configured:
            return False
        with self._lock:
            now = self._clock()
            last = self._last.get(kind)
            if last is not None and now - last < ALERT_EVERY:
                return False
            self._last[kind] = now
        body = json.dumps({"title": title, "message": message, "priority": 8}).encode()
        req = urllib.request.Request(self._url + "/message", data=body, method="POST", headers={
            "Content-Type": "application/json", "X-Gotify-Key": self._token, "User-Agent": self._user_agent})
        try:
            with self._opener(req, timeout=5) as resp:
                resp.read()
        except OSError as e:
            log.warning("Gotify alert not delivered: %s", type(e).__name__)
            return False
        return True
