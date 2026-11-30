"""Network-login sessions and the wrong-passcode limits (docs/lan.md).

Sessions live in ``<pm home>/lan-sessions.json`` (mode 0600), keyed by the
SHA-256 of the cookie, so the file opens nothing: ``{hash: {created,
expires, addr, agent, pc}}``. ``pc`` is the passcode's id
(``lan_passcode.record_id``): a new passcode ends every older session. The
server re-reads the file when it changes, so ``pm lan logout-all`` reaches
a running board. :class:`Limiter` is in memory. Standard library only."""

import hashlib
import json
import os
import secrets
import threading
import time

FILE = "lan-sessions.json"
SESSION_S = 30 * 24 * 3600
MAX_SESSIONS = 50          # the oldest goes first
COOKIE_PREFIX = "pm_lan_"


def path(home=None):
    if home is None:
        from pmtool import paths
        home = paths.pm_home()
    return os.path.join(home, FILE)


def token_hash(token):
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


def _read(p):
    try:
        with open(p) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items()
            if isinstance(k, str) and isinstance(v, dict)
            and isinstance(v.get("expires"), (int, float))}


def _write(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = "%s.%s.tmp" % (p, secrets.token_hex(4))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, sort_keys=True)
            f.write("\n")
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class Store:
    """The session file, cached by its stat and re-read when it changes."""

    def __init__(self, p):
        self.path = p
        self._lock = threading.Lock()
        self._stamp = None
        self._data = {}

    def _stat(self):
        try:
            st = os.stat(self.path)
            return (st.st_ino, st.st_size, st.st_mtime_ns)
        except OSError:
            return None

    def _load(self):
        stamp = self._stat()
        if stamp != self._stamp:
            self._data = _read(self.path) if stamp else {}
            self._stamp = stamp
        return self._data

    def _save(self, data):
        _write(self.path, data)
        self._data, self._stamp = data, self._stat()

    def create(self, pc, addr, agent, now=None):
        """A new session; returns the cookie value (only the caller has
        it)."""
        now = time.time() if now is None else now
        token = secrets.token_urlsafe(32)  # 256 bits
        with self._lock:
            data = {k: v for k, v in self._load().items()
                    if v["expires"] > now}
            data[token_hash(token)] = {
                "created": int(now), "expires": int(now + SESSION_S),
                "addr": str(addr)[:64], "agent": str(agent or "")[:120],
                "pc": pc}
            if len(data) > MAX_SESSIONS:
                for k in sorted(data, key=lambda k: data[k]["created"])[
                        :len(data) - MAX_SESSIONS]:
                    del data[k]
            self._save(data)
        return token

    def check(self, token, pc, now=None):
        """The session record for cookie ``token`` if it is live and was
        made with passcode ``pc``, else None."""
        if not token or not pc:
            return None
        now = time.time() if now is None else now
        with self._lock:
            rec = self._load().get(token_hash(token))
        if rec and rec["expires"] > now and rec.get("pc") == pc:
            return rec
        return None

    def end(self, token):
        with self._lock:
            data = dict(self._load())
            if data.pop(token_hash(token), None) is None:
                return False
            self._save(data)
            return True

    def end_all(self):
        with self._lock:
            n = len(self._load())
            self._save({})
            return n

    def live(self, pc, now=None):
        now = time.time() if now is None else now
        with self._lock:
            data = self._load()
        return [v for v in data.values()
                if v["expires"] > now and v.get("pc") == pc]


class Limiter:
    """Wrong-passcode limits: per address and over all addresses, in a
    rolling window; and at most ``checks`` passcode checks at once."""

    WINDOW_S = 15 * 60
    PER_ADDR = 5
    GLOBAL = 30
    LOCK_S = 15 * 60
    DELAY_S = 1.0
    CHECKS = 2

    def __init__(self):
        self._lock = threading.Lock()
        self._fails = {}       # addr -> [times]
        self._all = []         # times
        self._locked = {}      # addr -> until
        self._global_until = 0.0
        self.checks = threading.BoundedSemaphore(self.CHECKS)

    def _prune(self, now):
        cut = now - self.WINDOW_S
        self._all = [t for t in self._all if t > cut]
        for a in list(self._fails):
            self._fails[a] = [t for t in self._fails[a] if t > cut]
            if not self._fails[a]:
                del self._fails[a]
        for a in list(self._locked):
            if self._locked[a] <= now:
                del self._locked[a]

    def blocked(self, addr, now=None):
        """Seconds until ``addr`` may try again (0: it may)."""
        now = time.monotonic() if now is None else now
        with self._lock:
            self._prune(now)
            until = max(self._locked.get(addr, 0.0), self._global_until)
            return max(0.0, until - now)

    def failed(self, addr, now=None):
        now = time.monotonic() if now is None else now
        with self._lock:
            self._prune(now)
            self._fails.setdefault(addr, []).append(now)
            self._all.append(now)
            if len(self._fails[addr]) >= self.PER_ADDR:
                self._locked[addr] = now + self.LOCK_S
            if len(self._all) >= self.GLOBAL:
                self._global_until = now + self.LOCK_S

    def succeeded(self, addr):
        with self._lock:
            self._fails.pop(addr, None)
