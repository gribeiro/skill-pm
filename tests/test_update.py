"""``pm update`` (pmtool/update.py): move the install to the newest release.

Every test builds its own world under a temp folder: a source repository
holding a copy of this checkout's ``pmtool/`` and ``bin/`` (with a stub
``install.sh`` that only records its arguments under the temp HOME), a
local bare repository as its ``origin``, tagged by the test with annotated
``vX.Y.Z`` tags as scripts/release.py makes them, and the install: a clone
of that origin, linked from the temp HOME's ``~/.skillpm/app``. ``pm
update`` runs as that clone's ``bin/pm`` (the installed pm), with HOME,
PM_HOME and PM_DB in the temp folder. Nothing here fetches from, pushes to
or tags the real origin, and the real checkout, its worktrees and the real
home are never moved or written: each test first asserts (fail closed)
that the install it acts on is under its temp root.
"""
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

from pmtool import db, plugin_trust, update

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

INSTALL_STUB = """#!/bin/sh
# Stand-in for install.sh: records its arguments under the temp HOME.
echo "ran $*" >> "$HOME/install-ran.log"
"""

DROP = {"PM_DB", "PM_HOME", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
        "PM_UPDATE_FAULT", "PM_UPDATE_FETCH_TIMEOUT_S", "PM_NO_PLUGINS",
        "PM_SERVE_RECHECK_S", "PM_SERVE_SETTLE_S", "GIT_SSH_COMMAND"}
DROP.update(plugin_trust.AGENT_ENVS)


def sh(cwd, *args, env=None, check=True, timeout=120):
    p = subprocess.run(list(args), cwd=cwd, env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True, timeout=timeout,
                       stdin=subprocess.DEVNULL)
    if check and p.returncode != 0:
        raise AssertionError("%s failed: %s%s" % (args, p.stdout, p.stderr))
    return p


def _template(tmp, env):
    """A repository with this checkout's code at version 70.3.0, tagged."""
    src = os.path.join(tmp, "template")
    skip = shutil.ignore_patterns("__pycache__", ".*")
    shutil.copytree(os.path.join(ROOT, "pmtool"),
                    os.path.join(src, "pmtool"), ignore=skip)
    shutil.copytree(os.path.join(ROOT, "bin"), os.path.join(src, "bin"),
                    ignore=skip)
    with open(os.path.join(src, ".gitignore"), "w") as f:
        f.write("__pycache__/\n*.db\n")
    with open(os.path.join(src, "install.sh"), "w") as f:
        f.write(INSTALL_STUB)
    os.chmod(os.path.join(src, "install.sh"), 0o755)
    with open(os.path.join(src, "CHANGELOG.md"), "w") as f:
        f.write("# Changelog\n")
    set_version(src, "70.3.0")
    g = ["git", "-C", src]
    sh(src, "git", "init", "-q", "-b", "main", env=env)
    sh(src, *g, "add", "-A", env=env)
    sh(src, *g, "commit", "-q", "-m", "Release v70.3.0", env=env)
    sh(src, *g, "tag", "-a", "v70.3.0", "-m", "## [70.3.0] - 2026-11-29\n\n"
       "### Added\n\n- The first release.", env=env)
    # One pack instead of about 700 loose objects: the clones made from
    # here (hard links) and each test's copy of them hold 30 files, not 700.
    sh(src, *g, "repack", "-a", "-d", "-q", env=env)
    # Build the CLI index once (pmtool/__pycache__, ignored by git): each
    # install clone gets a copy, so its first pm command doesn't rebuild it.
    sh(src, sys.executable, os.path.join(src, "bin", "pm"), "--help",
       env=env)
    return src


def set_version(repo, version):
    path = os.path.join(repo, "pmtool", "__init__.py")
    with open(path, "w") as f:
        f.write('__version__ = "%s"\n' % version)


def _clonefile():
    """macOS's clonefile(2) (one call clones a whole folder on APFS), or
    None where there is none."""
    try:
        import ctypes
        f = ctypes.CDLL(None, use_errno=True).clonefile
    except (ImportError, OSError, AttributeError):
        return None
    f.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
    f.restype = ctypes.c_int
    return f


_CLONEFILE = _clonefile() if sys.platform == "darwin" else None


def _copy_tree(names, dest):
    """Copy the folders ``names`` into ``dest`` keeping modification times
    (so the install's bytecode stays current): one clonefile(2) per folder
    on APFS (a few milliseconds for a thousand files, where ``cp -cR``
    clones file by file), else one ``cp``."""
    if _CLONEFILE is not None:
        if all(_CLONEFILE(os.fsencode(n), os.fsencode(os.path.join(
                dest, os.path.basename(n))), 0) == 0 for n in names):
            return
        for n in names:   # not APFS, say: copy them all below
            shutil.rmtree(os.path.join(dest, os.path.basename(n)), True)
    for flags in ("-cpR", "-pR"):
        p = subprocess.run(["cp", flags] + list(names) + [dest],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           stdin=subprocess.DEVNULL)
        if p.returncode == 0:
            return
        for n in names:   # a partial copy before the retry
            shutil.rmtree(os.path.join(dest, os.path.basename(n)), True)
    raise AssertionError("cp failed: %s" % p.stderr)


