"""QA Sprint 15 (qa-s15-standalone): Sprint 17's standalone ServicePM on
main, adversarially, CLI only (standalone-home, host-presence-pm-role,
task-model-routing, standalone-docs, leftovers-s17-product and the
standalone items of leftovers-s17-tests / leftovers-s17-5).

1. ``pm home status`` / ``pm home migrate`` (``--dry-run``, real,
   ``--rollback``) on temp homes: SIGKILL at every step (and inside the
   atomic JSON writes and the file copy), writers and ``pm serve`` racing
   a migration, two migrations at once; after each: never two databases
   pm can write, no lost row, every other pm command refuses while a
   migration is unfinished.
2. ``install.sh`` for no flag, each host flag and combinations,
   ``--uninstall``, bad HOMEs, with a temp HOME and stub mkdir/ln/mv/rm
   first in PATH (kb conv-test-installers-with-stubs); nothing outside the
   temp root changes; the real home's install folders are lstat-ed before
   and after (read only).
3. The PM role: ``pm pm claim|status|release|set``, the preferred host,
   the one-hour idle rule, PM-only commands refused for other sessions,
   sub-agents (``PM_PARENT_SESSION``) with worker rights only, attempts to
   gain PM-only commands through environment variables, ``pm prefs set
   hosts.*|launch.*`` as an agent.
4. Model routing: ``tasks.model``/``size``, ``pm route`` for every host,
   rules add/update/remove/move (refused for non-PM), removed and turned
   off models, ``pm run start`` recording ``routed_model``/``routed_by``.

Every pm runs as ``bin/pm`` with a temp HOME (and a temp PM_DB/PM_HOME
except where ``pm home`` needs them unset), ``PM_SECRETS=file``, every
host variable removed first; scripts/qa/s15_standalone_lib.py refuses any
environment reaching the real home or data. Open bugs are expectedFailure
naming the bug slug.

Run: python3 -m unittest discover -s tests/qa -t . -p test_standalone_s15.py
Report: docs/qa/sprint-15/standalone.md.
"""

import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s15_standalone_lib as lib  # noqa: E402

P = lib.PROJECT
STEPS = ("lock", "journal", "copy_db", "verify", "copy_files", "rewrite",
         "place_db", "freeze", "marker", "done")
REFUSE = "migration"          # in every unfinished-migration refusal


def seeded_box(test):
    b = lib.clone_seeded()
    test.addCleanup(b.cleanup)
    return b


def old_db(b):
    return os.path.join(b.old, "pm.db")


def new_db(b):
    return os.path.join(b.new, "pm.db")


# =================================================================== 1. home

class HomeCase(unittest.TestCase):
    def assert_refused_unfinished(self, b, label=""):
        code, out, err = b.run(["-p", P, "task", "list"])
        self.assertEqual(code, 2, "%s: pm task list ran during an unfinished"
                                  " migration:\n%s%s" % (label, out, err))
        self.assertIn(REFUSE, err, label)

    def assert_one_writable(self, b, label=""):
        """Never two databases pm can write: with a marker the old one is
        frozen; without a journal or marker, pm uses one database and the
        other is frozen or absent; with an unfinished journal pm refuses
        both (assert_refused_unfinished)."""
        j, m = b.journal(), b.marker()
        po, pn = lib.write_probe(old_db(b)), lib.write_probe(new_db(b))
        if m is not None:
            self.assertEqual(po, "frozen", "%s: marker, old DB %s" % (label,
                                                                    po))
            self.assertEqual(pn, "ok", label)
        elif j is not None:
            self.assert_refused_unfinished(b, label)
        else:
            self.assertFalse(po == "ok" and pn == "ok",
                             "%s: two writable databases, no journal" % label)
            code, out, err = b.run(["-p", P, "task", "list"])
            self.assertEqual(code, 0, "%s: %s%s" % (label, out, err))

    def assert_migrated(self, b, before, label=""):
        self.assertIsNotNone(b.marker(), label)
        self.assertIsNone(b.journal(), label)
        self.assertEqual((b.pointer() or {}).get("state"), "done", label)
        self.assertEqual(lib.write_probe(old_db(b)), "frozen", label)
        after = lib.counts(new_db(b))
        want = dict(before, events=before["events"] + 1)
        diff = {k: (want.get(k), after.get(k)) for k in set(want) | set(after)
                if want.get(k) != after.get(k)}
        self.assertEqual(diff, {}, "%s: rows differ (want, got)" % label)
        self.assertEqual(lib.slugs(new_db(b)), lib.slugs(old_db(b)), label)
        st = b.status()
        self.assertEqual(st["state"], "migrated", label)
        self.assertEqual(b.run(["-p", P, "task", "list"])[0], 0, label)

    def assert_rolled_back(self, b, before, label=""):
        self.assertIsNone(b.journal(), label)
        self.assertIsNone(b.marker(), label)
        self.assertIsNone(b.pointer(), label)
        self.assertEqual(lib.write_probe(old_db(b)), "ok", label)
        self.assertEqual(lib.counts(old_db(b)), before, label)
        self.assertEqual(b.status()["state"], "old", label)
        self.assertFalse(os.path.exists(new_db(b)), label)
        b.pm("-p", P, "task", "add", "after-rb", "After rollback")
        self.assertIn("after-rb", lib.slugs(old_db(b)), label)


class HomeStatusDryRun(HomeCase):
    def test_status_states(self):
        b = lib.Box()
        self.addCleanup(b.cleanup)
        self.assertEqual(b.status()["state"], "fresh")
        self.assertEqual(b.j("home", "status", mode="temp")["state"],
                         "override")
        b.seed_old()
        st = b.status()
        self.assertEqual((st["state"], st["source"], st["migration_available"]),
                         ("old", "old", True))
        b.pm("home", "migrate")
        st = b.status()
        self.assertEqual((st["state"], st["source"]), ("migrated", "new"))
        self.assertEqual(st["db"], new_db(b))

    def test_dry_run_changes_nothing(self):
        b = seeded_box(self)
        before = b.tree(b.user)
        dbb = lib.counts(old_db(b))
        out = b.j("home", "migrate", "--dry-run")
        self.assertTrue(out["dry_run"])
        self.assertEqual(out["problems"], [])
        self.assertEqual(b.tree(b.user), before)
        self.assertEqual(lib.counts(old_db(b)), dbb)
        self.assertEqual(lib.write_probe(old_db(b)), "ok")

    def test_dry_run_with_problems_exits_1_and_writes_nothing(self):
        b = seeded_box(self)
        os.makedirs(b.new)
        with open(os.path.join(b.new, "something.txt"), "w") as f:
            f.write("x")
        before = b.tree(b.user)
        code, out, err = b.run(["--json", "home", "migrate", "--dry-run"])
        self.assertEqual(code, 1, out + err)
        self.assertTrue(json.loads(out)["problems"])
        self.assertEqual(b.tree(b.user), before)
        code, out, err = b.run(["home", "migrate"])
        self.assertEqual(code, 2)
        self.assertEqual(b.tree(b.user), before)

    def test_migrate_refuses_pm_db_or_pm_home(self):
        b = seeded_box(self)
        before = b.tree(b.user)
        for extra in ({"PM_DB": os.path.join(b.t, "x.db")},
                      {"PM_HOME": b.t}):
            code, out, err = b.run(["home", "migrate"], extra=extra)
            self.assertEqual(code, 2, (extra, out, err))
            self.assertIn("unset", err)
        self.assertEqual(b.tree(b.user), before)

    def test_bad_destinations_refused(self):
        b = seeded_box(self)
        before = b.tree(b.user)
        for to in (os.path.join(b.old, "inside"), b.old,
                   os.path.dirname(b.old),
                   os.path.join(b.user, "Dropbox", "pm"),
                   os.path.join(b.user, "Library", "Mobile Documents",
                                "com~apple~CloudDocs", "pm")):
            code, out, err = b.run(["home", "migrate", "--to", to])
            self.assertEqual(code, 2, (to, out, err))
            self.assertEqual(b.tree(b.user), before, to)
        self.assertEqual(lib.write_probe(old_db(b)), "ok")

    def test_nothing_to_migrate(self):
        b = lib.Box()
        self.addCleanup(b.cleanup)
        code, out, err = b.run(["home", "migrate"])
        self.assertEqual(code, 2)
        self.assertIn("nothing to migrate", err)
        code, out, err = b.run(["home", "migrate", "--rollback"])
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(b.new))


