"""QA Sprint 19 (qa-s19-home): helpers for testing the SkillPM home and
its migration (skillpm-home and the fixes after it), the real-home guard
fixes (fix-s18-real-home-guard), ``pm update`` (pm-update-command) and
``scripts/release.py`` (release-tags) on main.

Used by tests/qa/test_home_s19.py. Builds on scripts/qa/s18_guard_lib.py
(a FAKE installed home: ``<box>/user/.skillpm/app`` links to a FAKE
installed checkout; non-installed copies; snapshots before/after) and
scripts/qa/s15_standalone_lib.py (a temp HOME with no app link, where
``pm home migrate`` runs; the kill/hold runner; install.sh with stubs).

Safety, on top of those two files' guards:

* :class:`HomeBox` is an s15 box (``HOME`` a temp folder, ``PM_SECRETS=
  file``, no app link) with helpers for data in ``~/.servicepm``.
* :class:`UpdateWorld` is a temp root holding a local bare repository
  (``origin``), a source clone that makes the releases (annotated
  ``v70.x.y`` tags: numbers that can never be a real release, kb
  pm-update-moves-install-to-release-tag), the install (a clone of that
  origin) and a fake user home whose ``~/.skillpm/app`` links to it. Every
  child environment passes :func:`s18_guard_lib.guard` for that root, and
  :meth:`UpdateWorld.check_safe` asserts (fail closed) that the install
  and its origin are inside the root before any ``pm update`` runs. Its
  ``install.sh`` is a stub that records its arguments in the fake home.
* :class:`ReleaseClone` is a temp clone of this repository whose
  ``origin`` is replaced, before anything runs, by a local bare repository
  inside the same temp root (asserted). :meth:`ReleaseClone.release`
  refuses to run ``scripts/release.py`` without ``--dry-run`` (or
  ``--suggest``): this QA module never commits, tags or pushes a release,
  not even into the temp origin.
* Servers only on random free ports (never 8765), stopped in cleanup.

Standard library only.
"""

import hashlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (ROOT, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from scripts.run_tests import error_line  # noqa: E402

import s15_standalone_lib as s15  # noqa: E402
import s18_guard_lib as g  # noqa: E402

PROJECT = "demo"
Unsafe = g.Unsafe

# ------------------------------------------------------------ misc


def first_line(text):
    return error_line(text or "", cap=200)


def last_line(text):
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1][:200] if lines else ""


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha1(f.read()).hexdigest()[:12]


# ------------------------------------------------------------ homes


class HomeBox(s15.Box):
    """An s15 box (temp ``HOME``, no app link: the code under test is
    this worktree's, unguarded, as for any test home) with the SkillPM
    home ``new`` (``~/.skillpm``), the ServicePM home ``svc``
    (``~/.servicepm``) and the oldest ``old`` (``~/.claude/pm``)."""

    def __init__(self, prefix="qa-s19-home-"):
        super().__init__(prefix=prefix)
        self.svc = os.path.join(self.user, ".servicepm")

    def at(self, home_dir):
        """``extra`` naming ``home_dir`` as PM_DB/PM_HOME (seeding)."""
        return {"PM_DB": os.path.join(home_dir, "pm.db"),
                "PM_HOME": home_dir}

    def seed_in(self, home_dir, tasks=4):
        """A project with ``tasks`` tasks, a comment, a pref, a path into
        ``home_dir`` in a task's notes and in a state file, a backup and a
        secrets file, made by pm itself with PM_DB naming ``home_dir``."""
        os.makedirs(home_dir, exist_ok=True)
        x = self.at(home_dir)
        self.pm("-p", PROJECT, "project", "set", "--goal", "ship it",
                extra=x)
        for i in range(tasks):
            self.pm("-p", PROJECT, "task", "add", "t%d" % i, "Task %d" % i,
                    extra=x)
        self.pm("-p", PROJECT, "task", "update", "t0", "--notes",
                "log at %s/workers/demo/t0.log" % home_dir, extra=x)
        self.pm("-p", PROJECT, "comment", "add", "t1", "--author", "you",
                "a comment", extra=x)
        self.pm("-p", PROJECT, "prefs", "set", "qa.flag", "1", extra=x)
        wk = os.path.join(home_dir, "workers", PROJECT)
        os.makedirs(wk, exist_ok=True)
        with open(os.path.join(wk, "t0.json"), "w") as f:
            json.dump({"log": os.path.join(wk, "t0.log")}, f)
        with open(os.path.join(wk, "t0.log"), "w") as f:
            f.write("a worker log\n")
        bk = os.path.join(home_dir, "backups")
        os.makedirs(bk, exist_ok=True)
        with open(os.path.join(bk, "pm-before-x.db"), "wb") as f:
            f.write(b"not really a database\n")
        sec = os.path.join(home_dir, "secrets.json")
        with open(sec, "w") as f:
            json.dump({"qa": "x"}, f)
        os.chmod(sec, 0o600)
        return os.path.join(home_dir, "pm.db")

    def tree_of(self, home_dir):
        return self.tree(home_dir)