class UpdateWorld(unittest.TestCase):
    """The world described in the module docstring, one per test: built
    once per class (the origin, the source repository and the install
    cloned from the packed template, the install's bytecode compiled, the
    indexes refreshed) and copied into each test's own folder, its remotes
    pointed at the copy."""

    WORLD = ("origin.git", "src", "install")

    @classmethod
    def setUpClass(cls):
        cls.ctmp = os.path.realpath(tempfile.mkdtemp(prefix="pm-update-tpl-"))
        cls.base_env = cls._env(os.path.join(cls.ctmp, "nohome"))
        cls.template = _template(cls.ctmp, cls.base_env)
        cls.world = os.path.join(cls.ctmp, "world")
        os.makedirs(cls.world)
        bare, src, co = (os.path.join(cls.world, n) for n in cls.WORLD)
        env = cls.base_env
        sh(cls.world, "git", "clone", "-q", "--bare", cls.template, bare,
           env=env)
        sh(cls.world, "git", "clone", "-q", bare, src, env=env)
        sh(cls.world, "git", "clone", "-q", bare, co, env=env)
        shutil.copytree(os.path.join(cls.template, "pmtool", "__pycache__"),
                        os.path.join(co, "pmtool", "__pycache__"))
        # The checked-out files a minute old: written in the same second as
        # the index, git would take each as possibly changed ("racily
        # clean") and hash it again at every git status or add.
        past = time.time() - 60
        for repo in (src, co):
            for d, dirs, names in os.walk(repo):
                dirs[:] = [x for x in dirs if x not in (".git", "__pycache__")]
                for n in names:
                    os.utime(os.path.join(d, n), (past, past),
                             follow_symlinks=False)
        # The install's bytecode, current for its checkout: each test's
        # first pm command then doesn't compile every module it imports.
        sh(cls.world, sys.executable, "-m", "compileall", "-q",
           os.path.join(co, "pmtool"), env=env)
        # A copy has new inode numbers and change times, so git's index
        # would take every file as possibly changed and hash it again at
        # each test's first git status or add (0.1 s each, twice a test).
        # Compare modification time and size only (both kept by the copy;
        # file contents and what git reports are the same), with the index
        # refreshed once here.
        for repo in (src, co):
            sh(repo, "git", "-C", repo, "config", "core.checkStat", "minimal",
               env=env)
            sh(repo, "git", "-C", repo, "update-index", "-q", "--refresh",
               env=env)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.ctmp, True)

    @staticmethod
    def _env(home):
        env = {k: v for k, v in os.environ.items() if k not in DROP}
        env.update(HOME=home, GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@example.com",
                   GIT_COMMITTER_NAME="T",
                   GIT_COMMITTER_EMAIL="t@example.com", PM_HOSTS="0")
        return env

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="pm-update-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.pmhome = os.path.join(self.home, ".skillpm")
        os.makedirs(self.pmhome)
        self.env = self._env(self.home)
        self.env.update(PM_HOME=self.pmhome,
                        PM_DB=os.path.join(self.pmhome, "pm.db"))
        self.src = os.path.join(self.tmp, "src")
        self.bare = os.path.join(self.tmp, "origin.git")
        self.co = os.path.join(self.tmp, "install")
        _copy_tree([os.path.join(self.world, n) for n in self.WORLD],
                   self.tmp)
        old = os.path.join(self.world, "origin.git")
        for repo in (self.src, self.co):
            cfg = os.path.join(repo, ".git", "config")
            with open(cfg) as f:
                text = f.read()
            self.assertIn(old, text)
            with open(cfg, "w") as f:
                f.write(text.replace(old, self.bare))
        self.assertEqual(self.out(self.co, "remote", "get-url", "origin"),
                         self.bare)
        self.app = os.path.join(self.pmhome, "app")
        os.symlink(self.co, self.app)
        self.helpers = []
        self.addCleanup(self._stop_helpers)
        self.assertFailsClosed()

    def assertFailsClosed(self, checkout=None):
        """The install this test acts on is under its temp root, and so
        is every home it could resolve: never the real one."""
        target = os.path.realpath(checkout or self.app)
        self.assertTrue(target.startswith(self.tmp + os.sep), target)
        self.assertNotEqual(target, os.path.realpath(ROOT))
        for k in ("HOME", "PM_HOME", "PM_DB"):
            self.assertTrue(os.path.realpath(self.env[k]).startswith(
                self.tmp + os.sep), (k, self.env[k]))

    def _stop_helpers(self):
        for p in self.helpers:
            if p.poll() is None:
                p.kill()
            p.wait()

    # -- helpers

    def git(self, cwd, *args, check=True):
        return sh(cwd, "git", *args, env=self.env, check=check)

    def out(self, repo, *args):
        return self.git(repo, *args).stdout.strip()

    def release(self, version, files=None, migration=False, push=True,
                message=None):
        """Commit version ``version`` in the source repository (with
        ``files``), tag it as scripts/release.py does and push both."""
        set_version(self.src, version)
        for rel, text in (files or {}).items():
            path = os.path.join(self.src, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(text)
        if migration:
            with open(os.path.join(self.src, "pmtool", "db.py"), "a") as f:
                f.write('\nMIGRATIONS += ["CREATE TABLE update_test_%s '
                        '(x INTEGER)"]\n' % version.replace(".", "_"))
        self.git(self.src, "add", "-A")
        self.git(self.src, "commit", "-q", "-m", "Release v" + version)
        self.git(self.src, "tag", "-a", "v" + version, "-m", message or (
            "## [%s] - 2026-12-01\n\n### Added\n\n- Things in %s."
            % (version, version)))
        if push:
            self.git(self.src, "push", "-q", "origin", "main",
                     "v" + version)
        return self.out(self.src, "rev-parse", "HEAD")

    def pm(self, *argv, env=None, pm=None, timeout=300):
        e = dict(self.env, **(env or {}))
        return sh(self.co, sys.executable, pm or os.path.join(
            self.co, "bin", "pm"), *argv, env=e, check=False,
            timeout=timeout)

    def update(self, *argv, **kw):
        return self.pm("update", *argv, **kw)

    def seed_db(self):
        p = self.pm("-p", "demo", "task", "add", "first", "The first task")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def version(self):
        return self.pm("--version").stdout.strip()

    def head(self):
        return self.out(self.co, "rev-parse", "HEAD")

    def branch(self):
        p = self.git(self.co, "symbolic-ref", "-q", "--short", "HEAD",
                     check=False)
        return p.stdout.strip() if p.returncode == 0 else None

    def snapshot(self):
        """What an update could change: the tree, HEAD, the branch, the
        working tree's status, the links, the database's bytes."""
        links = {}
        for d, dirs, names in os.walk(self.home):
            for n in dirs + names:
                p = os.path.join(d, n)
                if os.path.islink(p):
                    links[p] = os.readlink(p)
        dbf = self.env["PM_DB"]
        digest = None
        if os.path.exists(dbf):
            with open(dbf, "rb") as f:
                digest = hashlib.sha256(f.read()).hexdigest()
        return {"tree": self.out(self.co, "rev-parse", "HEAD^{tree}"),
                "head": self.head(), "branch": self.branch(),
                "status": self.out(self.co, "status", "--porcelain"),
                "links": links, "db": digest,
                "record": os.path.exists(os.path.join(self.pmhome,
                                                      update.RECORD)),
                "backups": sorted(os.listdir(os.path.join(
                    self.pmhome, "backups"))) if os.path.isdir(
                    os.path.join(self.pmhome, "backups")) else []}

    def events(self):
        dbf = self.env["PM_DB"]
        if not os.path.exists(dbf):
            return []
        conn = sqlite3.connect("file:%s?mode=ro" % dbf, uri=True)
        try:
            return [json.loads(r[0]) for r in conn.execute(
                "SELECT data FROM events WHERE kind = ?",
                (update.EVENT_KIND,))]
        finally:
            conn.close()

    def assertRefused(self, p, words):
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("pm update: refused: ", p.stdout)
        self.assertIn(words, p.stdout)
        self.assertNotIn("Traceback", p.stdout + p.stderr)
        self.assertEqual(len([x for x in p.stdout.splitlines()
                              if x.startswith("pm update")]), 1)

    def assertUnchanged(self, before):
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.events(), [])