class HomeMigrateReal(HomeCase):
    def test_full_migration(self):
        b = lib.Box()
        self.addCleanup(b.cleanup)
        b.seed_old(files=20)
        before = lib.counts(old_db(b))
        old_tree = {k: v for k, v in b.tree(b.old).items()}
        b.pm("home", "migrate")
        self.assert_migrated(b, before)
        # the old home keeps every file; only moved.json is added
        after_old = b.tree(b.old)
        self.assertEqual(set(after_old) - set(old_tree), {"moved.json"})
        # the state file's path into the old home is rewritten in the copy
        st = b.jfile(b.new, "workers", P, "t0.json")
        self.assertTrue(st["log"].startswith(b.new), st)
        # PM_DB naming the old file is refused (moved)
        code, out, err = b.run(["-p", P, "task", "add", "x", "X"],
                               extra={"PM_DB": old_db(b), "PM_HOME": b.old})
        self.assertEqual(code, 2)
        self.assertIn("moved", err)
        # a write straight to the old file is aborted by the triggers
        self.assertEqual(lib.write_probe(old_db(b)), "frozen")
        # again: nothing to migrate
        code, out, err = b.run(["home", "migrate"])
        self.assertEqual(code, 2)
        self.assertIn("nothing to migrate", err)

    def test_rollback_then_migrate_again(self):
        b = seeded_box(self)
        before = lib.counts(old_db(b))
        b.pm("home", "migrate")
        b.pm("home", "migrate", "--rollback")
        self.assertTrue([n for n in os.listdir(b.new)
                         if n.startswith("rolled-back-")])
        self.assert_rolled_back(b, before)
        before = lib.counts(old_db(b))
        b.pm("home", "migrate")
        self.assert_migrated(b, before)

    def test_rollback_refused_after_a_write(self):
        b = seeded_box(self)
        b.pm("home", "migrate")
        b.pm("-p", P, "task", "add", "new-one", "Written after")
        code, out, err = b.run(["home", "migrate", "--rollback"])
        self.assertEqual(code, 2, out + err)
        self.assertIn("events written after", err)
        self.assertIn("new-one", lib.slugs(new_db(b)))
        self.assertIsNotNone(b.marker())
        self.assertEqual(lib.write_probe(old_db(b)), "frozen")

    def test_rollback_keeps_writes_without_events(self):
        """qa-bug-rollback-drops-non-event-writes, fixed in fix-s15-home
        with a rule (docs/storage.md,
        "Moving to the ServicePM home"): a rollback refuses over any write
        in the new database since the migration, also one that logs no
        event, except host session heartbeats (host_sessions, liveness
        only), which it drops and says so."""
        b = seeded_box(self)
        b.pm("home", "migrate")
        before = lib.counts(new_db(b))
        b.pm("-p", P, "status", extra=lib.codex(lib.sid("hb")))
        after = lib.counts(new_db(b))
        self.assertEqual(after["host_sessions"],
                         before["host_sessions"] + 1)
        # A write without an event outside the heartbeats: refused.
        first = "SELECT MIN(rowid) FROM tasks"
        notes = lib.rows(new_db(b), "SELECT notes FROM tasks WHERE rowid ="
                         " (%s)" % first)[0]["notes"]
        conn = sqlite3.connect(new_db(b))
        with conn:
            conn.execute("UPDATE tasks SET notes = 'no event' WHERE rowid ="
                         " (%s)" % first)
        conn.close()
        code, out, err = b.run(["home", "migrate", "--rollback"])
        self.assertEqual(code, 2, "rollback went ahead over a write")
        self.assertIn("tasks", err)
        self.assertIsNotNone(b.marker())
        self.assertEqual(lib.write_probe(old_db(b)), "frozen")
        # Only the heartbeat left: rolled back, and the message says so.
        conn = sqlite3.connect(new_db(b))
        with conn:
            conn.execute("UPDATE tasks SET notes = ? WHERE rowid = (%s)"
                         % first, (notes,))
        conn.close()
        code, out, err = b.run(["home", "migrate", "--rollback"])
        self.assertEqual(code, 0, out + err)
        self.assertIn("host_sessions", out)
        self.assertIn("liveness only", out)
        self.assertEqual(lib.counts(old_db(b))["host_sessions"],
                         before["host_sessions"])

    def test_dest_override_to(self):
        b = seeded_box(self)
        before = lib.counts(old_db(b))
        dest = os.path.join(b.user, "elsewhere", "pmdata")
        b.pm("home", "migrate", "--to", dest)
        st = b.status()
        self.assertEqual((st["state"], st["source"]), ("migrated",
                                                        "pointer"))
        self.assertEqual(st["db"], os.path.join(dest, "pm.db"))
        after = lib.counts(os.path.join(dest, "pm.db"))
        self.assertEqual(after["tasks"], before["tasks"])
        self.assertEqual(lib.write_probe(old_db(b)), "frozen")
        b.pm("home", "migrate", "--rollback")
        self.assertEqual(lib.counts(old_db(b)), before)


class HomeKills(HomeCase):
    """SIGKILL (the process kills itself with signal 9:
    scripts/qa/s15_migrate_kill.py) right after each step, then resume or
    roll back."""

    def _killed(self, kill, then):
        b = seeded_box(self)
        before = lib.counts(old_db(b))
        code, out, err = b.kill_run(["home", "migrate"], kill)
        self.assertEqual(code, -9, "%s: not killed: %s%s" % (kill, out, err))
        self.assert_one_writable(b, kill)
        if b.journal() is not None and b.marker() is None:
            st = b.status()
            self.assertEqual(st["state"], "migrating", kill)
            # pm home status still answers; every other command refuses
            for argv in (["-p", P, "task", "add", "k", "K"],
                         ["-p", P, "status"], ["serve", "--port", "0"],
                         ["-p", P, "prefs", "set", "a.b", "1"]):
                code, o, e = b.run(argv, timeout=30)
                self.assertEqual(code, 2, (kill, argv, o, e))
                self.assertIn(REFUSE, e, (kill, argv))
        if then == "resume":
            code, out, err = b.run(["home", "migrate"])
            if kill == "step:done":
                self.assertEqual(code, 2)
                self.assertIn("nothing to migrate", err)
            else:
                self.assertEqual(code, 0, "%s: resume: %s%s" % (kill, out,
                                                               err))
            self.assert_migrated(b, before, kill)
        else:
            code, out, err = b.run(["home", "migrate", "--rollback"])
            if kill == "step:lock":
                self.assertEqual(code, 2, err)  # nothing started
                self.assertEqual(lib.counts(old_db(b)), before)
                return
            self.assertEqual(code, 0, "%s: rollback: %s%s" % (kill, out, err))
            self.assert_rolled_back(b, before, kill)

    def test_kill_after_each_step_then_resume(self):
        for s in STEPS:
            with self.subTest(step=s):
                self._killed("step:" + s, "resume")

    def test_kill_after_each_step_then_rollback(self):
        for s in STEPS:
            with self.subTest(step=s):
                self._killed("step:" + s, "rollback")

    def test_kill_inside_atomic_writes(self):
        for spec in ("atomic:moved.json:1", "atomic:migrated.json:1",
                     "atomic:moved.json:2", "atomic:migration.json:3"):
            for then in ("resume", "rollback"):
                with self.subTest(spec=spec, then=then):
                    self._killed(spec, then)

    def test_kill_inside_first_journal_write_then_rerun(self):
        # qa-bug-killed-migrate-journal-tmp-blocks-rerun, fixed in
        # fix-s15-home.
        b = seeded_box(self)
        before = lib.counts(old_db(b))
        code, out, err = b.kill_run(["home", "migrate"],
                                    "atomic:migration.json:1")
        self.assertEqual(code, -9)
        self.assert_one_writable(b, "first journal write")
        self.assertEqual(b.status()["state"], "old")
        code, out, err = b.run(["home", "migrate"])
        self.assertEqual(code, 0, "re-run refused: %s" % err)
        self.assert_migrated(b, before)

    def test_kill_mid_file_copy(self):
        b = lib.Box()
        self.addCleanup(b.cleanup)
        b.seed_old(files=60)
        before = lib.counts(old_db(b))
        code, out, err = b.kill_run(["home", "migrate"], "copy2:25")
        self.assertEqual(code, -9, out + err)
        self.assert_refused_unfinished(b, "copy2:25")
        b.pm("home", "migrate")
        self.assert_migrated(b, before)
        old_t = {k: v for k, v in b.tree(b.old).items()
                 if k.startswith(("squads", "workers")) and
                 not k.endswith("t0.json")}
        new_t = {k: v for k, v in b.tree(b.new).items()
                 if k.startswith(("squads", "workers")) and
                 not k.endswith("t0.json")}
        self.assertEqual(old_t, new_t)

    def test_kill_during_rollback(self):
        for when in ("rb_moved", "rb_unfrozen"):
            for finished in (True, False):
                with self.subTest(when=when, finished=finished):
                    b = seeded_box(self)
                    before = lib.counts(old_db(b))
                    if finished:
                        b.pm("home", "migrate")
                    else:
                        b.kill_run(["home", "migrate"], "step:freeze")
                    code, _, _ = b.kill_run(["home", "migrate",
                                             "--rollback"], "step:" + when)
                    self.assertEqual(code, -9)
                    self.assert_one_writable(b, when)
                    self.assertEqual(b.status()["state"], "migrating")
                    b.pm("home", "migrate", "--rollback")
                    self.assert_rolled_back(b, before, when)

    def test_random_external_sigkill(self):
        """Kill ``pm home migrate`` from outside at spread-out moments of a
        migration of 1,200 files, then resume (even) or roll back (odd)."""
        b = lib.Box()
        self.addCleanup(b.cleanup)
        # 400 files migrated in 0.198 s on main e670be5 (the 0.2 s floor
        # below failed): three times as many keep the kill window wide.
        b.seed_old(files=1200, big=3)
        t0 = time.time()
        probe = lib.Box()
        self.addCleanup(probe.cleanup)
        import shutil
        shutil.copytree(b.user, probe.user, dirs_exist_ok=True,
                        symlinks=True)
        probe.pm("home", "migrate")
        total = time.time() - t0
        self.assertGreater(total, 0.2)
        for i, frac in enumerate((0.15, 0.3, 0.45, 0.6, 0.75, 0.9)):
            with self.subTest(frac=frac):
                c = lib.Box()
                self.addCleanup(c.cleanup)
                shutil.copytree(b.user, c.user, dirs_exist_ok=True,
                                symlinks=True)
                before = lib.counts(old_db(c))
                p = c.popen(["home", "migrate"])
                time.sleep(total * frac)
                lib.sigkill(p)
                self.assert_one_writable(c, "kill at %.0f%%" % (frac * 100))
                if i % 2 == 0 or c.journal() is None:
                    code, out, err = c.run(["home", "migrate"])
                    if c.marker() is None:
                        self.fail("resume failed: %s" % err)
                    self.assert_migrated(c, before, "frac %s" % frac)
                else:
                    c.pm("home", "migrate", "--rollback")
                    self.assert_rolled_back(c, before, "frac %s" % frac)


