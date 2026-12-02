"""QA Sprint 15 (qa-s15-standalone): helpers for testing Sprint 17's
standalone ServicePM on main: the home folder and ``pm home migrate``,
``install.sh``, the PM role (``pm pm``) and model routing (``pm route``).

Used by tests/qa/test_standalone_s15.py; ``python3
scripts/qa/s15_standalone_lib.py probe`` prints a few facts for the report.

Safety (the whole point of this file's first half):

* Every ``pm`` and ``install.sh`` run goes through :func:`guard`, which
  refuses unless ``HOME`` is a folder inside this box's temp root (never the
  real home, never empty), ``PM_DB``/``PM_HOME`` are unset or inside the
  temp root, nothing resolves into the real ``~/.skillpm``,
  ``~/.servicepm`` or ``~/.claude/pm``, and ``PM_SECRETS=file`` (so the Keychain is never
  reached, even with ``PM_DB`` unset). The real home comes from the
  password database, not from ``$HOME``.
* ``pm home migrate`` needs ``PM_DB`` and ``PM_HOME`` unset; it then works
  on ``$HOME/.claude/pm``, ``$HOME/.servicepm`` and ``$HOME/.skillpm`` of
  the *temp* HOME.
* The real home's install folders are only ever ``lstat``-ed
  (:func:`real_install_snapshot`), never listed deeper or written.
* install.sh runs with stub ``mkdir``/``ln``/``mv``/``rm`` first in PATH
  (kb conv-test-installers-with-stubs): each refuses (exit 97, recorded)
  a path outside the temp root and otherwise runs the real tool.

Standard library only.
"""

import hashlib
import json
import os
import pwd
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import proc_guard  # noqa: E402  (helpers end with the test, even on SIGKILL)


def _install_force():
    """tests/install_flags.FORCE: install.sh refuses a linked worktree
    without --force (0dcb760, install-from-worktree-moves-install) and QA
    runs in worktrees. Loaded by path: importing the ``tests`` package
    would give this process (and the helper scripts that import this lib,
    s15_migrate_kill / s19_rollback_hold) a temp PM_DB, PM_HOME and HOME
    (tests/__init__.py)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "qa_install_flags", os.path.join(ROOT, "tests", "install_flags.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return tuple(mod.FORCE)


FORCE = _install_force()

PM = os.path.join(ROOT, "bin", "pm")
INSTALL = os.path.join(ROOT, "install.sh")
KILLER = os.path.join(ROOT, "scripts", "qa", "s15_migrate_kill.py")
PROJECT = "demo"

GIT_ENV = {"GIT_AUTHOR_NAME": "QA", "GIT_AUTHOR_EMAIL": "qa@example.com",
           "GIT_COMMITTER_NAME": "QA", "GIT_COMMITTER_EMAIL": "qa@example.com",
           "GIT_CONFIG_NOSYSTEM": "1"}

# ------------------------------------------------------------ the guard


def real_home():
    """The real home, from the password database (an agent can change
    ``$HOME``, not this)."""
    return os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)


def real_data_dirs():
    """The real data folders: ``~/.skillpm``, ``~/.servicepm`` and
    ``~/.claude/pm`` of the real home (from the password database: a child
    run with a temp ``$HOME`` still finds the real ones)."""
    h = real_home()
    return [os.path.join(h, ".skillpm"), os.path.join(h, ".servicepm"),
            os.path.join(h, ".claude", "pm")]


def _within(path, folder):
    p = os.path.realpath(path)
    f = os.path.realpath(folder)
    return p == f or p.startswith(f.rstrip(os.sep) + os.sep)


class Unsafe(RuntimeError):
    """An environment that could reach the real home or data."""


def guard(env, root):
    """Refuse (:class:`Unsafe`) unless ``env`` keeps pm inside ``root``."""
    root = os.path.realpath(root)
    if _within(real_home(), root) or root in ("/", ""):
        raise Unsafe("the temp root %s holds the real home" % root)
    home = env.get("HOME") or ""
    if not home or not os.path.isabs(home):
        raise Unsafe("HOME must be an absolute temp folder (got %r)" % home)
    if not _within(home, root):
        raise Unsafe("HOME %s is outside the temp root %s" % (home, root))
    if os.path.realpath(home) == real_home():
        raise Unsafe("HOME is the real home")
    for k in ("PM_DB", "PM_HOME"):
        v = env.get(k)
        if v and not _within(os.path.expanduser(v) if not v.startswith("~")
                             else os.path.join(home, v[2:]), root):
            raise Unsafe("%s=%s is outside the temp root" % (k, v))
    for d in real_data_dirs():
        for k in ("HOME", "PM_DB", "PM_HOME"):
            v = env.get(k)
            if v and (_within(v, d) or _within(d, v) and k != "HOME"):
                raise Unsafe("%s=%s reaches the real data folder %s"
                             % (k, v, d))
        if _within(os.path.join(home, ".skillpm"), d) or \
                _within(os.path.join(home, ".servicepm"), d) or \
                _within(os.path.join(home, ".claude", "pm"), d):
            raise Unsafe("HOME resolves into the real data folder %s" % d)
    if env.get("PM_SECRETS") != "file":
        raise Unsafe("PM_SECRETS must be file (never the Keychain)")
    return True


# Host markers and session variables (pmtool.plugin_trust.HOST_KINDS,
# hosts.SESSION_ENVS, PID_ENVS) and every PM_* variable: removed from the
# base environment; each run sets its own.
_HOST_PREFIXES = ("CLAUDE_CODE_", "ANTIGRAVITY_", "CODEX_", "PM_")
_DROP = {"CLAUDECODE", "CLAUDE_PID"}


def clean_env():
    return {k: v for k, v in os.environ.items()
            if k not in _DROP and not k.startswith(_HOST_PREFIXES)}


# ------------------------------------------------------------ hosts

def claude(sid, pid=None, parent=None):
    e = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": sid}
    if pid is not None:
        e["CLAUDE_PID"] = str(pid)
    if parent:
        e["PM_PARENT_SESSION"] = parent
    return e


def codex(sid, parent=None):
    e = {"CODEX_THREAD_ID": sid}
    if parent:
        e["PM_PARENT_SESSION"] = parent
    return e


def agy(sid, parent=None):
    e = {"ANTIGRAVITY_AGENT": "1", "ANTIGRAVITY_CONVERSATION_ID": sid}
    if parent:
        e["PM_PARENT_SESSION"] = parent
    return e


HOST_ENV = {"claude-code": claude, "codex": codex, "antigravity": agy}


def sid(tag):
    """A session id shaped like the hosts' (a UUID), deterministic."""
    h = hashlib.sha256(("s15/" + tag).encode()).hexdigest()
    return "%s-%s-4%s-8%s-%s" % (h[:8], h[8:12], h[13:16], h[17:20],
                                 h[20:32])


