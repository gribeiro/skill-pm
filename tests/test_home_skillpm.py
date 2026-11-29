"""The SkillPM home, ``~/.skillpm`` (task skillpm-home): three homes can
exist (the oldest ``~/.claude/pm``, frozen with a ``moved.json`` to
``~/.servicepm``; ``~/.servicepm``; ``~/.skillpm``), the resolver follows
the pointers to the newest without loops, ``pm home migrate`` moves a
``~/.servicepm`` home (or straight from ``~/.claude/pm``, tests/test_home.py)
to ``~/.skillpm``, and the installed-app guard keeps allowing the installed
checkout and refusing any other, for each of the three homes, before,
during and after the move.

Every test works in a temp HOME (as tests/test_home.py): subprocesses get
``HOME`` set to it and no ``PM_DB``/``PM_HOME``; the "earlier" migration
from ``~/.claude/pm`` to ``~/.servicepm`` is made with the same code,
in-process, with explicit paths. Secrets use the file backend only."""

import json
import os
import sqlite3
import subprocess
import sys
import unittest
from unittest import mock

from pmtool import home, home_migrate as hm, secrets_store, serve_handover
from pmtool import serve_presence
from tests import test_install_guard as tig
from tests.test_home import PM, ROOT, HomeCase, rows, seed, tree


def tearDownModule():
    tig.tearDownModule()


class ThreeHomesCase(HomeCase):
    def setUp(self):
        super().setUp()
        self.claude = self.old                     # ~/.claude/pm
        self.svc = os.path.join(self.user, ".servicepm")
        self.new = os.path.join(self.user, ".skillpm")

    def servicepm_state(self, app=None):
        """The state the user's machine is in: the data moved from
        ~/.claude/pm to ~/.servicepm by the earlier migration, and
        optionally ~/.servicepm/app linking to ``app``."""
        seed(self.claude)
        hm.migrate(self.claude, self.svc)
        if app:
            os.symlink(app, os.path.join(self.svc, "app"))
        return os.path.join(self.svc, "pm.db")

    def status(self):
        return json.loads(self.pm("home", "status", "--json").stdout)


# ---------------------------------------------------------------- resolve