class MainCaseTest(UpdateWorld):
    def test_behind_by_one_tag(self):
        """The task's done line: a clone at v70.3.0 whose origin has
        v70.4.0: 70.3.0 to 70.4.0, and the version command says 70.4.0."""
        self.seed_db()
        with open(os.path.join(self.co, "notes.txt"), "w") as f:
            f.write("untracked, not in the way\n")
        commit = self.release("70.4.0")
        self.assertEqual(self.version(), "pm 70.3.0")
        p = self.update()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("Updated SkillPM from 70.3.0 to 70.4.0 (v70.4.0).",
                      p.stdout)
        self.assertIn("main in ", p.stdout)
        self.assertIn("was fast-forwarded to v70.4.0", p.stdout)
        self.assertIn("What is new in v70.4.0:", p.stdout)
        self.assertIn("- Things in 70.4.0.", p.stdout)
        self.assertEqual(self.version(), "pm 70.4.0")
        self.assertEqual(self.head(), commit)
        self.assertEqual(self.branch(), "main")
        self.assertTrue(os.path.exists(os.path.join(self.co, "notes.txt")))
        # The backup, named with both versions, a copy of the database.
        backups = os.listdir(os.path.join(self.pmhome, "backups"))
        self.assertEqual(len(backups), 1, backups)
        self.assertRegex(backups[0],
                         r"^pm-before-update-70\.3\.0-to-70\.4\.0-\d{8}T\d{6}Z"
                         r"\.db$")
        self.assertIn("Database backup: ", p.stdout)
        bk = os.path.join(self.pmhome, "backups", backups[0])
        conn = sqlite3.connect("file:%s?mode=ro" % bk, uri=True)
        try:
            self.assertEqual(conn.execute(
                "SELECT count(*) FROM tasks").fetchone()[0], 1)
        finally:
            conn.close()
        # The record and the event, once.
        last = update.last_update(self.pmhome)
        self.assertEqual((last["from"], last["to"], last["backup"]),
                         ("70.3.0", "70.4.0", bk))
        ev = self.events()
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0]["from"], ev[0]["to"]), ("70.3.0", "70.4.0"))
        # Then --check and pm home status show it; nothing more to do.
        c = self.update("--check")
        self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        self.assertIn("SkillPM 70.4.0 is the newest release (v70.4.0)",
                      c.stdout)
        self.assertIn("Last update: 70.3.0 to 70.4.0", c.stdout)
        s = self.pm("home", "status")
        self.assertIn("Last update: 70.3.0 to 70.4.0", s.stdout)
        js = json.loads(self.pm("--json", "home", "status").stdout)
        self.assertEqual(js["last_update"]["to"], "70.4.0")

    def test_behind_by_three_highest_number_wins(self):
        self.release("70.4.0")
        self.release("70.9.0")
        top = self.release("70.10.0")
        # Not releases: a lightweight tag, a pre-release, two other forms.
        self.git(self.src, "commit", "-q", "--allow-empty", "-m", "x")
        self.git(self.src, "push", "-q", "origin", "main")
        self.git(self.src, "tag", "v70.11.0")
        self.git(self.src, "tag", "-a", "v1.0.0-rc1", "-m", "rc")
        self.git(self.src, "tag", "-a", "v70.12", "-m", "short")
        self.git(self.src, "tag", "-a", "v70.010.0", "-m", "zero")
        self.git(self.src, "push", "-q", "origin", "--tags")
        p = self.update("--json")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual((r["state"], r["target"], r["record"]["from"]),
                         ("updated", "v70.10.0", "70.3.0"))
        self.assertEqual(self.head(), top)
        self.assertEqual(self.version(), "pm 70.10.0")

    def test_parse_tag_compares_numbers(self):
        self.assertGreater(update.parse_tag("v70.10.0"),
                           update.parse_tag("v70.9.0"))
        for bad in ("v70.10", "70.1.0", "v1.0.0-rc1", "v01.0.0", "v1.0.0.1",
                    "release-1"):
            self.assertIsNone(update.parse_tag(bad), bad)

    def test_schema_at_counts_this_checkout(self):
        self.assertEqual(update.schema_at(ROOT, "HEAD"), len(db.MIGRATIONS))

    def test_already_newest(self):
        self.seed_db()
        before = self.snapshot()
        p = self.update()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("SkillPM 70.3.0 is the newest release (v70.3.0); "
                      "nothing to update.", p.stdout)
        self.assertUnchanged(before)

    def test_development_checkout_ahead(self):
        with open(os.path.join(self.co, "dev.txt"), "w") as f:
            f.write("work\n")
        self.git(self.co, "add", "dev.txt")
        self.git(self.co, "commit", "-q", "-m", "work in progress")
        self.seed_db()
        before = self.snapshot()
        for args in ((), ("--check",)):
            p = self.update(*args)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("This is a development checkout ahead of v70.3.0; "
                          "nothing to update.", p.stdout)
        self.assertUnchanged(before)

    def test_detached_when_not_on_the_default_branch(self):
        self.git(self.co, "checkout", "-q", "-b", "mine")
        commit = self.release("70.4.0")
        p = self.update()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("is now detached at v70.4.0. To go back: git -C %s "
                      "switch mine" % self.co, p.stdout)
        self.assertEqual(self.head(), commit)
        self.assertIsNone(self.branch())
        self.assertNotEqual(self.out(self.co, "rev-parse", "mine"), commit)
        self.assertEqual(self.version(), "pm 70.4.0")