def strip_db_journal(tree):
    """A :meth:`s15.Box.tree` without the database's -wal/-shm."""
    return {k: v for k, v in tree.items()
            if not k.endswith(("pm.db-wal", "pm.db-shm"))}


# ------------------------------------------------------------ git worlds

INSTALL_STUB = """#!/bin/sh
# QA stand-in for install.sh (qa-s19-home): records its arguments under
# the fake HOME and writes nothing else.
echo "ran $*" >> "$HOME/install-ran.log"
"""


def _git(cwd, *args, env, check=True, timeout=120):
    p = subprocess.run(["git", "-C", cwd] + g.GIT_ID + list(args),
                       capture_output=True, text=True, timeout=timeout,
                       env=env, stdin=subprocess.DEVNULL)
    if check and p.returncode:
        raise AssertionError("git %s in %s: %s%s" % (args, cwd, p.stdout,
                                                     p.stderr))
    return p.stdout.strip()


def set_version(repo, version):
    with open(os.path.join(repo, "pmtool", "__init__.py"), "w") as f:
        f.write('__version__ = "%s"\n' % version)


def base_env(root, home, extra=None):
    """A guarded child environment for a temp ``root`` and fake ``home``."""
    e = g.clean_env()
    e.update(g.GIT_ENV)
    e.update({"HOME": home, "PM_SECRETS": "file", "PM_INSIGHTS_AUTO": "0",
              "PM_HOSTS": "0", "PYTHONDONTWRITEBYTECODE": "1",
              "GIT_CONFIG_GLOBAL": os.devnull,
              "TMPDIR": os.path.join(root, "tmpdir"),
              "PM_CLAUDE_BIN": os.path.join(root, "no-such-claude")})
    os.makedirs(e["TMPDIR"], exist_ok=True)
    for k, v in (extra or {}).items():
        if v is None:
            e.pop(k, None)
        else:
            e[k] = v
    g.guard(e, root)
    return e


class _Template:
    path = None
    root = None


def update_template():
    """A repository holding this checkout's ``pmtool`` and ``bin`` at
    version 70.0.0, a stub ``install.sh`` and a CHANGELOG.md, tagged
    ``v70.0.0`` (annotated); made once per process."""
    if _Template.path:
        return _Template.path
    root = os.path.realpath(tempfile.mkdtemp(prefix="qa-s19-upd-tpl-"))
    if g.within(g.real_home(), root):
        raise Unsafe("temp root inside the real home")
    import atexit
    atexit.register(shutil.rmtree, root, True)
    env = base_env(root, os.path.join(root, "githome"))
    os.makedirs(env["HOME"], exist_ok=True)
    src = os.path.join(root, "template")
    g.copy_code(src)
    with open(os.path.join(src, ".gitignore"), "w") as f:
        f.write("__pycache__/\n*.pyc\n")
    with open(os.path.join(src, "install.sh"), "w") as f:
        f.write(INSTALL_STUB)
    os.chmod(os.path.join(src, "install.sh"), 0o755)
    with open(os.path.join(src, "CHANGELOG.md"), "w") as f:
        f.write("# Changelog\n")
    set_version(src, "70.0.0")
    _git(src, "init", "-q", "-b", "main", env=env)
    _git(src, "add", "-A", env=env)
    _git(src, "commit", "-qm", "Release v70.0.0", env=env)
    _git(src, "tag", "-a", "v70.0.0", "-m",
         "## [70.0.0] - 2026-11-30\n\n### Added\n\n- QA's first release.",
         env=env)
    _Template.path, _Template.root = src, root
    return src