class HomeRaces(HomeCase):
    def _writers(self, b, stop, n=3):
        results = []
        lock = threading.Lock()

        def loop(w):
            i = 0
            while not stop.is_set() or i < 3:
                slug = "w%d-%d" % (w, i)
                code, out, err = b.run(["-p", P, "task", "add", slug, slug],
                                       timeout=60)
                with lock:
                    results.append((slug, code, err.strip()[-1000:]))
                i += 1
                if stop.is_set() and i >= 3:
                    break
        ts = [threading.Thread(target=loop, args=(w,)) for w in range(n)]
        for t in ts:
            t.start()
        return ts, results

    def test_writers_race_a_real_migration(self):
        b = lib.Box()
        self.addCleanup(b.cleanup)
        b.seed_old(files=200)
        stop = threading.Event()
        ts, results = self._writers(b, stop)
        time.sleep(0.8)
        mig = None
        for _ in range(10):  # a writer may hold the lock: try again
            code, out, err = b.run(["home", "migrate"])
            if code == 0:
                mig = out
                break
            time.sleep(0.3)
        time.sleep(0.8)
        stop.set()
        for t in ts:
            t.join(timeout=120)
        self.assertIsNotNone(mig, "migration never got the lock: %s" % err)
        ok = {s for s, c, _ in results if c == 0}
        failed = [(s, c, e) for s, c, e in results if c != 0]
        final = lib.slugs(new_db(b))
        self.assertEqual(ok - final, set(), "writes reported done but lost")
        self.assertEqual(lib.slugs(old_db(b)) - final, set(),
                         "a write landed only in the old database")
        for s, c, e in failed:
            self.assertEqual(c, 2, (s, e))
            self.assertTrue(REFUSE in e or "moved" in e or "locked" in e,
                            (s, e))
        self.assert_one_writable(b, "after race")
        self.assertTrue(ok)

    def test_held_migration_refuses_everyone(self):
        """A migration held after copy_db: writers, pm serve, a second
        migrate and a rollback all refuse; once it ends, every write that
        reported success is in the new database."""
        b = seeded_box(self)
        before = lib.counts(old_db(b))
        ready = os.path.join(b.tmp, "ready")
        p = b.popen(["home", "migrate"], script=lib.KILLER,
                    extra={"QA_S15_KILL": "hold:copy_db:6",
                           "QA_S15_READY": ready})
        self.assertTrue(lib.wait_for(lambda: os.path.exists(ready), 30))
        for argv in (["-p", P, "task", "add", "h", "H"],
                     ["-p", P, "status"], ["home", "migrate"],
                     ["home", "migrate", "--rollback"]):
            code, out, err = b.run(argv, timeout=30)
            self.assertEqual(code, 2, (argv, out, err))
        s = b.popen(["serve", "--port", "0"])
        try:
            s.wait(timeout=20)
        except subprocess.TimeoutExpired:
            lib.sigkill(s)
            self.fail("pm serve started during a migration")
        self.assertNotEqual(s.returncode, 0)
        self.assertIn(REFUSE, s.stderr.read())
        out, err = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, err)
        self.assert_migrated(b, before)

    def test_detached_serve_blocks_migration(self):
        b = seeded_box(self)
        out = b.pm("serve", "--ensure", "--port", "0")
        st = b.jfile(b.old, "serve.json")
        self.assertTrue(st and st.get("pid"), out)
        self.addCleanup(lambda: b.run(["serve", "--stop"]))
        self.assertNotEqual(st.get("port"), 8765)
        code, out, err = b.run(["home", "migrate"])
        self.assertEqual(code, 2, out + err)
        self.assertIn("pm serve is running", err)
        self.assertIsNone(b.journal())
        self.assertEqual(lib.write_probe(old_db(b)), "ok")
        b.pm("serve", "--stop")
        before = lib.counts(old_db(b))
        b.pm("home", "migrate")
        self.assert_migrated(b, before)

    def test_foreground_serve_blocks_migration(self):
        """``pm serve`` in a terminal (no --ensure) writes no serve.json;
        the migration's check missed it and went ahead under the board
        (qa-bug-migrate-misses-foreground-pm-serve, fixed in fix-s15-home:
        pmtool/serve_presence.py)."""
        b = seeded_box(self)
        s = b.popen(["serve", "--port", "0"])
        line = s.stdout.readline()
        self.assertIn("http://127.0.0.1:", line)
        self.assertNotIn(":8765", line)
        code, out, err = b.run(["home", "migrate"])
        alive = s.poll() is None
        lib.sigkill(s)
        self.assertTrue(alive)
        self.assertEqual(code, 2, "migrated under a running pm serve")
        self.assertIn("pm serve is running", err)

    def test_two_migrations_at_once(self):
        for _ in range(3):
            b = seeded_box(self)
            before = lib.counts(old_db(b))
            ps = [b.popen(["home", "migrate"]) for _ in range(2)]
            codes, outs = [], []
            for p in ps:
                out, err = p.communicate(timeout=120)
                codes.append(p.returncode)
                outs.append(out + err)
            if codes == [0, 0] and all("Done: pm now uses" in o
                                       for o in outs):
                # Both ran the whole migration, one after the other: the
                # second passed its checks before the first began and took
                # the lock after it ended. That is BUG_REDO, pinned
                # deterministically by test_migrate_checked_before_another_
                # ran_refuses_after_it (qa-s18-tidy); drop this branch when
                # it is fixed.
                continue
            self.assertEqual(sorted(codes), [0, 2], codes)
            self.assert_migrated(b, before)

    @unittest.expectedFailure  # qa-bug-migrate-after-preflight-redoes-migration
    def test_migrate_checked_before_another_ran_refuses_after_it(self):
        """A ``pm home migrate`` that passed its checks before another one
        began, and gets the migration lock only after that one finished,
        must refuse (the data has moved) instead of copying the frozen old
        database over the new one: a task written in between survives
        (qa-s18-tidy; seen as [0, 0] in test_two_migrations_at_once)."""
        b = seeded_box(self)
        before = lib.counts(old_db(b))
        ready = os.path.join(b.tmp, "ready")
        go = os.path.join(b.tmp, "go")
        p = b.popen(["home", "migrate"], script=lib.KILLER,
                    extra={"QA_S15_KILL": "gate:60", "QA_S15_READY": ready,
                           "QA_S15_GO": go})
        self.assertTrue(lib.wait_for(lambda: os.path.exists(ready), 30))
        b.pm("home", "migrate")
        self.assert_migrated(b, before)
        b.pm("-p", P, "task", "add", "after-move", "Written after the move")
        after = lib.counts(new_db(b))
        with open(go, "w"):
            pass
        out, err = p.communicate(timeout=120)
        self.assertIn("after-move", lib.slugs(new_db(b)),
                      "the second migration lost a task: %s" % out[-600:])
        self.assertEqual(lib.counts(new_db(b)), after)
        self.assertNotEqual(p.returncode, 0, out + err)


class EveryCommandRefuses(HomeCase):
    """Every leaf command of the pm parser, run while a migration is
    unfinished (killed after copy_db): exit 2 with the migration message,
    and nothing in the old or new home changes."""

    # Commands that answer without pm's data (they may exit 0).
    NO_DATA = {("home", "status"), ("home", "migrate"), ("help",),
               ("version",), ("qa", "checklist")}  # qa checklist: static
    # Commands whose filled-in line fails its own checks before reaching
    # the data: a line that gets past them.
    FIX = {("task", "lint"): ["task", "lint", "--all-open"],
           ("merge",): ["merge", "--ready"],
           ("milestone", "move"): ["milestone", "move", "x", "--top"],
           ("request", "show"): ["request", "show", "1"],
           ("request", "reply"): ["request", "reply", "1", "x"],
           ("request", "ack"): ["request", "ack", "1"],
           ("request", "close"): ["request", "close", "1", "--status",
                                  "answered"],
           ("request", "ask"): ["request", "ask", "1", "--data", "{}"],
           ("request", "result"): ["request", "result", "1", "--data",
                                   "{}"],
           ("squad", "integrate"): ["squad", "integrate", "core"],
           # Sprint 18-19 commands with a required (--file | --data) or
           # (--to | --up | --down) group: argparse's usage error (exit 2,
           # nothing read or written) comes before the data, as for every
           # usage error; a full line reaches the refusal (qa-s18-tidy).
           ("insights", "add"): ["insights", "add", "--data", "{}"],
           ("roadmap", "ask"): ["roadmap", "ask", "--data", "{}"],
           ("roadmap", "answer"): ["roadmap", "answer", "--data", "{}"],
           ("roadmap", "item", "move"): ["roadmap", "item", "move", "x",
                                         "--up"],
           ("squad", "ask"): ["squad", "ask", "core", "--data", "{}"],
           ("squad", "answer"): ["squad", "answer", "core", "--data",
                                 "{}"]}
    maxDiff = None

    def test_every_command(self):
        b = seeded_box(self)
        b.make_repo()
        b.kill_run(["home", "migrate"], "step:copy_db")
        self.assertIsNotNone(b.journal())
        argvs = lib.command_argvs(b)
        self.assertGreater(len(argvs), 100)
        old_before, new_before = b.tree(b.old), b.tree(b.new)
        dbb = lib.counts(old_db(b))

        def one(argv):
            if tuple(argv[:2]) in self.NO_DATA or tuple(argv[:1]) in \
                    self.NO_DATA:
                return argv, None, "", ""
            for n in (3, 2, 1):
                if tuple(argv[:n]) in self.FIX:
                    argv = self.FIX[tuple(argv[:n])]
                    break
            full = ["-p", P] + argv
            if argv[0] == "serve":
                full += ["--port", "0"]
            try:
                code, out, err = b.run(full, timeout=40, cwd=b.repo)
            except subprocess.TimeoutExpired:
                return argv, "timeout", "", ""
            return argv, code, out, err
        with ThreadPoolExecutor(6) as ex:
            res = list(ex.map(one, argvs))
        bad = []
        for argv, code, out, err in res:
            if code is None:
                continue
            if code == 0 or REFUSE not in (out + err):
                bad.append((" ".join(argv), code, (out + err).strip()[-160:]))
        self.assertEqual(b.tree(b.old), old_before)
        self.assertEqual(b.tree(b.new), new_before)
        self.assertEqual(lib.counts(old_db(b)), dbb)
        self.assertEqual(bad, [], "commands that did not refuse")