# ------------------------------------------------------------ the box

class Box:
    """A temp root with a fake user home (``user``), its old home
    (``user/.claude/pm``) and new home (``user/.skillpm``), and a temp
    pm home (``t``) for runs with ``PM_DB`` set.

    ``run(argv, mode=...)``: ``home`` runs with ``HOME`` only (the
    resolver picks the old or new home, as for the user: ``pm home``
    needs this), ``old`` with ``PM_DB``/``PM_HOME`` naming the old home
    (seeding), ``temp`` with them naming ``t``."""

    def __init__(self, prefix="qa-s15-sa-"):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix=prefix))
        self.user = os.path.join(self.tmp, "user")
        self.old = os.path.join(self.user, ".claude", "pm")
        self.new = os.path.join(self.user, ".skillpm")
        self.t = os.path.join(self.tmp, "t")
        self.repo = os.path.join(self.tmp, PROJECT)
        self.logs = os.path.join(self.tmp, "logs")
        for d in (self.user, self.t, self.logs, os.path.join(self.tmp, "bin"),
                  os.path.join(self.tmp, "tmpdir")):
            os.makedirs(d, exist_ok=True)
        e = clean_env()
        e.update(GIT_ENV)
        e.update({"HOME": self.user, "PM_SECRETS": "file",
                  # no Insights analyst at sprint close (e670be5)
                  "PM_INSIGHTS_AUTO": "0",
                  "TMPDIR": os.path.join(self.tmp, "tmpdir"),
                  "PM_CLAUDE_BIN": os.path.join(self.tmp, "bin",
                                                "no-such-claude")})
        self.base = e
        self.procs = []
        guard(self.env("home"), self.tmp)

    def cleanup(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
            for f in (p.stdout, p.stderr):
                if f is not None:
                    f.close()
        shutil.rmtree(self.tmp, True)

    def env(self, mode="home", extra=None):
        e = dict(self.base)
        if mode == "old":
            e["PM_DB"] = os.path.join(self.old, "pm.db")
            e["PM_HOME"] = self.old
        elif mode == "temp":
            e["PM_DB"] = os.path.join(self.t, "pm.db")
            e["PM_HOME"] = self.t
        elif mode != "home":
            raise ValueError(mode)
        for k, v in (extra or {}).items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        guard(e, self.tmp)
        return e

    def run(self, argv, mode="home", extra=None, timeout=120, cwd=None,
            stdin=""):
        e = self.env(mode, extra)
        p = subprocess.run([sys.executable, PM] + [str(a) for a in argv],
                           cwd=cwd or self.tmp, env=e, text=True,
                           input=stdin, capture_output=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr

    def pm(self, *argv, rc=0, **kw):
        code, out, err = self.run(list(argv), **kw)
        if rc is not None and code != rc:
            raise AssertionError("pm %s -> %d (wanted %d)\n%s\n%s" % (
                " ".join(map(str, argv)), code, rc, out[-3000:],
                err[-3000:]))
        return out

    def j(self, *argv, **kw):
        return json.loads(self.pm("--json", *argv, **kw))

    def popen(self, argv, mode="home", extra=None, script=None, cwd=None,
              stdout=subprocess.PIPE, stderr=subprocess.PIPE):
        e = self.env(mode, extra)
        cmd = [sys.executable, script or PM] + [str(a) for a in argv]
        # Watched (its own session): a pm serve started here ends with the
        # test process even if that is SIGKILLed before cleanup.
        p = proc_guard.popen(cmd, cwd=cwd or self.tmp, env=e, text=True,
                             stdout=stdout, stderr=stderr,
                             stdin=subprocess.DEVNULL)
        self.procs.append(p)
        return p

    def kill_run(self, argv, kill, mode="home", extra=None, timeout=120):
        """``pm argv`` through :data:`KILLER` with ``QA_S15_KILL=kill``
        (the process SIGKILLs itself there): ``(code, out, err)``."""
        x = dict(extra or {})
        x["QA_S15_KILL"] = kill
        e = self.env(mode, x)
        p = subprocess.run([sys.executable, KILLER] + [str(a) for a in argv],
                           cwd=self.tmp, env=e, text=True, input="",
                           capture_output=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr

    def git(self, *argv):
        p = subprocess.run(["git", "-C", self.repo] + list(argv),
                           env=self.env("temp"), capture_output=True,
                           text=True, timeout=60)
        if p.returncode:
            raise AssertionError("git %s: %s" % (argv, p.stderr))
        return p.stdout.strip()

    def make_repo(self):
        os.makedirs(self.repo, exist_ok=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "commit.gpgsign", "false")
        with open(os.path.join(self.repo, "README.md"), "w") as f:
            f.write("# demo\n")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "init")

    # ---- seeding the old home (through pm, PM_DB naming the old home)
    def seed_old(self, tasks=6, files=0, big=0):
        """A project with ``tasks`` tasks, a comment, a pref and a path
        into the old home in a task's notes, made by pm itself; ``files``
        small files under ``squads/`` and ``workers/`` (so copying takes
        a while); ``big`` tasks with a 20 KB detail (a bigger DB)."""
        os.makedirs(self.old, exist_ok=True)
        self.pm("-p", PROJECT, "project", "set", "--goal", "ship it",
                mode="old")
        for i in range(tasks):
            self.pm("-p", PROJECT, "task", "add", "t%d" % i, "Task %d" % i,
                    mode="old")
        self.pm("-p", PROJECT, "task", "update", "t0", "--notes",
                "log at %s/workers/demo/t0.log" % self.old, mode="old")
        self.pm("-p", PROJECT, "comment", "add", "t1", "--author", "you",
                "a comment", mode="old")
        self.pm("-p", PROJECT, "prefs", "set", "qa.flag", "1", mode="old")
        for i in range(big):
            self.pm("-p", PROJECT, "task", "add", "big%d" % i, "Big %d" % i,
                    "--detail", ("lorem ipsum %d " % i) * 1500, mode="old")
        for i in range(files):
            d = os.path.join(self.old, ("squads" if i % 2 else "workers"),
                             PROJECT, "d%d" % (i // 50))
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "f%d.log" % i), "w") as f:
                f.write(("line %d\n" % i) * 40)
        with open(os.path.join(self.old, "workers", PROJECT, "t0.json")
                  if files else os.path.join(self.old, "state.json"),
                  "w") as f:
            json.dump({"log": os.path.join(self.old, "workers", PROJECT,
                                           "t0.log")}, f)

    # ---- looking
    def jfile(self, *parts):
        try:
            with open(os.path.join(*parts)) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def journal(self, dest=None):
        return self.jfile(dest or self.new, "migration.json")

    def marker(self, dest=None):
        return self.jfile(dest or self.new, "migrated.json")

    def pointer(self):
        return self.jfile(self.old, "moved.json")

    def status(self):
        return self.j("home", "status")

    def tree(self, base):
        """``{relpath: kind/size/sha}`` of everything under ``base``
        (links not followed). SQLite's ``-shm`` files and empty ``-wal``
        files are left out: opening a WAL database, even read-only, makes
        them, and they hold no data."""
        out = {}
        if not os.path.isdir(base):
            return out
        for d, dirs, files in os.walk(base):
            for n in list(dirs) + files:
                p = os.path.join(d, n)
                rel = os.path.relpath(p, base)
                if n.endswith("-shm") or (n.endswith("-wal") and
                                          os.path.getsize(p) == 0):
                    continue
                if os.path.islink(p):
                    out[rel] = ("link", os.readlink(p))
                    if n in dirs:
                        dirs.remove(n)
                elif os.path.isdir(p):
                    out[rel] = ("dir",)
                else:
                    with open(p, "rb") as f:
                        out[rel] = ("file", hashlib.sha1(f.read())
                                    .hexdigest())
        return out


# ------------------------------------------------------------ databases

def _q(s):
    return '"%s"' % s.replace('"', '""')


def ro(path):
    return sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=10)


def counts(path, skip=("_servicepm_moved",)):
    """``{table: rows}`` of the database at ``path`` (read-only)."""
    conn = ro(path)
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT"
            " LIKE 'sqlite_%' AND sql NOT LIKE 'CREATE VIRTUAL%'")]
        return {n: conn.execute("SELECT COUNT(*) FROM %s" % _q(n))
                .fetchone()[0] for n in names if n not in skip}
    finally:
        conn.close()


