"""Settings > Data on a board started with ``pm serve --ensure``
(qa-bug-board-data-says-pm-db-set-under-ensure): the launcher starts the
detached server with ``PM_DB`` set to the database it resolved, so
``GET /api/home`` used to say "Set by PM_DB or PM_HOME" (state
``override``) and offered no move, though the user had set neither. The
launcher now records what the user's environment held
(``home.LAUNCH_ENV``) and ``/api/home`` describes that; a ``PM_DB`` the
user did set is still reported, by the board and by ``pm home status``.

Every test works in a temp HOME (tests/test_home.py's ``clean_env``: no
``PM_DB``/``PM_HOME`` unless the test sets one, file secrets, no plugins,
no update check); the boards run on free ports and are stopped in
cleanup."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

from pmtool import home, home_migrate as hm
from tests.test_home import PM, clean_env, seed
from tests.test_serve_ensure import free_port


class Box(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.user = os.path.join(self.tmp, "user")
        self.servicepm = os.path.join(self.user, ".servicepm")
        self.skillpm = os.path.join(self.user, ".skillpm")
        os.makedirs(self.user)
        self.env = clean_env(self.user, PM_AUTO_UPDATE="0")


class LaunchRecordTest(Box):
    """``home.launch_record`` / ``home.as_launched`` in-process."""

    def launched(self, user_env, db_file):
        """The environment the detached server sees, as server._spawn
        builds it from ``user_env``."""
        env = dict(user_env, PM_DB=db_file)
        env[home.LAUNCH_ENV] = home.launch_record(user_env, db_file)
        return env

    def test_nothing_set_data_in_servicepm_offers_the_move(self):
        seed(self.servicepm)
        db_file = home.resolve(self.env).db
        s = hm.status(home.as_launched(self.launched(self.env, db_file)))
        self.assertEqual((s["state"], s["source"]), ("old", "old"))
        self.assertTrue(s["migration_available"])
        self.assertEqual(s["dest"], self.skillpm)
        self.assertEqual(s["command"],
                         "pm home migrate --dry-run, then pm home migrate")
        # Without the record (the old launcher) it was "override".
        bare = dict(self.env, PM_DB=db_file)
        self.assertEqual(hm.status(home.as_launched(bare))["state"],
                         "override")

    def test_nothing_set_data_in_skillpm_says_home(self):
        seed(self.skillpm)
        db_file = home.resolve(self.env).db
        s = hm.status(home.as_launched(self.launched(self.env, db_file)))
        self.assertEqual(s["state"], "home")
        self.assertFalse(s["migration_available"])

    def test_user_set_pm_db_is_still_reported(self):
        mine = os.path.join(self.tmp, "mine", "pm.db")
        seed(os.path.dirname(mine))
        user = dict(self.env, PM_DB=mine)
        s = hm.status(home.as_launched(self.launched(user, mine)))
        self.assertEqual((s["state"], s["source"]), ("override", "PM_DB"))

    def test_user_set_pm_home_is_still_reported(self):
        mine = os.path.join(self.tmp, "mine")
        seed(mine)
        user = dict(self.env, PM_HOME=mine)
        db_file = home.resolve(user).db
        s = hm.status(home.as_launched(self.launched(user, db_file)))
        self.assertEqual((s["state"], s["source"]), ("override", "PM_HOME"))

    def test_record_for_another_database_is_ignored(self):
        seed(self.servicepm)
        other = os.path.join(self.tmp, "other.db")
        env = self.launched(self.env, home.resolve(self.env).db)
        env["PM_DB"] = other   # e.g. a worker that set its own PM_DB
        self.assertIs(home.as_launched(env), env)

    def test_record_kept_across_a_restart_by_the_server(self):
        seed(self.servicepm)
        db_file = home.resolve(self.env).db
        first = self.launched(self.env, db_file)
        # The detached server restarting itself has PM_DB set: the record
        # it inherited still says the user set nothing.
        again = self.launched(first, db_file)
        self.assertEqual(again[home.LAUNCH_ENV], first[home.LAUNCH_ENV])
        self.assertEqual(hm.status(home.as_launched(again))["state"], "old")

    def test_user_env_resolving_elsewhere_now_is_not_used(self):
        seed(self.servicepm)
        db_file = home.resolve(self.env).db
        env = self.launched(self.env, db_file)
        seed(self.skillpm)   # the user's environment now picks ~/.skillpm
        self.assertIs(home.as_launched(env), env)

    def test_bad_record_is_ignored(self):
        env = dict(self.env, PM_DB=os.path.join(self.tmp, "x.db"))
        for raw in ("", "{", "[]", '{"db": 3}'):
            env[home.LAUNCH_ENV] = raw
            self.assertIs(home.as_launched(env), env)


class EnsureBoardTest(Box):
    """A real ``pm serve --ensure`` and ``GET /api/home``."""

    def pm(self, env, *argv):
        p = subprocess.run([sys.executable, PM] + list(argv), env=env,
                           cwd=self.tmp, text=True, capture_output=True,
                           timeout=120)
        self.assertEqual(p.returncode, 0, "%s\n%s" % (p.stdout, p.stderr))
        return p.stdout

    def ensure(self, env):
        from tests import serve_procs  # before the start: one cut short too
        self.addCleanup(serve_procs.stop_under, self.tmp)
        out = json.loads(self.pm(env, "--json", "serve", "--ensure",
                                 "--port", str(free_port())))
        self.addCleanup(self.stop, env, out["pid"])
        return out

    def stop(self, env, pid):
        subprocess.run([sys.executable, PM, "serve", "--stop"], env=env,
                       cwd=self.tmp, capture_output=True, timeout=60)
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass

    def api_home(self, url):
        deadline = time.monotonic() + 60
        while True:
            try:
                with urllib.request.urlopen(url + "api/home",
                                            timeout=30) as r:
                    return json.loads(r.read())
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.2)

    def test_ensure_board_offers_the_move_when_nothing_was_set(self):
        seed(self.servicepm)
        out = self.ensure(self.env)
        data = self.api_home(out["url"])
        self.assertEqual(data["state"], "old", data)
        self.assertEqual(data["source"], "old", data)
        self.assertTrue(data["migration_available"], data)
        self.assertEqual(data["home"], self.servicepm)
        self.assertEqual(data["dest"], self.skillpm)
        # The terminal says the same.
        s = json.loads(self.pm(self.env, "home", "status", "--json"))
        self.assertEqual((s["state"], s["source"]), ("old", "old"))

    def test_ensure_board_and_terminal_report_a_pm_db_the_user_set(self):
        mine = os.path.join(self.tmp, "mine", "pm.db")
        seed(os.path.dirname(mine))
        env = dict(self.env, PM_DB=mine)
        out = self.ensure(env)
        data = self.api_home(out["url"])
        self.assertEqual((data["state"], data["source"]),
                         ("override", "PM_DB"), data)
        self.assertFalse(data["migration_available"])
        s = json.loads(self.pm(env, "home", "status", "--json"))
        self.assertEqual((s["state"], s["source"], s["why"]),
                         ("override", "PM_DB", data["why"]))


if __name__ == "__main__":
    unittest.main()