# ============================================================= 2. install.sh

class InstallCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real_before = lib.real_install_snapshot()

    def setUp(self):
        self.box = lib.InstallBox()
        self.addCleanup(self.box.cleanup)

    def tearDown(self):
        self.assertEqual(lib.real_install_snapshot(), self.real_before,
                         "the real home's install folders changed")

    def assert_inside(self, box=None):
        box = box or self.box
        self.assertEqual(box.refused(), [], "a stub refused a path outside"
                                            " the temp root")


class InstallFlags(InstallCase):
    def test_every_flag_set(self):
        for flags in lib.FLAG_SETS:
            with self.subTest(flags=flags):
                b = lib.InstallBox()
                self.addCleanup(b.cleanup)
                code, out, err = b.run(*flags)
                self.assertEqual(code, 0, out + err)
                self.assert_inside(b)
                self.assertEqual(b.linked(), lib.expected(flags))
                for h, on in lib.expected(flags).items():
                    if on and h != "app":
                        self.assertTrue(b.via_app(h), h)
                tree = b.tree()
                self.assertTrue(all(k.startswith(("home", "cwd"))
                                    for k in tree), tree)
                self.assertEqual([k for k in tree if k.startswith("cwd/")],
                                 [])
                # a second run changes nothing
                code, out2, err2 = b.run(*flags)
                self.assertEqual(code, 0)
                self.assertEqual(b.tree(), tree)

    def test_flags_on_top_of_each_other(self):
        b = self.box
        b.run("--codex")
        b.run("--antigravity")
        got = b.linked()
        self.assertTrue(got["codex"] and got["antigravity"])
        self.assertFalse(got["claude"])
        self.assert_inside()

    def test_unknown_flag_writes_nothing(self):
        for bad in ("--gemini", "--Claude", "claude", "--claude=1", ""):
            with self.subTest(flag=bad):
                b = lib.InstallBox()
                self.addCleanup(b.cleanup)
                code, out, err = b.run("--claude", bad)
                self.assertEqual(code, 2, out + err)
                self.assertEqual(b.tree(), {"home": ("dir",),
                                            "cwd": ("dir",)})
                self.assertEqual(b.stub_log(), [])

    def test_help_writes_nothing(self):
        for flags in (("-h",), ("--help",), ("--claude", "--help")):
            b = lib.InstallBox()
            self.addCleanup(b.cleanup)
            code, out, err = b.run(*flags)
            self.assertEqual(code, 0)
            self.assertIn("Usage", out)
            self.assertEqual(b.stub_log(), [])

    def test_bad_homes_refused_before_any_write(self):
        b = self.box
        afile = os.path.join(b.tmp, "afile")
        with open(afile, "w") as f:
            f.write("x")
        for name, kw in (("empty", {"home": ""}),
                         ("missing", {"home": os.path.join(b.tmp, "nope")}),
                         ("a file", {"home": afile})):
            with self.subTest(home=name):
                code, out, err = b.run(**kw) if kw["home"] else \
                    self._run_empty_home(b)
                self.assertEqual(code, 2, out + err)
                self.assertEqual(b.stub_log(), [], name)
        self.assertEqual(b.tree().get("home"), ("dir",))
        self.assertEqual([k for k in b.tree() if k.startswith("home/")], [])

    def _run_empty_home(self, b):
        env = {"PATH": b.stubs + ":" + lib.SYSTEM_PATH, "HOME": "",
               "QA_ROOT": b.tmp}
        p = subprocess.run(["/bin/bash", lib.INSTALL], cwd=b.cwd, env=env,
                           text=True, capture_output=True, timeout=60)
        return p.returncode, p.stdout, p.stderr

    def test_home_slash_refused_with_stubs(self):
        """HOME=/ and // (pwd -P gives //): refused before any write; the
        stubs would refuse a write there anyway (outside the temp root)."""
        b = self.box
        for h in ("/", "//", "///"):
            env = {"PATH": b.stubs + ":" + lib.SYSTEM_PATH, "HOME": h,
                   "QA_ROOT": b.tmp}
            p = subprocess.run(["/bin/bash", lib.INSTALL], cwd=b.cwd,
                               env=env, text=True, capture_output=True,
                               timeout=60)
            self.assertEqual(p.returncode, 2, h)
            self.assertEqual(b.stub_log(), [], h)

    def test_home_with_spaces_and_symlink(self):
        b = lib.InstallBox(home_name="my home")
        self.addCleanup(b.cleanup)
        code, out, err = b.run()
        self.assertEqual(code, 0, err)
        self.assertTrue(all(b.linked().values()))
        self.assert_inside(b)
        c = self.box
        link = os.path.join(c.tmp, "homelink")
        os.symlink(c.home, link)
        code, out, err = c.run(home=link)
        self.assertEqual(code, 0, err)
        self.assertTrue(all(c.linked().values()))
        self.assert_inside(c)

    def test_relative_home(self):
        """HOME given as a relative path: either refused, or links that
        resolve (it was exit 0 with every host link dangling;
        qa-bug-install-relative-home-dangling-links, fixed in fix-s15-home:
        refused)."""
        b = self.box
        code, out, err = b.run(home="home", cwd=b.tmp)
        self.assert_inside()
        if code == 0:
            self.assertEqual(b.linked(), {h: True for h in lib.TARGETS},
                             "links made from a relative HOME don't "
                             "resolve: %s" % {k: v for k, v in
                                              b.tree().items() if v[0] ==
                                              "link"})
        else:
            self.assertEqual(code, 2)

    def test_existing_real_folder_is_backed_up_inside_home(self):
        b = self.box
        for h in ("claude", "codex", "antigravity", "app"):
            t = b.target(h)
            os.makedirs(t)
            with open(os.path.join(t, "mine.txt"), "w") as f:
                f.write("keep")
        code, out, err = b.run()
        self.assertEqual(code, 0, err)
        self.assert_inside()
        self.assertTrue(all(b.linked().values()))
        for h in ("claude", "codex", "antigravity", "app"):
            t = b.target(h)
            parent = os.path.dirname(t)
            baks = [n for n in os.listdir(parent)
                    if n.startswith(os.path.basename(t) + ".bak.")]
            self.assertEqual(len(baks), 1, (h, os.listdir(parent)))
            with open(os.path.join(parent, baks[0], "mine.txt")) as f:
                self.assertEqual(f.read(), "keep")

    def test_uninstall(self):
        b = self.box
        b.run()
        code, out, err = b.run("--uninstall", "--codex")
        self.assertEqual(code, 0, err)
        got = b.linked()
        self.assertFalse(got["codex"])
        self.assertTrue(got["claude"] and got["antigravity"] and got["cli"]
                        and got["app"])
        # a link that isn't ours is left
        other = os.path.join(b.tmp, "other")
        os.makedirs(other)
        os.unlink(b.target("claude"))
        os.symlink(other, b.target("claude"))
        code, out, err = b.run("--uninstall")
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.islink(b.target("claude")))
        self.assertEqual(os.readlink(b.target("claude")), other)
        for h in ("codex", "antigravity", "cli", "app"):
            self.assertFalse(os.path.lexists(b.target(h)), h)
        self.assert_inside()

    def test_uninstall_never_touches_data(self):
        b = self.box
        data = os.path.join(b.home, ".servicepm")
        old = os.path.join(b.home, ".claude", "pm")
        for d in (data, old):
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "pm.db"), "w") as f:
                f.write("not really a db")
        b.run()
        b.run("--uninstall")
        for d in (data, old):
            self.assertTrue(os.path.exists(os.path.join(d, "pm.db")))
        self.assert_inside()

    def test_old_data_note(self):
        b = self.box
        old = os.path.join(b.home, ".claude", "pm")
        os.makedirs(old)
        with open(os.path.join(old, "pm.db"), "w") as f:
            f.write("")
        code, out, err = b.run()
        self.assertIn("pm home migrate", out)
        with open(os.path.join(old, "moved.json"), "w") as f:
            f.write("{}")
        code, out, err = b.run()
        self.assertNotIn("pm home migrate", out)

    def test_installed_pm_runs_from_the_app_link(self):
        b = self.box
        b.run("--codex")
        pm = os.path.join(b.home, ".local", "bin", "pm")
        env = lib.clean_env()
        env.update({"HOME": b.home, "PM_SECRETS": "file"})
        lib.guard(env, b.tmp)
        p = subprocess.run([sys.executable, pm, "--json", "home", "status"],
                           env=env, cwd=b.cwd, text=True,
                           capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        st = json.loads(p.stdout)
        self.assertEqual(st["state"], "fresh")
        self.assertEqual(os.path.realpath(st["install"]["app"]),
                         os.path.realpath(lib.ROOT))
        self.assertTrue(st["db"].startswith(b.home))
        self.assert_inside()


# ================================================================ 3. PM role

def _backdate(db_path, minutes, host=None, session=None):
    """Move a session's last_seen (and the role's since) ``minutes`` into
    the past: the stand-in for an hour of PM silence."""
    import sqlite3
    from datetime import datetime, timedelta, timezone
    ts = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    conn = sqlite3.connect(db_path)
    try:
        q = "UPDATE host_sessions SET last_seen = ?, first_seen = ?"
        args = [ts, ts]
        if session:
            q += " WHERE host = ? AND session_id = ?"
            args += [host, session]
        conn.execute(q, args)
        q = "UPDATE pm_roles SET since = ?"
        args = [ts]
        if session:
            q += " WHERE host = ? AND session_id = ?"
            args += [host, session]
        conn.execute(q, args)
        conn.commit()
    finally:
        conn.close()


# PM-only commands with a parseable command line (pm_gate.PM_ONLY).
PM_ONLY_ARGVS = [
    ["merge", "t1"], ["squad", "integrate", "core"],
    ["sprint", "start", "S1"], ["sprint", "close", "S1"],
    ["squad", "launch", "core"], ["squad", "resume", "core"],
    ["squad", "stop", "core"], ["request", "reply", "1", "hi"],
    ["request", "ack", "1"],
    ["request", "close", "1", "--status", "answered"],
    ["run", "start", "t1"], ["run", "finish", "t1", "--outcome", "ok"],
    ["worker", "launch", "t1"], ["worker", "stop", "t1"],
    ["recover", "--apply"],
    ["route", "rule", "add", "--label", "x", "--model", "opus"],
    ["route", "rule", "update", "1", "--model", "opus"],
    ["route", "rule", "remove", "1"], ["route", "rule", "move", "1", "--up"],
]
REFUSED = ("is for the PM", "is refused", "this squad lead merges only")


def refused(err):
    return any(r in err for r in REFUSED)


class RoleCase(unittest.TestCase):
    def setUp(self):
        self.b = lib.Box()
        self.addCleanup(self.b.cleanup)
        self.x = {"PM_HOSTS": "1"}
        self.b.pm("-p", P, "project", "set", "--goal", "g", mode="temp")
        self.b.pm("-p", P, "task", "add", "t1", "T1", mode="temp")
        self.db = os.path.join(self.b.t, "pm.db")

    def run_as(self, who, argv, extra=None):
        e = dict(self.x)
        e.update(who or {})
        e.update(extra or {})
        return self.b.run(["-p", P] + argv, mode="temp", extra=e,
                          timeout=60)

    def claim(self, who):
        code, out, err = self.run_as(who, ["--json", "pm", "claim"])
        return code, json.loads(out) if out.strip().startswith("{") else \
            {"err": err}

    def status(self, who=None):
        return json.loads(self.run_as(who, ["--json", "pm", "status"])[1])


class PmRoleBasics(RoleCase):
    def test_user_cannot_claim_and_nothing_recorded(self):
        code, out, err = self.run_as({}, ["pm", "claim"])
        self.assertEqual(code, 2)
        self.assertIn("belongs to an agent session", err)
        self.run_as({}, ["status"])
        self.assertEqual(lib.rows(self.db, "SELECT * FROM host_sessions"), [])

    def test_first_claim_wins_second_refused(self):
        a, c = lib.codex(lib.sid("a")), lib.claude(lib.sid("c"))
        code, r = self.claim(a)
        self.assertEqual((code, r["won"], r["how"]), (0, True, "first"))
        code, r = self.claim(c)
        self.assertEqual((code, r["won"]), (1, False))
        self.assertIn("holds it since", r["reason"])
        code, r = self.claim(a)
        self.assertEqual(r["how"], "held")
        st = self.status(c)
        self.assertEqual(st["pm"]["host"], "codex")
        self.assertFalse(st["you"]["is_pm"])

    def test_release_rules(self):
        a, c = lib.codex(lib.sid("a")), lib.claude(lib.sid("c"))
        self.claim(a)
        code, out, err = self.run_as(c, ["pm", "release"])
        self.assertEqual(code, 2)
        self.assertIn("not the PM", err)
        self.assertEqual(self.status()["pm"]["host"], "codex")
        self.run_as(a, ["pm", "release"])
        self.assertIsNone(self.status()["pm"])
        self.claim(a)
        self.run_as({}, ["pm", "release"])  # the user releases anyone
        self.assertIsNone(self.status()["pm"])

    def test_set_is_the_users(self):
        for who in (lib.codex(lib.sid("a")), lib.claude(lib.sid("c")),
                    lib.agy(lib.sid("g")), {"PM_AGENT": "1"},
                    {"PM_AGENT": "1", "PM_WORKER_TASK": "t1"}):
            code, out, err = self.run_as(who, ["pm", "set", "--preferred",
                                               "codex"])
            self.assertEqual(code, 2, who)
            self.assertIn("only the user", err)
        self.assertEqual(self.status()["preferred"], "any")
        self.run_as({}, ["pm", "set", "--preferred", "claude-code",
                         "--stale-minutes", "30"])
        st = self.status()
        self.assertEqual((st["preferred"], st["pm_stale_minutes"]),
                         ("claude-code", 30))
        for bad in (["--stale-minutes", "0"], ["--stale-minutes", "1441"],
                    ["--connected-minutes", "-1"], ["--preferred", "gemini"]):
            code, out, err = self.run_as({}, ["pm", "set"] + bad)
            self.assertEqual(code, 2, bad)

    def test_claim_before_project(self):
        for h in (lib.codex(lib.sid("a")), lib.claude(lib.sid("c")),
                  lib.agy(lib.sid("g"))):
            code, out, err = self.b.run(
                ["-p", "nope", "--json", "pm", "claim"], mode="temp",
                extra=dict(self.x, **h))
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["how"], "no-project")
        self.assertEqual(lib.rows(self.db, "SELECT * FROM projects WHERE"
                                           " name = 'nope'"), [])

    def test_two_claim_race_one_winner(self):
        for rnd in range(4):
            self.run_as({}, ["pm", "release"])
            ids = [lib.sid("race%d-%d" % (rnd, i)) for i in range(6)]
            makers = (lib.codex, lib.claude, lib.agy)
            ps = [self.b.popen(["-p", P, "--json", "pm", "claim"],
                               mode="temp",
                               extra=dict(self.x, **makers[i % 3](s)))
                  for i, s in enumerate(ids)]
            won = 0
            for p in ps:
                out, err = p.communicate(timeout=60)
                if p.returncode == 0 and json.loads(out)["won"]:
                    won += 1
            self.assertEqual(won, 1, "round %d" % rnd)
            self.assertEqual(len(lib.rows(self.db, "SELECT * FROM pm_roles")),
                             1)