class ResolveChainTest(ThreeHomesCase):
    def test_fresh_install_uses_skillpm(self):
        r = home.resolve(self.env)
        self.assertEqual((r.source, r.home), ("fresh", self.new))
        self.pm("-p", "demo", "task", "add", "a", "A")
        self.assertTrue(os.path.exists(os.path.join(self.new, "pm.db")))
        self.assertFalse(os.path.exists(self.svc))
        self.assertIn("Data: ~/.skillpm (the SkillPM home)",
                      self.pm("home", "status").stdout)

    def test_data_only_in_servicepm_keeps_working(self):
        svc_db = self.servicepm_state()
        claude_rows = rows(os.path.join(self.claude, "pm.db"))
        r = home.resolve(self.env)
        self.assertEqual((r.source, r.home, r.old), ("old", self.svc,
                                                     self.svc))
        self.pm("-p", "demo", "task", "add", "t3", "Third")
        self.assertEqual(rows(svc_db)["tables"]["tasks"][0], 3)
        self.assertEqual(rows(os.path.join(self.claude, "pm.db")),
                         claude_rows)
        self.assertFalse(os.path.exists(self.new))  # nothing moved silently
        s = self.status()
        self.assertEqual((s["state"], s["home"], s["dest"],
                          s["migration_available"]),
                         ("old", self.svc, self.new, True))
        self.assertEqual([(x["from"], x["to"]) for x in s["history"]],
                         [(self.claude, self.svc)])
        out = self.pm("home", "status").stdout
        self.assertIn("Data: ~/.servicepm (an older home, not moved yet",
                      out)
        self.assertIn("history: ~/.claude/pm -> ~/.servicepm (moved ", out)
        self.assertIn("`pm home migrate --dry-run`", out)
        self.assertIn("to ~/.skillpm.", out)

    def test_chain_resolves_to_the_newest(self):
        self.servicepm_state()
        self.pm("home", "migrate")
        r = home.resolve(self.env)
        self.assertEqual((r.source, r.home), ("new", self.new))
        # Both older homes point on; each frozen database is refused by name.
        for h, to in ((self.claude, self.svc), (self.svc, self.new)):
            p = home.read_json(os.path.join(h, home.POINTER))
            self.assertEqual((p["state"], p["to"]), ("done", to))
            self.assertTrue(hm.frozen(os.path.join(h, "pm.db")))
        p = self.pm("-p", "demo", "status", rc=2, env=dict(
            self.env, PM_DB=os.path.join(self.claude, "pm.db")))
        self.assertIn("and from there to %s" % self.new, p.stderr)
        s = self.status()
        self.assertEqual(s["state"], "migrated")
        self.assertEqual([x["to"] for x in s["history"]],
                         [self.svc, self.new])
        out = self.pm("home", "status").stdout
        self.assertIn("history: ~/.claude/pm -> ~/.servicepm (moved ", out)
        self.assertIn("-> ~/.skillpm (moved ", out)
        self.assertIn("the older homes are left as they were", out)
        self.assertIn("`pm home migrate --rollback`", out)

    def test_pointer_chain_through_a_to_destination(self):
        self.servicepm_state()
        dest = os.path.join(self.tmp, "elsewhere", "pmdata")
        self.pm("home", "migrate", "--to", dest)
        r = home.resolve(self.env)
        self.assertEqual((r.source, r.home), ("pointer", dest))
        self.assertIn(os.path.join(dest, "pm.db"),
                      home.default_db_paths(self.env))
        self.pm("-p", "demo", "status")
        self.assertEqual(self.status()["state"], "migrated")

    def test_keychain_choice_covers_every_home(self):
        """The Keychain (service claude-pm, unchanged) stays the store for
        the real database in any of the three homes; a temp one gets the
        file next to it."""
        self.assertEqual(secrets_store.SERVICE, "claude-pm")
        with mock.patch.dict(os.environ, {"HOME": self.user}):
            for h in (self.new, self.svc, self.claude):
                self.assertTrue(home.is_default_db(os.path.join(h, "pm.db")),
                                h)
                self.assertTrue(secrets_store._is_default_db(
                    os.path.join(h, "pm.db")), h)
            self.assertFalse(home.is_default_db(
                os.path.join(self.tmp, "t", "pm.db")))

    def test_a_pointer_loop_is_refused(self):
        a, b = self.svc, os.path.join(self.tmp, "b")
        for x, y in ((a, b), (b, a)):
            home.write_json_atomic(os.path.join(x, home.POINTER),
                                   {"to": y, "state": "done"})
            home.write_json_atomic(os.path.join(x, home.MARKER), {})
        with self.assertRaises(home.PointerLoop):
            home.resolve(self.env)
        p = self.pm("-p", "demo", "status", rc=2)
        self.assertIn("lead round in a circle", p.stderr)
        # The guard's list of real databases doesn't loop either.
        self.assertIn(os.path.join(a, "pm.db"),
                      home.default_db_paths(self.env))

    def test_empty_or_app_only_skillpm_is_not_a_home_yet(self):
        svc_db = self.servicepm_state()
        os.makedirs(self.new)
        self.assertEqual(home.resolve(self.env).home, self.svc)
        os.symlink(ROOT, os.path.join(self.new, "app"))
        open(os.path.join(self.new, home.WARN_STAMP), "w").close()
        self.assertEqual(home.resolve(self.env).home, self.svc)
        self.pm("home", "migrate")
        self.assertEqual(home.resolve(self.env).home, self.new)
        self.assertEqual(os.readlink(os.path.join(self.new, "app")), ROOT)
        self.assertTrue(hm.frozen(svc_db))

    def test_straight_from_claude_with_an_old_install_link(self):
        """Data never moved (still in ~/.claude/pm), but install.sh from
        before the rename made ~/.servicepm/app: the move goes straight
        to ~/.skillpm and links the app there too."""
        seed(self.claude)
        os.makedirs(self.svc)
        os.symlink(ROOT, os.path.join(self.svc, "app"))
        r = home.resolve(self.env)
        self.assertEqual((r.source, r.home), ("old", self.claude))
        self.pm("home", "migrate")
        self.assertEqual(home.resolve(self.env).home, self.new)
        self.assertEqual(os.readlink(os.path.join(self.new, "app")), ROOT)
        self.assertEqual(sorted(os.listdir(self.svc)), ["app"])
        self.assertTrue(hm.frozen(os.path.join(self.claude, "pm.db")))

    def test_both_homes_hold_databases(self):
        svc_db = self.servicepm_state()
        os.makedirs(self.new)
        sqlite3.connect(os.path.join(self.new, "pm.db")).close()
        self.assertEqual(home.resolve(self.env).home, self.new)
        s = self.status()
        self.assertEqual(s["state"], "home")
        self.assertTrue(any(w.startswith(self.svc + " also holds a database")
                            for w in s["warnings"]), s["warnings"])
        self.assertIn("move %s aside" % self.new,
                      self.pm("home", "status").stdout)
        p = self.pm("home", "migrate", rc=2)
        self.assertIn("nothing to migrate", p.stderr)
        self.assertFalse(hm.frozen(svc_db))
        # The frozen oldest home is not warned about: it is history.
        self.assertFalse(any(self.claude + " also" in w
                             for w in s["warnings"]))

    def test_old_migration_unfinished_in_servicepm_refuses(self):
        seed(self.claude)
        self.pm("home", "migrate", "--to", self.svc, rc=137, env=dict(
            self.env, PM_HOME_MIGRATE_FAULT="copy_files:kill"))
        p = self.pm("-p", "demo", "status", rc=2)
        self.assertIn("has started and not finished", p.stderr)
        s = self.status()
        self.assertEqual((s["state"], s["journal"]["to"]),
                         ("migrating", self.svc))
        self.pm("home", "migrate")  # resumes it, to ~/.servicepm
        self.assertEqual(home.resolve(self.env).home, self.svc)


