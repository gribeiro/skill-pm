"""Only the installed app opens the real database (pmtool/install_guard.py).

Every check here runs against a FAKE real home: a temp ``HOME`` whose
``~/.skillpm/app`` links to this checkout (tests/test_home_skillpm.py has
the older homes and the move between them), so "the installed app" is the
code under test and a copy of ``pmtool`` plays the worktree. Child
processes get that ``HOME`` and no ``PM_DB``/``PM_HOME``, exactly the
incident's setup, and never the user's own home.
"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from pmtool import db, install_guard, plugin_trust

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONNECT = "from pmtool import db; c = db.connect(); print(c.execute(" \
          "'PRAGMA user_version').fetchone()[0])"
_COPY = {}


def _copy_of_pmtool():
    """A copy of this checkout's pmtool (the "worktree"), once per run."""
    if "dir" not in _COPY:
        d = tempfile.mkdtemp(prefix="pm-guard-copy-")
        shutil.copytree(os.path.join(ROOT, "pmtool"),
                        os.path.join(d, "pmtool"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        _COPY["dir"] = d
    return _COPY["dir"]


def tearDownModule():
    if "dir" in _COPY:
        shutil.rmtree(_COPY.pop("dir"), True)


def _version(path):
    c = sqlite3.connect(path)
    try:
        return c.execute("PRAGMA user_version").fetchone()[0]
    finally:
        c.close()


class FakeHome(unittest.TestCase):
    HOME_PARTS = (".skillpm",)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pm-guard-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.user = os.path.join(self.tmp, "user")
        self.home = os.path.join(self.user, *self.HOME_PARTS)
        os.makedirs(self.home)
        self.app = os.path.join(self.home, "app")
        os.symlink(ROOT, self.app)
        self.db = os.path.join(self.home, "pm.db")
        self.copy = _copy_of_pmtool()

    def env(self, code=ROOT, **extra):
        env = {k: v for k, v in os.environ.items()
               if k not in ("PM_DB", "PM_HOME", "PYTHONPATH",
                            install_guard.OVERRIDE_ENV)
               and k not in plugin_trust.AGENT_ENVS}
        env.update(HOME=self.user, PYTHONPATH=code,
                   PYTHONDONTWRITEBYTECODE="1", PM_NO_PLUGINS="1")
        env.update(extra)
        return env

    def run_py(self, script, code=ROOT, **extra):
        return subprocess.run([sys.executable, "-c", script],
                              cwd=self.tmp, env=self.env(code, **extra),
                              capture_output=True, text=True, timeout=120)

    def make_db(self, version):
        c = sqlite3.connect(self.db)
        c.execute("PRAGMA user_version = %d" % version)
        c.close()


class CheckoutRefusedTest(FakeHome):
    def test_a_copy_may_not_migrate_the_real_database(self):
        self.make_db(0)
        r = self.run_py(CONNECT, code=self.copy)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("NotInstalledApp", r.stderr)
        self.assertIn("refusing to open your real pm database", r.stderr)
        self.assertIn("upgrade it from schema version 0 to %d"
                      % len(db.MIGRATIONS), r.stderr)
        self.assertIn(os.path.realpath(os.path.join(self.copy, "pmtool")),
                      r.stderr)
        self.assertIn(os.path.realpath(os.path.join(ROOT, "pmtool")),
                      r.stderr)
        self.assertIn("PM_DB", r.stderr)
        self.assertEqual(_version(self.db), 0)

    def test_installed_path_works_and_then_a_copy_may_not_even_read(self):
        r = self.run_py(CONNECT)
        self.assertEqual((r.returncode, r.stdout.strip()),
                         (0, str(len(db.MIGRATIONS))), r.stderr)
        # Through the link itself, as ~/.local/bin/pm runs it.
        r = self.run_py(CONNECT, code=self.app)
        self.assertEqual(r.returncode, 0, r.stderr)
        mtime = os.stat(self.db).st_mtime_ns
        r = self.run_py(CONNECT, code=self.copy)
        self.assertIn("refusing to open your real pm database", r.stderr)
        self.assertNotIn("would upgrade", r.stderr)
        self.assertEqual(os.stat(self.db).st_mtime_ns, mtime)

    def test_pm_command_from_a_copy_exits_2_with_the_message(self):
        r = subprocess.run([sys.executable, "-m", "pmtool", "task", "list",
                            "-p", "demo"], cwd=self.tmp,
                           env=self.env(self.copy, PM_NO_PLUGINS=""),
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertTrue(r.stderr.startswith(
            "pm: error: refusing to open your real pm database"), r.stderr)
        # Plugins on: their state read is refused quietly too (no
        # plugins.log in the real home), the command says why.
        self.assertFalse(os.path.exists(self.db))
        self.assertEqual(sorted(os.listdir(self.home)), ["app"])

    def test_missing_database_is_not_created(self):
        r = self.run_py(CONNECT, code=self.copy)
        self.assertIn("NotInstalledApp", r.stderr)
        self.assertEqual(sorted(os.listdir(self.home)), ["app"])

    def test_old_home_counts_too(self):
        old = os.path.join(self.user, ".claude", "pm")
        os.makedirs(old)
        c = sqlite3.connect(os.path.join(old, "pm.db"))
        c.execute("PRAGMA user_version = 1")
        c.close()
        r = self.run_py(CONNECT, code=self.copy)
        self.assertIn("refusing to open your real pm database", r.stderr)
        self.assertEqual(_version(os.path.join(old, "pm.db")), 1)

    def test_home_migrate_from_a_copy_is_refused(self):
        old = os.path.join(self.user, ".claude", "pm")
        os.makedirs(old)
        sqlite3.connect(os.path.join(old, "pm.db")).close()
        r = subprocess.run([sys.executable, "-m", "pmtool", "home",
                            "migrate"], cwd=self.tmp, env=self.env(self.copy),
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("refusing to open your real pm database", r.stderr)
        self.assertEqual(sorted(os.listdir(old)), ["pm.db"])
        self.assertEqual(sorted(os.listdir(self.home)), ["app"])

    def test_pm_home_set_to_the_real_home_counts(self):
        r = self.run_py(CONNECT, code=self.copy, PM_HOME=self.home)
        self.assertIn("refusing to open your real pm database", r.stderr)

    def test_a_temp_database_is_fine_from_a_copy(self):
        temp = os.path.join(self.tmp, "elsewhere", "pm.db")
        r = self.run_py(CONNECT, code=self.copy, PM_DB=temp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(temp))

    def test_no_app_link_means_no_check(self):
        os.unlink(self.app)
        r = self.run_py(CONNECT, code=self.copy)
        self.assertEqual((r.returncode, r.stdout.strip()),
                         (0, str(len(db.MIGRATIONS))), r.stderr)

    def test_dangling_link_refuses_with_how_to_fix(self):
        os.unlink(self.app)
        os.symlink(os.path.join(self.tmp, "gone"), self.app)
        r = self.run_py(CONNECT, code=self.copy)
        self.assertIn("holds no pmtool (run ./install.sh", r.stderr)


class CheckoutRefusedServicePMTest(FakeHome):
    """An install from before the rename: data and the only app link in
    ``~/.servicepm`` (tests/test_home_skillpm.py and
    tests/test_real_home_guard.py have the chain)."""

    HOME_PARTS = (".servicepm",)

    def test_installed_works_and_a_copy_is_refused(self):
        self.make_db(0)
        r = self.run_py(CONNECT)
        self.assertEqual((r.returncode, r.stdout.strip()),
                         (0, str(len(db.MIGRATIONS))), r.stderr)
        mtime = os.stat(self.db).st_mtime_ns
        r = self.run_py(CONNECT, code=self.copy)
        self.assertIn("refusing to open your real pm database", r.stderr)
        self.assertIn("~/.servicepm/pm.db", r.stderr)  # the home found
        self.assertEqual(os.stat(self.db).st_mtime_ns, mtime)
        # A fresh ~/.skillpm is guarded by the same (old) link.
        r = self.run_py(CONNECT, code=self.copy, PM_HOME=os.path.join(
            self.user, ".skillpm"))
        self.assertIn("refusing to open your real pm database", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.user, ".skillpm")))


class OverrideTest(FakeHome):
    def test_override_naming_the_checkout_is_allowed_and_logged(self):
        r = self.run_py(CONNECT, code=self.copy,
                        **{install_guard.OVERRIDE_ENV: self.copy})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("%s is set: this checkout" % install_guard.OVERRIDE_ENV,
                      r.stderr)
        with open(os.path.join(self.home, install_guard.LOG_FILE)) as f:
            line = f.read()
        self.assertIn("checkout=%s" % os.path.realpath(self.copy), line)

    def test_override_is_refused_for_agents(self):
        for marker in plugin_trust.AGENT_ENVS:
            r = self.run_py(CONNECT, code=self.copy,
                            **{install_guard.OVERRIDE_ENV: self.copy,
                               marker: "1"})
            self.assertIn("is only for you", r.stderr, marker)
            self.assertIn(marker, r.stderr)
        self.assertFalse(os.path.exists(self.db))

    def test_override_must_name_this_checkout(self):
        for value in ("1", "yes", ROOT):
            r = self.run_py(CONNECT, code=self.copy,
                            **{install_guard.OVERRIDE_ENV: value})
            self.assertIn("doesn't name the checkout this pm runs from",
                          r.stderr, value)
        self.assertFalse(os.path.exists(self.db))


class NewerSchemaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pm-newer-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "pm.db")
        c = sqlite3.connect(self.path)
        c.execute("PRAGMA user_version = %d" % (len(db.MIGRATIONS) + 1))
        c.close()

    def test_connect_refuses(self):
        with self.assertRaises(db.SchemaTooNew) as cm:
            db.connect(self.path)
        msg = str(cm.exception)
        self.assertIn("schema version %d, newer than this pm knows (%d)"
                      % (len(db.MIGRATIONS) + 1, len(db.MIGRATIONS)), msg)
        self.assertIn(install_guard.running_checkout(), msg)
        self.assertEqual(_version(self.path), len(db.MIGRATIONS) + 1)

    def test_same_version_is_fine(self):
        c = sqlite3.connect(self.path)
        c.execute("PRAGMA user_version = 0")
        c.close()
        conn = db.connect(self.path)
        conn.close()
        conn = db.connect(self.path)  # at this code's version: used as is
        self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
        conn.close()

    def test_pm_exits_2(self):
        env = dict(os.environ, PM_DB=self.path, PM_NO_PLUGINS="1")
        r = subprocess.run([sys.executable, "-m", "pmtool", "task", "list",
                            "-p", "demo"], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 2)
        self.assertIn("newer than this pm knows", r.stderr)

    def test_plugin_state_reads_nothing_from_it(self):
        from pmtool.plugins import state
        with mock.patch.dict(os.environ, {"PM_DB": self.path}):
            self.assertEqual(state.read().enabled, {})


PROBE = r"""
import io, contextlib, json, os, sqlite3, sys
opened = []
real = sqlite3.connect
def spy(*a, **k):
    opened.append(str(a[0] if a else k.get("database")))
    return real(*a, **k)
sqlite3.connect = spy
import pmtool
from pmtool import cli, cli_index
cli.build_parser([], plugins=True)
cli.build_parser(None)
cli.build_parser(["task", "--help"], lazy=True)
cli_index.build()
with contextlib.redirect_stdout(io.StringIO()):
    for argv in (["--help"], ["--version"], [], ["task", "--help"],
                 ["kb", "--help"], ["-p", "x", "--help"]):
        cli.main(argv)
print(json.dumps(opened))
"""


class ParserOpensNothingTest(FakeHome):
    def setUp(self):
        super().setUp()
        os.unlink(self.app)  # the guard isn't what keeps these closed

    def _files(self):
        out = []
        for d, _, names in os.walk(self.user):
            out.extend(os.path.join(d, n) for n in names)
        return sorted(out)

    def test_no_file_appears_at_the_default_path(self):
        r = self.run_py(PROBE, PM_NO_PLUGINS="")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout.splitlines()[-1]), [])
        self.assertEqual(self._files(), [])

    def test_an_existing_database_is_not_opened(self):
        self.make_db(0)
        r = self.run_py(PROBE, PM_NO_PLUGINS="")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout.splitlines()[-1]), [])
        self.assertEqual(_version(self.db), 0)
        self.assertEqual(self._files(), [self.db])

    def test_plugin_state_for_a_command_is_read_only(self):
        self.make_db(0)
        r = self.run_py("from pmtool import cli; "
                        "cli.build_parser(['status'], plugins=True)",
                        PM_NO_PLUGINS="")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(_version(self.db), 0)


