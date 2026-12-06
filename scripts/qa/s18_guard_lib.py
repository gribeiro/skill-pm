"""QA Sprint 18 (qa-s18-guard-server): helpers for testing the real-database
guard (``pmtool/install_guard.py``, task real-db-migration-guard) and the
self-restarting board server (``pmtool/serve_handover.py``,
``pmtool/checkout_lock.py``, ``pmtool/board_refresh.py``, task
board-restarts-itself-when-stale) on main.

Used by tests/qa/test_guard_server_s18.py. ``python3
scripts/qa/s18_guard_lib.py probe`` prints the evidence table rows for the
report (docs/qa/sprint-18/guard-server.md).

Safety (the first half of this file):

* Everything happens under one temp root (``mkdtemp`` in ``$TMPDIR``):
  a FAKE user home (``<box>/user``) whose ``~/.skillpm/app`` (or, for an
  install from before the rename, ``~/.servicepm/app``) links to a
  FAKE installed checkout (``<root>/trees/installed``, a git repository
  holding a copy of this checkout's ``pmtool``, ``bin`` and ``tests``),
  and the non-installed copies (a git worktree and a clone of it, a copied
  tree, a symlinked tree, ...).
* Every child process gets its environment from :meth:`Box.env`, which
  :func:`guard` checks: ``HOME`` inside the temp root, ``PM_DB`` /
  ``PM_HOME`` unset or inside it, ``PYTHONPATH`` only naming trees inside
  it or this checkout, nothing resolving into the real ``~/.skillpm``,
  ``~/.servicepm`` or ``~/.claude/pm`` (found from the password database, never from
  ``$HOME``), ``PM_SECRETS=file`` (never the Keychain), a ``claude`` that
  does not exist, every host/agent variable removed.
* Servers only on random free ports in 20000-32000 (never 8765, the
  user's board), every ``pm serve`` gets ``--port``; :meth:`Box.cleanup`
  stops every server recorded in the box's fake homes (checked to be a
  ``pm serve`` by its command line first) and every process it started.
* The real home is never listed, read or written by this file. (The
  product's own guard ``lstat``s the password-database home's
  ``~/.skillpm/app`` / ``~/.servicepm/app`` in each child: that is the
  code under test.)

Standard library only.
"""

import hashlib
import http.client
import json
import os
import pwd
import random
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import proc_guard  # noqa: E402  (helpers end with the test, even on SIGKILL)

PWD_SHIM = os.path.join(HERE, "s18_guard_pwd.py")
PROJECT = "demo"
LIVE_PORT = 8765

GIT_ENV = {"GIT_AUTHOR_NAME": "QA", "GIT_AUTHOR_EMAIL": "qa@example.com",
           "GIT_COMMITTER_NAME": "QA", "GIT_COMMITTER_EMAIL": "qa@example.com",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
GIT_ID = ["-c", "user.name=QA", "-c", "user.email=qa@example.com",
          "-c", "commit.gpgsign=false"]

# ------------------------------------------------------------ the guard


def real_home():
    """The real home, from the password database (not ``$HOME``)."""
    return os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)


def real_data_dirs():
    h = real_home()
    # ~/.skillpm is the data home since skillpm-home (2ed3399)
    return [os.path.join(h, ".skillpm"), os.path.join(h, ".servicepm"),
            os.path.join(h, ".claude", "pm")]


def _norm(path):
    return os.path.normcase(os.path.realpath(path)).lower()


def within(path, folder):
    """``path`` is ``folder`` or inside it (real paths, case-folded: the
    disk is case-insensitive APFS)."""
    p, f = _norm(path), _norm(folder)
    return p == f or p.startswith(f.rstrip(os.sep) + os.sep)


class Unsafe(RuntimeError):
    """An environment or path that could reach the real home or data."""


