"""The automatic update (pmtool/auto_update.py): the board server keeps the
install on the newest release about once a day when nothing runs.

Three layers:

* the scheduler with a fake clock, a fake check and a fake apply (no git,
  no network): default on, off means no check, due and idle updates, due
  and busy waits, not due does nothing, each skip reason, the lock, the
  timer kept across restarts, the backup rule;
* the real thing in a temporary install (tests/test_update.py's world: a
  clone at v70.3.0 whose local bare origin gets v70.4.0; versions that are
  never current), run as that clone's code: the daily check moves it to
  v70.4.0 when idle and leaves it alone, with no git process at all, when
  the preference is off; and a board server started from that install
  updates itself and comes back on the new code;
* the Settings markup and the API wiring.

Nothing here reaches GitHub, the real checkout, the real home or the
running board: every world is under a temp root, asserted first.
"""
import fcntl
import http.client
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from pmtool import auto_update, db, prefs, update
from tests import board_files
from tests.test_update import UpdateWorld, set_version

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = auto_update.DAY_S


class FakeClock:
    def __init__(self, t=1_900_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def update_result(installed="70.3.0", newest="v70.4.0"):
    return {"state": "update", "installed": installed, "newest": newest,
            "target": newest, "target_version": newest[1:]}


def refused(text, **extra):
    return dict({"state": "refused", "refused": text}, **extra)


class SchedulerWorld(unittest.TestCase):
    """A temp home, a fake clock, a fake check and a fake apply."""

    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="pm-auto-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.clock = FakeClock()
        self.on = True
        self.checks = []
        self.applies = []
        self.result = update_result()
        self.applied = {"state": "updated", "target_version": "70.4.0",
                        "record": {"from": "70.3.0", "to": "70.4.0",
                                   "at": "2030-03-17T17:46:40Z"}}

    def check(self):
        self.checks.append(self.clock())
        return self.result

    def apply(self):
        self.applies.append(self.clock())
        return 0, self.applied, ""

    def sched(self):
        return auto_update.Scheduler(
            self.home, lambda: self.on, clock=self.clock, check=self.check,
            apply=self.apply, rng=random.Random(7))

    def due_now(self):
        auto_update.write_state(self.home, dict(
            auto_update.read_state(self.home), next_check=self.clock() - 1))

    def state(self):
        return auto_update.read_state(self.home)

    def tick(self, s=None, **kw):
        s = s or self.sched()
        out = s.tick(**kw)
        for th in threading.enumerate():
            if th.name == "pm-auto-update-apply":
                th.join(30)
        return out


class DefaultAndPrefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="pm-auto-pref-")
        self.addCleanup(shutil.rmtree, tmp, True)
        self.conn = db.connect(os.path.join(tmp, "pm.db"))
        self.addCleanup(self.conn.close)

    def test_on_by_default(self):
        self.assertTrue(auto_update.enabled(self.conn))
        prefs.set_pref(self.conn, "global", "update.auto", False)
        self.assertFalse(auto_update.enabled(self.conn))
        prefs.set_pref(self.conn, "global", "update.auto", True)
        self.assertTrue(auto_update.enabled(self.conn))
        prefs.unset_pref(self.conn, "global", "update.auto")
        self.assertTrue(auto_update.enabled(self.conn))

    def test_global_and_true_or_false_only(self):
        self.assertIn("update.auto", prefs.GLOBAL_KEYS)
        db.upsert_project(self.conn, "demo")
        with self.assertRaisesRegex(ValueError, "one setting for every "
                                    "project: add --global"):
            prefs.set_pref(self.conn, "project", "update.auto", False, "demo")
        with self.assertRaisesRegex(ValueError, "takes true or false"):
            prefs.set_pref(self.conn, "global", "update.auto", "no")
        self.assertTrue(auto_update.enabled(self.conn))

    def test_cli_get_set_unset(self):
        tmp = tempfile.mkdtemp(prefix="pm-auto-cli-")
        self.addCleanup(shutil.rmtree, tmp, True)
        env = dict(os.environ, PM_DB=os.path.join(tmp, "pm.db"),
                   PM_HOME=tmp)

        def pm(*a):
            return subprocess.run([sys.executable, os.path.join(
                ROOT, "bin", "pm")] + list(a), env=env, cwd=tmp,
                capture_output=True, text=True, timeout=120)
        p = pm("prefs", "set", "update.auto", "false", "--global")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("update.auto = false  (global)", p.stdout)
        p = pm("prefs", "get", "update.auto", "--global")
        self.assertIn("update.auto = false  (global)", p.stdout)
        p = pm("prefs", "unset", "update.auto", "--global")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        p = pm("-p", "demo", "task", "add", "t", "T")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        p = pm("-p", "demo", "prefs", "set", "update.auto", "false")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("add --global", p.stderr)