def slugs(path, project=PROJECT):
    conn = ro(path)
    try:
        return {r[0] for r in conn.execute(
            "SELECT slug FROM tasks WHERE project = ?", (project,))}
    finally:
        conn.close()


def rows(path, sql, args=()):
    conn = ro(path)
    try:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


def write_probe(path):
    """Can anything write to the database at ``path``? A real write in a
    transaction that is rolled back: ``ok``, ``frozen`` (the freeze
    trigger aborted it), ``missing`` or the error text."""
    if not os.path.exists(path):
        return "missing"
    conn = sqlite3.connect(path, timeout=5, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("INSERT INTO prefs (scope, project, key, value,"
                         " updated) VALUES ('global', '', 'qa.probe', '1',"
                         " 'x')")
            return "ok"
        except sqlite3.DatabaseError as e:
            return "frozen" if "moved this database" in str(e) else str(e)
        finally:
            conn.execute("ROLLBACK")
    except sqlite3.Error as e:
        return str(e)
    finally:
        conn.close()


# ------------------------------------------------------------ install.sh

TARGETS = {"codex": (".agents", "skills", "pm"),
           "claude": (".claude", "skills", "pm"),
           "antigravity": (".gemini", "config", "plugins", "skillpm"),
           "cli": (".local", "bin", "pm"),
           "app": (".skillpm", "app")}
SOURCES = {"codex": os.path.join(ROOT, "skills", "pm"),
           "claude": os.path.join(ROOT, "skills", "pm"),
           "antigravity": ROOT,
           "cli": os.path.join(ROOT, "bin", "pm"),
           "app": ROOT}
# install.sh links each host to the one install (~/.skillpm/app/...).
VIA_APP = {"codex": "skills/pm", "claude": "skills/pm", "antigravity": "",
           "cli": "bin/pm"}
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
STUBBED = ("mkdir", "ln", "mv", "rm")

_STUB = r"""#!/bin/bash
# QA stub (s15_standalone_lib): record, refuse paths outside $QA_ROOT.
tool="$(basename "$0")"
echo "$tool $*" >> "$QA_ROOT/stub.log"
args=("$@")
n=${#args[@]}
check() {
  local p="$1"
  case "$p" in /*) ;; *) p="$PWD/$p" ;; esac
  case "$p" in *"/../"*|*"/..") echo "REFUSED $tool $p" >> "$QA_ROOT/stub.log"; exit 97 ;; esac
  case "$p" in "$QA_ROOT"/*) return 0 ;; esac
  echo "REFUSED $tool $p" >> "$QA_ROOT/stub.log"
  exit 97
}
paths=()
for a in "${args[@]}"; do
  case "$a" in -*) ;; *) paths+=("$a") ;; esac
done
if [ "$tool" = "ln" ]; then
  # only the link (the last operand) is written; its target is text.
  [ ${#paths[@]} -gt 0 ] && check "${paths[${#paths[@]}-1]}"
else
  for p in "${paths[@]}"; do check "$p"; done
fi
exec "/bin/$tool" "$@"
"""


def real_install_snapshot():
    """``{path: lstat facts}`` of the real home's install folders and
    links (lstat only: nothing is listed or read)."""
    home = real_home()
    paths = set()
    for parts in TARGETS.values():
        for i in range(1, len(parts) + 1):
            paths.add(os.path.join(home, *parts[:i]))
    out = {}
    for p in sorted(paths):
        try:
            st = os.lstat(p)
        except OSError:
            out[p] = None
            continue
        link = os.path.islink(p)
        out[p] = (link, os.readlink(p) if link else None, st.st_mtime_ns,
                  st.st_ino, st.st_mode)
    return out


class InstallBox:
    """install.sh against a temp ``HOME`` (``root/home``) with the stubs
    first in PATH; :meth:`stub_log` says what they ran and refused."""

    def __init__(self, prefix="qa-s15-inst-", home_name="home"):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix=prefix))
        self.home = os.path.join(self.tmp, home_name)
        self.cwd = os.path.join(self.tmp, "cwd")
        self.stubs = os.path.join(self.tmp, "stubs")
        for d in (self.home, self.cwd, self.stubs):
            os.makedirs(d)
        for t in STUBBED:
            p = os.path.join(self.stubs, t)
            with open(p, "w") as f:
                f.write(_STUB)
            os.chmod(p, 0o755)
        if _within(real_home(), self.tmp) or \
                os.path.realpath(self.home) == real_home():
            raise Unsafe("refusing to install into the real HOME")

    def cleanup(self):
        shutil.rmtree(self.tmp, True)

    def run(self, *flags, home=None, path=None, extra=None, cwd=None,
            script=None):
        h = self.home if home is None else home
        if not h or not os.path.isabs(h) and not _within(
                os.path.join(cwd or self.cwd, h), self.tmp):
            raise Unsafe("install.sh needs a temp HOME (got %r)" % h)
        if os.path.isabs(h) and not _within(h, self.tmp):
            raise Unsafe("HOME %s is outside the temp root" % h)
        env = {"PATH": self.stubs + ":" + (path or SYSTEM_PATH),
               "HOME": h, "QA_ROOT": self.tmp}
        env.update(extra or {})
        force = list(FORCE) if script in (None, INSTALL) else []
        p = subprocess.run(["/bin/bash", script or INSTALL] + list(flags) +
                           force, cwd=cwd or self.cwd, env=env, text=True,
                           capture_output=True, timeout=60)
        return p.returncode, p.stdout, p.stderr

    def stub_log(self):
        try:
            with open(os.path.join(self.tmp, "stub.log")) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def refused(self):
        return [ln for ln in self.stub_log() if ln.startswith("REFUSED")]

    def target(self, host, home=None):
        return os.path.join(home or self.home, *TARGETS[host])

    def tree(self):
        out = {}
        for d, dirs, files in os.walk(self.tmp):
            for n in list(dirs) + files:
                p = os.path.join(d, n)
                rel = os.path.relpath(p, self.tmp)
                if rel.startswith(("stubs", "stub.log")):
                    continue
                if os.path.islink(p):
                    out[rel] = ("link", os.readlink(p))
                    if n in dirs:
                        dirs.remove(n)
                elif os.path.isdir(p):
                    out[rel] = ("dir",)
                else:
                    out[rel] = ("file",)
        return out

    def linked(self, home=None):
        """``{host: True/False}``: does the host's target resolve to its
        source (through ~/.skillpm/app)?"""
        out = {}
        for h in TARGETS:
            t = self.target(h, home)
            out[h] = os.path.islink(t) and \
                os.path.realpath(t) == os.path.realpath(SOURCES[h])
        return out

    def via_app(self, host, home=None):
        """The link text of ``host``'s target is ``$HOME/.skillpm/app/...``."""
        t = self.target(host, home)
        if not os.path.islink(t):
            return False
        want = os.path.join(home or self.home, ".skillpm", "app")
        rel = VIA_APP[host]
        return os.readlink(t) == (want + ("/" + rel if rel else ""))