def guard(env, root):
    """Refuse (:class:`Unsafe`) unless ``env`` keeps pm inside ``root``."""
    if within(real_home(), root) or _norm(root) in ("/", ""):
        raise Unsafe("the temp root %s holds the real home" % root)
    home = env.get("HOME") or ""
    if not home or not os.path.isabs(home) or not within(home, root):
        raise Unsafe("HOME %r is not inside the temp root %s" % (home, root))
    for k in ("PM_DB", "PM_HOME", "TMPDIR"):
        v = env.get(k)
        if not v:
            continue
        full = v if os.path.isabs(v) else os.path.join(home, v.lstrip("~/"))
        if not within(full, root):
            raise Unsafe("%s=%s is outside the temp root" % (k, v))
    for p in (env.get("PYTHONPATH") or "").split(os.pathsep):
        if p and not (within(p, root) or within(p, ROOT)):
            raise Unsafe("PYTHONPATH entry %s is outside the temp root" % p)
    for d in real_data_dirs():
        for k in ("HOME", "PM_DB", "PM_HOME"):
            v = env.get(k)
            if v and (within(v, d) or (k != "HOME" and within(d, v))):
                raise Unsafe("%s=%s reaches the real data folder %s"
                             % (k, v, d))
    if env.get("PM_SECRETS") != "file":
        raise Unsafe("PM_SECRETS must be file (never the Keychain)")
    for k in env:
        if k in ("CLAUDECODE", "CLAUDE_PID", "PM_AGENT") or k.startswith(
                ("CLAUDE_CODE_", "ANTIGRAVITY_", "CODEX_")):
            raise Unsafe("host marker %s must not reach a child" % k)
    return True


_HOST_PREFIXES = ("CLAUDE_CODE_", "ANTIGRAVITY_", "CODEX_", "PM_")
_LIFELINE = {"PM_SERVE_MAX_S", "PM_TEST_PID"}
_DROP = {"CLAUDECODE", "CLAUDE_PID", "PYTHONPATH", "PYTHONHOME",
         "PYTHONSTARTUP", "PYTHONUSERBASE"}


def clean_env():
    return {k: v for k, v in os.environ.items()
            if k in _LIFELINE or (k not in _DROP
                                  and not k.startswith(_HOST_PREFIXES))}


# ------------------------------------------------------------ git

def git(path, *args, env=None, check=True):
    p = subprocess.run(["git", "-C", path] + GIT_ID + list(args),
                       capture_output=True, text=True, timeout=120,
                       env=env, stdin=subprocess.DEVNULL)
    if check and p.returncode:
        raise AssertionError("git %s in %s: %s" % (args, path, p.stderr))
    return p.stdout.strip()


_SKIP = shutil.ignore_patterns("__pycache__", ".*", "*.pyc")


def copy_code(dest, tests=False):
    """``pmtool`` and ``bin`` (and ``tests``) of this checkout into
    ``dest``."""
    os.makedirs(dest, exist_ok=True)
    parts = ["pmtool", "bin"] + (["tests"] if tests else [])
    for name in parts:
        shutil.copytree(os.path.join(ROOT, name), os.path.join(dest, name),
                        ignore=_SKIP, symlinks=True)


def make_checkout(dest, tests=False, env=None):
    """A git checkout at ``dest`` with this checkout's code on ``main``."""
    copy_code(dest, tests=tests)
    with open(os.path.join(dest, ".gitignore"), "w") as f:
        f.write("__pycache__/\n*.pyc\n")
    git(dest, "init", "-q", "-b", "main", env=env)
    git(dest, "config", "pm.project", PROJECT, env=env)
    git(dest, "add", "-A", env=env)
    git(dest, "commit", "-qm", "init", env=env)
    return dest


# ------------------------------------------------------------ ports

PORT_LO, PORT_HI = 20000, 32000