class TimerTest(SchedulerWorld):
    def test_off_means_no_check_and_no_git(self):
        self.on = False
        self.due_now()
        with mock.patch("subprocess.Popen", side_effect=AssertionError(
                "a process was started")), \
                mock.patch("subprocess.run", side_effect=AssertionError(
                    "a process was started")):
            self.assertEqual(self.tick(), "off")
            # The real check too: nothing reaches update.check().
            s = auto_update.Scheduler(self.home, lambda: False,
                                      clock=self.clock)
            self.assertEqual(s.tick(), "off")
        self.assertEqual((self.checks, self.applies), ([], []))
        self.assertNotIn("last_check", self.state())

    def test_first_check_is_scheduled_with_jitter_not_run(self):
        self.assertEqual(self.tick(), "not due")
        self.assertEqual(self.checks, [])
        nxt = self.state()["next_check"]
        self.assertGreaterEqual(nxt, self.clock() + auto_update.FIRST_S)
        self.assertLessEqual(nxt, self.clock() + auto_update.FIRST_S
                             + auto_update.FIRST_JITTER_S)
        self.clock.t = nxt + 1
        self.assertEqual(self.tick(), "updating")

    def test_due_and_idle_updates(self):
        self.due_now()
        self.assertEqual(self.tick(), "updating")
        self.assertEqual(len(self.checks), 1)
        self.assertEqual(len(self.applies), 1)
        st = self.state()
        self.assertNotIn("applying", st)
        self.assertEqual(st["last_check"]["kind"], "updated")
        self.assertEqual(st["last_check"]["reason"],
                         "Updated from 70.3.0 to 70.4.0.")
        self.assertEqual(st["last_auto"]["from"], "70.3.0")
        self.assertEqual(st["last_auto"]["to"], "70.4.0")
        self.assertEqual(st["last_auto"]["at"], "2030-03-17T17:46:40Z")
        self.assertGreaterEqual(st["next_check"], self.clock() + DAY)
        self.assertLessEqual(st["next_check"], self.clock() + DAY
                             + auto_update.DAY_JITTER_S)

    def test_due_and_busy_waits_about_an_hour(self):
        self.due_now()
        self.result = refused("work is running on this install, and pm "
                              "update would change its code under it: pm "
                              "worker demo--t1 is running (pid 4)",
                              running=["pm worker demo--t1 is running "
                                       "(pid 4)"])
        self.assertEqual(self.tick(), "busy")
        self.assertEqual(self.applies, [])
        st = self.state()
        self.assertEqual(st["last_check"]["kind"], "busy")
        self.assertIn("pm worker demo--t1 is running", st["last_check"][
            "reason"])
        self.assertIn("tries again in about an hour", st["last_check"][
            "reason"])
        wait = st["next_check"] - self.clock()
        self.assertGreaterEqual(wait, auto_update.RETRY_S)
        self.assertLessEqual(wait, auto_update.RETRY_S
                             + auto_update.RETRY_JITTER_S)
        # Not before that; then again, and now idle: the update.
        self.clock.t += 60
        self.assertEqual(self.tick(), "not due")
        self.clock.t = st["next_check"] + 1
        self.result = update_result()
        self.assertEqual(self.tick(), "updating")
        self.assertEqual(len(self.applies), 1)

    def test_busy_by_another_update_and_a_half_done_checkout(self):
        for text in ("another pm update is running on this install; wait "
                     "for it to finish", "the install's checkout is busy (a "
                     "git rebase is in progress); try again when it is "
                     "done"):
            self.assertEqual(auto_update.classify(refused(text))[0], "busy")

    def test_not_due_does_nothing(self):
        auto_update.write_state(self.home, {"next_check": self.clock() + 5})
        before = self.state()
        self.assertEqual(self.tick(), "not due")
        self.assertEqual((self.checks, self.applies), ([], []))
        self.assertEqual(self.state(), before)

    def test_a_restart_does_not_check_again(self):
        self.result = {"state": "current", "installed": "70.4.0",
                       "newest": "v70.4.0", "target": "v70.4.0"}
        self.due_now()
        self.assertEqual(self.tick(), "current")
        for _ in range(3):   # three server restarts, a minute apart
            self.clock.t += 60
            self.assertEqual(self.tick(self.sched()), "not due")
        self.assertEqual(len(self.checks), 1)

    def test_jitter_spreads_installs(self):
        rng = random.Random(1)
        times = {round(auto_update.next_after("current", 0, rng))
                 for _ in range(50)}
        self.assertGreater(len(times), 40)
        self.assertTrue(all(DAY <= t <= DAY + auto_update.DAY_JITTER_S
                            for t in times))

    def test_check_now_runs_when_not_due_and_checks_only_when_off(self):
        auto_update.write_state(self.home, {"next_check": self.clock() + DAY})
        self.on = False
        self.assertEqual(self.tick(forced="button"), "update")
        self.assertEqual((len(self.checks), self.applies), (1, []))
        st = self.state()
        self.assertEqual(st["last_check"]["by"], "button")
        self.assertIn("The automatic update is off: run pm update.",
                      st["last_check"]["reason"])
        self.on = True
        self.assertEqual(self.tick(forced="button"), "updating")
        self.assertEqual(len(self.applies), 1)

    def test_apply_refused_when_it_got_busy(self):
        self.due_now()
        self.applied = refused("another pm update is running on this "
                               "install; wait for it to finish")
        self.assertEqual(self.tick(), "updating")
        st = self.state()
        self.assertEqual(st["last_check"]["kind"], "busy")
        self.assertNotIn("last_auto", st)
        self.assertLess(st["next_check"] - self.clock(), 2 * 3600)

    def test_a_check_that_raises_is_a_skip_not_a_loop(self):
        self.due_now()

        def boom():
            raise ValueError("pm home migrate is moving this home")
        self.check = boom
        self.assertEqual(self.tick(), "refused")
        st = self.state()
        self.assertIn("pm home migrate is moving this home",
                      st["last_check"]["reason"])
        self.assertGreaterEqual(st["next_check"], self.clock() + DAY)

    def test_apply_crash_is_one_quiet_line(self):
        self.due_now()
        self.apply = lambda: (1, None, "Traceback...\nOSError: disk full\n")
        self.assertEqual(self.tick(), "updating")
        st = self.state()
        self.assertEqual(st["last_check"]["kind"], "failed")
        self.assertIn("OSError: disk full", st["last_check"]["reason"])
        self.assertGreaterEqual(st["next_check"], self.clock() + DAY)

    def test_an_update_whose_process_ended_is_read_from_the_record(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        auto_update.write_state(self.home, {
            "next_check": self.clock() + DAY, "applying": {
                "pid": dead.pid, "at": "2030-01-01T00:00:00Z",
                "from": "70.3.0", "to": "70.4.0", "by": "timer"}})
        with open(os.path.join(self.home, update.RECORD), "w") as f:
            json.dump({"last": {"from": "70.3.0", "to": "70.4.0",
                                "at": "2030-01-01T00:00:09Z"}}, f)
        self.assertEqual(self.tick(), "not due")
        st = self.state()
        self.assertNotIn("applying", st)
        self.assertEqual(st["last_auto"]["to"], "70.4.0")
        self.assertEqual(self.checks, [])


class SkipReasonTest(SchedulerWorld):
    """Every refusal is a quiet skip until the next daily check."""

    CASES = (
        ({"state": "ahead", "target": "v70.4.0", "installed": "70.5.0"},
         "ahead", "development checkout ahead of the newest release "
         "(v70.4.0), so nothing is updated"),
        ({"state": "current", "installed": "70.4.0", "target": "v70.4.0"},
         "current", "SkillPM 70.4.0 is the newest release."),
        (refused("the install's working tree /x has local changes (2 files, "
                 "e.g. a): commit or stash them first", files=["a", "b"]),
         "local_changes", "This install has local changes (2 files), so pm "
         "does not update it."),
        (refused("HEAD has 1 commit that v70.4.0 does not contain",
                 why_state="diverged"), "local_commits",
         "commits that are not in a release"),
        (refused("the install /x has no origin remote, so there is nowhere "
                 "to get a release from"), "no_origin", "no origin remote"),
        (refused("origin (/x) has no release yet: no annotated vX.Y.Z tag; "
                 "nothing to update to", newest=None), "no_release",
         "The repository has no release yet."),
        (refused("could not reach origin (git@github.com:x/y): fatal: "
                 "Could not read from remote repository", fetch="failed"),
         "offline", "Couldn't reach the repository"),
        (refused("asking origin (x) for its releases took more than 120s",
                 fetch="timeout"), "offline", "no network"),
        (refused("an untracked file is in the way: docs/new.md, where "
                 "v70.4.0 adds a file", path="docs/new.md"), "in_the_way",
         "docs/new.md"),
        (refused("this pm runs from /a, not from the install ~/.skillpm/app "
                 "points at (/b)"), "not_install", "does not run the "
         "installed app"),
        (refused("v70.4.0's code reads database schema 3 ...",
                 schema={"database": 4, "target": 3}), "schema",
         "newer schema"),
        (refused("something new"), "refused", "pm update refused: something "
         "new."),
        (refused("origin (/x) has no release on its default branch (main): "
                 "its release tags (v70.5.0) are not on that branch's "
                 "history; nothing to update to", newest=None,
                 ignored=[{"tag": "v70.5.0"}]), "no_release",
         "no release on its default branch: its release tags (v70.5.0) are "
         "not on that branch, so pm ignores them."),
        ({"state": "current", "installed": "70.4.0", "target": "v70.4.0",
          "default_branch": "main", "ignored": [{"tag": "v70.5.0"}]},
         "current", "SkillPM 70.4.0 is the newest release. Ignored v70.5.0: "
         "not on origin's default branch (main)."),
    )

    def test_each_reason_waits_a_day(self):
        for result, kind, words in self.CASES:
            with self.subTest(kind=kind):
                self.result = result
                self.due_now()
                self.assertEqual(self.tick(), kind)
                st = self.state()
                self.assertEqual(st["last_check"]["kind"], kind)
                self.assertIn(words, st["last_check"]["reason"])
                self.assertGreaterEqual(st["next_check"], self.clock() + DAY)
                self.assertEqual(self.applies, [])
                # The next tick, a minute later: nothing (no retry storm).
                n = len(self.checks)
                self.clock.t += 60
                self.assertEqual(self.tick(), "not due")
                self.assertEqual(len(self.checks), n)


class LockTest(SchedulerWorld):
    def test_a_second_server_skips_while_one_ticks(self):
        self.due_now()
        holder = subprocess.Popen(
            [sys.executable, "-c", "import fcntl, sys, time; f = open(%r, "
             "'a+'); fcntl.flock(f, fcntl.LOCK_EX); print('held', "
             "flush=True); time.sleep(60)" % os.path.join(
                 self.home, auto_update.LOCK_FILE)],
            stdout=subprocess.PIPE, text=True)
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        self.assertEqual(holder.stdout.readline().strip(), "held")
        self.assertEqual(self.tick(), "locked")
        self.assertEqual(self.checks, [])
        holder.kill()
        holder.wait()
        self.assertEqual(self.tick(), "updating")

    def test_an_update_under_way_elsewhere_is_left_alone(self):
        sleeper = subprocess.Popen([sys.executable, "-c",
                                    "import time; time.sleep(60)"])
        self.addCleanup(sleeper.wait)
        self.addCleanup(sleeper.kill)
        auto_update.write_state(self.home, {
            "next_check": self.clock() - 1, "applying": {
                "pid": sleeper.pid, "at": "2030-01-01T00:00:00Z",
                "from": "70.3.0", "to": "70.4.0"}})
        self.assertEqual(self.tick(), "applying")
        self.assertEqual(self.checks, [])

    def test_one_tick_at_a_time_in_a_process(self):
        self.due_now()
        gate = threading.Event()
        self.apply = lambda: (gate.wait(10), (0, self.applied, ""))[1]
        s = self.sched()
        self.assertEqual(s.tick(), "updating")
        self.assertEqual(s.tick(), "running")
        self.assertFalse(s.check_now())
        gate.set()
        for th in threading.enumerate():
            if th.name == "pm-auto-update-apply":
                th.join(10)
        self.assertFalse(s.running)


class BackupTest(unittest.TestCase):
    def test_keeps_the_last_five_and_nothing_else_is_touched(self):
        home = tempfile.mkdtemp(prefix="pm-auto-bk-")
        self.addCleanup(shutil.rmtree, home, True)
        folder = os.path.join(home, "backups")
        os.makedirs(os.path.join(folder, "pm-before-update-a-to-b-"
                                 "20300101T000000Z.db"))   # a folder
        names = ["pm-before-update-70.%d.0-to-70.%d.0-2030010%dT120000Z.db"
                 % (i, i + 1, i) for i in range(1, 9)]
        others = ["pm-before-migrate-20300101T000000Z.db", "notes.txt",
                  "pm-before-update-odd.db", "pm-before-update-70.1.0-to-"
                  "70.2.0-20300101T120000Z.db-journal"]
        for n in names + others:
            with open(os.path.join(folder, n), "w") as f:
                f.write("x")
        os.symlink(os.path.join(folder, "notes.txt"), os.path.join(
            folder, "pm-before-update-70.0.0-to-70.0.1-20290101T000000Z.db"))
        gone = auto_update.prune_backups(home)
        self.assertEqual(sorted(gone), sorted(names[:3]))
        left = set(os.listdir(folder))
        for n in names[3:] + others:
            self.assertIn(n, left)
        self.assertIn("pm-before-update-70.0.0-to-70.0.1-20290101T000000Z.db",
                      left)
        self.assertIn("pm-before-update-a-to-b-20300101T000000Z.db", left)
        self.assertEqual(auto_update.prune_backups(home), [])

    def test_no_folder(self):
        self.assertEqual(auto_update.prune_backups("/nonexistent/x"), [])


class WhereTest(unittest.TestCase):
    def test_never_in_tests_or_a_temporary_home(self):
        tmp = tempfile.mkdtemp(prefix="pm-auto-where-")
        self.addCleanup(shutil.rmtree, tmp, True)
        env = {"HOME": tmp, "PM_HOME": tmp}
        self.assertIn("test or temporary environment",
                      auto_update.not_here(env))
        self.assertIn("test or temporary environment",
                      auto_update.not_here(dict(os.environ)))
        self.assertIn("PM_AUTO_UPDATE=0", auto_update.not_here(
            dict(env, PM_AUTO_UPDATE="0", PM_AUTO_UPDATE_IN_TEMP="1")))
        # Allowed in a temp home (this feature's tests): no app link.
        self.assertIn("no ~/.skillpm/app link", auto_update.not_here(
            dict(env, PM_AUTO_UPDATE_IN_TEMP="1")))

    def test_a_checkout_that_is_not_the_installed_app(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="pm-auto-where-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        other = os.path.join(tmp, "other")
        os.makedirs(os.path.join(tmp, ".skillpm"))
        os.makedirs(other)
        os.symlink(other, os.path.join(tmp, ".skillpm", "app"))
        why = auto_update.not_here({"HOME": tmp, "PM_AUTO_UPDATE_IN_TEMP":
                                    "1"})
        self.assertIn("which is not the installed app", why)
        self.assertIn(other, why)


def serve_test_server(test, db_path, watcher=False):
    from pmtool import server
    srv = server.BoardServer("127.0.0.1", 0, db_path=db_path)
    srv.quiet = True
    if watcher:
        srv.watcher = object()
    th = threading.Thread(target=srv.serve_forever, args=(0.05,),
                          daemon=True)
    th.start()
    test.addCleanup(srv.server_close)
    test.addCleanup(srv.shutdown)
    return srv


def call(srv, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=30)
    try:
        headers = {"Host": "127.0.0.1:%d" % srv.port}
        data = None
        if method != "GET":
            data = json.dumps(body or {}).encode()
            headers.update({"Content-Type": "application/json",
                            "X-PM-Token": srv.write_token})
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse()
        return r.status, json.loads(r.read() or b"null")
    finally:
        c.close()


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pm-auto-api-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.db_path = os.path.join(self.tmp, "pm.db")
        db.connect(self.db_path).close()

    def test_status_and_check_now_in_a_test_environment(self):
        srv = serve_test_server(self, self.db_path)
        st, body = call(srv, "GET", "/api/auto-update")
        self.assertEqual(st, 200, body)
        import pmtool
        self.assertEqual(body["installed"], pmtool.__version__)
        self.assertTrue(body["enabled"])
        self.assertEqual((body["source"], body["key"]), ("default",
                                                         "update.auto"))
        self.assertFalse(body["runs_here"])
        self.assertFalse(body["can_check"])
        self.assertIn("test or temporary environment", body["why_not"])
        st, body = call(srv, "POST", "/api/auto-update/check")
        self.assertEqual(st, 409, body)
        self.assertIn("test or temporary environment", body["error"])
        # The switch is the global pref, through the prefs API.
        st, body = call(srv, "PUT", "/api/prefs", {
            "scope": "global", "key": "update.auto", "value": False})
        self.assertEqual(st, 200, body)
        self.assertFalse(call(srv, "GET", "/api/auto-update")[1]["enabled"])
        st, body = call(srv, "PUT", "/api/prefs", {
            "scope": "project", "project": "nope", "key": "update.auto",
            "value": False})
        self.assertIn(st, (400, 404), body)

    def test_check_now_starts_in_the_background(self):
        srv = serve_test_server(self, self.db_path)
        home = os.path.join(self.tmp, "home")
        gate = threading.Event()

        def slow_check():
            gate.wait(10)
            return {"state": "current", "installed": "70.3.0",
                    "newest": "v70.3.0", "target": "v70.3.0"}
        srv.auto_update = auto_update.Scheduler(
            home, lambda: True, check=slow_check, why_not="started in a "
            "terminal")
        st, body = call(srv, "POST", "/api/auto-update/check")
        self.assertEqual(st, 202, body)
        self.assertTrue(body["started"])
        st, body = call(srv, "POST", "/api/auto-update/check")
        self.assertEqual(st, 409, body)
        self.assertTrue(call(srv, "GET", "/api/auto-update")[1]["checking"])
        gate.set()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and srv.auto_update.running:
            time.sleep(0.05)
        body = call(srv, "GET", "/api/auto-update")[1]
        self.assertFalse(body["checking"])
        self.assertEqual(body["last_check"]["kind"], "current")
        self.assertEqual(body["last_check"]["by"], "button")

    def test_history_shows_who_updated(self):
        srv = serve_test_server(self, self.db_path)
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        with open(os.path.join(home, update.RECORD), "w") as f:
            json.dump({"history": [
                {"from": "70.2.0", "to": "70.3.0", "at": "2030-01-01T00:00:00Z"},
                {"from": "70.3.0", "to": "70.4.0", "at": "2030-01-02T00:00:00Z",
                 "by": "auto"}]}, f)
        srv.auto_update = auto_update.Scheduler(home, lambda: True)
        body = call(srv, "GET", "/api/auto-update")[1]
        self.assertEqual([(h["to"], h["by"]) for h in body["history"]],
                         [("70.4.0", "auto"), ("70.3.0", "command")])

    def test_app_update_events_reach_every_project(self):
        conn = db.connect(self.db_path)
        try:
            db.upsert_project(conn, "demo")
            db.log_event(conn, "", update.EVENT_KIND, None,
                         {"from": "70.3.0", "to": "70.4.0", "by": "auto"})
        finally:
            conn.close()
        srv = serve_test_server(self, self.db_path)
        body = call(srv, "GET", "/api/events?project=demo")[1]
        self.assertIn(update.EVENT_KIND, [e["kind"] for e in body["events"]])


class MarkupTest(unittest.TestCase):
    def test_settings_section_and_wiring(self):
        js = board_files.read("auto-update.js")
        self.assertIn("auto-update", board_files.features())
        self.assertTrue(js.startswith("// PM local board: "))
        self.assertLessEqual(len(js.splitlines()), 400)
        for text in ('"Update automatically"', '"Check now"',
                     'settingsSection({ id: "updates", title: "Updates"',
                     '"/api/auto-update"', '"/api/auto-update/check"',
                     'scope: "global", key: KEY', 'var KEY = "update.auto"',
                     'eventKind("app_update"', 'role", "status"',
                     'input.type = "checkbox"', '"aria-describedby"',
                     "announce(", "It runs whatever is tagged on the "
                     "repository's default branch.",
                     "Turning this off stops every check."):
            self.assertIn(text, js)
        from pmtool import routes
        paths = {(r.method, r.path) for r in routes.table()}
        self.assertIn(("GET", "auto-update"), paths)
        self.assertIn(("POST", "auto-update/check"), paths)
        with open(os.path.join(ROOT, "pmtool", "server.py")) as f:
            self.assertIn("auto_update.start(server)", f.read())

    def test_docs(self):
        with open(os.path.join(ROOT, "README.md")) as f:
            self.assertIn("Update automatically", f.read())
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        try:
            import reference
        finally:
            sys.path.pop(0)
        text = reference.agents_text()
        self.assertIn("`GET /api/auto-update`", text)
        self.assertIn("`update.auto`", text)
        with open(os.path.join(ROOT, "docs", "releasing.md")) as f:
            doc = " ".join(f.read().split())
        self.assertIn("runs whatever is tagged on the repository's default "
                      "branch", doc)
        self.assertIn("Turning it off stops every check", doc)


# ---------------------------------------------------------------- for real

TICK = r"""
import json, os, sys, threading
sys.path.insert(0, os.getcwd())
from pmtool import auto_update, db, paths
clock = float(sys.argv[1])
def pref():
    conn = db.connect(os.environ["PM_DB"])
    try:
        return auto_update.enabled(conn)
    finally:
        conn.close()
s = auto_update.Scheduler(paths.state_dir(), pref, clock=lambda: clock)
print(json.dumps({"tick": s.tick(), "why": auto_update.not_here()}),
      flush=True)
"""

GIT_STUB = """#!/bin/sh
echo "$*" >> "%s"
exec "%s" "$@"
"""


class InstallTest(UpdateWorld):
    """The task's done line, in a temporary install at v70.3.0 whose origin
    has v70.4.0, with a fake clock."""

    def setUp(self):
        super().setUp()
        self.env[auto_update.TEMP_OK_ENV] = "1"
        # A git that logs each call first in PATH: "no fetch" is "no git".
        stub_dir = os.path.join(self.tmp, "stub-bin")
        os.makedirs(stub_dir)
        self.git_log = os.path.join(self.tmp, "git-calls.log")
        with open(os.path.join(stub_dir, "git"), "w") as f:
            f.write(GIT_STUB % (self.git_log, shutil.which("git")))
        os.chmod(os.path.join(stub_dir, "git"), 0o755)
        self.env["PATH"] = stub_dir + os.pathsep + self.env.get("PATH", "")

    def git_calls(self):
        try:
            with open(self.git_log) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def tick(self, clock):
        p = sh_py(self.co, TICK, str(clock), env=self.env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return json.loads(p.stdout.splitlines()[-1])

    def state(self):
        return auto_update.read_state(self.pmhome)

    def test_the_daily_check_moves_it_to_the_new_release_when_idle(self):
        self.seed_db()
        self.release("70.4.0")
        t0 = 1_900_000_000.0
        out = self.tick(t0)
        self.assertIsNone(out["why"])
        self.assertEqual(out["tick"], "not due")     # the first is scheduled
        nxt = self.state()["next_check"]
        self.assertGreater(nxt, t0)
        self.assertEqual(self.version(), "pm 70.3.0")
        out = self.tick(nxt + 1)
        self.assertEqual(out["tick"], "updating")
        self.assertEqual(self.version(), "pm 70.4.0")
        st = self.state()
        self.assertNotIn("applying", st)
        self.assertEqual((st["last_auto"]["from"], st["last_auto"]["to"]),
                         ("70.3.0", "70.4.0"))
        self.assertEqual(st["last_check"]["kind"], "updated")
        self.assertGreaterEqual(st["next_check"], nxt + 1 + DAY)
        ev = self.events()
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0]["from"], ev[0]["to"], ev[0]["by"]),
                         ("70.3.0", "70.4.0", "auto"))
        self.assertEqual(update.last_update(self.pmhome)["by"], "auto")
        # The next day: current, nothing to do, one quiet line.
        out = self.tick(st["next_check"] + 1)
        self.assertEqual(out["tick"], "current")
        self.assertEqual(len(self.events()), 1)

    def test_a_stray_higher_tag_does_not_stop_the_daily_update(self):
        """A higher release tag pushed from a side branch (not on origin's
        default branch) is ignored: the daily check still moves the install
        to the newest release on main, and Settings' line names the tag."""
        self.seed_db()
        self.git(self.src, "checkout", "-q", "-b", "side")
        self.release("70.5.0", push=False)
        self.git(self.src, "push", "-q", "origin", "v70.5.0")
        self.git(self.src, "checkout", "-q", "main")
        set_version(self.src, "70.3.0")
        good = self.release("70.4.0")
        auto_update.write_state(self.pmhome, {"next_check": 1.0})
        out = self.tick(1_900_000_000.0)
        self.assertEqual(out["tick"], "updating")
        self.assertEqual((self.version(), self.head()), ("pm 70.4.0", good))
        last = self.state()["last_check"]
        self.assertEqual(last["kind"], "updated")
        self.assertEqual(last["reason"], "Updated from 70.3.0 to 70.4.0. "
                         "Ignored v70.5.0: not on origin's default branch "
                         "(main).")
        self.assertEqual([i["tag"] for i in last["ignored"]], ["v70.5.0"])

    def test_off_leaves_it_alone_with_no_git_at_all(self):
        self.release("70.4.0")
        p = self.pm("prefs", "set", "update.auto", "false", "--global")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        auto_update.write_state(self.pmhome, {"next_check": 1.0})
        before = self.snapshot()
        open(self.git_log, "w").close()
        out = self.tick(1_900_000_000.0)
        self.assertEqual(out["tick"], "off")
        self.assertEqual(self.git_calls(), [])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.events(), [])
        self.assertEqual(self.version(), "pm 70.3.0")

    def test_skips_in_a_real_install(self):
        """Local changes, a development checkout (the maintainer's), no
        origin and a failed fetch: nothing moves, nothing is logged, one
        reason, the next try a day later."""
        self.release("70.4.0")
        changelog = os.path.join(self.co, "CHANGELOG.md")
        with open(changelog, "a") as f:
            f.write("edited\n")
        cases = [("local_changes", "has local changes (1 file)")]
        t = 1_900_000_000.0
        auto_update.write_state(self.pmhome, {"next_check": t - 1})
        head = self.head()
        out = self.tick(t)
        self.assertEqual(out["tick"], "local_changes")
        self.git(self.co, "checkout", "--", "CHANGELOG.md")
        # The maintainer's checkout: ahead of the newest release.
        self.git(self.co, "pull", "-q", "--ff-only", "origin", "main")
        self.git(self.co, "commit", "-q", "--allow-empty", "-m", "dev work")
        head = self.head()
        t += DAY * 2
        auto_update.write_state(self.pmhome, dict(self.state(),
                                                  next_check=t - 1))
        out = self.tick(t)
        self.assertEqual(out["tick"], "ahead")
        self.assertIn("development checkout ahead of the newest release "
                      "(v70.4.0)", self.state()["last_check"]["reason"])
        self.assertEqual(self.head(), head)
        # Offline / a private repository without credentials.
        self.git(self.co, "remote", "set-url", "origin",
                 os.path.join(self.tmp, "gone.git"))
        t += DAY * 2
        auto_update.write_state(self.pmhome, dict(self.state(),
                                                  next_check=t - 1))
        out = self.tick(t)
        self.assertEqual(out["tick"], "offline")
        st = self.state()
        self.assertIn("Couldn't reach the repository", st["last_check"][
            "reason"])
        self.assertIn("could not reach origin", st["last_check"]["detail"])
        self.assertGreaterEqual(st["next_check"], t + DAY)
        n = len(self.git_calls())
        self.assertEqual(self.tick(t + 3600)["tick"], "not due")
        self.assertEqual(len(self.git_calls()), n)
        self.git(self.co, "remote", "remove", "origin")
        t += DAY * 2
        auto_update.write_state(self.pmhome, dict(self.state(),
                                                  next_check=t - 1))
        self.assertEqual(self.tick(t)["tick"], "no_origin")
        self.assertEqual(self.head(), head)
        self.assertEqual(self.events(), [])
        del cases

    def test_busy_install_waits(self):
        self.release("70.4.0")
        self.seed_db()
        w = subprocess.Popen([sys.executable, "-c",
                              "import time; time.sleep(120)", "worker_wrap"])
        self.helpers.append(w)
        os.makedirs(os.path.join(self.pmhome, "workers"))
        with open(os.path.join(self.pmhome, "workers", "demo--t1.json"),
                  "w") as f:
            json.dump({"status": "running", "pid": w.pid}, f)
        t = 1_900_000_000.0
        auto_update.write_state(self.pmhome, {"next_check": t - 1})
        open(self.git_log, "w").close()
        self.assertEqual(self.tick(t)["tick"], "busy")
        st = self.state()
        self.assertLessEqual(st["next_check"], t + auto_update.RETRY_S
                             + auto_update.RETRY_JITTER_S)
        self.assertIn("pm worker demo--t1 is running", st["last_check"][
            "reason"])
        # Busy is found before anything is fetched.
        self.assertFalse([c for c in self.git_calls() if c.startswith(
            ("ls-remote", "fetch"))], self.git_calls())
        self.assertEqual(self.version(), "pm 70.3.0")
        w.kill()
        w.wait()
        self.assertEqual(self.tick(st["next_check"] + 1)["tick"], "updating")
        self.assertEqual(self.version(), "pm 70.4.0")

    def test_the_lock_of_pm_update(self):
        self.release("70.4.0")
        gd = self.out(self.co, "rev-parse", "--absolute-git-dir")
        t = 1_900_000_000.0
        auto_update.write_state(self.pmhome, {"next_check": t - 1})
        with open(os.path.join(gd, update.LOCK), "a+") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            self.assertEqual(self.tick(t)["tick"], "updating")
        st = self.state()
        self.assertEqual(st["last_check"]["kind"], "busy")
        self.assertEqual(self.version(), "pm 70.3.0")
        self.assertEqual(self.events(), [])

    def test_backups_are_pruned_after_an_automatic_update(self):
        self.seed_db()
        folder = os.path.join(self.pmhome, "backups")
        os.makedirs(folder)
        for i in range(6):
            with open(os.path.join(folder, "pm-before-update-70.0.%d-to-"
                                   "70.0.%d-2020010%dT000000Z.db"
                                   % (i, i + 1, i + 1)), "w") as f:
                f.write("old")
        with open(os.path.join(folder, "mine.db"), "w") as f:
            f.write("keep")
        self.release("70.4.0")
        t = 1_900_000_000.0
        auto_update.write_state(self.pmhome, {"next_check": t - 1})
        self.assertEqual(self.tick(t)["tick"], "updating")
        left = sorted(os.listdir(folder))
        ours = [n for n in left if n.startswith("pm-before-update-")]
        self.assertEqual(len(ours), 5, left)
        self.assertTrue(any("70.3.0-to-70.4.0" in n for n in ours))
        self.assertIn("mine.db", left)