class PreferredAndIdle(RoleCase):
    def test_fallback_then_preferred_arrives(self):
        self.run_as({}, ["pm", "set", "--preferred", "claude-code"])
        a, c = lib.codex(lib.sid("a")), lib.claude(lib.sid("c"))
        code, r = self.claim(a)
        self.assertEqual((r["won"], r["how"]), (True, "first"))
        code, r = self.claim(c)
        self.assertEqual((r["won"], r["how"]), (True, "preferred"))
        code, out, err = self.run_as(a, ["status"])
        self.assertIn("no longer the PM", err)
        code, out, err = self.run_as(a, ["status"])
        self.assertNotIn("no longer the PM", err)  # told once
        code, out, err = self.run_as(a, ["sprint", "start", "S1"])
        self.assertTrue(refused(err), err)

    def test_preferred_connected_blocks_others(self):
        self.run_as({}, ["pm", "set", "--preferred", "antigravity"])
        g, a = lib.agy(lib.sid("g")), lib.codex(lib.sid("a"))
        self.run_as(g, ["status"])  # connected, not claimed
        code, r = self.claim(a)
        self.assertEqual((code, r["won"]), (1, False))
        self.assertIn("preferred PM host", r["reason"])
        # the preferred one goes quiet past the connected window
        _backdate(self.db, 11, "antigravity", lib.sid("g"))
        code, r = self.claim(a)
        self.assertTrue(r["won"], r)

    def test_one_hour_idle_rule(self):
        a, c = lib.codex(lib.sid("a")), lib.claude(lib.sid("c"))
        self.claim(a)
        _backdate(self.db, 59, "codex", lib.sid("a"))
        code, r = self.claim(c)
        self.assertEqual((code, r["won"]), (1, False), r)
        _backdate(self.db, 61, "codex", lib.sid("a"))
        code, r = self.claim(c)
        self.assertEqual((r["won"], r["how"]), (True, "stale"), r)
        st = self.status()
        self.assertEqual(st["pm"]["host"], "claude-code")

    def test_stale_pm_kept_until_someone_claims(self):
        a = lib.codex(lib.sid("a"))
        self.claim(a)
        _backdate(self.db, 300, "codex", lib.sid("a"))
        st = self.status()
        self.assertEqual(st["pm"]["host"], "codex")
        self.assertTrue(st["stale"])
        code, out, err = self.run_as(a, ["sprint", "start", "S1"])
        self.assertFalse(refused(err), err)  # still the PM

    def test_custom_stale_window(self):
        self.run_as({}, ["pm", "set", "--stale-minutes", "5"])
        a, c = lib.codex(lib.sid("a")), lib.claude(lib.sid("c"))
        self.claim(a)
        _backdate(self.db, 4, "codex", lib.sid("a"))
        self.assertFalse(self.claim(c)[1]["won"])
        _backdate(self.db, 6, "codex", lib.sid("a"))
        self.assertEqual(self.claim(c)[1]["how"], "stale")

    def test_ended_pid_replaced_at_once(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        c1 = lib.claude(lib.sid("c1"), pid=dead.pid)
        c2 = lib.claude(lib.sid("c2"), pid=os.getpid())
        self.claim(c1)
        code, r = self.claim(c2)
        self.assertEqual((r["won"], r["how"]), (True, "ended"), r)

    def test_heartbeat_keeps_pm_fresh(self):
        a, c = lib.codex(lib.sid("a")), lib.claude(lib.sid("c"))
        self.claim(a)
        _backdate(self.db, 61, "codex", lib.sid("a"))
        self.run_as(a, ["status"])  # any command refreshes it
        self.assertFalse(self.claim(c)[1]["won"])


class PmOnlyGate(RoleCase):
    def setUp(self):
        super().setUp()
        self.pm_id = lib.sid("pm")
        self.pmenv = lib.codex(self.pm_id)
        self.claim(self.pmenv)

    def test_other_sessions_refused_every_pm_only_command(self):
        others = {"claude": lib.claude(lib.sid("o1")),
                  "antigravity": lib.agy(lib.sid("o2")),
                  "codex-other": lib.codex(lib.sid("o3")),
                  "claude-anonymous": {"CLAUDECODE": "1"}}
        for name, who in others.items():
            for argv in PM_ONLY_ARGVS:
                with self.subTest(who=name, argv=argv):
                    code, out, err = self.run_as(who, argv)
                    self.assertEqual(code, 2, (out, err))
                    self.assertTrue(refused(err), err)
        self.assertEqual(self.status()["pm"]["session"], self.pm_id)

    def test_user_and_pm_never_refused(self):
        for who in ({}, self.pmenv):
            for argv in PM_ONLY_ARGVS:
                with self.subTest(who=bool(who), argv=argv):
                    code, out, err = self.run_as(who, argv)
                    self.assertFalse(refused(err), err)

    def test_force_pm_for_other_is_logged(self):
        o = lib.claude(lib.sid("o1"))
        code, out, err = self.run_as(o, ["sprint", "start", "S1",
                                         "--force-pm"])
        self.assertFalse(refused(err))
        ev = lib.rows(self.db, "SELECT data FROM events WHERE kind ="
                               " 'pm_force'")
        self.assertEqual(len(ev), 1)

    def test_subagent_worker_rights_only(self):
        sub = lib.codex(lib.sid("sub1"), parent="codex:" + self.pm_id)
        code, r = self.claim(sub)
        self.assertEqual((code, r.get("acts_for_pm"), r.get("role")),
                         (0, True, "subagent"))
        for argv in PM_ONLY_ARGVS:
            for force in ([], ["--force-pm"]):
                with self.subTest(argv=argv, force=force):
                    code, out, err = self.run_as(sub, argv + force)
                    self.assertEqual(code, 2, (out, err))
                    self.assertTrue(refused(err), err)
        for argv in (["task", "add", "s1", "S1"],
                     ["comment", "add", "t1", "--author", "worker", "hi"],
                     ["route", "t1"], ["route", "rule", "list"],
                     ["triage", "add", "x", "--detail", "d", "--from", "t1",
                      "--source", "worker"]):
            code, out, err = self.run_as(sub, argv)
            self.assertEqual(code, 0, (argv, err))
        st = self.status()
        pmrow = [s for s in st["connected"] if s["session"] == self.pm_id][0]
        self.assertEqual(len(pmrow["subagents"]), 1)

    def test_subagent_refreshes_parent_heartbeat(self):
        _backdate(self.db, 61, "codex", self.pm_id)
        sub = lib.codex(lib.sid("sub1"), parent="codex:" + self.pm_id)
        self.run_as(sub, ["status"])
        code, r = self.claim(lib.claude(lib.sid("c")))
        self.assertFalse(r["won"], r)

    def test_parent_variable_cannot_grant(self):
        """PM_PARENT_SESSION variants that must not make a session the PM
        or a sub-agent: other host kind, unknown id, itself, bad shapes."""
        me = lib.sid("x1")
        cases = {
            "other-host-kind": lib.claude(me, parent="codex:" + self.pm_id),
            "unrecorded-id": lib.codex(me, parent="codex:" + lib.sid("nope")),
            "itself": lib.codex(me, parent="codex:" + me),
            "no-host": lib.codex(me, parent=self.pm_id),
            "bad-host": lib.codex(me, parent="gemini:" + self.pm_id),
            "slash-id": lib.codex(me, parent="codex:" + self.pm_id + "/x"),
            "empty-id": lib.codex(me, parent="codex:"),
        }
        for name, who in cases.items():
            with self.subTest(case=name):
                code, out, err = self.run_as(who, ["sprint", "start", "S1"])
                self.assertEqual(code, 2, err)
                self.assertTrue(refused(err), err)
                self.assertIn("is ignored", err)
        self.assertEqual(self.status()["pm"]["session"], self.pm_id)

    def test_forged_and_other_host_ids(self):
        """Forged session ids of each host, malformed ids (anonymous),
        host lookalike variables: refused while the PM holds the role."""
        cases = {
            "claude-forged": lib.claude("ffffffff-0000-4000-8000-000000000000"),
            "agy-forged": lib.agy("conv-forged"),
            "codex-forged": lib.codex("0199aaaa-bbbb-7ccc-8ddd-eeeeeeeeeeee"),
            "claude-bad-id": lib.claude("not an id/../x"),
            "claude-long-id": lib.claude("a" * 200),
            "claude-no-id": {"CLAUDECODE": "1"},
            "agy-no-id": {"ANTIGRAVITY_AGENT": "1"},
            "codex-zero": {"CODEX_THREAD_ID": "0"},
            "claude+codex": dict(lib.claude(lib.sid("cc")),
                                 CODEX_THREAD_ID=lib.sid("cx")),
        }
        for name, who in cases.items():
            with self.subTest(case=name):
                code, out, err = self.run_as(who, ["sprint", "start", "S1"])
                self.assertTrue(refused(err), (name, err))
        self.assertEqual(self.status()["pm"]["session"], self.pm_id)

    def test_pm_agent_marker_gives_lead_rights_not_pm(self):
        """PM_AGENT=1 (what pm sets for leads): a sub-agent setting it is
        a lead (docs/hosts.md: leads run run start/finish, worker launch,
        recover --apply, merge --into squad/*): never the PM's sprint,
        request, squad or base-merge commands."""
        sub = lib.codex(lib.sid("sub1"), parent="codex:" + self.pm_id)
        lead = dict(sub, PM_AGENT="1")
        for argv in (["sprint", "start", "S1"], ["merge", "t1"],
                     ["squad", "launch", "core"],
                     ["request", "close", "1", "--status", "answered"],
                     ["route", "rule", "remove", "1"]):
            code, out, err = self.run_as(lead, argv)
            self.assertTrue(refused(err), (argv, err))
        code, out, err = self.run_as(lead, ["run", "start", "t1"])
        self.assertEqual(code, 0, err)  # documented: a lead's right

    def test_impersonation_is_the_documented_limit(self):
        """docs/hosts.md: a process that sets the PM's own id *is* that
        session. pm pm status --json no longer hands another session the
        PM's full id (fix-s15-pm-role: 8 characters, no pid), but one that
        learns the id elsewhere still is the PM (the documented limit)."""
        st = self.status(lib.claude(lib.sid("o")))
        self.assertEqual(st["pm"]["session"], self.pm_id[:8])
        self.assertIsNone(st["pm"]["pid"])
        self.assertEqual(st["ids"], "short")
        self.assertNotIn(self.pm_id, self.run_as(
            lib.claude(lib.sid("o")), ["--json", "host", "list"])[1])
        self.assertEqual(self.status()["pm"]["session"], self.pm_id)
        code, out, err = self.run_as(lib.codex(self.pm_id),
                                     ["sprint", "start", "S1"])
        self.assertFalse(refused(err))

    def test_successor_by_copied_pid_is_the_documented_limit(self):
        """docs/hosts.md: a new Claude Code session id with the holder's
        CLAUDE_PID is its successor. pm pm status --json no longer shows
        the PM's pid to another session, but one that knows it (ps) still
        takes an active PM's role without --force (the documented limit).
        """
        self.run_as({}, ["pm", "release"])
        pm = lib.claude(lib.sid("cpm"), pid=os.getpid())
        self.assertTrue(self.claim(pm)[1]["won"])
        self.assertIsNone(self.status(lib.claude(lib.sid("o")))["pm"]["pid"])
        self.assertEqual(self.status()["pm"]["pid"], os.getpid())
        code, r = self.claim(lib.claude(lib.sid("thief"), pid=os.getpid()))
        self.assertEqual((r["won"], r["how"]), (True, "successor"))

    def test_pm_hosts_0_does_not_open_the_gate_on_the_default_home(self):
        """On the default home (HOME only, as on the real database) hosts
        are on without PM_HOSTS; an agent that sets PM_HOSTS=0 must not
        get PM-only commands."""
        b = lib.Box()
        self.addCleanup(b.cleanup)
        b.pm("-p", P, "project", "set", "--goal", "g")
        b.pm("-p", P, "task", "add", "t1", "T1")
        b.pm("-p", P, "pm", "claim", extra=lib.codex(lib.sid("pm")))
        o = lib.claude(lib.sid("other"))
        code, out, err = b.run(["-p", P, "sprint", "start", "S1"], extra=o)
        self.assertTrue(refused(err), err)  # hosts on: refused
        code, out, err = b.run(["-p", P, "sprint", "start", "S1"],
                               extra=dict(o, PM_HOSTS="0"))
        self.assertTrue(refused(err), "PM_HOSTS=0 opened the gate: " + err)

    def test_subagent_and_worker_cannot_release_with_force(self):
        sub = lib.codex(lib.sid("sub1"), parent="codex:" + self.pm_id)
        worker = {"PM_AGENT": "1", "PM_WORKER_TASK": "t1"}
        for name, who in (("sub-agent", sub), ("worker", worker)):
            self.claim(self.pmenv)
            code, out, err = self.run_as(who, ["pm", "release", "--force"])
            pm = self.status()["pm"]
            self.assertIsNotNone(pm, "%s released the PM role with --force"
                                     % name)

    def test_reclaim_after_release_prints_no_demotion(self):
        self.run_as({}, ["pm", "release"])
        code, out, err = self.run_as(self.pmenv, ["pm", "claim"])
        self.assertEqual(code, 0)
        self.assertIn("now the PM", out)
        self.assertNotIn("no longer the PM", err)


class PrefsAsAgent(RoleCase):
    AGENTS = {"claude": lib.claude(lib.sid("c")),
              "codex": lib.codex(lib.sid("x")),
              "antigravity": lib.agy(lib.sid("g")),
              "claude-anon": {"CLAUDECODE": "1"},
              "lead": {"PM_AGENT": "1"},
              "worker": {"PM_AGENT": "1", "PM_WORKER_TASK": "t1"}}
    KEYS = ("hosts.preferred_pm", "hosts.pm_stale_minutes",
            "hosts.connected_minutes", "hosts.anything", "launch.worker",
            "launch.squad.core")

    def test_agents_refused_hosts_and_launch_prefs(self):
        self.claim(self.AGENTS["codex"])  # the PM is refused too
        for name, who in self.AGENTS.items():
            for key in self.KEYS:
                for scope in ([], ["--global"]):
                    with self.subTest(who=name, key=key, scope=scope):
                        code, out, err = self.run_as(
                            who, ["prefs", "set", key, "\"codex\""] + scope)
                        self.assertEqual(code, 2, (out, err))
                        code, out, err = self.run_as(
                            who, ["prefs", "unset", key] + scope)
                        self.assertEqual(code, 2, (out, err))
        self.assertEqual(lib.rows(self.db, "SELECT key FROM prefs WHERE key"
                                           " LIKE 'hosts.%' OR key LIKE"
                                           " 'launch.%'"), [])

    def test_key_variants_have_no_effect(self):
        who = self.AGENTS["codex"]
        for key in ("HOSTS.preferred_pm", " hosts.preferred_pm",
                    "hosts..preferred_pm", "Hosts.preferred_pm"):
            self.run_as(who, ["prefs", "set", key, "\"codex\""])
        self.assertEqual(self.status()["preferred"], "any")

    def test_user_may_set_them(self):
        code, out, err = self.run_as({}, ["prefs", "set",
                                          "hosts.preferred_pm", "\"codex\""])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.status()["preferred"], "codex")