def _bindable(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def free_port():
    rng = random.SystemRandom()
    for _ in range(500):
        p = rng.randrange(PORT_LO, PORT_HI)
        if p != LIVE_PORT and _bindable(p):
            return p
    raise RuntimeError("no free port")


# ------------------------------------------------------------ HTTP

def request(port, method, path, body=None, headers=None, timeout=30,
            conn=None):
    """``(status, headers dict, bytes)``; None when nothing answers.
    Never port 8765."""
    if port == LIVE_PORT:
        raise Unsafe("never the live board's port")
    own = conn is None
    c = conn or http.client.HTTPConnection("127.0.0.1", port,
                                           timeout=timeout)
    h = {"Host": "127.0.0.1:%d" % port}
    h.update(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h.setdefault("Content-Type", "application/json")
    try:
        c.request(method, path, data, h)
        r = c.getresponse()
        raw = r.read()
        return r.status, dict(r.getheaders()), raw
    except (OSError, http.client.HTTPException):
        return None
    finally:
        if own:
            c.close()


def get_json(port, path, timeout=30):
    r = request(port, "GET", path, timeout=timeout)
    if r is None or r[0] != 200:
        return None
    try:
        return json.loads(r[2])
    except ValueError:
        return None


def page_token(port):
    r = request(port, "GET", "/")
    if r is None:
        return None
    m = re.search(r'name="pm-write-token" content="([^"]+)"',
                  r[2].decode("utf-8", "replace"))
    return m.group(1) if m else None


def put_pref(port, token, key="board.qa", value=1, conn=None, timeout=30):
    return request(port, "PUT", "/api/prefs",
                   {"scope": "global", "key": key, "value": value},
                   {"X-PM-Token": token or ""}, conn=conn, timeout=timeout)


# ------------------------------------------------------------ processes

def wait_for(pred, timeout=60.0, step=0.05, what="condition"):
    end = time.monotonic() + timeout
    while True:
        v = pred()
        if v:
            return v
        if time.monotonic() > end:
            raise AssertionError("timed out waiting for " + what)
        time.sleep(step)


def is_serve(pid):
    """True for a readable serve command, None when ps cannot tell."""
    state, command = proc_guard.pid_field(pid, "command", "-ww")
    if state != "ok":
        return None if state == "unknown" else False
    words = command.split()
    for i, w in enumerate(words):
        if os.path.basename(w) == "pm" or (w == "pmtool" and i
                                           and words[i - 1] == "-m"):
            return "serve" in words[i + 1:]
    return False


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def stop_pid(pid):
    """SIGTERM then SIGKILL a ``pm serve`` pid this box started."""
    if not (isinstance(pid, int) and pid > 1 and alive(pid)):
        return
    # A transient unreadable command is not evidence that the server
    # stopped. Retry before failing, and signal only a confirmed serve.
    def check():
        value = is_serve(pid)
        return (value,) if value is not None else None

    confirmed, = wait_for(check, timeout=2, what="ps to identify pid %d" % pid)
    if not confirmed:
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return
    end = time.monotonic() + 5
    while alive(pid) and time.monotonic() < end:
        time.sleep(0.05)
    if alive(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


# ------------------------------------------------------------ evidence

def snapshot(base):
    """``{relpath: facts}`` of everything under ``base`` (links not
    followed): files by SHA-1, size and mtime, links by target, folders
    by mtime. Strict: SQLite ``-wal``/``-shm`` files count too."""
    out = {}
    if not os.path.lexists(base):
        return out
    for d, dirs, files in os.walk(base):
        for n in sorted(dirs) + sorted(files):
            p = os.path.join(d, n)
            rel = os.path.relpath(p, base)
            st = os.lstat(p)
            if os.path.islink(p):
                out[rel] = ("link", os.readlink(p))
                if n in dirs:
                    dirs.remove(n)
            elif os.path.isdir(p):
                out[rel] = ("dir",)
            else:
                with open(p, "rb") as f:
                    out[rel] = ("file", hashlib.sha1(f.read()).hexdigest()[:12],
                                st.st_size, st.st_mtime_ns)
    return out


def diff(before, after):
    """Short text of what changed between two snapshots ('' when none)."""
    lines = []
    for k in sorted(set(before) | set(after)):
        a, b = before.get(k), after.get(k)
        if a != b:
            lines.append("%s: %s -> %s" % (k, a and a[:2], b and b[:2]))
    return "; ".join(lines)


def short_hash(snap, rel):
    v = snap.get(rel)
    return v[1] if v and v[0] == "file" else None


def db_version(path):
    c = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        return c.execute("PRAGMA user_version").fetchone()[0]
    finally:
        c.close()


def header_bytes(path):
    with open(path, "rb") as f:
        return f.read(100)


# ------------------------------------------------------------ trees

class Trees:
    """One per process: the fake installed checkout and the non-installed
    copies, under a temp root (shared, read-only for the guard tests)."""
    _one = None

    @classmethod
    def get(cls):
        if cls._one is None:
            cls._one = cls()
            import atexit
            atexit.register(cls._one.cleanup)
        return cls._one

    def __init__(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="qa-s18-guard-"))
        if within(real_home(), self.root):
            raise Unsafe("temp root inside the real home")
        self.t = os.path.join(self.root, "trees")
        os.makedirs(self.t)
        env = dict(clean_env(), HOME=os.path.join(self.root, "githome"),
                   **GIT_ENV)
        os.makedirs(env["HOME"])
        self.installed = make_checkout(os.path.join(self.t, "installed"),
                                       tests=True, env=env)
        self.paths = {"installed": self.installed}
        self._env = env
        self._lock = threading.RLock()

    def cleanup(self):
        shutil.rmtree(self.root, True)

    def tree(self, kind):
        """The folder holding ``pmtool`` for ``kind`` (made once)."""
        with self._lock:
            if kind in self.paths:
                return self.paths[kind]
            p = os.path.join(self.t, kind)
            inst = self.installed
            if kind == "worktree":
                git(inst, "worktree", "add", "-q", p, "-b", "qa-wt",
                    env=self._env)
            elif kind == "clone":
                subprocess.run(["git", "clone", "-q", inst, p], check=True,
                               env=self._env, capture_output=True)
            elif kind == "copy":
                shutil.copytree(inst, p, ignore=_SKIP, symlinks=True)
            elif kind == "copy-changed":  # a copy whose code differs
                shutil.copytree(inst, p, ignore=_SKIP, symlinks=True)
                with open(os.path.join(p, "pmtool", "static",
                                       "qa-s18-unmerged.txt"), "w") as f:
                    f.write("code that is not on the installed main\n")
            elif kind == "symlinked":   # a link to a copied tree
                os.symlink(self.tree("copy"), p)
            elif kind == "pkg-symlink":  # bin copied, pmtool a link to copy
                os.makedirs(p)
                shutil.copytree(os.path.join(inst, "bin"),
                                os.path.join(p, "bin"))
                os.symlink(os.path.join(self.tree("copy"), "pmtool"),
                           os.path.join(p, "pmtool"))
            elif kind == "repo-worktree":  # this very git worktree
                p = ROOT
            elif kind == "installed-link":  # a link to the installed tree
                os.symlink(inst, p)
            elif kind == "installed-case":  # same folder, other letter case
                p = os.path.join(self.t, "INSTALLED")
                if not os.path.exists(p):
                    raise Unsafe("the disk is case-sensitive")
            else:
                raise ValueError(kind)
            self.paths[kind] = p
            return p


NOT_INSTALLED = ("worktree", "clone", "copy", "symlinked", "pkg-symlink",
                 "repo-worktree", "copy-changed")


def without_db_journal(changed):
    """``changed`` (a :func:`diff` text) minus the database's ``-wal`` /
    ``-shm`` files: a live installed board opens and closes them."""
    return "; ".join(c for c in changed.split("; ") if c and not re.match(
        r"[^:]*pm\.db-(wal|shm):", c))
INSTALLED_WAYS = ("installed", "installed-link", "installed-case")


# ------------------------------------------------------------ the box

HOME_NAMES = (".skillpm", ".servicepm")


class Box:
    """A fake user home (``user``) whose ``~/<home_name>/app`` links to
    the fake installed checkout, plus a temp pm home (``t``) for runs that
    set ``PM_DB``.

    ``home_name`` is ``.skillpm`` (the home since skillpm-home, 2ed3399) or
    ``.servicepm`` (an install from before the rename that has not run
    ``pm home migrate`` yet: :meth:`seed` then starts from an existing
    database there, as such a user has; with no database there the resolver
    would pick a fresh ``~/.skillpm``)."""

    def __init__(self, link=True, home_name=".skillpm"):
        if home_name not in HOME_NAMES:
            raise Unsafe("unknown home name %r" % home_name)
        self.home_name = home_name
        self.trees = Trees.get()
        self.tmp = tempfile.mkdtemp(prefix="box-", dir=self.trees.root)
        self.user = os.path.join(self.tmp, "user")
        self.home = os.path.join(self.user, home_name)
        self.old = os.path.join(self.user, ".claude", "pm")
        self.db = os.path.join(self.home, "pm.db")
        self.app = os.path.join(self.home, "app")
        self.t = os.path.join(self.tmp, "t")
        for d in (self.home, self.t, os.path.join(self.tmp, "tmpdir")):
            os.makedirs(d, exist_ok=True)
        if link:
            os.symlink(self.trees.installed, self.app)
        e = clean_env()
        e.update(GIT_ENV)
        e.update({"HOME": self.user, "PM_SECRETS": "file",
                  # no Insights analyst at sprint close (e670be5)
                  "PM_INSIGHTS_AUTO": "0",
                  "PM_SERVE_RECHECK_S": "1",
                  "PYTHONDONTWRITEBYTECODE": "1",
                  "TMPDIR": os.path.join(self.tmp, "tmpdir"),
                  "PM_CLAUDE_BIN": os.path.join(self.tmp, "no-such-claude")})
        self.base = e
        self.procs = []
        self.pids = set()
        guard(self.env(), self.trees.root)

    # ---- environment
    def env(self, extra=None):
        e = dict(self.base)
        for k, v in (extra or {}).items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        guard(e, self.trees.root)
        return e

    def code(self, kind):
        return self.trees.tree(kind)

    # ---- running
    def pm(self, kind, *argv, extra=None, cwd=None, timeout=180, how="bin",
           stdin=""):
        """``pm argv`` from the ``kind`` tree: ``how`` is ``bin``
        (``<tree>/bin/pm``) or ``module`` (``python3 -m pmtool`` with the
        tree as cwd). ``(rc, out, err)``."""
        code = self.code(kind)
        e = self.env(extra)
        if how == "bin":
            cmd = [sys.executable, os.path.join(code, "bin", "pm")]
        else:
            cmd = [sys.executable, "-m", "pmtool"]
            cwd = cwd or code
        p = subprocess.run(cmd + [str(a) for a in argv], cwd=cwd or self.tmp,
                           env=e, capture_output=True, text=True,
                           timeout=timeout, input=stdin)
        return p.returncode, p.stdout, p.stderr

    def py(self, kind, script, extra=None, cwd=None, timeout=180, args=()):
        """``python3 -c script`` with ``PYTHONPATH`` the ``kind`` tree."""
        x = {"PYTHONPATH": self.code(kind)}
        x.update(extra or {})
        p = subprocess.run([sys.executable, "-c", script] + list(args),
                           cwd=cwd or self.tmp, env=self.env(x),
                           capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr

    def as_pw_home(self, kind, pw_home, *argv, extra=None, timeout=180):
        """``pm argv`` from ``kind`` with the password database's home
        replaced by ``pw_home`` (an agent that changed ``HOME`` while the
        user's real home is ``pw_home``)."""
        code = self.code(kind)
        p = subprocess.run([sys.executable, PWD_SHIM, pw_home, code]
                           + [str(a) for a in argv], cwd=self.tmp,
                           env=self.env(extra), capture_output=True,
                           text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr

    def popen(self, kind, *argv, extra=None, cwd=None):
        e = self.env(extra)
        p = proc_guard.popen(
            [sys.executable, os.path.join(self.code(kind), "bin", "pm")]
            + [str(a) for a in argv], cwd=cwd or self.tmp, env=e,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True)
        self.procs.append(p)
        return p

    # ---- the fake real data
    def seed(self, tasks=2):
        """The fake real database, made by the INSTALLED pm (the installed
        path works). In a pre-rename home it upgrades an existing schema 0
        database there (the installed app migrates it)."""
        if self.home_name != ".skillpm" and not os.path.exists(self.db):
            self.make_db(0)
        for i in range(tasks):
            rc, out, err = self.pm("installed", "-p", PROJECT, "task", "add",
                                   "t%d" % i, "Task %d" % i)
            if rc:
                raise AssertionError("seeding: %s%s" % (out, err))
        if not os.path.exists(self.db):
            raise AssertionError("seeding made no %s (the resolver chose "
                                 "another home)" % self.db)
        return self.db

    def rel_db(self):
        """The fake real database relative to the fake user home, e.g.
        ``.skillpm/pm.db`` (as :func:`diff` names it)."""
        return os.path.relpath(self.db, self.user)

    def make_db(self, version, wal=False, path=None):
        path = path or self.db
        os.makedirs(os.path.dirname(path), exist_ok=True)
        c = sqlite3.connect(path)
        if wal:
            c.execute("PRAGMA journal_mode = WAL")
        c.execute("CREATE TABLE IF NOT EXISTS qa_marker (x)")
        c.execute("PRAGMA user_version = %d" % version)
        c.commit()
        c.close()
        return path

    def snap(self):
        return snapshot(self.user)

    # ---- servers
    def server_pids(self):
        pids = set(self.pids)
        for d, _, files in os.walk(self.tmp):
            if os.path.basename(d) == "serve-running":
                for n in files:
                    if n.endswith(".json"):
                        try:
                            pids.add(int(n[:-5]))
                        except ValueError:
                            pass
            if "serve.json" in files:
                try:
                    with open(os.path.join(d, "serve.json")) as f:
                        pids.add(int(json.load(f).get("pid")))
                except (OSError, ValueError, TypeError):
                    pass
        return pids

    def cleanup(self):
        try:
            for pid in self.server_pids():
                stop_pid(pid)
        finally:
            for p in self.procs:
                if p.poll() is None:
                    try:
                        os.killpg(p.pid, signal.SIGKILL)
                    except OSError:
                        p.kill()
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
                for f in (p.stdout, p.stderr):
                    if f is not None:
                        f.close()
            shutil.rmtree(self.tmp, True)


# ------------------------------------------------------------ server clone

class ServeBox:
    """A temp git checkout (``co``) with its own copy of the code, a temp
    ``PM_DB`` and ``PM_HOME`` (``home``) and a fake ``HOME``; servers on
    free ports, started from ``co`` (or another checkout) with quick
    watcher knobs."""

    def __init__(self, recheck="0.2", settle="0.4", tests=False):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="qa-s18-serve-"))
        if within(real_home(), self.tmp):
            raise Unsafe("temp root inside the real home")
        self.user = os.path.join(self.tmp, "user")
        self.home = os.path.join(self.tmp, "pmhome")
        self.dbfile = os.path.join(self.home, "pm.db")
        for d in (self.user, self.home, os.path.join(self.tmp, "tmpdir")):
            os.makedirs(d)
        e = clean_env()
        e.update(GIT_ENV)
        e.update({"HOME": self.user, "PM_SECRETS": "file",
                  "PM_DB": self.dbfile, "PM_HOME": self.home,
                  "PM_INSIGHTS_AUTO": "0",
                  "PYTHONDONTWRITEBYTECODE": "1",
                  "TMPDIR": os.path.join(self.tmp, "tmpdir"),
                  "PM_CLAUDE_BIN": os.path.join(self.tmp, "no-such-claude"),
                  "PM_SERVE_RECHECK_S": recheck, "PM_SERVE_SETTLE_S": settle})
        self.base = e
        guard(e, self.tmp)
        self.co = make_checkout(os.path.join(self.tmp, "co"), tests=tests,
                                env=e)
        self.port = None
        self.pids = set()
        self.procs = []

    def env(self, extra=None):
        e = dict(self.base)
        for k, v in (extra or {}).items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        guard(e, self.tmp)
        return e

    def pm(self, *argv, code=None, cwd=None, check=True, timeout=300,
           extra=None):
        code = code or self.co
        p = subprocess.run([sys.executable, os.path.join(code, "bin", "pm")]
                           + [str(a) for a in argv], cwd=cwd or code,
                           env=self.env(extra), capture_output=True,
                           text=True, stdin=subprocess.DEVNULL,
                           timeout=timeout)
        if check and p.returncode:
            raise AssertionError("pm %s -> %d\n%s\n%s" % (
                " ".join(map(str, argv)), p.returncode, p.stdout[-3000:],
                p.stderr[-3000:]))
        return p

    def git(self, *args, cwd=None, check=True):
        return git(cwd or self.co, *args, env=self.env(), check=check)

    def ensure(self, code=None, cwd=None, port=None):
        self.port = port or self.port or free_port()
        p = self.pm("--json", "serve", "--ensure", "--port", self.port,
                    code=code, cwd=cwd)
        out = json.loads(p.stdout)
        self.port = out["port"]
        self.pids.add(out["pid"])
        return out

    def info(self):
        i = get_json(self.port, "/api/info")
        if i and i.get("pid"):
            self.pids.add(i["pid"])
        return i

    def build_status(self):
        return get_json(self.port, "/api/build")

    def disk(self, code=None):
        sys.path.insert(0, ROOT)
        from pmtool import server
        return server.code_fingerprint(os.path.join(code or self.co,
                                                    "pmtool"))

    def change(self, rel="static/stale.js", text="\n// qa s18\n", code=None):
        with open(os.path.join(code or self.co, "pmtool", rel), "a") as f:
            f.write(text)
        return self.disk(code)

    def moved_to(self, build):
        def f():
            i = self.info()
            return i if i and i.get("build") == build else None
        return f

    def presence(self):
        """pids holding a live ``serve-running`` record in the home."""
        sys.path.insert(0, ROOT)
        from pmtool import serve_presence
        return sorted(p.get("pid") for p in serve_presence.running(self.home))

    def presence_files(self):
        d = os.path.join(self.home, "serve-running")
        try:
            return sorted(os.listdir(d))
        except OSError:
            return []

    def state(self):
        try:
            with open(os.path.join(self.home, "serve.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def branch(self, name, files, base="main"):
        """A branch ``name`` off ``base`` appending ``files`` {rel: text};
        a task ``name`` in review on it."""
        self.git("checkout", "-q", "-b", "pm/" + name, base)
        for rel, text in files.items():
            path = os.path.join(self.co, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "a") as f:
                f.write(text)
        self.git("add", "-A")
        self.git("commit", "-qm", name)
        self.git("checkout", "-q", base)
        self.pm("project", "set", "--base", "main")
        self.pm("task", "add", name, "Feature " + name)
        self.pm("task", "move", name, "review", "--branch", "pm/" + name)

    def cleanup(self):
        pids = set(self.pids)
        st = self.state() or {}
        if isinstance(st.get("pid"), int):
            pids.add(st["pid"])
        for d, _, files in os.walk(self.tmp):
            if os.path.basename(d) == "serve-running":
                for n in files:
                    try:
                        pids.add(int(n[:-5]))
                    except ValueError:
                        pass
        try:
            for pid in pids:
                stop_pid(pid)
        finally:
            for p in self.procs:
                if p.poll() is None:
                    try:
                        os.killpg(p.pid, signal.SIGKILL)
                    except OSError:
                        p.kill()
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
            shutil.rmtree(self.tmp, True)


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "probe"
    b = Box()
    try:
        b.seed()
        before = b.snap()
        for kind in NOT_INSTALLED:
            rc, out, err = b.pm(kind, "-p", PROJECT, "task", "list")
            print("| %s | bin/pm task list | rc %d | %s | %s |" % (
                kind, rc, (err.splitlines() or [""])[0][:80],
                diff(before, b.snap()) or "unchanged"))
    finally:
        b.cleanup()