def sh_py(cwd, code, *args, env=None):
    return subprocess.run([sys.executable, "-c", code] + list(args),
                          cwd=cwd, env=env, capture_output=True, text=True,
                          timeout=600, stdin=subprocess.DEVNULL)


class BoardServerTest(UpdateWorld):
    """The main case end to end: the board server started from the install
    (pm serve --ensure) checks, updates itself to v70.4.0 and comes back on
    the new code, which shows the automatic update."""

    def test_the_board_updates_itself(self):
        from tests.test_serve_ensure import free_port
        from pmtool import server
        env = {auto_update.TEMP_OK_ENV: "1", "PM_AUTO_UPDATE_FIRST_S": "0",
               "PM_AUTO_UPDATE_FIRST_JITTER_S": "0",
               "PM_AUTO_UPDATE_TICK_S": "0.3",
               "PM_SERVE_RECHECK_S": "0.2", "PM_SERVE_SETTLE_S": "0.4"}
        self.seed_db()
        self.release("70.4.0", files={"pmtool/static/zz-auto-test.txt":
                                     "new code\n"})
        from tests import serve_procs  # before the start (test_update's)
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
        want = None
        deadline = time.monotonic() + 180
        status = None
        while time.monotonic() < deadline:
            if want is None and self.version() == "pm 70.4.0":
                want = server.code_fingerprint(os.path.join(self.co,
                                                            "pmtool"))
            info = server._info("127.0.0.1", port)
            if want and info and info.get("build") == want:
                pids.add(info.get("pid"))
                res = server._probe("127.0.0.1", port, "/api/auto-update")
                status = res[1] if res and res[0] == 200 else None
                if status and status.get("last_auto"):
                    break
            time.sleep(0.3)
        self.assertEqual(self.version(), "pm 70.4.0")
        self.assertIsNotNone(status, "the board did not come back on the "
                             "new code with the update recorded")
        self.assertEqual(status["installed"], "70.4.0")
        self.assertEqual((status["last_auto"]["from"],
                          status["last_auto"]["to"]), ("70.3.0", "70.4.0"))
        self.assertTrue(status["runs_here"])
        self.assertEqual(status["history"][0]["by"], "auto")
        ev = self.events()
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["by"], "auto")
        conn = sqlite3.connect("file:%s?mode=ro" % self.env["PM_DB"], uri=True)
        try:
            n = conn.execute("SELECT count(*) FROM events WHERE kind = ?",
                             (update.EVENT_KIND,)).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(n, 1)
        # The old server, kept for the update's result, then ends.
        old = first["pid"]
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and server._pid_alive(old):
            time.sleep(0.2)
        self.assertFalse(server._pid_alive(old) and
                         server._is_serve_process(old))
        log = os.path.join(self.pmhome, server.LOG_FILE)
        if os.path.exists(log):
            with open(log) as f:
                self.assertNotIn("Traceback", f.read())


if __name__ == "__main__":
    unittest.main()