# ---------------------------------------------------------------- migrate

class MigrateFromServicePMTest(ThreeHomesCase):
    def test_dry_run_prints_the_plan_and_writes_nothing(self):
        self.servicepm_state(app=ROOT)
        with open(os.path.join(self.svc, "serve.json"), "w") as f:
            json.dump({"pid": 999999}, f)
        before = tree(self.user)
        p = self.pm("home", "migrate", "--dry-run")
        out = p.stdout
        for s in ("Plan: move pm's data from ~/.servicepm to ~/.skillpm "
                  "(dry run: nothing is changed).",
                  "Copied to ~/.skillpm (~/.servicepm keeps its files",
                  "  database        ~/.servicepm/pm.db",
                  "  secrets.json    ", "(keeps its mode 0600)",
                  "Linked:\n  ~/.skillpm/app -> %s (the installed app, as "
                  "~/.servicepm/app)" % ROOT,
                  "Rewritten in the copy only (paths into ~/.servicepm "
                  "become ~/.skillpm):",
                  "    events.data", "workers/demo/t1.json",
                  "Left in ~/.servicepm, not copied:",
                  "  migrated.json   the marker of the earlier move",
                  "  serve.json      the board server's state",
                  "  app             the installed app's link",
                  "To undo: `pm home migrate --rollback`",
                  "Every check passed. Run `pm home migrate` to do it."):
            self.assertIn(s, out)
        self.assertEqual(tree(self.user), before)
        self.assertFalse(os.path.exists(self.new))
        j = json.loads(self.pm("home", "migrate", "--dry-run",
                               "--json").stdout)
        self.assertEqual((j["from"], j["to"], j["link"]["action"]),
                         (self.svc, self.new, "make"))
        self.assertNotIn("migrated.json", [c["name"] for c in j["copy"]])

    def test_migrate_status_and_rollback(self):
        svc_db = self.servicepm_state(app=ROOT)
        claude_db = os.path.join(self.claude, "pm.db")
        before, claude_before = rows(svc_db), rows(claude_db)
        before_tree, claude_tree = tree(self.svc), tree(self.claude)
        mode = os.stat(os.path.join(self.svc, "secrets.json")).st_mode
        with open(os.path.join(self.svc, "prefs-extra.json"), "w") as f:
            json.dump({"log": self.svc + "/workers/demo/t1.log"}, f)
        before_tree = tree(self.svc)
        p = self.pm("home", "migrate")
        self.assertIn("Done: pm now uses ~/.skillpm/pm.db.", p.stdout)
        self.assertNotIn("sk-test", p.stdout + p.stderr)
        new_db = os.path.join(self.new, "pm.db")
        # The new home: its own marker (from ~/.servicepm), the copy
        # verified, paths rewritten, the app link made, secrets with mode.
        marker = home.read_json(os.path.join(self.new, home.MARKER))
        self.assertEqual(marker["from"], self.svc)
        self.assertEqual(rows(new_db)["tables"]["tasks"],
                         before["tables"]["tasks"])
        self.assertEqual(os.readlink(os.path.join(self.new, "app")), ROOT)
        self.assertFalse(os.path.exists(os.path.join(self.new, home.JOURNAL)))
        self.assertEqual(
            os.stat(os.path.join(self.new, "secrets.json")).st_mode, mode)
        self.assertEqual(secrets_store.FileBackend(
            os.path.join(self.new, "secrets.json")).get_key("m1"),
            "sk-test-not-a-real-key-123456")
        conn = sqlite3.connect(new_db)
        data = [json.loads(r[0]) for r in conn.execute(
            "SELECT data FROM events WHERE kind = 'run_start'")]
        conn.close()
        self.assertEqual(data[0]["transcript"],
                         self.new + "/workers/demo/t1.log")
        with open(os.path.join(self.new, "workers/demo/t1.json")) as f:
            self.assertEqual(json.load(f)["transcript"],
                             self.new + "/workers/demo/t1.log")
        with open(os.path.join(self.new, "prefs-extra.json")) as f:
            self.assertEqual(json.load(f)["log"],
                             self.new + "/workers/demo/t1.log")
        # The old homes: every file as it was (plus the pointer), rows the
        # same, both frozen.
        after = tree(self.svc)
        self.assertEqual(set(after) - set(before_tree), {home.POINTER})
        for k, v in before_tree.items():
            self.assertEqual(after[k], v, k)
        self.assertEqual(rows(svc_db), before)
        self.assertTrue(hm.frozen(svc_db))
        self.assertEqual(tree(self.claude), claude_tree)
        self.assertEqual(rows(claude_db), claude_before)
        c = sqlite3.connect(svc_db)
        with self.assertRaises(sqlite3.DatabaseError) as cm:
            c.execute("UPDATE tasks SET title = 'x'")
        c.close()
        self.assertIn("SkillPM moved this database to %s" % new_db,
                      str(cm.exception))
        out = self.pm("home", "status").stdout
        self.assertIn("Data: ~/.skillpm (the SkillPM home; moved here by "
                      "pm home migrate)", out)
        self.assertIn("Install: ~/.skillpm/app -> %s" % ROOT, out)
        # Roll back: the ServicePM home as it was, the oldest still frozen.
        p = self.pm("home", "migrate", "--rollback")
        self.assertIn("Rolled back: pm uses ~/.servicepm again.", p.stdout)
        self.assertIn("~/.skillpm/app is kept", p.stdout)
        self.assertEqual(tree(self.svc), before_tree)
        self.assertEqual(rows(svc_db), before)
        self.assertFalse(hm.frozen(svc_db))
        self.assertTrue(hm.frozen(claude_db))
        self.assertEqual(self.status()["state"], "old")
        self.pm("-p", "demo", "task", "add", "t9", "After rollback")
        self.assertEqual(rows(svc_db)["tables"]["tasks"][0], 3)
        # ...and the move again (the app link left by the rollback is fine).
        self.pm("home", "migrate")
        self.assertEqual(rows(new_db)["tables"]["tasks"][0], 3)

    def test_refuses_while_a_board_or_worker_runs(self):
        self.servicepm_state()
        rec = serve_presence.hold(self.svc, {"url": "http://127.0.0.1:1/"})
        self.addCleanup(serve_presence.release, rec)
        p = self.pm("home", "migrate", rc=2)
        self.assertIn("pm serve is running (pid %d" % os.getpid(), p.stderr)
        serve_presence.release(rec)
        with open(os.path.join(self.svc, "serve.json"), "w") as f:
            json.dump({"pid": os.getpid()}, f)
        p = self.pm("home", "migrate", rc=2)
        self.assertIn("pm serve is running", p.stderr)
        self.assertFalse(os.path.exists(self.new))
        self.assertFalse(os.path.exists(os.path.join(self.svc,
                                                     home.POINTER)))
        self.assertFalse(hm.frozen(os.path.join(self.svc, "pm.db")))