class RefusalTest(UpdateWorld):
    def refused(self, words, *args, env=None, setup=None):
        before = self.snapshot()
        p = self.update(*args, env=env)
        self.assertRefused(p, words)
        self.assertUnchanged(before)
        return p

    def test_local_commit_on_top_and_a_newer_release(self):
        """The done line: a local commit on top refuses, nothing changes."""
        self.release("70.4.0")
        with open(os.path.join(self.co, "mine.txt"), "w") as f:
            f.write("mine\n")
        self.git(self.co, "add", "mine.txt")
        self.git(self.co, "commit", "-q", "-m", "mine")
        self.seed_db()
        self.refused("HEAD has 1 commit that v70.4.0 does not contain")
        p = self.update("--check")
        self.assertRefused(p, "HEAD has 1 commit that v70.4.0 does not")

    def test_local_changes(self):
        self.release("70.4.0")
        with open(os.path.join(self.co, "CHANGELOG.md"), "a") as f:
            f.write("edited\n")
        self.seed_db()
        self.refused("has local changes (1 file, e.g. CHANGELOG.md): commit "
                     "or stash them first")

    def test_untracked_file_in_the_way(self):
        self.release("70.4.0", files={"docs/new.md": "new\n"})
        os.makedirs(os.path.join(self.co, "docs"))
        with open(os.path.join(self.co, "docs", "new.md"), "w") as f:
            f.write("mine, untracked\n")
        self.refused("an untracked file is in the way: docs/new.md")

    def test_untracked_file_where_a_folder_comes(self):
        self.release("70.4.0", files={"extra/inner.txt": "new\n"})
        with open(os.path.join(self.co, "extra"), "w") as f:
            f.write("a file where a folder comes\n")
        self.refused("an untracked file is in the way: extra,")

    def test_a_merge_running(self):
        self.release("70.4.0")
        self.seed_db()
        lock = os.path.join(self.pmhome, "merge-demo-main.lock")
        holder = subprocess.Popen(
            [sys.executable, "-c", "import fcntl, sys, time; f = open(%r, "
             "'a+'); fcntl.flock(f, fcntl.LOCK_EX); print('held', "
             "flush=True); time.sleep(120)" % lock],
            stdout=subprocess.PIPE, text=True)
        self.helpers.append(holder)
        self.assertEqual(holder.stdout.readline().strip(), "held")
        p = self.refused("work is running on this install")
        self.assertIn("running: a `pm merge` holds the merge lock", p.stdout)

    def test_a_worker_running(self):
        self.release("70.4.0")
        self.seed_db()
        w = subprocess.Popen([sys.executable, "-c",
                              "import time; time.sleep(120)", "worker_wrap"])
        self.helpers.append(w)
        os.makedirs(os.path.join(self.pmhome, "workers"))
        with open(os.path.join(self.pmhome, "workers", "demo--t1.json"),
                  "w") as f:
            json.dump({"status": "running", "pid": w.pid}, f)
        p = self.refused("work is running on this install")
        self.assertIn("pm worker demo--t1 is running (pid %d)" % w.pid,
                      p.stdout)
        js = json.loads(self.update("--json", "--check").stdout)
        self.assertEqual(js["state"], "refused")
        self.assertEqual(len(js["running"]), 1)

    def test_fetch_fails(self):
        self.release("70.4.0")
        missing = os.path.join(self.tmp, "gone.git")
        self.git(self.co, "remote", "set-url", "origin", missing)
        p = self.refused("could not reach origin (%s): " % missing)
        self.assertIn("does not appear to be a git repository", p.stdout)
        self.assertIn("nothing was changed", p.stdout)

    def test_fetch_times_out(self):
        self.release("70.4.0")
        slow = os.path.join(self.tmp, "slow-upload-pack")
        with open(slow, "w") as f:
            f.write("#!/bin/sh\nsleep 60\nexec git-upload-pack \"$@\"\n")
        os.chmod(slow, 0o755)
        self.git(self.co, "config", "remote.origin.uploadpack", slow)
        t = time.monotonic()
        self.refused("took more than 1s", env={
            "PM_UPDATE_FETCH_TIMEOUT_S": "1"})
        self.assertLess(time.monotonic() - t, 40)

    def test_no_release_tags(self):
        for t in self.out(self.bare, "tag", "-l").split():
            self.git(self.bare, "tag", "-d", t)
        self.git(self.co, "tag", "-d", "v70.3.0")
        self.refused("has no release yet: no annotated vX.Y.Z tag")

    def test_only_a_lightweight_tag(self):
        self.git(self.bare, "tag", "-d", "v70.3.0")
        self.git(self.bare, "tag", "v70.3.0", "main")
        self.refused("has no release yet")

    def test_tag_not_on_origin(self):
        self.release("70.4.0", push=False)
        self.git(self.co, "fetch", "-q", self.src, "refs/tags/v70.4.0:"
                 "refs/tags/v70.4.0")
        self.refused("v70.4.0 is not a release tag on origin (its releases: "
                     "v70.3.0)", "--to", "v70.4.0")
        # And the newest is origin's, whatever tags the clone has.
        p = self.update("--check")
        self.assertIn("newest release (v70.3.0)", p.stdout)

    def test_to_a_tag_off_the_default_branch(self):
        """--to naming a tag off the default branch is still refused, with
        the same sentence (a stray tag is only ignored when choosing)."""
        self.git(self.src, "checkout", "-q", "-b", "side")
        self.release("70.5.0", push=False)
        self.git(self.src, "push", "-q", "origin", "side", "v70.5.0")
        self.refused("v70.5.0 on origin is not on the history of origin's "
                     "default branch (main), so it is not a release pm "
                     "update installs", "--to", "v70.5.0")

    def test_every_tag_off_the_default_branch(self):
        self.git(self.bare, "tag", "-d", "v70.3.0")
        self.git(self.src, "checkout", "-q", "-b", "side")
        self.release("70.5.0", push=False)
        self.git(self.src, "push", "-q", "origin", "v70.5.0")
        p = self.refused("has no release on its default branch (main): its "
                         "release tags (v70.5.0) are not on that branch's "
                         "history")
        js = json.loads(self.update("--json", "--check").stdout)
        self.assertEqual([i["tag"] for i in js["ignored"]], ["v70.5.0"])
        self.assertNotIn("Ignored", p.stdout)

    def test_not_a_link(self):
        os.unlink(self.app)
        os.makedirs(self.app)
        p = self.update(pm=os.path.join(self.co, "bin", "pm"))
        self.assertRefused(p, "is not a link to a source checkout")

    def test_not_a_git_checkout(self):
        plain = os.path.join(self.tmp, "plain")
        shutil.copytree(self.co, plain, ignore=shutil.ignore_patterns(
            ".git", "__pycache__"))
        os.unlink(self.app)
        os.symlink(plain, self.app)
        self.assertFailsClosed(plain)
        p = self.update(pm=os.path.join(plain, "bin", "pm"))
        self.assertRefused(p, "which is not the top of a git checkout")

    def test_never_from_code_that_is_not_the_install(self):
        """Fail closed: this checkout's own pm, with a home whose app link
        is the temp clone, refuses to move that clone (and so a worktree
        can never move the real install)."""
        self.release("70.4.0")
        self.seed_db()
        before = self.snapshot()
        mine = os.path.join(ROOT, "bin", "pm")
        # The home's database: the install guard refuses first (exit 2).
        p = self.update(pm=mine)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("from code that is not the installed app", p.stderr)
        # A database elsewhere: pm update's own check refuses.
        other = os.path.join(self.tmp, "other")
        p = self.update(pm=mine, env={"PM_HOME": other, "PM_DB": os.path.join(
            other, "pm.db")})
        self.assertRefused(p, "this pm runs from %s, not from the install"
                           % os.path.realpath(ROOT))
        self.assertUnchanged(before)

    def test_no_origin(self):
        self.git(self.co, "remote", "remove", "origin")
        self.refused("has no origin remote")

    def test_two_at_once(self):
        self.release("70.4.0")
        gd = self.out(self.co, "rev-parse", "--absolute-git-dir")
        with open(os.path.join(gd, update.LOCK), "a+") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            self.refused("another pm update is running on this install")
        p = self.update()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_switch_fails_midway_and_is_put_back(self):
        old = self.head()
        self.release("70.4.0")
        self.seed_db()
        p = self.update(env={update.FAULT_ENV: "after_move"})
        self.assertRefused(p, "the switch to v70.4.0 failed (a test fault "
                              "after the switch")
        self.assertIn("the install is back on 70.3.0 as before", p.stdout)
        self.assertEqual((self.head(), self.branch()), (old, "main"))
        self.assertEqual(self.version(), "pm 70.3.0")
        self.assertEqual(self.events(), [])
        self.assertIsNone(update.last_update(self.pmhome))