class UpdateWorld:
    """See the module docstring. ``install`` is the installed checkout
    (on ``main`` at v70.0.0); ``user`` the fake user home; ``home`` its
    ``~/.skillpm`` (or ``~/.servicepm`` for ``home_name='.servicepm'``,
    an install from before the rename)."""

    def __init__(self, home_name=".skillpm", seed=True):
        tpl = update_template()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="qa-s19-upd-"))
        if g.within(g.real_home(), self.tmp):
            raise Unsafe("temp root inside the real home")
        self.user = os.path.join(self.tmp, "user")
        self.home = os.path.join(self.user, home_name)
        self.home_name = home_name
        os.makedirs(self.home)
        self.env0 = base_env(self.tmp, self.user)
        self.bare = os.path.join(self.tmp, "origin.git")
        self.src = os.path.join(self.tmp, "src")
        self.install = os.path.join(self.tmp, "install")
        subprocess.run(["git", "clone", "-q", "--bare", tpl, self.bare],
                       check=True, env=self.env0, capture_output=True)
        for d in (self.src, self.install):
            subprocess.run(["git", "clone", "-q", self.bare, d], check=True,
                           env=self.env0, capture_output=True)
        self.app = os.path.join(self.home, "app")
        os.symlink(self.install, self.app)
        self.pids = set()
        self.procs = []
        self.check_safe()
        if home_name != ".skillpm":
            # An existing (schema 0) database, as such a user has: with
            # none the resolver would pick a fresh ~/.skillpm.
            c = sqlite3.connect(os.path.join(self.home, "pm.db"))
            c.execute("CREATE TABLE IF NOT EXISTS qa_marker (x)")
            c.execute("PRAGMA user_version = 0")
            c.commit()
            c.close()
        if seed:
            self.seed()

    # ---- safety
    def check_safe(self, checkout=None):
        """Fail closed: the install (and ``checkout``) and its origin are
        inside the temp root, never this checkout or the real home."""
        for p in (checkout or self.install, os.path.realpath(self.app)):
            rp = os.path.realpath(p)
            if not rp.startswith(self.tmp + os.sep):
                raise Unsafe("%s is outside the temp root" % rp)
            if g.within(rp, ROOT) or g.within(ROOT, rp):
                raise Unsafe("%s is this checkout" % rp)
        url = _git(self.install, "remote", "get-url", "origin",
                   env=self.env0, check=False)
        if url and not os.path.realpath(url).startswith(self.tmp + os.sep):
            raise Unsafe("the install's origin %s is outside the temp root"
                         % url)

    def env(self, extra=None):
        e = dict(self.env0)
        for k, v in (extra or {}).items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        g.guard(e, self.tmp)
        return e

    # ---- running
    def pm(self, *argv, code=None, extra=None, timeout=300, cwd=None):
        """``pm argv`` from ``code`` (default the install): ``(rc, out,
        err)``."""
        code = code or self.install
        self.check_safe(code)
        p = subprocess.run([sys.executable, os.path.join(code, "bin", "pm")]
                           + [str(a) for a in argv], cwd=cwd or self.tmp,
                           env=self.env(extra), capture_output=True,
                           text=True, stdin=subprocess.DEVNULL,
                           timeout=timeout)
        return p.returncode, p.stdout, p.stderr

    def update(self, *argv, **kw):
        return self.pm("update", *argv, **kw)

    def jupdate(self, *argv, **kw):
        rc, out, err = self.pm("--json", "update", *argv, **kw)
        try:
            return rc, json.loads(out), err
        except ValueError:
            return rc, {"_raw": out}, err

    def git(self, repo, *args, check=True):
        return _git(repo, *args, env=self.env0, check=check)

    def seed(self, tasks=3):
        for i in range(tasks):
            rc, out, err = self.pm("-p", PROJECT, "task", "add", "t%d" % i,
                                   "Task %d" % i)
            if rc:
                raise AssertionError("seeding: %s%s" % (out, err))
        if not os.path.exists(os.path.join(self.home, "pm.db")):
            raise AssertionError("seeding made no %s/pm.db" % self.home)

    def release(self, version, files=None, push=True, message=None,
                lightweight=False, migration=False):
        """Commit ``version`` in the source clone (with ``files``), tag it
        (annotated, as scripts/release.py does) and push both to the temp
        origin. The commit sha."""
        set_version(self.src, version)
        for rel, text in (files or {}).items():
            p = os.path.join(self.src, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)
        if migration:
            with open(os.path.join(self.src, "pmtool", "db.py"), "a") as f:
                f.write('\nMIGRATIONS += ["CREATE TABLE qa_s19_%s (x)"]\n'
                        % version.replace(".", "_"))
        self.git(self.src, "add", "-A")
        self.git(self.src, "commit", "-qm", "Release v" + version)
        if lightweight:
            self.git(self.src, "tag", "v" + version)
        else:
            self.git(self.src, "tag", "-a", "v" + version, "-m", message or (
                "## [%s] - 2026-12-01\n\n### Added\n\n- QA things in %s."
                % (version, version)))
        if push:
            self.git(self.src, "push", "-q", "origin", "main", "v" + version)
        return self.git(self.src, "rev-parse", "HEAD")

    def version(self, code=None):
        rc, out, err = self.pm("--version", code=code)
        return out.strip()

    def head(self, repo=None):
        return self.git(repo or self.install, "rev-parse", "HEAD")

    def branch(self, repo=None):
        return self.git(repo or self.install, "symbolic-ref", "-q",
                        "--short", "HEAD", check=False)

    def state(self, repo=None):
        """What pm update may change in a checkout: HEAD, branch, the
        porcelain status (untracked too), local branches and tags."""
        r = repo or self.install
        return {"head": self.head(r), "branch": self.branch(r),
                "status": self.git(r, "status", "--porcelain",
                                   "--untracked-files=all"),
                "refs": self.git(r, "for-each-ref", "--format=%(refname) "
                                 "%(objectname)", "refs/heads", "refs/tags")}

    def home_snap(self):
        return g.snapshot(self.user)

    def worktree(self, name="wt"):
        p = os.path.join(self.tmp, name)
        self.git(self.install, "worktree", "add", "-q", p, "-b", "qa-" + name)
        return p

    def copy(self, name="copy"):
        p = os.path.join(self.tmp, name)
        shutil.copytree(self.install, p, symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        return p

    def task_slugs(self):
        return s15.slugs(os.path.join(self.home, "pm.db"))

    def events(self, kind):
        return s15.rows(os.path.join(self.home, "pm.db"),
                        "SELECT kind, data FROM events WHERE kind = ?",
                        (kind,))

    # ---- servers
    def serve(self, port=None):
        port = port or g.free_port()
        rc, out, err = self.pm("--json", "serve", "--ensure", "--port", port)
        if rc:
            raise AssertionError("serve --ensure: %s%s" % (out, err))
        st = json.loads(out)
        self.pids.add(st["pid"])
        return st

    def server_pids(self):
        pids = set(self.pids)
        for d, _, files in os.walk(self.user):
            if os.path.basename(d) == "serve-running":
                for n in files:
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
                g.stop_pid(pid)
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


def fingerprint(world, code):
    """The board build id of the code in ``code`` (server.code_fingerprint
    of its pmtool), computed in a child with ``world``'s guarded env."""
    p = subprocess.run(
        [sys.executable, "-c", "import sys; sys.path.insert(0, %r); "
         "from pmtool import server; print(server.code_fingerprint(%r))"
         % (ROOT, os.path.join(code, "pmtool"))],
        capture_output=True, text=True, timeout=60, cwd=world.tmp,
        env=world.env({"PM_DB": os.path.join(world.tmp, "fp", "pm.db"),
                       "PM_HOME": os.path.join(world.tmp, "fp")}))
    return p.stdout.strip()


# ------------------------------------------------------------ release clone

class _RelTemplate:
    path = None


def release_template():
    """One temp clone of this repository's ``main`` per process (later
    clones are cloned from it); its origin is cut off at once."""
    if _RelTemplate.path:
        return _RelTemplate.path
    root = os.path.realpath(tempfile.mkdtemp(prefix="qa-s19-rel-tpl-"))
    if g.within(g.real_home(), root):
        raise Unsafe("temp root inside the real home")
    import atexit
    atexit.register(shutil.rmtree, root, True)
    env = base_env(root, os.path.join(root, "githome"))
    os.makedirs(env["HOME"], exist_ok=True)
    tpl = os.path.join(root, "tpl")
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", "--branch",
                    "main", ROOT, tpl], check=True, env=env,
                   capture_output=True, timeout=300)
    _git(tpl, "remote", "remove", "origin", env=env)
    _RelTemplate.path = tpl
    return tpl