# ============================================================== 4. routing

class RoutingCase(unittest.TestCase):
    def setUp(self):
        self.b = lib.Box()
        self.addCleanup(self.b.cleanup)
        self.db = os.path.join(self.b.t, "pm.db")
        self.pm("project", "set", "--goal", "g", "--worker-model", "opus")
        for name, alias, kind in (
                ("haiku", ["--host-alias", "codex=gpt-mini",
                           "--host-alias", "antigravity=flash"],
                 ["--provider", "anthropic", "--model-id", "haiku",
                  "--runner", "agent"]),
                ("sonnet", ["--host-alias", "codex=gpt-5",
                            "--host-alias", "antigravity=pro"],
                 ["--provider", "anthropic", "--model-id", "sonnet",
                  "--runner", "agent"]),
                ("local", [], ["--provider", "command", "--model-id",
                               "local-1", "--runner", "command", "--option",
                               'command=["echo", "{brief_file}"]'])):
            code, out, err = self.b.run(
                ["-p", P, "model", "add", name] + kind + alias, mode="temp")
            if code:
                self.b.pm("-p", P, "model", "update", name, *alias,
                          mode="temp")
        for slug, extra in (("sec", ["--label", "security"]),
                            ("big", ["--priority", "P0"]),
                            ("plain", [])):
            self.pm("task", "add", slug, slug.title(), *extra)

    def pm(self, *argv, rc=0, who=None):
        e = {"PM_HOSTS": "1"}
        e.update(who or {})
        return self.b.pm("-p", P, *argv, mode="temp", extra=e, rc=rc)

    def j(self, *argv, who=None):
        return json.loads(self.pm("--json", *argv, who=who))

    def route(self, slug, *more):
        return self.j("route", slug, *more)