class StrayTagTest(UpdateWorld):
    """A higher annotated release tag that is not on origin's default
    branch (pushed from a side branch, alone or with it) is ignored, not a
    reason to refuse: the highest tag on the branch is the newest release,
    and --check says which tag was ignored and why."""

    WHY = ("Ignored v70.5.0 on origin: it is not on the history of origin's "
           "default branch (main), so it is not a release pm update "
           "installs.")

    def stray(self, with_branch=False):
        """v70.5.0 on a side branch of the source repository, pushed (the
        tag alone, or with its branch); the source goes back to main."""
        self.git(self.src, "checkout", "-q", "-b", "side")
        commit = self.release("70.5.0", push=False)
        self.git(self.src, "push", "-q", "origin", "v70.5.0",
                 *(["side"] if with_branch else []))
        self.git(self.src, "checkout", "-q", "main")
        set_version(self.src, "70.3.0")
        return commit

    def tags(self):
        return self.out(self.co, "for-each-ref", "--format=%(refname)",
                        "refs/tags", "refs/heads", "refs/remotes")

    def test_check_names_it_and_the_update_takes_the_newest_on_main(self):
        stray = self.stray()
        good = self.release("70.4.0")
        self.seed_db()
        refs = self.tags()
        before = self.snapshot()
        c = self.update("--check")
        self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        self.assertIn("Installed: 70.3.0. Newest release: v70.4.0.", c.stdout)
        self.assertIn(self.WHY, c.stdout)
        j = json.loads(self.update("--json", "--check").stdout)
        self.assertEqual((j["state"], j["newest"], j["target"]),
                         ("update", "v70.4.0", "v70.4.0"))
        self.assertEqual(j["ignored"], [{
            "tag": "v70.5.0", "version": "70.5.0",
            "why": "it is not on the history of origin's default branch "
                   "(main), so it is not a release pm update installs"}])
        self.assertUnchanged(before)
        # Nothing of the stray tag was fetched: not its commit, not a ref.
        self.assertFalse(self.git(self.co, "cat-file", "-e", stray,
                                  check=False).returncode == 0)
        self.assertEqual(self.tags(), refs)
        ns = self.out(self.co, "for-each-ref", "--format=%(refname)",
                      update.NS)
        self.assertNotIn("v70.5.0", ns)
        p = self.update()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("Updated SkillPM from 70.3.0 to 70.4.0 (v70.4.0).",
                      p.stdout)
        self.assertIn(self.WHY, p.stdout)
        self.assertEqual((self.head(), self.branch()), (good, "main"))
        c = self.update("--check")
        self.assertIn("SkillPM 70.4.0 is the newest release (v70.4.0); "
                      "nothing to update.", c.stdout)
        self.assertIn(self.WHY, c.stdout)

    def test_with_its_branch_pushed_too(self):
        """The side branch on origin as well (its commits reachable from
        origin, and fetched by a plain git fetch into the clone): still
        not on the default branch, so still ignored."""
        self.stray(with_branch=True)
        self.git(self.co, "fetch", "-q", "origin")
        good = self.release("70.4.0")
        p = self.update("--json")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual((r["state"], r["target"]), ("updated", "v70.4.0"))
        self.assertEqual([i["tag"] for i in r["ignored"]], ["v70.5.0"])
        self.assertEqual(self.head(), good)

    def test_already_newest_on_main(self):
        self.stray()
        p = self.update("--check")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("SkillPM 70.3.0 is the newest release (v70.3.0)",
                      p.stdout)
        self.assertIn(self.WHY, p.stdout)

    def test_a_lower_stray_tag_is_not_named(self):
        self.git(self.src, "checkout", "-q", "-b", "side")
        self.release("70.3.1", push=False)
        self.git(self.src, "push", "-q", "origin", "v70.3.1")
        self.git(self.src, "checkout", "-q", "main")
        set_version(self.src, "70.3.0")
        self.release("70.4.0")
        j = json.loads(self.update("--json", "--check").stdout)
        self.assertEqual((j["newest"], j["ignored"]), ("v70.4.0", []))

    def test_three_hundred_tags_cost_a_fixed_number_of_git_calls(self):
        """Hundreds of release tags (old ones on main, and stray ones above
        the newest) don't make --check slow: git runs a fixed number of
        times whatever the count (one batch for which commits are here,
        then one ancestry check), never once per tag."""
        # 290 annotated tags on HEAD, as `git tag -a v1.N.0 -m r` makes
        # them, written by one git process instead of 290.
        head = self.out(self.src, "rev-parse", "HEAD")
        stream = "".join("tag v1.%d.0\nfrom %s\ntagger T <t@example.com> "
                         "1764547200 +0000\ndata 2\nr\n\n" % (i, head)
                         for i in range(290))
        p = subprocess.run(["git", "-C", self.src, "fast-import", "--quiet"],
                           input=stream, env=self.env, text=True,
                           capture_output=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(len(self.out(self.src, "for-each-ref", "--format=x",
                                      "refs/tags/v1.*").split()), 290)
        self.assertEqual(self.out(self.src, "cat-file", "-t", "v1.289.0"),
                         "tag")
        self.git(self.src, "push", "-q", "origin", "--tags")
        self.git(self.src, "checkout", "-q", "-b", "side")
        for v in range(1, 11):
            self.git(self.src, "commit", "-q", "--allow-empty", "-m", str(v))
            self.git(self.src, "tag", "-a", "v80.%d.0" % v, "-m", "stray")
        self.git(self.src, "push", "-q", "origin", "--tags")
        stub_dir = os.path.join(self.tmp, "stub-bin")
        os.makedirs(stub_dir)
        log = os.path.join(self.tmp, "git-calls.log")
        with open(os.path.join(stub_dir, "git"), "w") as f:
            f.write('#!/bin/sh\necho "$*" >> "%s"\nexec "%s" "$@"\n'
                    % (log, shutil.which("git")))
        os.chmod(os.path.join(stub_dir, "git"), 0o755)
        env = {"PATH": stub_dir + os.pathsep + self.env.get("PATH", "")}
        # The stray commits not in the clone, then in it (the side branch
        # fetched): either way a fixed number of git calls.
        for side_fetched in (False, True):
            if side_fetched:
                self.git(self.src, "push", "-q", "origin", "side")
                self.git(self.co, "fetch", "-q", "origin")
            with self.subTest(side_fetched=side_fetched):
                open(log, "w").close()
                p = self.update("--json", "--check", env=env)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                r = json.loads(p.stdout)
                self.assertEqual((r["state"], r["newest"]),
                                 ("current", "v70.3.0"))
                self.assertEqual(len(r["ignored"]), 10)
                with open(log) as f:
                    calls = f.read().splitlines()
                self.assertLessEqual(
                    len([c for c in calls if "merge-base" in c]),
                    update.ANCESTRY_CHECKS + 1, calls)
                self.assertLessEqual(
                    len([c for c in calls if " fetch " in " " + c]), 2, calls)
                self.assertLess(len(calls), 40, calls)


class CheckAndDryRunTest(UpdateWorld):
    def test_check_dry_run_and_json_change_nothing(self):
        self.seed_db()
        os.makedirs(os.path.join(self.home, ".claude", "skills"))
        os.symlink(os.path.join(self.app, "skills", "pm"),
                   os.path.join(self.home, ".claude", "skills", "pm"))
        self.release("70.4.0", files={"install.sh": INSTALL_STUB + "# v2\n"},
                     migration=True)
        before = self.snapshot()
        c = self.update("--check")
        self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        self.assertIn("Installed: 70.3.0. Newest release: v70.4.0.", c.stdout)
        self.assertIn("pm update would fast-forward main in", c.stdout)
        self.assertIn("The next pm command would upgrade the database from "
                      "schema %d to %d" % (len(db.MIGRATIONS),
                                           len(db.MIGRATIONS) + 1), c.stdout)
        self.assertIn("it would run ./install.sh --claude", c.stdout)
        d = self.update("--dry-run")
        self.assertEqual(d.returncode, 0, d.stdout + d.stderr)
        self.assertIn("Dry run: nothing was changed.", d.stdout)
        j = json.loads(self.update("--json", "--check").stdout)
        self.assertEqual((j["state"], j["installed"], j["newest"], j["how"],
                          j["check"]),
                         ("update", "70.3.0", "v70.4.0", "fast-forward", True))
        self.assertEqual(j["links"], {"changed": True, "flags": ["--claude"]})
        self.assertUnchanged(before)
        self.assertFalse(os.path.exists(os.path.join(self.home,
                                                     "install-ran.log")))
        # Then for real: install.sh changed, so it runs for the linked host.
        p = self.update("--json")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual(r["links_result"]["command"][1:], ["--claude"])
        with open(os.path.join(self.home, "install-ran.log")) as f:
            self.assertEqual(f.read(), "ran --claude\n")
        self.assertEqual(r["migration"], {"from": len(db.MIGRATIONS),
                                          "to": len(db.MIGRATIONS) + 1})

    def test_install_sh_unchanged_is_not_run(self):
        os.makedirs(os.path.join(self.home, ".agents", "skills"))
        os.symlink(os.path.join(self.app, "skills", "pm"),
                   os.path.join(self.home, ".agents", "skills", "pm"))
        self.release("70.4.0")
        p = self.update("--json")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        r = json.loads(p.stdout)
        self.assertFalse(r["links_result"]["ran"])
        self.assertFalse(os.path.exists(os.path.join(self.home,
                                                     "install-ran.log")))


class ToTest(UpdateWorld):
    def test_forwards_backwards_and_past_a_migration(self):
        self.seed_db()
        v4 = self.release("70.4.0")
        v5 = self.release("70.5.0", migration=True)
        # --to forwards, to the one asked for, not the newest.
        p = self.update("--to", "70.4.0")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual((self.head(), self.branch()), (v4, "main"))
        # Then to the newest; the next pm command migrates the database.
        p = self.update()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("The next pm command upgrades the database from "
                      "schema %d to %d" % (len(db.MIGRATIONS),
                                           len(db.MIGRATIONS) + 1), p.stdout)
        self.assertEqual(self.head(), v5)
        backup = update.last_update(self.pmhome)["backup"]
        self.assertIn("pm-before-update-70.4.0-to-70.5.0-", backup)
        self.seed_more()
        self.assertEqual(update.db_schema(self.env["PM_DB"]),
                         len(db.MIGRATIONS) + 1)
        # Back past the migration: refused, naming the backup.
        before = self.snapshot()
        p = self.update("--to", "v70.4.0")
        self.assertRefused(p, "older code cannot open a newer database")
        self.assertIn("the backup pm update took before leaving 70.4.0 is %s"
                      % backup, p.stdout)
        self.assertEqual(self.snapshot(), before)

    def seed_more(self):
        p = self.pm("-p", "demo", "task", "add", "second", "Another")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_backwards_from_a_release_detaches(self):
        self.seed_db()
        v4 = self.release("70.4.0")
        v5 = self.release("70.5.0")
        self.assertEqual(self.update().returncode, 0)
        self.assertEqual(self.head(), v5)
        p = self.update("--to", "v70.4.0")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("now detached at v70.4.0. To go back: git -C %s switch "
                      "main" % self.co, p.stdout)
        self.assertEqual((self.head(), self.branch()), (v4, None))
        self.assertEqual(self.out(self.co, "rev-parse", "main"), v5)
        self.assertEqual(self.version(), "pm 70.4.0")
        # Forward again from the detached release.
        p = self.update()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.head(), v5)

    def test_backwards_from_a_development_checkout_refused(self):
        self.release("70.4.0")
        self.git(self.co, "pull", "-q", "--ff-only", "origin", "main")
        self.git(self.co, "commit", "-q", "--allow-empty", "-m", "dev")
        before = self.snapshot()
        p = self.update("--to", "v70.3.0")
        self.assertRefused(p, "HEAD has 2 commits that v70.3.0 does not "
                              "contain: this is a development checkout")
        self.assertUnchanged(before)

    def test_bad_names(self):
        p = self.update("--to", "latest")
        self.assertRefused(p, "latest is not a release name: use vX.Y.Z")