class _ServicePMFaults(ThreeHomesCase):
    """Killed right after each step of a move from ~/.servicepm, then
    resumed or rolled back (as tests/test_home.py's from ~/.claude/pm)."""

    def check_step(self, step, then):
        svc_db = self.servicepm_state(app=ROOT)
        claude_db = os.path.join(self.claude, "pm.db")
        before, before_tree = rows(svc_db), tree(self.svc)
        claude_before = rows(claude_db)
        p = self.pm("home", "migrate", rc=137, env=dict(
            self.env, PM_HOME_MIGRATE_FAULT=step + ":kill"))
        self.assertEqual(rows(svc_db), before, step)
        self.assertEqual(rows(claude_db), claude_before, step)
        state = hm.status(self.env)["state"]
        if step == "lock":
            self.assertEqual(state, "old")
        elif step in ("marker", "done"):
            self.assertEqual(home.resolve(self.env).home, self.new)
        else:
            self.assertEqual(state, "migrating", step)
            p = self.pm("-p", "demo", "task", "add", "x", "X", rc=2)
            self.assertIn("has started and not finished", p.stderr)
            # Each database, named with PM_DB, refuses too.
            for d in (svc_db, os.path.join(self.new, "pm.db")):
                if os.path.exists(d):
                    self.pm("-p", "demo", "status", rc=2,
                            env=dict(self.env, PM_DB=d))
        if then == "resume":
            if step == "done":
                self.pm("home", "migrate", rc=2)
            else:
                self.pm("home", "migrate")
            self.assertEqual(hm.status(self.env)["state"], "migrated", step)
            self.assertTrue(hm.frozen(svc_db))
            self.pm("-p", "demo", "task", "add", "y", "Y")
            self.assertEqual(rows(os.path.join(self.new, "pm.db"))
                             ["tables"]["tasks"][0], 3)
        else:
            if step == "lock":
                self.pm("home", "migrate", "--rollback", rc=2)
                return
            self.pm("home", "migrate", "--rollback")
            self.assertEqual(tree(self.svc), before_tree, step)
            self.assertFalse(hm.frozen(svc_db))
            self.assertTrue(hm.frozen(claude_db))
            self.assertEqual(hm.status(self.env)["state"], "old")
            self.pm("-p", "demo", "task", "add", "y", "Y")
            self.assertEqual(rows(svc_db)["tables"]["tasks"][0], 3)

    def run_steps(self, steps, then):
        import shutil
        for step in steps:
            with self.subTest(step=step):
                for p in (self.claude, self.svc, self.new):
                    if os.path.exists(p):
                        shutil.rmtree(p)
                self.check_step(step, then)