class PlainUnittestTest(FakeHome):
    def test_importing_tests_isolates_the_session(self):
        script = ("import json, os, tests; print(json.dumps({k: os.environ"
                  "[k] for k in ('HOME', 'PM_DB', 'PM_HOME')}))")
        r = subprocess.run([sys.executable, "-c", script], cwd=ROOT,
                           env=self.env(), capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        for k, v in got.items():
            self.assertFalse(v.startswith(self.user), (k, v))
        self.assertTrue(got["PM_DB"].startswith(got["HOME"]))
        self.assertFalse(os.path.exists(got["HOME"]))  # removed at exit

    def test_a_module_run_by_hand_leaves_the_home_alone(self):
        self.make_db(0)
        before = sorted(os.listdir(self.home))
        r = subprocess.run([sys.executable, "-m", "unittest", "-q",
                            "tests.test_db"], cwd=ROOT, env=self.env(),
                           capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(sorted(os.listdir(self.home)), before)
        self.assertEqual(_version(self.db), 0)


class CostTest(unittest.TestCase):
    def test_answer_is_cached_per_process(self):
        path = os.path.join(tempfile.gettempdir(), "pm-guard-cost.db")
        install_guard.reset()
        self.assertIsNone(install_guard.problem(path))
        calls = []
        real = install_guard._problem
        install_guard._problem = lambda *a: calls.append(a) or real(*a)
        try:
            for _ in range(100):
                install_guard.problem(path)
        finally:
            install_guard._problem = real
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