class SwitchInOneSecondTest(UpdateWorld):
    """Two switches within one second: ToTest's backwards test read 'pm
    70.5.0' after going back to v70.4.0 in a full check. Python takes a
    .pyc as current when its source has the size and whole-second mtime it
    was compiled from; both versions' ``pmtool/__init__.py`` are 23 bytes,
    and the board refresh after the first switch had compiled v70.5.0's.
    Here a ``git`` first on PATH stamps the install's ``__init__.py`` with
    one fixed second after each checkout or merge, so the two switches
    always land in the same second: pm update must drop the bytecode of
    the files it changed."""

    STAMP = "203305180333.20"   # touch -t: one second, the same each time

    def setUp(self):
        super().setUp()
        shims = os.path.join(self.tmp, "gitshim")
        os.makedirs(shims)
        shim = os.path.join(shims, "git")
        with open(shim, "w") as f:
            f.write('#!/bin/sh\n"%s" "$@"; rc=$?\n'
                    'case " $* " in *" merge "*|*" checkout "*)\n'
                    '  if [ "$1" = "-C" ] && [ "$2" = "%s" ]; then\n'
                    '    touch -m -t %s "$2/pmtool/__init__.py"; fi;;\n'
                    'esac\nexit $rc\n' % (shutil.which("git"), self.co,
                                          self.STAMP))
        os.chmod(shim, 0o755)
        self.env["PATH"] = shims + os.pathsep + self.env.get("PATH", "")

    def stamp(self):
        return int(os.stat(os.path.join(self.co, "pmtool",
                                        "__init__.py")).st_mtime)

    def test_back_and_forth_in_one_second(self):
        self.seed_db()
        self.release("70.4.0")
        self.release("70.5.0")
        self.assertEqual(self.update().returncode, 0)
        self.assertEqual(self.version(), "pm 70.5.0")
        first = self.stamp()
        p = self.update("--to", "v70.4.0")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.stamp(), first)   # the shim did its part
        self.assertEqual(self.version(), "pm 70.4.0")
        self.assertEqual(self.update().returncode, 0)
        self.assertEqual(self.version(), "pm 70.5.0")

    def test_only_changed_files_lose_their_bytecode(self):
        cache = os.path.join(self.co, "pmtool", "__pycache__")
        kept = [n for n in os.listdir(cache) if n.startswith("db.")]
        self.assertTrue(kept)
        old = self.head()
        new = self.release("70.4.0")
        self.git(self.co, "fetch", "-q", "origin")
        self.git(self.co, "merge", "-q", "--ff-only", new)
        self.assertTrue([n for n in os.listdir(cache)
                         if n.startswith("__init__.")])
        update.drop_stale_bytecode(self.co, old, new)
        names = os.listdir(cache)
        self.assertEqual([n for n in names if n.startswith("__init__.")], [])
        self.assertEqual([n for n in names if n.startswith("db.")], kept)
        self.assertIn("cli_index.json", names)


