"""Where ``pm`` keeps model API keys: the macOS Keychain or a 0600 file.

One interface, two backends::

    store = get_backend(db_path)        # or KeychainBackend() / FileBackend()
    store.set_key(name, key)            # add or replace
    store.get_key(name)                 # the key, or None
    store.has_key(name)                 # bool, without reading the key
    store.delete_key(name)              # True if one was removed
    store.backend_name                  # "keychain" or "file"

``name`` is a registered model name (:func:`pmtool.models.check_name`).
Keys must be 1..4096 printable ASCII characters with no whitespace
(:func:`check_key`). The SQLite DB never holds a key; it only records
``has_key`` and the last 4 characters (``models.set_key_state``).

**Choosing a backend.** ``PM_SECRETS=file`` or ``PM_SECRETS=keychain``
forces one. Otherwise: when the DB is not the user's real one
(``home.default_db_paths``: ``~/.skillpm/pm.db``, the older
``~/.servicepm/pm.db`` and ``~/.claude/pm/pm.db``, or where ``pm home
migrate --to`` moved it; ``PM_DB`` points elsewhere: tests, temp DBs) the
file backend next to that DB is used, so a test never touches the real
Keychain; else the Keychain on macOS when ``/usr/bin/security`` exists;
else the file backend.

**Keychain** (``KeychainBackend``): generic passwords with service
``claude-pm`` and account = the model name, managed with
``/usr/bin/security`` called with argument lists (never a shell). Writing
uses ``security -i`` and sends the ``add-generic-password`` command on
**stdin**, so the key is never in any process's argv (``ps`` shows only
``security -i``). It lives in the pipe buffer and in the memory of ``pm``
and ``security`` for the few milliseconds the call takes. Reading uses
``find-generic-password -w``, which prints the key to a pipe read by
``pm``; the model name (not secret) is visible in ``ps``. macOS may show
an access prompt the first time another program reads the item.

**File** (``FileBackend``): ``secrets.json`` in the DB's directory,
``{"version": 1, "keys": {name: key}}``. The directory is created 0700
when ``pm`` creates it (an existing directory is left as it is); the file
is always written 0600 through a temporary file in the same directory
(``mkstemp``, fsync, ``os.replace``), under an ``flock`` so two ``pm``
processes don't lose each other's writes. On read, a file that is not a
regular file, not owned by the user, or readable/writable by group or
others produces a warning on stderr (the key is still read; the next write
rewrites it 0600). The key is in plain text on disk, protected by file
permissions only.

Error messages and ``repr`` never contain a key.
"""

import errno
import json
import os
import stat
import subprocess
import sys
import tempfile

try:
    import fcntl
except ImportError:  # pragma: no cover - not on Unix
    fcntl = None

from pmtool import db
from pmtool.models import check_name

SERVICE = "claude-pm"
SECURITY = "/usr/bin/security"
FILE_NAME = "secrets.json"
MAX_KEY = 4096
# The Keychain's "item not found" exit status.
_NOT_FOUND = 44
_TIMEOUT = 60  # seconds; the Keychain may show an access prompt


class SecretError(OSError):
    """The secret store failed. The message never contains a key. (An
    OSError, so ``pm`` reports it as an error instead of a traceback.)"""


def check_key(key):
    """``key`` stripped of surrounding whitespace if it is a plausible API
    key (1..4096 printable ASCII characters, no inner whitespace), else
    ValueError. The message never repeats the key."""
    if not isinstance(key, str):
        raise ValueError("the API key must be a string")
    key = key.strip()
    if not key:
        raise ValueError("the API key is empty")
    if len(key) > MAX_KEY:
        raise ValueError("the API key is too long (%d characters, max %d)"
                         % (len(key), MAX_KEY))
    if not all("\x21" <= c <= "\x7e" for c in key):
        raise ValueError("the API key must be printable ASCII with no "
                         "spaces or line breaks (%d characters given)"
                         % len(key))
    return key


def key_hint(key):
    """The last 4 characters of ``key``, or ``""`` for a key shorter than
    12 characters (where 4 characters would give away too much)."""
    return key[-4:] if len(key) >= 12 else ""