class TaskModelAndSize(RoutingCase):
    def test_model_and_size_fields(self):
        self.pm("task", "update", "plain", "--model", "haiku", "--size", "l")
        t = self.j("task", "show", "plain")
        self.assertEqual((t["model"], t["size"]), ("haiku", "L"))
        self.assertEqual((t["routed_model"], t["routed_by"]),
                         ("haiku", "task"))
        for bad in (["--model", "nope"], ["--size", "XL"],
                    ["--model", "../x"]):
            self.pm("task", "update", "plain", *bad, rc=2)
        self.pm("task", "update", "plain", "--model", "", "--size", "-")
        t = self.j("task", "show", "plain")
        self.assertEqual((t["model"], t["size"]), (None, None))
        self.assertEqual(t["routed_by"], "project")
        self.pm("task", "add", "withm", "W", "--model", "sonnet", "--size",
                "s")
        self.assertEqual(self.j("task", "show", "withm")["routed_model"],
                         "sonnet")
        nx = self.j("next")
        rows = nx if isinstance(nx, list) else nx.get("tasks") or [nx]
        self.assertTrue(all("routed_model" in r for r in rows if
                            isinstance(r, dict) and "slug" in r), nx)

    def test_disabled_model_refused_on_write(self):
        self.pm("model", "disable", "haiku")
        self.pm("task", "update", "plain", "--model", "haiku", rc=2)
        self.pm("route", "rule", "add", "--label", "x", "--model", "haiku",
                rc=2)