class ReleaseClone:
    """A temp clone (``co``) of this repository's main with a temp bare
    ``origin``, a fake ``HOME`` and a temp ``PM_DB``; ``RELEASE_CHECK_CMD``
    is ``true`` (the suite is not run again)."""

    def __init__(self, origin=True):
        tpl = release_template()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="qa-s19-rel-"))
        if g.within(g.real_home(), self.tmp):
            raise Unsafe("temp root inside the real home")
        self.user = os.path.join(self.tmp, "user")
        self.pmhome = os.path.join(self.tmp, "pmhome")
        for d in (self.user, self.pmhome):
            os.makedirs(d)
        self.env0 = base_env(self.tmp, self.user, {
            "PM_DB": os.path.join(self.pmhome, "pm.db"),
            "PM_HOME": self.pmhome, "RELEASE_CHECK_CMD": "true"})
        self.co = os.path.join(self.tmp, "co")
        self.bare = os.path.join(self.tmp, "origin.git")
        subprocess.run(["git", "clone", "-q", "--branch", "main", tpl,
                        self.co], check=True, env=self.env0,
                       capture_output=True, timeout=300)
        _git(self.co, "remote", "remove", "origin", env=self.env0)
        if origin:
            subprocess.run(["git", "clone", "-q", "--bare", self.co,
                            self.bare], check=True, env=self.env0,
                           capture_output=True, timeout=300)
            _git(self.co, "remote", "add", "origin", self.bare, env=self.env0)
            _git(self.co, "fetch", "-q", "origin", env=self.env0)
            _git(self.co, "branch", "-q", "-u", "origin/main", "main",
                 env=self.env0)
        self.check_safe()

    def check_safe(self):
        rp = os.path.realpath(self.co)
        if not rp.startswith(self.tmp + os.sep) or g.within(rp, ROOT):
            raise Unsafe("the clone %s is not a temp clone" % rp)
        for name in _git(self.co, "remote", env=self.env0).split():
            url = _git(self.co, "remote", "get-url", name, env=self.env0)
            if not os.path.realpath(url).startswith(self.tmp + os.sep):
                raise Unsafe("remote %s (%s) is outside the temp root"
                             % (name, url))

    def env(self, extra=None):
        e = dict(self.env0)
        for k, v in (extra or {}).items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        return e

    def git(self, *args, cwd=None, check=True):
        return _git(cwd or self.co, *args, env=self.env0, check=check)

    def release(self, *args, extra=None, env=None, root=None, script=None,
                timeout=300):
        """``scripts/release.py ARGS`` of the clone (or ``script``), only
        with ``--dry-run`` or ``--suggest``. ``(rc, out, err)``."""
        args = [str(a) for a in args]
        if "--dry-run" not in args and "--suggest" not in args:
            raise Unsafe("QA runs scripts/release.py only as a dry run")
        self.check_safe()
        e = env or self.env(extra)
        g.guard(e, root or self.tmp)
        p = subprocess.run([sys.executable, script or os.path.join(
            self.co, "scripts", "release.py")] + args, cwd=self.co, env=e,
            capture_output=True, text=True, stdin=subprocess.DEVNULL,
            timeout=timeout)
        return p.returncode, p.stdout, p.stderr

    def state(self, repo=None):
        """Everything a dry run must leave as it was: HEAD, branch, status,
        every ref (branches, tags), the bare origin's refs, and a hash of
        each version file, CHANGELOG.md and changes/."""
        r = repo or self.co
        st = {"head": self.git("rev-parse", "HEAD", cwd=r),
              "branch": self.git("symbolic-ref", "-q", "--short", "HEAD",
                                 cwd=r, check=False),
              "status": self.git("status", "--porcelain",
                                 "--untracked-files=all", cwd=r),
              "refs": self.git("for-each-ref", "--format=%(refname) "
                               "%(objectname)", "refs/heads", "refs/tags",
                               cwd=r)}
        if os.path.isdir(self.bare):
            st["origin"] = self.git("for-each-ref", "--format=%(refname) "
                                    "%(objectname)", cwd=self.bare)
        files = {}
        for rel in ("pmtool/__init__.py", "plugin.json", "CHANGELOG.md",
                    "README_AGENTS.md"):
            p = os.path.join(r, rel)
            files[rel] = sha(p) if os.path.exists(p) else None
        ch = os.path.join(r, "changes")
        files["changes/"] = sorted(os.listdir(ch)) if os.path.isdir(ch) \
            else None
        st["files"] = files
        return st

    def commit(self, rel, text, msg="qa change"):
        p = os.path.join(self.co, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        self.git("add", "-A")
        self.git("commit", "-qm", msg)

    def cleanup(self):
        shutil.rmtree(self.tmp, True)


# ------------------------------------------------------------ sqlite

def write_now(conn):
    """A real write on an open connection (``prefs``): None when it
    committed, else the error text."""
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO prefs (scope, project, key, value, "
                     "updated) VALUES ('global', '', 'qa.s19.held', '1', "
                     "'x')")
        conn.execute("COMMIT")
        return None
    except sqlite3.Error as e:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        return str(e)


def has_pref(path, key="qa.s19.held"):
    if not os.path.exists(path):
        return None
    return bool(s15.rows(path, "SELECT key FROM prefs WHERE key = ?",
                         (key,)))


def wait_file(path, timeout=60):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if os.path.exists(path):
            return True
        time.sleep(0.05)
    return os.path.exists(path)


if __name__ == "__main__":
    w = UpdateWorld()
    try:
        w.release("70.1.0")
        print(w.update("--check"))
    finally:
        w.cleanup()
