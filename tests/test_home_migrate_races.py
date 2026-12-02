"""``pm home migrate`` and ``--rollback`` racing each other
(qa-bug-migrate-after-preflight-redoes-migration): a migration that passed
its checks before another one finished used to run the whole migration
again and copy the frozen old database over the new one, losing what was
written since. Every decision is now made again under the locks, right
before acting, and the copy refuses to replace a database this migration
did not place (``home_migrate.overwrite_problems``).

The gate: a ``pm`` run through :data:`GATE`, which holds the process in
``_Run.flock`` (after the first checks, before the migration lock) until
a file appears, as QA's ``scripts/qa/s15_migrate_kill.py gate:`` does.
Nothing in pm sleeps for it. Temp HOME only, as tests/test_home.py."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import unittest
from unittest import mock

from pmtool import home, home_migrate as hm
from tests.test_home import PM, ROOT, HomeCase, rows

GATE = r'''
import os, sys, time
sys.path.insert(0, %r)
from pmtool import home_migrate as hm
_flock = hm._Run.flock
def flock(self):
    open(os.environ["GATE_READY"], "w").close()
    end = time.monotonic() + 60
    while not os.path.exists(os.environ["GATE_GO"]) and time.monotonic() < end:
        time.sleep(0.02)
    return _flock(self)
hm._Run.flock = flock
from pmtool.cli import main
sys.exit(main(sys.argv[1:]))
''' % ROOT

# A ``pm`` held while it holds the migration lock and is writing its
# journal: its temp file (migration.json.tmp-<pid>) is in the destination,
# as when a second migration once read it as "not empty".
HOLD_IN_JOURNAL = r'''
import json, os, sys, time
sys.path.insert(0, %r)
from pmtool import home
_write = home.write_json_atomic
def write_json_atomic(path, data):
    if os.path.basename(path) == home.JOURNAL and not os.path.exists(
            os.environ["GATE_READY"]):
        with open("%%s.tmp-%%d" %% (path, os.getpid()), "w") as f:
            json.dump(data, f)
        open(os.environ["GATE_READY"], "w").close()
        end = time.monotonic() + 60
        while not os.path.exists(os.environ["GATE_GO"]) and \
                time.monotonic() < end:
            time.sleep(0.02)
    return _write(path, data)
home.write_json_atomic = write_json_atomic
from pmtool.cli import main
sys.exit(main(sys.argv[1:]))
''' % ROOT

MOVED = "the data has already moved to"
RUNNING = "another `pm home migrate` (or `--rollback`) is running on"


def tasks(path):
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        return {r[0] for r in conn.execute("SELECT slug FROM tasks")}
    finally:
        conn.close()


def wait_for(path, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if os.path.exists(path):
            return True
        time.sleep(0.02)
    return False


class RaceCase(HomeCase):
    def setUp(self):
        super().setUp()
        self.new_db = os.path.join(self.new, "pm.db")
        self.old_db = os.path.join(self.old, "pm.db")
        self.gate_py = os.path.join(self.tmp, "gate.py")
        with open(self.gate_py, "w") as f:
            f.write(GATE)

    def seed_small(self):
        """The old home with a small database (a migration of it takes a
        fraction of a second, which is when two at once collided)."""
        from pmtool import db
        os.makedirs(self.old)
        conn = db.connect(self.old_db)
        try:
            db.upsert_project(conn, "demo", goal="g")
            db.add_task(conn, "demo", "t1", "First")
            db.add_task(conn, "demo", "t2", "Second")
        finally:
            conn.close()

    def gated(self, *argv, script=None):
        """``pm argv`` held before the migration lock (or where ``script``
        holds it): ``(process, go)``; touch ``go`` to let it on."""
        ready = os.path.join(self.tmp, "ready-%d" % time.monotonic_ns())
        go = ready + ".go"
        p = subprocess.Popen(
            [sys.executable, script or self.gate_py] + list(argv),
            env=dict(self.env, GATE_READY=ready, GATE_GO=go), cwd=self.tmp,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        self.assertTrue(wait_for(ready), "the gated pm never got there")
        return p, go

    def release(self, p, go):
        open(go, "w").close()
        out, err = p.communicate(timeout=120)
        return p.returncode, out, err

    def tree_of(self, folder):
        return sorted(os.listdir(folder))


class MigrateAfterMigrateTest(RaceCase):
    def test_checked_before_another_ran_refuses_after_it(self):
        """The reported interleaving: A passes its checks, B migrates to
        the end, a task is written to the new database, A goes on. A
        refuses plainly and the task is still there."""
        self.seed_small()
        a, go = self.gated("home", "migrate")
        self.pm("home", "migrate")
        self.pm("-p", "demo", "task", "add", "after-move", "Written after")
        before = rows(self.new_db)
        pointer = home.read_json(os.path.join(self.old, home.POINTER))
        code, out, err = self.release(a, go)
        self.assertEqual(code, 2, out + err)
        self.assertIn("nothing to migrate: %s ~/.skillpm; nothing to do"
                      % MOVED, err)
        self.assertNotIn("Done", out)
        self.assertIn("after-move", tasks(self.new_db))
        self.assertEqual(rows(self.new_db), before)
        self.assertEqual(home.read_json(os.path.join(self.old, home.POINTER)),
                         pointer)
        self.assertFalse(os.path.exists(os.path.join(self.new,
                                                     home.JOURNAL)))
        self.assertEqual(self.state(), "migrated")

    def test_checked_before_a_move_elsewhere_refuses(self):
        """A passes its checks for ~/.skillpm; B moves the data to
        another folder (--to); A must not copy the frozen database into
        ~/.skillpm (pm would then use that stale copy)."""
        self.seed_small()
        a, go = self.gated("home", "migrate")
        other = os.path.join(self.user, "elsewhere")
        self.pm("home", "migrate", "--to", other)
        self.pm("-p", "demo", "task", "add", "after-move", "Written after")
        code, out, err = self.release(a, go)
        self.assertEqual(code, 2, out + err)
        self.assertIn(MOVED + " ~/elsewhere", err)
        self.assertFalse(os.path.exists(self.new_db))
        self.assertIn("after-move", tasks(os.path.join(other, "pm.db")))
        self.assertEqual(hm.status(self.env)["db"],
                         os.path.join(other, "pm.db"))

    def test_resume_checked_before_another_resume_refuses(self):
        """Two resumes of a killed migration: the one that decided first
        but locked second finds it finished and copies nothing."""
        self.seed_small()
        self.pm("home", "migrate", rc=137,
                env=dict(self.env, PM_HOME_MIGRATE_FAULT="copy_files:kill"))
        a, go = self.gated("home", "migrate")
        self.pm("home", "migrate")
        self.pm("-p", "demo", "task", "add", "after-move", "Written after")
        before = rows(self.new_db)
        code, out, err = self.release(a, go)
        self.assertEqual(code, 2, out + err)
        self.assertIn(MOVED, err)
        self.assertEqual(rows(self.new_db), before)

    def test_a_write_after_the_first_survives_the_second(self):
        """In-process: the second migration's lock is taken only once the
        first one has finished and a task was written (its checks passed
        before). The second refuses; every row written stays."""
        self.seed_small()
        flock = hm._Run.flock
        ran = []

        def first_then_lock(r):
            if not ran:
                ran.append(1)
                self.pm("home", "migrate")
                self.pm("-p", "demo", "task", "add", "w1", "W1")
            return flock(r)

        with mock.patch.dict(os.environ, {"HOME": self.user}), \
                mock.patch.object(hm._Run, "flock", first_then_lock):
            with self.assertRaises(hm.MigrateError) as cm:
                hm.migrate(self.old, self.new)
        self.assertTrue(ran)
        self.assertIn(MOVED, str(cm.exception))
        self.assertEqual(tasks(self.new_db), {"t1", "t2", "w1"})
        self.pm("-p", "demo", "task", "add", "w2", "W2")
        self.assertEqual(tasks(self.new_db), {"t1", "t2", "w1", "w2"})

    def test_two_migrations_started_together(self):
        """Many rounds of two ``pm home migrate`` started at once. The
        loser refuses in whichever way its timing gives, all correct: at
        the migration lock ("is running on"), at its unlocked checks ("not
        migrating: ... is running on", or the winner's files make the
        destination "not empty"), or after the winner finished ("already
        moved to", "the data is the SkillPM home"). So what is asserted is
        the outcome, on the data: one migrated (exit 0), the other refused
        (exit 2, an error line, no traceback, no "Done"), pm uses the new
        database, the old one is frozen and refuses a raw write, and a task
        written after both is kept. The loser's sentence used to be
        asserted and a fourth correct refusal failed the run under load."""
        rounds = 20
        for i in range(rounds):
            with self.subTest(round=i):
                for p in (self.old, self.new):
                    if os.path.exists(p):
                        shutil.rmtree(p)
                self.seed_small()
                ps = [subprocess.Popen(
                    [sys.executable, PM, "home", "migrate"], env=self.env,
                    cwd=self.tmp, text=True, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE) for _ in range(2)]
                res = []
                for p in ps:
                    out, err = p.communicate(timeout=120)
                    res.append((p.returncode, out, err))
                said = "\n".join("process %d: exit %s\n stdout: %r\n stderr: %r"
                                 % (n, rc, out, err)
                                 for n, (rc, out, err) in enumerate(res))
                self.assertEqual(sorted(r[0] for r in res), [0, 2], said)
                won = [r for r in res if r[0] == 0][0]
                lost = [r for r in res if r[0] == 2][0]
                self.assertIn("Done: pm now uses", won[1], said)
                self.assertIn("pm: error: ", lost[2], said)
                self.assertNotIn("Traceback", lost[2], said)
                self.assertNotIn("Done", lost[1], said)
                # Never sent to another folder because the winner's files
                # were in this one (migration.json.tmp-<pid>).
                self.assertNotIn("--to", lost[2], said)
                self.assertNotIn("not empty", lost[2], said)
                # The data: one live database, the new one.
                s = hm.status(self.env)
                self.assertEqual((s["state"], s["db"], s["journal"]),
                                 ("migrated", self.new_db, None), said)
                self.assertTrue(hm.frozen(self.old_db), said)
                with self.assertRaises(sqlite3.DatabaseError, msg=said):
                    c = sqlite3.connect(self.old_db)
                    try:
                        c.execute("INSERT INTO tasks (id, project, slug, title)"
                                  " VALUES ('x', 'demo', 'raw', 'Raw')")
                        c.commit()
                    finally:
                        c.close()
                self.pm("-p", "demo", "task", "add", "after", "After")
                self.assertEqual(tasks(self.new_db), {"t1", "t2", "after"}, said)
                self.assertEqual(tasks(self.old_db), {"t1", "t2"}, said)


class LoserMessageTest(RaceCase):
    """A migration that loses to a running one says so, with the winner's
    pid, and never suggests another folder: it used to read the winner's
    journal temp file as "the destination is not empty
    (migration.json.tmp-N): pick an empty folder with --to PATH"."""

    def test_second_migration_while_the_first_writes_its_journal(self):
        self.seed_small()
        hold = os.path.join(self.tmp, "hold.py")
        with open(hold, "w") as f:
            f.write(HOLD_IN_JOURNAL)
        a, go = self.gated("home", "migrate", script=hold)
        self.assertIn("migration.json.tmp-%d" % a.pid, os.listdir(self.new))
        b = self.pm("home", "migrate", rc=2)
        self.assertIn(RUNNING, b.stderr)
        self.assertIn("(pid %d)" % a.pid, b.stderr)
        self.assertNotIn("--to", b.stderr)
        self.assertNotIn("not empty", b.stderr)
        self.assertNotIn("Traceback", b.stderr)
        # The dry run says the same.
        d = self.pm("home", "migrate", "--dry-run", rc=1)
        self.assertIn(RUNNING, d.stdout)
        self.assertNotIn("--to PATH", d.stdout.split("Would refuse:")[-1])
        code, out, err = self.release(a, go)
        self.assertEqual(code, 0, out + err)
        self.assertIn("Done: pm now uses", out)
        self.assertEqual(self.state(), "migrated")

    def test_refused_at_the_lock_names_the_holder(self):
        """A run that passed its checks and then finds the lock taken
        names the pid the holder wrote in the lock file."""
        self.seed_small()
        os.makedirs(self.new)
        ready = os.path.join(self.tmp, "holder-ready")
        go = ready + ".go"
        holder = subprocess.Popen([sys.executable, "-c", HOLD_LOCK % (
            os.path.join(self.new, hm.LOCK_NAME), ready, go)], cwd=self.tmp)
        self.addCleanup(lambda: holder.poll() is None and holder.kill())
        self.assertTrue(wait_for(ready), "the lock holder never got there")
        try:
            with self.assertRaises(hm.MigrateError) as cm:
                hm._Run(self.old, self.new).flock()
            self.assertEqual(hm.runner(self.new), (True, holder.pid))
        finally:
            open(go, "w").close()
            holder.wait(timeout=60)
        self.assertIn(RUNNING, str(cm.exception))
        self.assertIn("(pid %d)" % holder.pid, str(cm.exception))
        self.assertEqual(hm.runner(self.new), (False, None))


# Holds the migration lock as a migration does (its pid in the file) until
# the go file appears, or a deadline.
HOLD_LOCK = r'''
import fcntl, os, time
f = open(%r, "a+")
fcntl.flock(f.fileno(), fcntl.LOCK_EX)
f.truncate(0); f.write("%%d\n" %% os.getpid()); f.flush()
open(%r, "w").close()
end = time.monotonic() + 60
while not os.path.exists(%r) and time.monotonic() < end:
    time.sleep(0.02)
'''


class VanishedFileTest(unittest.TestCase):
    def test_a_file_gone_between_check_and_size_counts_zero(self):
        """A migration racing another once failed with a bare "[Errno 2]":
        a size read after an exists check, of a file the other process
        removed in between (SQLite drops pm.db-wal and -shm on close)."""
        with mock.patch("os.path.getsize", side_effect=FileNotFoundError(
                2, "No such file or directory")):
            self.assertEqual(hm._size(__file__), 0)
            self.assertEqual(hm._getsize(__file__), 0)


class RollbackRaceTest(RaceCase):
    def test_rollback_decided_before_a_resume_finished_refuses(self):
        """A rollback that read the killed migration's journal before a
        resume finished it, and gets the lock after a task was written to
        the new database: it refuses (the task would be lost), the new
        database stays in use."""
        self.seed_small()
        self.pm("home", "migrate", rc=137,
                env=dict(self.env, PM_HOME_MIGRATE_FAULT="copy_files:kill"))
        rb, go = self.gated("home", "migrate", "--rollback")
        self.pm("home", "migrate")
        self.pm("-p", "demo", "task", "add", "after-move", "Written after")
        before = rows(self.new_db)
        code, out, err = self.release(rb, go)
        self.assertEqual(code, 2, out + err)
        self.assertIn("written after the migration", err)
        self.assertEqual(rows(self.new_db), before)
        self.assertTrue(hm.frozen(self.old_db))
        self.assertEqual(self.state(), "migrated")
        self.assertFalse(os.path.exists(os.path.join(self.new,
                                                     home.JOURNAL)))

    def test_two_rollbacks(self):
        """Two rollbacks of a finished migration: the second, which
        decided before the first finished, finds nothing to roll back and
        leaves no journal behind (pm keeps working)."""
        self.seed_small()
        self.pm("home", "migrate")
        rb, go = self.gated("home", "migrate", "--rollback")
        self.pm("home", "migrate", "--rollback")
        code, out, err = self.release(rb, go)
        self.assertEqual(code, 2, out + err)
        self.assertIn("there is no migration", err)
        self.assertFalse(os.path.exists(os.path.join(self.new,
                                                     home.JOURNAL)))
        self.assertEqual(self.state(), "old")
        self.pm("-p", "demo", "task", "add", "after", "After")
        self.assertIn("after", tasks(self.old_db))

    def test_rollback_then_a_held_migrate_moves_the_live_data(self):
        """A migrate that decided before a migrate and its rollback both
        ran: the old home is live again, so it migrates, with everything
        written to it after the rollback."""
        self.seed_small()
        a, go = self.gated("home", "migrate")
        self.pm("home", "migrate")
        self.pm("home", "migrate", "--rollback")
        self.pm("-p", "demo", "task", "add", "after-rb", "After rollback")
        code, out, err = self.release(a, go)
        self.assertEqual(code, 0, out + err)
        self.assertIn("after-rb", tasks(self.new_db))

    def test_rollback_dry_run_says_it_would_refuse(self):
        self.seed_small()
        self.pm("home", "migrate")
        p = self.pm("home", "migrate", "--rollback", "--dry-run")
        self.assertNotIn("Would refuse", p.stdout)
        self.pm("-p", "demo", "task", "add", "t3", "Third")
        p = self.pm("home", "migrate", "--rollback", "--dry-run", rc=1)
        self.assertIn("Would refuse:", p.stdout)
        self.assertIn("written after the migration", p.stdout)
        self.assertEqual(self.state(), "migrated")


class OverwriteRefusalTest(RaceCase):
    """The second line, reached with the checks out of the way."""

    def test_migrate_with_the_checks_bypassed_replaces_nothing(self):
        self.seed_small()
        self.pm("home", "migrate")
        self.pm("-p", "demo", "task", "add", "after-move", "Written after")
        before = rows(self.new_db)
        pointer_file = os.path.join(self.old, home.POINTER)
        with open(pointer_file, "rb") as f:
            pointer = f.read()
        listing = self.tree_of(self.new)
        with mock.patch.dict(os.environ, {"HOME": self.user}), \
                mock.patch.object(hm, "_preflight",
                                  return_value={"problems": []}):
            with self.assertRaises(hm.MigrateError) as cm:
                hm.migrate(self.old, self.new)
        msg = str(cm.exception)
        self.assertIn("not replacing the database in %s" % self.new, msg)
        self.assertIn("a finished migration's database is in use", msg)
        self.assertEqual(rows(self.new_db), before)
        with open(pointer_file, "rb") as f:
            self.assertEqual(f.read(), pointer)
        self.assertEqual(self.tree_of(self.new), listing)

    def _run(self, journal=None):
        os.makedirs(self.new, exist_ok=True)
        r = hm._Run(self.old, self.new)
        r.journal = {"started": "now", "pid": os.getpid(), "steps": []}
        with open(r.journal_path, "w") as f:
            json.dump(r.journal, f)
        r.adopt(journal)
        return r

    def _db(self, value):
        os.makedirs(self.new, exist_ok=True)
        conn = sqlite3.connect(self.new_db)
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS t (x TEXT)")
            conn.execute("INSERT INTO t VALUES (?)", (value,))
            conn.commit()
        finally:
            conn.close()

    def snap(self):
        return rows(self.new_db)["tables"]

    def test_a_database_this_run_did_not_place(self):
        r = self._run()
        self.assertEqual(hm.overwrite_problems(r), [])
        self._db("someone else's")
        self.assertIn("this migration did not put it there",
                      " ".join(hm.overwrite_problems(r)))
        with self.assertRaises(hm.MigrateError):
            hm._check_overwrite(r)

    def test_a_placed_database_that_changed(self):
        self._db("placed")
        placed = self.snap()
        r = self._run({"steps": ["place_db"], "placed": placed})
        self.assertEqual(hm.overwrite_problems(r), [])
        self._db("written since")
        self.assertIn("changed since this migration put it there",
                      " ".join(hm.overwrite_problems(r)))
        # Killed between recording the next placement and the rename: the
        # file on disk is still the earlier placement, which is accepted.
        r = self._run({"steps": ["place_db"], "placing": self.snap(),
                       "placed": placed})
        self.assertEqual(hm.overwrite_problems(r), [])

    def test_a_marker_or_a_journal_not_this_runs(self):
        r = self._run()
        with open(os.path.join(self.new, home.MARKER), "w") as f:
            f.write("{}")
        self.assertIn("a finished migration's database is in use",
                      " ".join(hm.overwrite_problems(r)))
        os.unlink(os.path.join(self.new, home.MARKER))
        with open(r.journal_path, "w") as f:
            json.dump({"started": "other", "pid": 1}, f)
        self.assertIn("is not this run's",
                      " ".join(hm.overwrite_problems(r)))
        self.assertEqual(hm.overwrite_problems(r, journal_written=False), [])


class DryRunTest(RaceCase):
    def test_dry_run_sees_a_running_migration(self):
        """While a migration holds the lock, the dry run says it would
        refuse instead of offering to resume it."""
        import fcntl
        self.seed_small()
        self.pm("home", "migrate", rc=137,
                env=dict(self.env, PM_HOME_MIGRATE_FAULT="copy_files:kill"))
        with open(os.path.join(self.new, ".migration.lock"), "a+") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            p = self.pm("home", "migrate", "--dry-run", rc=1)
            self.assertIn("Would refuse:", p.stdout)
            self.assertIn("is running on", p.stdout)
            p = self.pm("home", "migrate", "--rollback", "--dry-run", rc=1)
            self.assertIn("is running on", p.stdout)
        p = self.pm("home", "migrate", "--dry-run")
        self.assertIn("This resumes the interrupted migration", p.stdout)


if __name__ == "__main__":
    unittest.main()