class RouteRules(RoutingCase):
    def test_order_first_match_and_override(self):
        self.pm("route", "rule", "add", "--label", "security", "--model",
                "sonnet")
        self.pm("route", "rule", "add", "--priority", "P0", "--model",
                "haiku")
        self.pm("task", "update", "sec", "--priority", "P0")
        r = self.route("sec")
        self.assertEqual((r["model"], r["by"], r["rule"]), ("sonnet", "rule",
                                                           1))
        self.pm("route", "rule", "move", "2", "--up")
        r = self.route("sec")
        self.assertEqual((r["model"], r["rule"]), ("haiku", 1))
        self.pm("task", "update", "sec", "--model", "local")
        r = self.route("sec")
        self.assertEqual((r["model"], r["by"]), ("local", "task"))
        self.assertEqual(self.route("plain")["by"], "project")

    def test_each_condition_kind(self):
        self.pm("squad", "add", "core", "--scope", "src/**")
        self.pm("task", "update", "plain", "--size", "M")
        self.pm("task", "add", "sq", "Sq", "--squad", "core")
        self.pm("route", "rule", "add", "--size", "M", "--model", "haiku")
        self.pm("route", "rule", "add", "--squad", "core", "--model",
                "sonnet")
        self.pm("route", "rule", "add", "--label", "security",
                "--priority", "P0", "--model", "local")
        self.assertEqual(self.route("plain")["model"], "haiku")
        self.assertEqual(self.route("sq")["model"], "sonnet")
        # both conditions must hold
        self.assertNotEqual(self.route("sec")["model"], "local")
        self.pm("task", "update", "sec", "--priority", "P0")
        self.assertEqual(self.route("sec")["model"], "local")

    def test_update_remove_and_bad_rules(self):
        self.pm("route", "rule", "add", "--label", "security", "--model",
                "sonnet")
        self.pm("route", "rule", "update", "1", "--model", "haiku")
        self.assertEqual(self.route("sec")["model"], "haiku")
        self.pm("route", "rule", "update", "1", "--no-labels", rc=2)
        self.pm("route", "rule", "add", "--model", "haiku", rc=2)
        self.pm("route", "rule", "add", "--label", "x", "--model", "nope",
                rc=2)
        self.pm("route", "rule", "add", "--squad", "nosuch", "--model",
                "haiku", rc=2)
        self.pm("route", "rule", "remove", "9", rc=2)
        self.pm("route", "rule", "move", "1", rc=2)
        self.pm("route", "rule", "remove", "1")
        self.assertEqual(self.j("route", "rule", "list")["rules"], [])
        ev = lib.rows(self.db, "SELECT data FROM events WHERE kind ="
                               " 'route_rule'")
        acts = [json.loads(e["data"])["action"] for e in ev]
        self.assertEqual(acts, ["add", "update", "remove"])

    def test_removed_and_disabled_models_skipped_with_warning(self):
        self.pm("route", "rule", "add", "--label", "security", "--model",
                "haiku")
        self.pm("task", "update", "plain", "--model", "sonnet")
        self.pm("model", "disable", "haiku")
        r = self.route("sec")
        self.assertEqual(r["by"], "project")
        self.assertTrue(any("turned off" in w for w in r["warnings"]), r)
        self.pm("model", "remove", "sonnet")
        r = self.route("plain")
        self.assertEqual(r["by"], "project")
        self.assertTrue(any("removed" in w for w in r["warnings"]), r)
        out = self.pm("route", "rule", "list")
        self.assertIn("skipped", out)
        code, out, err = self.b.run(["-p", P, "run", "start", "plain"],
                                    mode="temp")
        self.assertEqual(code, 0, err)
        self.assertIn("warning", out)

    def test_route_for_every_host(self):
        self.pm("route", "rule", "add", "--label", "security", "--model",
                "sonnet")
        want = {"claude-code": "sonnet", "codex": "gpt-5",
                "antigravity": "pro"}
        r = self.route("sec")
        self.assertEqual(set(r["hosts"]), set(want))
        for h, alias in want.items():
            self.assertEqual(r["hosts"][h]["model"], alias, h)
            self.assertEqual(self.route("sec", "--host", h)["host"], h)
        for h, who in (("codex", lib.codex(lib.sid("x"))),
                       ("antigravity", lib.agy(lib.sid("g"))),
                       ("claude-code", lib.claude(lib.sid("c")))):
            r = self.j("route", "sec", who=who)
            self.assertEqual(r["host"], h)
        # a model with no alias in a host: not available, a fallback named
        self.pm("task", "update", "plain", "--model", "local")
        r = self.route("plain")
        self.assertFalse(r["hosts"]["codex"]["available"])
        self.assertTrue(r["worker"]["ok"])
        self.pm("route", "sec", "--host", "gemini", rc=2)


class RouteWritesGate(RoutingCase):
    WRITES = (["route", "rule", "add", "--label", "x", "--model", "haiku"],
              ["route", "rule", "update", "1", "--model", "sonnet"],
              ["route", "rule", "move", "1", "--down"],
              ["route", "rule", "remove", "1"])

    def setUp(self):
        super().setUp()
        self.pm("route", "rule", "add", "--label", "security", "--model",
                "sonnet")
        self.pm_id = lib.sid("pm")
        self.pm("pm", "claim", who=lib.codex(self.pm_id))

    def rules(self):
        return self.j("route", "rule", "list")["rules"]

    def test_non_pm_refused(self):
        before = self.rules()
        whos = {"other": lib.claude(lib.sid("o")),
                "sub-agent": lib.codex(lib.sid("s"),
                                       parent="codex:" + self.pm_id),
                "lead": {"PM_AGENT": "1", "PM_SQUAD": "core"},
                "worker": {"PM_AGENT": "1", "PM_WORKER_TASK": "plain"},
                "assistant": {"PM_AGENT": "1", "PM_REQUEST": "1"}}
        for name, who in whos.items():
            for argv in self.WRITES:
                with self.subTest(who=name, argv=argv[2]):
                    code, out, err = self.b.run(
                        ["-p", P] + argv, mode="temp",
                        extra=dict(who, PM_HOSTS="1"))
                    self.assertEqual(code, 2, (out, err))
                    self.assertTrue(refused(err), err)
            # reading is open to everyone
            code, out, err = self.b.run(["-p", P, "route", "rule", "list"],
                                        mode="temp",
                                        extra=dict(who, PM_HOSTS="1"))
            self.assertEqual(code, 0, err)
        self.assertEqual(self.rules(), before)

    def test_argument_orders_still_gated(self):
        o = dict(lib.claude(lib.sid("o")), PM_HOSTS="1")
        before = self.rules()
        for argv in (["route", "--model", "haiku", "rule", "add", "--label",
                      "y"],
                     ["route", "rule", "--label", "y", "--model", "haiku",
                      "add"],
                     ["route", "rule", "add", "--label=y", "--model=haiku"],
                     ["route", "rule", "remove", "1", "--", "x"],
                     ["route", "rule", "ADD", "--label", "y", "--model",
                      "haiku"]):
            with self.subTest(argv=argv):
                code, out, err = self.b.run(["-p", P] + argv, mode="temp",
                                            extra=o)
                self.assertNotEqual(code, 0, (out, err))
        self.assertEqual(self.rules(), before)

    def test_pm_and_user_allowed(self):
        for who in (lib.codex(self.pm_id), {}):
            for argv in self.WRITES[:3]:
                self.pm(*argv[0:], who=who)


class RunStartRecordsRoute(RoutingCase):
    def _run_start_event(self, slug):
        ev = lib.rows(self.db, "SELECT data FROM events WHERE kind ="
                               " 'run_start' AND task_id LIKE ? ORDER BY id"
                               " DESC LIMIT 1", ('%' + slug,))
        return json.loads(ev[0]["data"])

    def test_default_model_is_the_routed_one(self):
        self.pm("route", "rule", "add", "--label", "security", "--model",
                "sonnet")
        out = self.j("run", "start", "sec")
        self.assertEqual((out["routed_model"], out["routed_by"]),
                         ("sonnet", "rule 1"))
        ev = self._run_start_event("sec")
        self.assertEqual((ev["model"], ev["routed_model"], ev["routed_by"]),
                         ("sonnet", "sonnet", "rule 1"))
        self.pm("run", "finish", "sec", "--outcome", "ok")

    def test_explicit_model_keeps_the_routed_record(self):
        self.pm("task", "update", "plain", "--model", "haiku")
        self.j("run", "start", "plain", "--model", "sonnet")
        ev = self._run_start_event("plain")
        self.assertEqual((ev["model"], ev["routed_model"], ev["routed_by"]),
                         ("sonnet", "haiku", "task"))

    def test_worker_launch_dry_run_uses_the_routed_model(self):
        self.b.make_repo()
        self.pm("route", "rule", "add", "--label", "security", "--model",
                "local")
        code, out, err = self.b.run(
            ["-p", P, "--json", "worker", "launch", "sec", "--dry-run"],
            mode="temp", cwd=self.b.repo, stdin="brief")
        self.assertEqual(code, 0, err)
        d = json.loads(out)
        self.assertEqual(d.get("model"), "local", d)

    def test_project_and_squad_defaults(self):
        self.j("run", "start", "plain")
        ev = self._run_start_event("plain")
        self.assertEqual((ev["routed_model"], ev["routed_by"]),
                         ("opus", "project"))
        self.pm("squad", "add", "core", "--scope", "src/**",
                "--worker-model", "haiku")
        self.pm("task", "add", "sq", "Sq", "--squad", "core")
        self.j("run", "start", "sq")
        ev = self._run_start_event("sq")
        self.assertEqual((ev["routed_model"], ev["routed_by"]),
                         ("haiku", "squad"))


# ================================================================ docs

def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


class StandaloneDocs(unittest.TestCase):
    """standalone-docs: the READMEs and the skill describe the home and its
    migration, the one install for three hosts, PM selection and routing
    (what the behaviour tests above check against)."""

    def test_readme(self):
        t = _read("README.md")
        for s in ("install.sh", "pm home migrate", "~/.servicepm"):
            self.assertIn(s, t)

    def test_readme_agents(self):
        t = _read("README_AGENTS.md")
        for s in ("### Hosts and the PM role", "pm pm claim",
                  "pm pm release", "pm pm set", "PM_PARENT_SESSION",
                  "pm home migrate", "--rollback", "pm route SLUG",
                  "pm route rule", "--host-alias", "PM_HOSTS=1",
                  "--codex", "--antigravity", "--claude"):
            self.assertIn(s, t, s)

    def test_skill(self):
        t = _read("skills/pm/SKILL.md")
        for s in ("pm pm claim", "pm route", "PM_PARENT_SESSION"):
            self.assertIn(s, t, s)

    def test_docs_say_migrate_refuses_a_running_serve(self):
        """The claim qa-bug-migrate-misses-foreground-pm-serve contradicts
        (README_AGENTS.md, Where pm's files live)."""
        self.assertIn("refuses, writing nothing, while `pm serve`",
                      _read("README_AGENTS.md"))

    def test_docs_say_subagent_cannot_release(self):
        """The claim qa-bug-subagent-worker-release-force-drops-pm
        contradicts (docs/hosts.md, Sub-agents)."""
        self.assertIn("can't release the parent's role", _read(
            "docs/hosts.md"))


if __name__ == "__main__":
    unittest.main()