class ServicePMFaultResumeTest(_ServicePMFaults):
    def test_kill_after_each_step_then_resume(self):
        self.run_steps(hm.STEPS, "resume")


class ServicePMFaultRollbackTest(_ServicePMFaults):
    def test_kill_after_each_step_then_rollback(self):
        self.run_steps(hm.STEPS[:8], "rollback")


# ---------------------------------------------------------------- guard

PROBE = ("import json, sys; from pmtool import install_guard as g; "
         "print(json.dumps({p: g.problem(p) for p in sys.argv[1:]}))")


class GuardAcrossTheMoveTest(ThreeHomesCase):
    """The installed checkout (``ROOT``, which ``~/.servicepm/app`` and
    later ``~/.skillpm/app`` name) keeps opening the real databases; a copy
    of ``pmtool`` (a worktree) is refused for each of the three homes, at
    every point of the move."""

    def setUp(self):
        super().setUp()
        self.copy = tig._copy_of_pmtool()
        self.dbs = [os.path.join(h, "pm.db")
                    for h in (self.new, self.svc, self.claude)]

    def probe(self, code):
        env = {k: v for k, v in self.env.items()}
        env.update(PYTHONPATH=code, PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, "-c", PROBE] + self.dbs,
                           cwd=self.tmp, env=env, capture_output=True,
                           text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def assert_guarded(self, when):
        mine = self.probe(ROOT)
        self.assertEqual(mine, {d: None for d in self.dbs}, when)
        other = self.probe(self.copy)
        for d in self.dbs:
            self.assertIn("refusing to open your real pm database",
                          other[d] or "", (when, d))

    def test_before_during_and_after(self):
        self.servicepm_state(app=ROOT)
        self.assert_guarded("before: only ~/.servicepm/app")
        p = subprocess.run([sys.executable, "-m", "pmtool", "-p", "demo",
                            "status"], cwd=self.tmp, env=dict(
                                self.env, PYTHONPATH=self.copy),
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("refusing to open your real pm database", p.stderr)
        for step in ("journal", "copy_db", "copy_files", "freeze"):
            with self.subTest(step=step):
                self.pm("home", "migrate", rc=137, env=dict(
                    self.env, PM_HOME_MIGRATE_FAULT=step + ":kill"))
                self.assert_guarded("killed after " + step)
                # The installed pm is refused by the migration, never by
                # the guard: it is never locked out of its own data.
                p = self.pm("-p", "demo", "status", rc=2)
                self.assertIn("has started and not finished", p.stderr)
                self.assertNotIn("installed app", p.stderr)
                self.pm("home", "migrate", "--rollback")
        self.pm("home", "migrate")
        self.assert_guarded("after, ~/.skillpm/app made by the migration")
        self.pm("-p", "demo", "status")
        # install.sh run again: ~/.skillpm/app stays the newest link; with
        # the old one removed (an --uninstall leftover cleanup), the same.
        os.unlink(os.path.join(self.svc, "app"))
        self.assert_guarded("after, only ~/.skillpm/app")
        self.pm("home", "migrate", "--rollback")
        self.assert_guarded("after a rollback (~/.skillpm/app kept)")
        self.pm("-p", "demo", "status")

    def test_pm_home_set_to_any_home_counts(self):
        self.servicepm_state(app=ROOT)
        for h in (self.new, self.svc, self.claude):
            env = dict(self.env, PYTHONPATH=self.copy, PM_HOME=h,
                       PYTHONDONTWRITEBYTECODE="1")
            r = subprocess.run(
                [sys.executable, "-c", "from pmtool import db; db.connect()"],
                cwd=self.tmp, env=env, capture_output=True, text=True,
                timeout=120)
            self.assertIn("refusing to open your real pm database",
                          r.stderr, h)
        self.assertFalse(os.path.exists(self.new))

    def test_newest_link_decides(self):
        """``~/.skillpm/app`` names the installed checkout even when an
        older ``~/.servicepm/app`` names another one."""
        self.servicepm_state(app=self.copy)
        os.makedirs(self.new)
        os.symlink(ROOT, os.path.join(self.new, "app"))
        self.assert_guarded("newest link names ROOT")
        self.assertEqual(home.app_link(self.env),
                         os.path.join(self.new, "app"))


# ---------------------------------------------------------------- server

class SelfRestartWaitsTest(ThreeHomesCase):
    def test_no_hand_over_into_a_moving_home(self):
        svc_db = self.servicepm_state()
        self.assertIsNone(serve_handover.home_unsettled(svc_db))
        home.write_json_atomic(os.path.join(self.svc, home.POINTER), {
            "state": "migrating", "to": self.new, "from_db": svc_db})
        why = serve_handover.home_unsettled(svc_db)
        self.assertIn("pm home migrate is moving or has moved", why)

        class Srv:
            build, db_path, handing_over = "old-build", svc_db, False

            def writes_in_flight(self):
                return False

        w = serve_handover.Watcher.__new__(serve_handover.Watcher)
        w.srv, w.gitdir, w.lock = Srv(), None, __import__(
            "threading").Lock()
        w.disk = mock.Mock(get=lambda: "new-build")
        w.candidate = w.waiting = w.error = w.failed_build = None
        w.restarting, w.attempts, w.urgent = False, 0, False
        with mock.patch.object(serve_handover.checkout_lock, "unsettled",
                               return_value=None), \
                mock.patch.object(w, "handover") as ho:
            self.assertFalse(w.tick(urgent=True))
        ho.assert_not_called()
        self.assertEqual(w.waiting, why)


if __name__ == "__main__":
    unittest.main()
