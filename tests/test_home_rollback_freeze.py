"""``pm home migrate --rollback`` freezes the new database before it lets
go of it (rollback-freeze-before-move-aside), and every command's
unfinished-migration refusal comes before its usage error.

The gap: the rollback checked "nothing new in the new database" under
``BEGIN EXCLUSIVE``, then rolled that transaction back and moved the file
aside. A ``pm`` that had opened the new database before the rollback's
journal (so the resolver's refusal never reached it) and was waiting on
SQLite's busy timeout committed in between; its write went into the copy
set aside and it said it had succeeded. Now the freeze triggers are
committed in that same transaction: the writer gets a plain refusal.

The gates are scripts that patch pm's own functions to wait for a file
(as tests/test_home_migrate_races.py does); nothing in pm sleeps for
them. Temp HOME only, as tests/test_home.py."""

import json
import os
import sqlite3
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor

from pmtool import home, home_migrate as hm
from tests.test_home import PM, ROOT, HomeCase, rows, tree
from tests.test_home_migrate_races import RaceCase, tasks, wait_for

REFUSE = "has started and not finished"
ROLLING = "SkillPM is rolling back the move of its data to this database"
MOVED_DB = "SkillPM moved this database to"

# A `pm task add` that has opened its database (and read from it) and
# stops right before its write transaction until W_GO exists: it resolved the home before the rollback (or
# migration) started, as a command started a moment earlier has.
WRITER = r'''
import os, sys, time
sys.path.insert(0, %r)
from pmtool import db
_sprint = db.active_sprint  # read by `task add` right before its write
def wait(name):
    end = time.monotonic() + 60
    while not os.path.exists(os.environ[name]) and time.monotonic() < end:
        time.sleep(0.02)
def active_sprint(*a, **k):
    open(os.environ["W_READY"], "w").close()
    wait("W_GO")
    open(os.environ["W_TRYING"], "w").close()
    return _sprint(*a, **k)
db.active_sprint = active_sprint
from pmtool.cli import main
try:
    code = main(sys.argv[1:])
finally:
    open(os.environ["W_DONE"], "w").close()
sys.exit(code)
''' % ROOT

# `pm home migrate [--rollback]` that, once it holds the database lock it
# decides under, says so (G_LOCKED) and waits until the writer is trying
# to write (blocked on that lock); a rollback then waits again right
# before it moves the files aside until the writer has finished.
GATE = r'''
import os, sys, time
sys.path.insert(0, %r)
from pmtool import home_migrate as hm
def wait(name):
    end = time.monotonic() + 60
    while not os.path.exists(os.environ[name]) and time.monotonic() < end:
        time.sleep(0.02)
def locked():
    open(os.environ["G_LOCKED"], "w").close()
    wait("W_TRYING")
    time.sleep(0.3)  # the writer is in its busy wait now
_check = hm._new_db_problems
def new_db_problems(*a, **k):
    out = _check(*a, **k)
    locked()
    return out
hm._new_db_problems = new_db_problems
_fault = hm._fault
def fault(step):
    if step == "copy_db":
        locked()
    return _fault(step)
hm._fault = fault
_stamp = hm._stamp
def stamp():
    wait("W_DONE")  # before the move aside
    return _stamp()
hm._stamp = stamp
from pmtool.cli import main
sys.exit(main(sys.argv[1:]))
''' % ROOT