def expected(flags):
    """``{host: linked?}`` for install.sh ``flags`` (no host flag: every
    host; pm and the app link always)."""
    names = {"--claude": "claude", "--codex": "codex",
             "--antigravity": "antigravity"}
    picked = {names[f] for f in flags if f in names}
    if not picked:
        picked = set(names.values())
    return {h: (h in picked or h in ("cli", "app")) for h in TARGETS}


FLAG_SETS = [(), ("--claude",), ("--codex",), ("--antigravity",),
             ("--claude", "--codex"), ("--claude", "--antigravity"),
             ("--codex", "--antigravity"),
             ("--claude", "--codex", "--antigravity"),
             ("--antigravity", "--claude"), ("--codex", "--codex")]


# ------------------------------------------------------------ misc

def wait_for(pred, timeout=30.0, step=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = pred()
        if v:
            return v
        time.sleep(step)
    return pred()


def sigkill(p):
    if p.poll() is None:
        try:
            os.kill(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return p.wait(timeout=30)


def _leaf_argvs():
    """``[argv]``: one parseable command line per leaf command of the pm
    parser (required positionals and options filled with a choice or
    ``x``). Run in a guarded child (``argvs`` below): building the parser
    reads no plugin (``plugins=False``)."""
    import argparse
    from pmtool import cli
    parser = cli.build_parser([], plugins=False)
    out = []

    def fill(a):
        if a.choices:
            return str(sorted(a.choices)[0])
        return "x"

    def walk(p, path):
        subs = [a for a in p._actions
                if isinstance(a, argparse._SubParsersAction)]
        if subs:
            for name, sp in subs[0].choices.items():
                walk(sp, path + [name])
            return
        argv = list(path)
        for a in p._actions:
            if a.option_strings:
                if a.required:
                    argv += [a.option_strings[-1], fill(a)]
                continue
            if a.nargs in ("?", "*", argparse.REMAINDER):
                continue
            n = a.nargs if isinstance(a.nargs, int) else 1
            argv += [fill(a)] * n
        out.append(argv)
    walk(parser, [])
    return out


class _Seeded:
    """A seeded old home made once per process; :meth:`Box.clone_from`
    copies it (faster than seeding through pm each time)."""
    box = None


def seeded_template(**kw):
    if _Seeded.box is None:
        b = Box(prefix="qa-s15-tpl-")
        b.seed_old(**kw)
        _Seeded.box = b
        import atexit
        atexit.register(b.cleanup)
    return _Seeded.box


def clone_seeded():
    """A new Box whose user home is a copy of :func:`seeded_template`'s
    (no process has the template's database open)."""
    tpl = seeded_template()
    b = Box()
    shutil.copytree(tpl.user, b.user, symlinks=True, dirs_exist_ok=True)
    return b


def command_argvs(box):
    """:func:`_leaf_argvs` computed in a child with ``box``'s temp env."""
    p = subprocess.run([sys.executable, os.path.abspath(__file__), "argvs"],
                       env=box.env("temp"), cwd=box.tmp, text=True,
                       capture_output=True, timeout=120)
    if p.returncode:
        raise AssertionError(p.stderr)
    return json.loads(p.stdout)


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "probe"
    if which == "argvs":
        guard(dict(os.environ), os.path.dirname(os.environ["HOME"]))
        print(json.dumps(_leaf_argvs()))
        sys.exit(0)
    b = Box()
    try:
        if which == "probe":
            b.seed_old()
            print(b.pm("home", "status"))
            print(b.pm("home", "migrate", "--dry-run"))
    finally:
        b.cleanup()
