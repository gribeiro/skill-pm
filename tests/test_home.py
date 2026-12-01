"""The SkillPM home (pmtool.home, pmtool.home_migrate, pm home): the
resolution order, never two databases (concurrent processes, a frozen old
database, a pointer), the migration's copy, checks and path rewrites, and
an interrupted migration killed after every step, then resumed or rolled
back.

Every test works in a temp HOME: subprocesses get ``HOME`` set to it and
no ``PM_DB``/``PM_HOME``; in-process calls pass explicit paths or an
``env``. Secrets use the file backend only, never the Keychain."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from pmtool import db, home, home_migrate as hm, secrets_store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PM = os.path.join(ROOT, "bin", "pm")


def clean_env(user_home, **extra):
    env = {"HOME": user_home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
           "PM_SECRETS": "file", "PM_NO_PLUGINS": "1",
           "TMPDIR": os.environ.get("TMPDIR", "/tmp")}
    for k in ("PM_SERVE_MAX_S", "PM_TEST_PID"):  # a test's server ends
        if os.environ.get(k):                     # by itself (and with it)
            env[k] = os.environ[k]
    env.update(extra)
    return env


def seed(old):
    """An old home with a database and run files, with paths into it in
    events, prefs, a task's notes and the state files."""
    os.makedirs(old, exist_ok=True)
    path = os.path.join(old, "pm.db")
    conn = db.connect(path)
    try:
        db.upsert_project(conn, "demo", goal="ship it")
        db.add_task(conn, "demo", "t1", "First task")
        db.add_task(conn, "demo", "t2", "Second task")
        db.update_task(conn, "demo", "t1",
                       notes="log was at %s/workers/demo/t1.log" % old)
        tid = db.task_id("demo", "t1")
        db.log_event(conn, "demo", "run_start", tid, {
            "run": 1, "transcript": old + "/workers/demo/t1.log",
            "worktree": "/elsewhere/wt/t1",
            "brief_file": old + "/workers/demo/t1.brief.md"})
        db.log_event(conn, "demo", "run_transcript", tid, {
            "run": 1, "archive": old + "/transcripts/demo/t1-run1.jsonl"})
        with conn:
            conn.execute(
                "INSERT INTO prefs (scope, project, key, value, updated)"
                " VALUES ('global', '', 'plugins.test_records', ?, ?)",
                (json.dumps([{"name": "x", "path": old + "/plugins/x"}]),
                 db.now()))
    finally:
        conn.close()
    files = {
        "workers/demo/t1.json": json.dumps(
            {"status": "done", "transcript": old + "/workers/demo/t1.log"}),
        "workers/demo/t1.log": "worker log\n",
        "squads/demo/lead.log": "lead log\n",
        "transcripts/demo/t1-run1.jsonl": json.dumps(
            {"type": "pm-transcript", "source": old + "/workers/demo/t1.log"},
            sort_keys=True) + "\n" + '{"type": "pm-item"}\n',
        "plugins/x/pm-plugin.json": "{}\n",
        "plugin-data/x/state.txt": "x\n",
        "templates/tasks/bug.md": "# bug\n",
        "backups/pm-before-rename.db": "not really a db\n",
        "serve.json": json.dumps({"pid": 999999, "port": 1}),
        "serve.log": "old server log\n",
        "merge-demo.lock": "",
    }
    for rel, text in files.items():
        p = os.path.join(old, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
    store = secrets_store.FileBackend(os.path.join(old, "secrets.json"))
    store.set_key("m1", "sk-test-not-a-real-key-123456")
    return path


def rows(path):
    conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        return hm.snapshot(conn)
    finally:
        conn.close()


DB_SIDE = ("pm.db", "pm.db-wal", "pm.db-shm")


def tree(root):
    """Every file under ``root`` and its bytes, except the database's own
    files (compared by :func:`rows`: opening a WAL database, even read-only,
    can write its -wal and -shm files)."""
    out = {}
    for base, _, names in os.walk(root):
        for n in names:
            if n in DB_SIDE:
                continue
            p = os.path.join(base, n)
            if os.path.islink(p):
                out[os.path.relpath(p, root)] = "-> " + os.readlink(p)
                continue
            with open(p, "rb") as f:
                out[os.path.relpath(p, root)] = f.read()
    return out


class HomeCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.user = os.path.join(self.tmp, "user")
        os.makedirs(self.user)
        self.old = os.path.join(self.user, ".claude", "pm")
        self.new = os.path.join(self.user, ".skillpm")
        self.env = clean_env(self.user)

    def pm(self, *argv, rc=0, env=None):
        proc = subprocess.run([sys.executable, PM] + list(argv),
                              env=env or self.env, cwd=self.tmp, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=120)
        if rc is not None:
            self.assertEqual(proc.returncode, rc,
                             "pm %s\n%s\n%s" % (" ".join(argv), proc.stdout,
                                                proc.stderr))
        return proc

    def seed_old(self):
        return seed(self.old)

    def state(self):
        """``pm home status --json``'s state, computed in-process for this
        HOME (as the CLI does; the CLI itself is tested in StatusTest)."""
        return hm.status(self.env)["state"]


class ResolveTest(HomeCase):
    def test_order(self):
        e = dict(self.env)
        r = home.resolve(e)
        self.assertEqual((r.source, r.db), ("fresh", os.path.join(
            self.new, "pm.db")))
        os.makedirs(self.old)
        open(os.path.join(self.old, "pm.db"), "w").close()
        r = home.resolve(e)
        self.assertEqual((r.source, r.home), ("old", self.old))
        os.makedirs(self.new)
        open(os.path.join(self.new, "pm.db"), "w").close()
        self.assertEqual(home.resolve(e).source, "new")
        os.unlink(os.path.join(self.new, "pm.db"))
        home.write_json_atomic(os.path.join(self.new, home.MARKER), {})
        self.assertEqual(home.resolve(e).source, "new")
        r = home.resolve(dict(e, PM_HOME=os.path.join(self.tmp, "ph")))
        self.assertEqual((r.source, r.db), ("PM_HOME", os.path.join(
            self.tmp, "ph", "pm.db")))
        r = home.resolve(dict(e, PM_HOME=os.path.join(self.tmp, "ph"),
                              PM_DB="~/x.db"))
        self.assertEqual((r.source, r.db, r.home),
                         ("PM_DB", os.path.join(self.user, "x.db"),
                          os.path.join(self.tmp, "ph")))
        r = home.resolve(dict(e, PM_DB=os.path.join(self.tmp, "d", "a.db")))
        self.assertEqual(r.home, os.path.join(self.tmp, "d"))

    def test_journal_refuses_and_pointer_follows(self):
        e = dict(self.env)
        os.makedirs(self.old)
        open(os.path.join(self.old, "pm.db"), "w").close()
        home.write_json_atomic(os.path.join(self.new, home.JOURNAL),
                               {"from": self.old, "step": "copy_db"})
        with self.assertRaises(home.MigrationInProgress) as cm:
            home.resolve(e)
        self.assertIn("pm home migrate --rollback", str(cm.exception))
        self.assertEqual(home.resolve(e, strict=False).source, "old")
        os.unlink(os.path.join(self.new, home.JOURNAL))
        # --to elsewhere: the pointer names it; no marker yet: refused.
        dest = os.path.join(self.tmp, "elsewhere")
        home.write_json_atomic(os.path.join(self.old, home.POINTER),
                               {"to": dest, "state": "migrating"})
        with self.assertRaises(home.MigrationInProgress):
            home.resolve(e)
        home.write_json_atomic(os.path.join(dest, home.MARKER), {})
        r = home.resolve(e)
        self.assertEqual((r.source, r.home), ("pointer", dest))
        self.assertIn(os.path.join(dest, "pm.db"), home.default_db_paths(e))

    def test_db_and_paths_use_the_resolver(self):
        from pmtool import paths
        with mock.patch.dict(os.environ, {"HOME": self.user}):
            os.environ.pop("PM_DB", None)
            os.environ.pop("PM_HOME", None)
            self.assertEqual(str(db.db_path()),
                             os.path.join(self.new, "pm.db"))
            self.assertEqual(paths.pm_home(), self.new)

    def test_secrets_backend_is_file_for_temp_dbs(self):
        with mock.patch.dict(os.environ, {"HOME": self.user}):
            os.environ.pop("PM_SECRETS", None)
            b = secrets_store.get_backend(os.path.join(self.tmp, "t.db"))
            self.assertEqual(b.backend_name, "file")
            self.assertTrue(home.is_default_db(
                os.path.join(self.new, "pm.db")))
            self.assertTrue(home.is_default_db(
                os.path.join(self.old, "pm.db")))

    def test_location_risks(self):
        e = dict(self.env)
        for rel in ("Library/Mobile Documents/com~apple~CloudDocs/pm",
                    "Library/CloudStorage/Dropbox/pm", "Dropbox/pm",
                    "OneDrive - Work/pm", "Google Drive/pm"):
            p = os.path.join(self.user, rel)
            self.assertTrue(home.location_risks(p, e), rel)
        self.assertEqual(home.location_risks(self.new, e), [])
        self.assertEqual(home.location_risks(
            os.path.join(self.user, "Documents", "pm"), e), [])
        os.makedirs(os.path.join(self.user, "Library", "Mobile Documents",
                                 "com~apple~CloudDocs", "Documents"))
        if sys.platform == "darwin":
            self.assertTrue(home.location_risks(
                os.path.join(self.user, "Documents", "pm"), e))

    def test_connect_warns_once_a_day_and_never_under_json(self):
        import io
        sync = os.path.join(self.user, "Dropbox", "pm")
        os.makedirs(sync)
        dbf = os.path.join(sync, "pm.db")
        with mock.patch.dict(os.environ, {"HOME": self.user}):
            err = io.StringIO()
            with mock.patch.object(sys, "argv", ["pm", "status", "--json"]):
                self.assertFalse(home.warn_location(dbf, err))
            with mock.patch.object(sys, "argv", ["pm", "status"]):
                self.assertTrue(home.warn_location(dbf, err))
                self.assertFalse(home.warn_location(dbf, err))
        self.assertIn("file-sync folder", err.getvalue())
        self.assertEqual(err.getvalue().count("warning"), 1)


class StatusTest(HomeCase):
    def test_status_before_and_after(self):
        self.seed_old()
        out = self.pm("home", "status").stdout
        self.assertIn("Data: ~/.claude/pm", out)
        self.assertIn("Next: stop `pm serve`", out)
        s = json.loads(self.pm("home", "status", "--json").stdout)
        self.assertEqual((s["state"], s["migration_available"]),
                         ("old", True))
        self.pm("home", "migrate")
        s = json.loads(self.pm("home", "status", "--json").stdout)
        self.assertEqual((s["state"], s["source"], s["db"]),
                         ("migrated", "new", os.path.join(self.new, "pm.db")))
        self.assertFalse(s["migration_available"])
        self.assertIn("the SkillPM home; moved here",
                      self.pm("home", "status").stdout)


class MigrateTest(HomeCase):
    def test_dry_run_writes_nothing(self):
        self.seed_old()
        before = tree(self.user)
        p = self.pm("home", "migrate", "--dry-run")
        self.assertIn("Every check passed", p.stdout)
        self.assertIn("events.data", p.stdout)
        self.assertIn("  serve.json      the board server", p.stdout)
        self.assertEqual(tree(self.user), before)
        self.assertFalse(os.path.exists(self.new))

    def test_migrate_copies_verifies_and_rewrites(self):
        self.seed_old()
        old_db = os.path.join(self.old, "pm.db")
        before_rows = rows(old_db)
        before_tree = tree(self.old)
        mode = os.stat(os.path.join(self.old, "secrets.json")).st_mode
        p = self.pm("home", "migrate")
        self.assertIn("Done: pm now uses ~/.skillpm/pm.db", p.stdout)
        self.assertNotIn("sk-test", p.stdout + p.stderr)
        # The old home: every file as it was, plus the pointer; same rows.
        after = tree(self.old)
        self.assertEqual(set(after) - set(before_tree), {home.POINTER})
        for k, v in before_tree.items():
            self.assertEqual(after[k], v, k)
        self.assertEqual(rows(old_db), before_rows)
        self.assertTrue(hm.frozen(old_db))
        # The new home.
        new_db = os.path.join(self.new, "pm.db")
        self.assertTrue(os.path.exists(os.path.join(self.new, home.MARKER)))
        self.assertFalse(os.path.exists(os.path.join(self.new, home.JOURNAL)))
        for rel in ("workers/demo/t1.log", "squads/demo/lead.log",
                    "plugins/x/pm-plugin.json", "plugin-data/x/state.txt",
                    "templates/tasks/bug.md", "backups/pm-before-rename.db",
                    "secrets.json"):
            self.assertTrue(os.path.exists(os.path.join(self.new, rel)), rel)
        for rel in ("serve.json", "serve.log", "merge-demo.lock"):
            self.assertFalse(os.path.exists(os.path.join(self.new, rel)), rel)
        self.assertEqual(
            os.stat(os.path.join(self.new, "secrets.json")).st_mode, mode)
        self.assertEqual(secrets_store.FileBackend(
            os.path.join(self.new, "secrets.json")).get_key("m1"),
            "sk-test-not-a-real-key-123456")
        conn = sqlite3.connect(new_db)
        data = [json.loads(r[0]) for r in conn.execute(
            "SELECT data FROM events WHERE kind IN ('run_start',"
            " 'run_transcript') ORDER BY id")]
        pref = json.loads(conn.execute(
            "SELECT value FROM prefs WHERE key = 'plugins.test_records'")
            .fetchone()[0])
        notes = conn.execute("SELECT notes FROM tasks WHERE slug = 't1'")\
            .fetchone()[0]
        kinds = [r[0] for r in conn.execute("SELECT kind FROM events")]
        conn.close()
        self.assertEqual(data[0]["transcript"],
                         self.new + "/workers/demo/t1.log")
        self.assertEqual(data[0]["brief_file"],
                         self.new + "/workers/demo/t1.brief.md")
        self.assertEqual(data[0]["worktree"], "/elsewhere/wt/t1")
        self.assertEqual(data[1]["archive"],
                         self.new + "/transcripts/demo/t1-run1.jsonl")
        self.assertEqual(pref[0]["path"], self.new + "/plugins/x")
        self.assertIn(self.old, notes)  # free text: left as written
        self.assertIn("home_migrate", kinds)
        with open(os.path.join(self.new, "workers/demo/t1.json")) as f:
            self.assertEqual(json.load(f)["transcript"],
                             self.new + "/workers/demo/t1.log")
        with open(os.path.join(self.new,
                               "transcripts/demo/t1-run1.jsonl")) as f:
            self.assertIn(self.new, f.readline())
        # pm now works on the new database, and the old one refuses writes.
        self.pm("-p", "demo", "task", "add", "t3", "Third")
        self.assertEqual(rows(old_db), before_rows)
        self.assertEqual(rows(new_db)["tables"]["tasks"][0], 3)
        c = sqlite3.connect(old_db)
        with self.assertRaises(sqlite3.DatabaseError) as cm:
            c.execute("UPDATE tasks SET title = 'x'")
        c.close()
        self.assertIn("SkillPM moved this database to %s" % new_db,
                      str(cm.exception))
        p = self.pm("-p", "demo", "status", rc=2,
                    env=dict(self.env, PM_DB=old_db))
        self.assertIn("was moved to", p.stderr)

    def test_no_backups_and_to_path(self):
        self.seed_old()
        dest = os.path.join(self.tmp, "elsewhere", "spm")
        self.pm("home", "migrate", "--no-backups", "--to", dest)
        self.assertFalse(os.path.exists(os.path.join(dest, "backups")))
        s = json.loads(self.pm("home", "status", "--json").stdout)
        self.assertEqual((s["source"], s["home"]), ("pointer", dest))
        self.pm("-p", "demo", "status")

    def test_refusals_write_nothing(self):
        self.seed_old()
        before = tree(self.user)
        # A live pm serve.
        with open(os.path.join(self.old, "serve.json"), "w") as f:
            json.dump({"pid": os.getpid()}, f)
        before = tree(self.user)
        p = self.pm("home", "migrate", rc=2)
        self.assertIn("pm serve is running", p.stderr)
        self.assertEqual(tree(self.user), before)
        with open(os.path.join(self.old, "serve.json"), "w") as f:
            json.dump({"pid": 999999}, f)
        before = tree(self.user)
        # A destination that isn't empty, one in a sync folder, PM_DB set.
        os.makedirs(self.new)
        with open(os.path.join(self.new, "notes.txt"), "w") as f:
            f.write("mine\n")
        p = self.pm("home", "migrate", rc=2)
        self.assertIn("is not empty", p.stderr)
        p = self.pm("home", "migrate", "--to",
                    os.path.join(self.user, "Dropbox", "spm"), rc=2)
        self.assertIn("file-sync folder", p.stderr)
        p = self.pm("home", "migrate", "--to", os.path.join(self.old, "in"),
                    rc=2)
        self.assertIn("must not be the old home", p.stderr)
        p = self.pm("home", "migrate", rc=2,
                    env=dict(self.env, PM_DB=os.path.join(self.tmp, "x.db")))
        self.assertIn("PM_DB is set", p.stderr)
        before[".skillpm/notes.txt"] = b"mine\n"
        self.assertEqual(tree(self.user), before)
        self.assertFalse(os.path.exists(os.path.join(self.old,
                                                     home.POINTER)))
        self.assertFalse(os.path.exists(os.path.join(self.user, "Dropbox")))
        # Not enough space.
        with mock.patch.object(hm.shutil, "disk_usage",
                               return_value=mock.Mock(free=10)):
            p = hm.preflight(self.old, os.path.join(self.tmp, "d2"))
        self.assertTrue(any("free space" in x for x in p["problems"]))

    def test_another_writer_holds_the_lock(self):
        self.seed_old()
        c = sqlite3.connect(os.path.join(self.old, "pm.db"),
                            isolation_level=None)
        c.execute("BEGIN IMMEDIATE")
        try:
            with self.assertRaises(hm.MigrateError) as cm:
                hm.migrate(self.old, self.new)
        finally:
            c.execute("ROLLBACK")
            c.close()
        self.assertIn("another pm process is writing", str(cm.exception))
        self.assertFalse(os.path.exists(self.new))
        self.assertFalse(os.path.exists(os.path.join(self.old,
                                                     home.POINTER)))

    def test_open_connection_cannot_write_after_migration(self):
        """A process that opened the old database before the migration
        (an older pm) can't write to it afterwards."""
        old_db = self.seed_old()
        before = rows(old_db)
        early = sqlite3.connect(old_db, timeout=0.2)
        early.execute("SELECT COUNT(*) FROM tasks").fetchone()
        hm.migrate(self.old, self.new)
        with self.assertRaises(sqlite3.DatabaseError) as cm:
            early.execute("INSERT INTO comments (task_id, author, body,"
                          " created) VALUES ('demo--t1', 'x', 'y', 'z')")
        early.close()
        self.assertIn("moved this database", str(cm.exception))
        self.assertEqual(rows(old_db), before)

    def test_rollback_after_finish(self):
        old_db = self.seed_old()
        before, before_tree = rows(old_db), tree(self.old)
        self.pm("home", "migrate")
        p = self.pm("home", "migrate", "--rollback")
        self.assertIn("Rolled back", p.stdout)
        self.assertEqual(tree(self.old), before_tree)
        self.assertEqual(rows(old_db), before)
        self.assertFalse(hm.frozen(old_db))
        s = json.loads(self.pm("home", "status", "--json").stdout)
        self.assertEqual(s["state"], "old")
        self.pm("-p", "demo", "task", "add", "t9", "After rollback")
        self.assertEqual(rows(old_db)["tables"]["tasks"][0], 3)
        # ...and migrating again works (the rolled-back copy is set aside).
        self.pm("home", "migrate")
        self.assertEqual(rows(os.path.join(self.new, "pm.db"))
                         ["tables"]["tasks"][0], 3)

    def test_rollback_refused_after_new_writes(self):
        self.seed_old()
        self.pm("home", "migrate")
        self.pm("-p", "demo", "task", "add", "t3", "Third")
        p = self.pm("home", "migrate", "--rollback", rc=2)
        self.assertIn("written after the migration", p.stderr)
        self.assertEqual(self.state(), "migrated")


class ConcurrentTest(HomeCase):
    def test_other_processes_refuse_while_migrating(self):
        """A migration held in the middle (a child killed after copying
        the database): every other pm process refuses, and neither database
        gets a write; resuming finishes it."""
        old_db = self.seed_old()
        before = rows(old_db)
        self.pm("home", "migrate", rc=137,
                env=dict(self.env, PM_HOME_MIGRATE_FAULT="copy_files:kill"))
        procs = [subprocess.Popen(
            [sys.executable, PM, "-p", "demo", "task", "add", "c%d" % i,
             "Racer"], env=self.env, cwd=self.tmp, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True) for i in range(6)]
        for pr in procs:
            out, err = pr.communicate(timeout=120)
            self.assertEqual(pr.returncode, 2, out + err)
            self.assertIn("has started and not finished", err)
        p = self.pm("-p", "demo", "status", rc=2,
                    env=dict(self.env, PM_DB=old_db))
        self.assertIn("has started and not finished", p.stderr)
        self.assertEqual(rows(old_db), before)
        self.assertFalse(os.path.exists(os.path.join(self.new, "pm.db")))
        self.assertIn("stopped after step copy_files",
                      self.pm("home", "status").stdout)
        self.pm("home", "migrate")
        self.pm("-p", "demo", "task", "add", "c9", "After")
        self.assertEqual(rows(os.path.join(self.new, "pm.db"))
                         ["tables"]["tasks"][0], 3)
        self.assertEqual(rows(old_db), before)


class RaceTest(HomeCase):
    def test_writer_racing_the_migration(self):
        """Writers running while the migration runs: each write lands in
        exactly one database, the one in use at the time, and is never
        lost: what the old database got before the copy is in the new
        one."""
        old_db = self.seed_old()
        script = (
            "import subprocess, sys, time\n"
            "ok = 0\n"
            "for i in range(12):\n"
            "    p = subprocess.run([sys.executable, %r, '-p', 'demo', "
            "'task', 'add', 'w%%s-%%d' %% (sys.argv[1], i), 'W'], "
            "capture_output=True, text=True)\n"
            "    if p.returncode == 0: ok += 1; print('ok', i)\n"
            "    time.sleep(0.01)\n" % PM)
        writers = [subprocess.Popen([sys.executable, "-c", script, str(n)],
                                    env=self.env, cwd=self.tmp, text=True,
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE)
                   for n in range(3)]
        time.sleep(1.0)
        for _ in range(50):
            p = self.pm("home", "migrate", rc=None)
            if p.returncode == 0:
                break
            self.assertIn("another pm process is writing", p.stderr)
            time.sleep(0.2)
        self.assertEqual(p.returncode, 0, p.stderr)
        oks = 0
        for w in writers:
            out, err = w.communicate(timeout=300)
            oks += out.count("ok ")
        new_db = os.path.join(self.new, "pm.db")
        c_old = sqlite3.connect(old_db)
        c_new = sqlite3.connect(new_db)
        old_slugs = {r[0] for r in c_old.execute("SELECT slug FROM tasks")}
        new_slugs = {r[0] for r in c_new.execute("SELECT slug FROM tasks")}
        c_old.close()
        c_new.close()
        self.assertTrue(old_slugs <= new_slugs)
        self.assertEqual(len(new_slugs) - 2, oks)


class _FaultCase(HomeCase):
    """Kill the migration right after each step, then check that nothing
    can write anywhere, and that both resuming and rolling back work."""

    def kill_at(self, step):
        return self.pm("home", "migrate", rc=None,
                       env=dict(self.env,
                                PM_HOME_MIGRATE_FAULT=step + ":kill"))

    def check_step(self, step, then):
        old_db = self.seed_old()
        before, before_tree = rows(old_db), tree(self.old)
        p = self.kill_at(step)
        self.assertEqual(p.returncode, 137, p.stderr)
        self.assertEqual(rows(old_db), before, step)
        state = self.state()
        # After "marker" the new home is in use; before "journal" the old.
        writable = None
        if step == "lock":
            self.assertEqual(state, "old")
            writable = old_db
        elif step in ("marker", "done"):
            writable = os.path.join(self.new, "pm.db")
        else:
            self.assertEqual(state, "migrating", step)
            p = self.pm("-p", "demo", "task", "add", "x", "X", rc=2)
            self.assertIn("has started and not finished", p.stderr)
        if writable:
            self.pm("-p", "demo", "task", "add", "x", "X")
        if then == "resume":
            if step == "done":  # nothing left to do
                p = self.pm("home", "migrate", rc=2)
                self.assertIn("nothing to migrate", p.stderr)
            else:
                self.pm("home", "migrate")
            self.assertEqual(self.state(), "migrated", step)
            self.pm("-p", "demo", "task", "add", "y", "Y")
            n = rows(os.path.join(self.new, "pm.db"))["tables"]["tasks"][0]
            self.assertEqual(n, 4 if writable else 3, step)
            self.assertTrue(hm.frozen(old_db))
        else:
            if step in ("marker", "done"):
                # pm wrote to the new database: rollback must refuse.
                p = self.pm("home", "migrate", "--rollback", rc=2)
                self.assertIn("written after the migration", p.stderr)
                return
            if step == "lock":
                p = self.pm("home", "migrate", "--rollback", rc=2)
                self.assertIn("no migration to roll back", p.stderr)
                return
            self.pm("home", "migrate", "--rollback")
            self.assertEqual(tree(self.old), before_tree, step)
            self.assertFalse(hm.frozen(old_db))
            self.assertEqual(self.state(), "old")
            self.pm("-p", "demo", "task", "add", "y", "Y")

    def run_steps(self, steps, then):
        for step in steps:
            with self.subTest(step=step):
                self.reset()
                self.check_step(step, then)

    def reset(self):
        for p in (self.old, self.new):
            if os.path.exists(p):
                shutil.rmtree(p)


class FaultEarlyTest(_FaultCase):
    """Steps lock to copy_files, and interruptions of a rollback."""

    def test_kill_after_each_step_then_resume(self):
        self.run_steps(hm.STEPS[:5], "resume")

    def test_kill_after_each_step_then_rollback(self):
        self.run_steps(hm.STEPS[:5], "rollback")

    def test_kill_during_rollback(self):
        for step in ("rb_moved", "rb_unfrozen"):
            with self.subTest(step=step):
                self.reset()
                old_db = self.seed_old()
                before = rows(old_db)
                self.kill_at("copy_files")
                p = self.pm("home", "migrate", "--rollback", rc=137,
                            env=dict(self.env, PM_HOME_MIGRATE_FAULT=step
                                     + ":kill"))
                self.assertEqual(p.returncode, 137)
                self.pm("-p", "demo", "status", rc=2)
                self.pm("home", "migrate", "--rollback")
                self.assertEqual(rows(old_db), before)
                self.pm("-p", "demo", "status")

    def test_raise_leaves_a_resumable_journal(self):
        old_db = self.seed_old()
        p = self.pm("home", "migrate", rc=2,
                    env=dict(self.env, PM_HOME_MIGRATE_FAULT="rewrite:raise"))
        self.assertIn("injected failure after step rewrite", p.stderr)
        self.assertFalse(hm.frozen(old_db))
        self.pm("home", "migrate")


class FaultLateTest(_FaultCase):
    """Steps rewrite to done (a class of its own so the runner runs it
    alongside FaultEarlyTest)."""

    def test_kill_after_each_step_then_resume(self):
        self.run_steps(hm.STEPS[5:], "resume")

    def test_kill_after_each_step_then_rollback(self):
        self.run_steps(hm.STEPS[5:], "rollback")

if __name__ == "__main__":
    unittest.main()