class HeldWriterTest(RaceCase):
    def setUp(self):
        super().setUp()
        self.files = {}
        for name in ("W_READY", "W_GO", "W_TRYING", "W_DONE", "G_LOCKED"):
            self.files[name] = os.path.join(self.tmp, name.lower())
        for name, text in (("writer.py", WRITER), ("gate2.py", GATE)):
            with open(os.path.join(self.tmp, name), "w") as f:
                f.write(text)

    def popen(self, script, *argv):
        p = subprocess.Popen(
            [sys.executable, os.path.join(self.tmp, script)] + list(argv),
            env=dict(self.env, **self.files), cwd=self.tmp, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        return p

    def race(self, *migrate_argv):
        """The writer opens the database pm uses now, then the migration
        (or rollback) takes its lock; the writer writes while it is held.
        ``((code, out, err) of the writer, of the migration)``."""
        w = self.popen("writer.py", "-p", "demo", "task", "add", "held",
                       "Held writer")
        self.assertTrue(wait_for(self.files["W_READY"]), "writer never ready")
        m = self.popen("gate2.py", "home", "migrate", *migrate_argv)
        self.assertTrue(wait_for(self.files["G_LOCKED"]), "never locked")
        open(self.files["W_GO"], "w").close()
        wout, werr = w.communicate(timeout=120)
        mout, merr = m.communicate(timeout=120)
        return (w.returncode, wout, werr), (m.returncode, mout, merr)

    def aside_db(self):
        names = [n for n in os.listdir(self.new)
                 if n.startswith(home.ROLLED_BACK_PREFIX)]
        self.assertEqual(len(names), 1, names)
        return os.path.join(self.new, names[0], "pm.db")

    def test_writer_waiting_on_the_rollback_is_refused(self):
        """Fails before the fix: the writer exits 0 ("added") and its task
        is only in the copy the rollback set aside."""
        self.seed_small()
        self.pm("home", "migrate")
        (wc, wout, werr), (mc, mout, merr) = self.race("--rollback")
        self.assertEqual(mc, 0, mout + merr)
        self.assertEqual(self.state(), "old")
        self.assertNotIn("held", tasks(self.aside_db()),
                         "the write went into the copy set aside")
        self.assertNotIn("held", tasks(self.old_db))
        self.assertEqual(wc, 2, "the writer was told it succeeded:\n"
                         + wout + werr)
        # The freeze refused its write; by the time pm reported it the
        # rollback's journal said why, so that is what it printed.
        self.assertIn("pm: error: a SkillPM home migration from", werr)
        self.assertIn(REFUSE, werr)
        # Run again, it lands in the data pm uses.
        self.pm("-p", "demo", "task", "add", "held", "Held writer")
        self.assertIn("held", tasks(self.old_db))
        # The copy set aside stays frozen, with the words a writer that
        # gets there after the journal is gone sees; the old one is live.
        self.assertEqual(hm.frozen_to(self.aside_db()), self.old_db)
        conn = sqlite3.connect(self.aside_db())
        try:
            with self.assertRaises(sqlite3.DatabaseError) as cm:
                conn.execute("DELETE FROM tasks")
        finally:
            conn.close()
        self.assertIn(ROLLING, str(cm.exception))
        self.assertIn("run the command again", str(cm.exception))
        self.assertFalse(hm.frozen(self.old_db))

    def test_writer_waiting_on_the_migration_is_refused(self):
        """The mirror image: the migration holds BEGIN EXCLUSIVE on the old
        database from before its copy until the freeze is committed, so a
        writer that opened it before waits and then hits the triggers;
        nothing is written to the old database after it was copied."""
        self.seed_small()
        before = rows(self.old_db)
        (wc, wout, werr), (mc, mout, merr) = self.race()
        self.assertEqual(mc, 0, mout + merr)
        self.assertEqual(wc, 2, wout + werr)
        self.assertIn(MOVED_DB, werr)
        self.assertEqual(rows(self.old_db), before)
        self.assertNotIn("held", tasks(self.new_db))
        self.pm("-p", "demo", "task", "add", "held", "Held writer")
        self.assertIn("held", tasks(self.new_db))


class RollbackKillTest(HomeCase):
    """A finished migration's rollback killed (or failing) after each of
    its steps from the freeze on: every pm command refuses, `pm home
    migrate` says to finish the rollback, and running the rollback again
    finishes it with the old database live and unfrozen."""

    def check(self, step, how):
        old_db = self.seed_old()
        new_db = os.path.join(self.new, "pm.db")
        self.pm("home", "migrate")
        before = rows(new_db)
        p = self.pm("home", "migrate", "--rollback", rc=None,
                    env=dict(self.env,
                             PM_HOME_MIGRATE_FAULT="%s:%s" % (step, how)))
        self.assertEqual(p.returncode, 137 if how == "kill" else 2,
                         p.stdout + p.stderr)
        if step == "rb_frozen":
            self.assertEqual(hm.frozen_to(new_db), old_db)
        p = self.pm("-p", "demo", "task", "add", "x", "X", rc=2)
        self.assertIn(REFUSE, p.stderr)
        p = self.pm("home", "migrate", rc=2)
        self.assertIn("stopped before it finished: run `pm home migrate "
                      "--rollback` again", p.stderr)
        p = self.pm("home", "migrate", "--dry-run", rc=1)
        self.assertIn("stopped before it finished", p.stdout)
        self.pm("home", "migrate", "--rollback")
        self.assertEqual(self.state(), "old")
        self.assertFalse(hm.frozen(old_db))
        self.assertFalse(os.path.exists(os.path.join(self.new,
                                                     home.JOURNAL)))
        aside = [n for n in os.listdir(self.new)
                 if n.startswith(home.ROLLED_BACK_PREFIX)]
        self.assertEqual(len(aside), 1, aside)
        self.assertEqual(rows(os.path.join(self.new, aside[0], "pm.db")),
                         before)
        self.pm("-p", "demo", "task", "add", "y", "Y")
        self.assertIn("y", tasks(old_db))

    def test_kill_after_each_rollback_step(self):
        for step in ("rb_frozen", "rb_moved", "rb_unfrozen"):
            with self.subTest(step=step):
                self.check(step, "kill")
                self.reset()

    def test_failure_after_the_freeze(self):
        self.check("rb_frozen", "raise")

    def reset(self):
        import shutil
        for p in (self.old, self.new):
            if os.path.exists(p):
                shutil.rmtree(p)


# Every command path of the parser (plugins off), groups included.
COMMANDS = r'''
import argparse, json
from pmtool import cli
out = []
def walk(p, path):
    subs = [a for a in p._actions if isinstance(a, argparse._SubParsersAction)]
    if path:
        out.append(path)
    if subs:
        for name, sp in subs[0].choices.items():
            walk(sp, path + [name])
walk(cli.build_parser([], plugins=False), [])
print(json.dumps(out))
'''


class EveryCommandRefusesFirstTest(HomeCase):
    """Every command of the parser, typed with no arguments at all while
    a migration is unfinished: the migration's refusal (exit 2), never
    argparse's usage error first, and nothing changes in either home. A
    command added later is in the parser, so it is covered."""

    # They answer without pm's data (exit 0 allowed), or are the move.
    NO_DATA = {("home",), ("help",), ("version",), ("qa", "checklist")}

    def commands(self):
        p = subprocess.run([sys.executable, "-c", COMMANDS], env=dict(
            self.env, PYTHONPATH=ROOT), cwd=self.tmp, text=True,
            capture_output=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_every_command_with_no_arguments(self):
        old_db = self.seed_old()
        p = self.pm("home", "migrate", rc=None,
                    env=dict(self.env, PM_HOME_MIGRATE_FAULT="copy_db:kill"))
        self.assertEqual(p.returncode, 137, p.stderr)
        commands = self.commands()
        self.assertIn(["insights", "answer"], commands)
        self.assertGreater(len(commands), 150)
        before = (tree(self.old), tree(self.new), rows(old_db))

        def one(path):
            if any(tuple(path[:n]) in self.NO_DATA for n in (1, 2)):
                return None
            argv = ["-p", "demo"] + path
            try:
                p = subprocess.run([sys.executable, PM] + argv, env=self.env,
                                   cwd=self.tmp, text=True,
                                   capture_output=True, timeout=60)
            except subprocess.TimeoutExpired:
                return " ".join(path), "timeout", ""
            if p.returncode != 2 or REFUSE not in p.stderr \
                    or "usage:" in p.stderr:
                return " ".join(path), p.returncode, (p.stdout +
                                                      p.stderr)[-200:]
            return None
        with ThreadPoolExecutor(4) as ex:
            bad = [r for r in ex.map(one, commands) if r]
        self.assertEqual(bad, [], "\n".join(map(repr, bad)))
        self.assertEqual((tree(self.old), tree(self.new), rows(old_db)),
                         before)

    def test_usage_errors_are_kept_otherwise(self):
        """No migration: the usage error as before; mid-migration, `pm
        home` keeps its own."""
        self.seed_old()
        p = self.pm("insights", "answer", rc=2)
        self.assertIn("usage:", p.stderr)
        self.assertNotIn(REFUSE, p.stderr)
        self.pm("home", "migrate", rc=None,
                env=dict(self.env, PM_HOME_MIGRATE_FAULT="copy_db:kill"))
        p = self.pm("insights", "answer", rc=2)
        self.assertIn(REFUSE, p.stderr)
        self.assertNotIn("usage:", p.stderr)
        p = self.pm("--json", "insights", "answer", rc=2)
        self.assertIn(REFUSE, json.loads(p.stdout)["error"])
        p = self.pm("home", "migrate", "--bogus", rc=2)
        self.assertIn("usage:", p.stderr)


if __name__ == "__main__":
    unittest.main()