class BoardRestartTest(UpdateWorld):
    """A running board server, started from the install, moves to the new
    code after the checkout moves (the existing hand-over: no second
    mechanism)."""

    def test_board_moves_to_the_new_code(self):
        from tests.test_serve_ensure import free_port
        from pmtool import server
        from tests import serve_procs
        env = {"PM_SERVE_RECHECK_S": "0.2", "PM_SERVE_SETTLE_S": "0.4"}
        self.seed_db()
        # Before the start: a server whose start was cut short is stopped
        # too (by its command line, which names this test's folder).
        self.addCleanup(serve_procs.stop_under, self.tmp)
        p = self.pm("--json", "serve", "--ensure", "--port", str(free_port()),
                    env=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        first = json.loads(p.stdout)
        pids = {first["pid"]}

        def stop():
            st = self.pm("--json", "serve", "--status", env=env)
            try:
                pids.add(json.loads(st.stdout).get("pid"))
            except (ValueError, AttributeError):
                pass
            self.pm("serve", "--stop", env=env)
            for pid in pids:
                if pid and server._pid_alive(pid) and \
                        server._is_serve_process(pid):
                    server._terminate(pid)
        self.addCleanup(stop)
        port = first["port"]
        before = server._info("127.0.0.1", port)
        self.release("70.4.0", files={"pmtool/static/zz-update-test.txt":
                                     "new code\n"})
        p = self.update("--json", env=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        r = json.loads(p.stdout)
        self.assertTrue(r["board"].get("running"), r["board"])
        self.assertIsNone(r["board"].get("error"), r["board"])
        want = server.code_fingerprint(os.path.join(self.co, "pmtool"))
        deadline = time.monotonic() + 90
        info = None
        while time.monotonic() < deadline:
            info = server._info("127.0.0.1", port)
            if info and info.get("build") == want:
                break
            time.sleep(0.1)
        self.assertEqual(info.get("build"), want)
        self.assertNotEqual(info.get("pid"), before.get("pid"))
        pids.add(info.get("pid"))
        self.assertEqual(r["board"]["url"], first["url"])


if __name__ == "__main__":
    unittest.main()