def redact(text, key, min_len=8):
    """``text`` with ``key`` and every run of at least ``min_len``
    characters of it replaced by ``[redacted]``."""
    if not text or not key:
        return text
    text = str(text)
    n = min(min_len, len(key))
    marks = [False] * len(text)
    for i in range(len(key) - n + 1):
        piece = key[i:i + n]
        start = text.find(piece)
        while start != -1:
            for j in range(start, start + n):
                marks[j] = True
            start = text.find(piece, start + 1)
    if not any(marks):
        return text
    out, i = [], 0
    while i < len(text):
        if marks[i]:
            while i < len(text) and marks[i]:
                i += 1
            out.append("[redacted]")
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _warn(msg):
    sys.stderr.write("pm: warning: %s\n" % msg)


# ---------------------------------------------------------------- file

class FileBackend:
    _check_name = staticmethod(check_name)
    _check_key = staticmethod(check_key)
    backend_name = "file"

    def __init__(self, path):
        self.path = os.path.abspath(os.path.expanduser(str(path)))
        self._warned = False

    def __repr__(self):
        return "FileBackend(%r)" % self.path

    @property
    def location(self):
        return self.path

    def _lock(self):
        d = os.path.dirname(self.path)
        if not os.path.isdir(d):
            os.makedirs(d, mode=0o700, exist_ok=True)
        fd = os.open(self.path + ".lock",
                     os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0),
                     0o600)
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def _read(self):
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(self.path, flags)
        except FileNotFoundError:
            return {}
        except OSError as e:
            if e.errno == errno.ELOOP:
                raise SecretError("secrets file %s is a symlink; refusing to "
                                  "read it" % self.path) from None
            raise SecretError("can't read secrets file %s: %s"
                              % (self.path, e.strerror)) from None
        try:
            st = os.fstat(fd)
            self._check_mode(st)
            with os.fdopen(fd, "r", encoding="utf-8") as f:
                fd = None
                raw = f.read()
        finally:
            if fd is not None:
                os.close(fd)
        try:
            data = json.loads(raw) if raw.strip() else {}
        except ValueError:
            raise SecretError("secrets file %s is not valid JSON"
                              % self.path) from None
        keys = data.get("keys") if isinstance(data, dict) else None
        if not isinstance(keys, dict):
            raise SecretError("secrets file %s has no \"keys\" object"
                              % self.path)
        return {k: v for k, v in keys.items() if isinstance(v, str)}

    def _check_mode(self, st):
        problems = []
        if not stat.S_ISREG(st.st_mode):
            raise SecretError("secrets file %s is not a regular file"
                              % self.path)
        if hasattr(os, "getuid") and st.st_uid != os.getuid():
            problems.append("is owned by another user")
        if st.st_mode & 0o077:
            problems.append("has mode %04o (group/others can access it)"
                            % stat.S_IMODE(st.st_mode))
        if problems and not self._warned:
            self._warned = True
            _warn("secrets file %s %s; it should be 0600 and yours "
                  "(chmod 600 %s)" % (self.path, " and ".join(problems),
                                      self.path))

    def _write(self, keys):
        d = os.path.dirname(self.path)
        fd, tmp = tempfile.mkstemp(prefix=".secrets-", suffix=".tmp", dir=d)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "keys": keys}, f, sort_keys=True,
                          indent=1)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        try:
            dfd = os.open(d, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass

    def _update(self, fn):
        lock = self._lock()
        try:
            keys = self._read()
            result = fn(keys)
            self._write(keys)
            return result
        finally:
            os.close(lock)

    def set_key(self, name, key):
        self._check_name(name)
        key = self._check_key(key)
        self._update(lambda keys: keys.__setitem__(name, key))

    def get_key(self, name):
        self._check_name(name)
        return self._read().get(name)

    def has_key(self, name):
        return self.get_key(name) is not None

    def delete_key(self, name):
        self._check_name(name)
        if not os.path.exists(self.path):
            return False
        return self._update(lambda keys: keys.pop(name, None) is not None)


# ---------------------------------------------------------------- keychain

def _quote(arg):
    """One argument for ``security -i``'s line parser (double quotes,
    backslash escapes)."""
    return '"%s"' % arg.replace("\\", "\\\\").replace('"', '\\"')


class KeychainBackend:
    _check_name = staticmethod(check_name)
    _check_key = staticmethod(check_key)
    backend_name = "keychain"

    def __init__(self, security=None, service=SERVICE):
        self.security = security or SECURITY
        self.service = service

    def __repr__(self):
        return "KeychainBackend(service=%r)" % self.service

    @property
    def location(self):
        return "macOS Keychain (service %s)" % self.service

    def _run(self, args, stdin=None):
        try:
            return subprocess.run(
                [self.security] + args, input=stdin, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, timeout=_TIMEOUT,
                close_fds=True)
        except FileNotFoundError:
            raise SecretError("%s not found; use PM_SECRETS=file"
                              % self.security) from None
        except subprocess.TimeoutExpired:
            raise SecretError("the Keychain did not answer within %d s"
                              % _TIMEOUT) from None
        except OSError as e:
            raise SecretError("can't run %s: %s"
                              % (self.security, e.strerror)) from None

    def _ids(self, name):
        return ["-a", self._check_name(name), "-s", self.service]

    def set_key(self, name, key):
        self._check_name(name)
        key = self._check_key(key)
        # ``security -i`` reads commands from stdin, so the key never
        # appears in argv. It exits 0 even when a command fails and reports
        # "<command>: returned N" on stderr instead.
        line = " ".join(
            ["add-generic-password", "-U", "-a", _quote(name), "-s",
             _quote(self.service), "-l", _quote("%s: %s" % (self.service,
                                                            name)),
             "-D", _quote("API key"), "-w", _quote(key)]) + "\n"
        r = self._run(["-i"], stdin=line)
        del line
        failed = r.returncode != 0 or "returned" in (r.stderr or "")
        if failed or not self.has_key(name):
            raise SecretError("the Keychain refused to store the key for %r "
                              "(%s)" % (name, _status(r)))

    def get_key(self, name):
        r = self._run(["find-generic-password"] + self._ids(name) + ["-w"])
        if r.returncode == _NOT_FOUND:
            return None
        if r.returncode != 0:
            raise SecretError("can't read the key for %r from the Keychain "
                              "(%s)" % (name, _status(r)))
        key = r.stdout.rstrip("\r\n")
        return key or None

    def has_key(self, name):
        # Without -w, find-generic-password prints the item's attributes,
        # not the password.
        r = self._run(["find-generic-password"] + self._ids(name))
        if r.returncode == _NOT_FOUND:
            return False
        if r.returncode != 0:
            raise SecretError("can't query the Keychain for %r (%s)"
                              % (name, _status(r)))
        return True

    def delete_key(self, name):
        r = self._run(["delete-generic-password"] + self._ids(name))
        if r.returncode == _NOT_FOUND:
            return False
        if r.returncode != 0:
            raise SecretError("can't delete the key for %r from the Keychain "
                              "(%s)" % (name, _status(r)))
        return True


def _status(r):
    # Only the exit status: security's messages could, in principle, echo
    # a command line.
    return "security exit status %d" % r.returncode


# ---------------------------------------------------------------- choice

def _default_db():
    """The SkillPM home's database (``~/.skillpm/pm.db``)."""
    from pmtool import home
    return os.path.join(home.new_home(), home.DB_NAME)


def _is_default_db(path):
    """The user's real database (``home.default_db_paths``: the SkillPM
    home's, the older ``~/.servicepm``'s and ``~/.claude/pm``'s, or where
    a migration moved it)."""
    from pmtool import home
    return home.is_default_db(path)


def get_backend(db_path=None):
    """The secret store for the DB at ``db_path`` (default: ``db.db_path()``);
    see the module docstring for how it is chosen."""
    path = os.path.abspath(os.path.expanduser(
        str(db_path if db_path is not None else db.db_path())))
    file_backend = FileBackend(os.path.join(os.path.dirname(path),
                                            FILE_NAME))
    forced = (os.environ.get("PM_SECRETS") or "").strip().lower()
    if forced == "file":
        return file_backend
    if forced == "keychain":
        return KeychainBackend()
    if forced:
        raise ValueError("PM_SECRETS must be 'file' or 'keychain', got %r"
                         % forced)
    if not _is_default_db(path):
        return file_backend
    if sys.platform == "darwin" and os.access(SECURITY, os.X_OK):
        return KeychainBackend()
    return file_backend
