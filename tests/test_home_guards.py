"""pm home migrate's guards from QA Sprint 15 (pmtool.home_guards,
pmtool.serve_presence; docs/qa/sprint-15/standalone.md):

- a ``pm serve`` started in a terminal (no ``serve.json``) refuses the
  migration and is named with its pid; a killed one leaves a record that
  never blocks (qa-bug-migrate-misses-foreground-pm-serve);
- a rollback of a finished migration refuses over writes that log no
  event, except host session heartbeats, which it drops and says so
  (qa-bug-rollback-drops-non-event-writes);
- a journal temp file left by a killed run doesn't block the next one
  (qa-bug-killed-migrate-journal-tmp-blocks-rerun).

Every pm runs with HOME in a temp folder and no PM_DB/PM_HOME (as
tests/test_home.py); secrets use the file backend."""

import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

from pmtool import home, home_guards, home_migrate as hm, serve_presence

from tests.test_home import PM, clean_env, rows, seed, tree

HOST_ENVS = ("CODEX_THREAD_ID", "CLAUDECODE", "CLAUDE_CODE_SESSION_ID",
             "ANTIGRAVITY_AGENT", "PM_PARENT_SESSION")


class GuardCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.user = os.path.join(self.tmp, "user")
        os.makedirs(self.user)
        self.old = os.path.join(self.user, ".claude", "pm")
        self.new = os.path.join(self.user, ".servicepm")
        self.env = clean_env(self.user)
        self.old_db = seed(self.old)
        self.new_db = os.path.join(self.new, "pm.db")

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

    def serve(self):
        """A foreground ``pm serve --port 0`` on the old home (this test's
        own process, stopped by the test)."""
        p = subprocess.Popen([sys.executable, PM, "serve", "--port", "0"],
                             env=self.env, cwd=self.tmp, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self._stop, p)
        line = p.stdout.readline()
        self.assertIn("http://127.0.0.1:", line, p.stderr.read()
                      if p.poll() is not None else "")
        self.assertNotIn(":8765/", line)
        return p, line.split("at ", 1)[1].split()[0]

    def _stop(self, p):
        if p.poll() is None:
            p.kill()
        p.wait(timeout=30)
        for f in (p.stdout, p.stderr):
            f.close()


class ForegroundServeTest(GuardCase):
    def test_foreground_serve_refuses_migration_and_says_what_to_stop(self):
        os.unlink(os.path.join(self.old, "serve.json"))  # no --ensure record
        p, url = self.serve()
        before = tree(self.user)
        r = self.pm("home", "migrate", rc=2)
        self.assertIn("pm serve is running (pid %d, %s)" % (p.pid, url),
                      r.stderr)
        self.assertIn("Ctrl-C in the terminal", r.stderr)
        self.assertIn("kill %d" % p.pid, r.stderr)
        self.assertEqual(tree(self.user), before)
        self.assertFalse(os.path.exists(self.new))
        self.assertFalse(hm.frozen(self.old_db))
        d = json.loads(self.pm("--json", "home", "migrate", "--dry-run",
                               rc=1).stdout)
        self.assertTrue(any("pid %d" % p.pid in x for x in d["problems"]))
        # Ctrl-C: the server removes its record (and the empty folder).
        p.send_signal(signal.SIGINT)
        p.wait(timeout=30)
        self.assertFalse(os.path.exists(os.path.join(
            self.old, serve_presence.FOLDER)))
        self.pm("home", "migrate")
        self.assertTrue(hm.frozen(self.old_db))

    def test_killed_serve_leaves_a_record_that_never_blocks(self):
        p, _ = self.serve()
        folder = os.path.join(self.old, serve_presence.FOLDER)
        self.assertEqual(os.listdir(folder), ["%d.json" % p.pid])
        p.kill()
        p.wait(timeout=30)
        self.assertEqual(os.listdir(folder), ["%d.json" % p.pid])
        self.assertEqual(serve_presence.running(self.old), [])
        r = self.pm("home", "migrate")
        self.assertIn("Done", r.stdout)
        # the records are not copied into the new home
        self.assertFalse(os.path.exists(os.path.join(
            self.new, serve_presence.FOLDER)))

    def test_serve_on_the_new_home_refuses_rollback(self):
        self.pm("home", "migrate")
        p, _ = self.serve()
        self.assertTrue(os.path.isdir(os.path.join(self.new,
                                                   serve_presence.FOLDER)))
        r = self.pm("home", "migrate", "--rollback", rc=2)
        self.assertIn("pm serve is running (pid %d" % p.pid, r.stderr)
        p.send_signal(signal.SIGINT)
        p.wait(timeout=30)
        self.pm("home", "migrate", "--rollback")
        self.assertFalse(hm.frozen(self.old_db))

    def test_presence_records(self):
        """Held by a live process, seen; that process gone, not seen, and
        the next holder removes the leftover."""
        home_dir = os.path.join(self.tmp, "h")
        code = textwrap.dedent("""
            import sys, time
            sys.path.insert(0, %r)
            from pmtool import serve_presence
            serve_presence.hold(%r, {"url": "http://x/"})
            print("held", flush=True)
            time.sleep(60)
        """ % (os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
               home_dir))
        p = subprocess.Popen([sys.executable, "-c", code],
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(self._stop_child, p)
        self.assertEqual(p.stdout.readline().strip(), "held")
        got = serve_presence.running(home_dir)
        self.assertEqual([(s["pid"], s["url"]) for s in got],
                         [(p.pid, "http://x/")])
        self.assertEqual(serve_presence.running(self.tmp), [])
        p.kill()
        p.wait(timeout=30)
        self.assertEqual(serve_presence.running(home_dir), [])
        mine = serve_presence.hold(home_dir, {"url": "http://y/"})
        folder = os.path.join(home_dir, serve_presence.FOLDER)
        self.assertEqual(os.listdir(folder), ["%d.json" % os.getpid()])
        self.assertEqual(serve_presence.running(home_dir), [])  # own: no
        serve_presence.release(mine)
        self.assertFalse(os.path.exists(folder))

    def _stop_child(self, p):
        if p.poll() is None:
            p.kill()
        p.wait(timeout=30)
        p.stdout.close()


class RollbackSilentWritesTest(GuardCase):
    def heartbeat_env(self):
        env = {k: v for k, v in self.env.items() if k not in HOST_ENVS}
        env["CODEX_THREAD_ID"] = "019a0000-0000-7000-8000-0000000000aa"
        return env

    def host_rows(self, path):
        return rows(path)["tables"]["host_sessions"][0]

    def test_heartbeat_dropped_and_said(self):
        self.pm("home", "migrate")
        self.pm("-p", "demo", "status", env=self.heartbeat_env())
        self.assertEqual(self.host_rows(self.new_db), 1)
        r = self.pm("home", "migrate", "--rollback")
        self.assertIn("Not carried back", r.stdout)
        self.assertIn("host_sessions", r.stdout)
        self.assertIn("liveness only, not your data", r.stdout)
        self.assertIn("0 rows then, 1 now", r.stdout)
        self.assertEqual(self.host_rows(self.old_db), 0)
        self.assertEqual(hm.status(self.env)["state"], "old")

    def test_write_without_event_refuses(self):
        self.pm("home", "migrate")
        cases = {
            "comments": "INSERT INTO comments (task_id, author, body, created)"
                        " VALUES ('demo--t1', 'you', 'no event', 'z')",
            "tasks": "UPDATE tasks SET title = 'changed, no event' WHERE"
                     " slug = 't2'",
        }
        for table, sql in cases.items():
            with self.subTest(table=table):
                before = rows(self.new_db)
                conn = sqlite3.connect(self.new_db)
                with conn:
                    conn.execute(sql)
                conn.close()
                r = self.pm("home", "migrate", "--rollback", rc=2)
                self.assertIn("without an event", r.stderr)
                self.assertIn(table + ":", r.stderr)
                self.assertIn("rolling back would lose that", r.stderr)
                self.assertEqual(hm.status(self.env)["state"], "migrated")
                self.assertTrue(hm.frozen(self.old_db))
                self.assertIsNotNone(home.read_json(os.path.join(
                    self.new, home.MARKER)))
                self.assertNotEqual(rows(self.new_db), before)
                self.restore(table, before)

    def restore(self, table, before):
        conn = sqlite3.connect(self.new_db)
        with conn:
            if table == "comments":
                conn.execute("DELETE FROM comments WHERE body = 'no event'")
            else:
                conn.execute("UPDATE tasks SET title = 'Second task' WHERE"
                             " slug = 't2'")
        conn.close()

    def test_marker_from_before_digests_compares_row_counts(self):
        """A migration finished by an older pm has row counts only (the
        user's own marker): an insert without an event still refuses; a
        heartbeat is still dropped."""
        self.pm("home", "migrate")
        mpath = os.path.join(self.new, home.MARKER)
        m = home.read_json(mpath)
        m.pop("digests")
        home.write_json_atomic(mpath, m)
        conn = sqlite3.connect(self.new_db)
        with conn:
            conn.execute("INSERT INTO comments (task_id, author, body,"
                         " created) VALUES ('demo--t1', 'you', 'x', 'z')")
        conn.close()
        r = self.pm("home", "migrate", "--rollback", rc=2)
        self.assertIn("comments: 0 rows then, 1 now", r.stderr)
        conn = sqlite3.connect(self.new_db)
        with conn:
            conn.execute("DELETE FROM comments")
        conn.close()
        self.pm("-p", "demo", "status", env=self.heartbeat_env())
        r = self.pm("home", "migrate", "--rollback")
        self.assertIn("host_sessions", r.stdout)

    def test_rollback_changes_rule(self):
        marker = {"digests": {"tasks": [2, "a"], "host_sessions": [0, "b"],
                              "gone": [1, "c"]},
                  "rows": {"tasks": 2}}
        kept, dropped = home_guards.rollback_changes(
            {"tasks": [2, "a2"], "host_sessions": [3, "b2"],
             "added": [0, "d"]}, marker)
        self.assertEqual(kept, [("added", 0, 0), ("gone", 1, 0),
                                ("tasks", 2, 2)])
        self.assertEqual(dropped, [("host_sessions", 0, 3)])
        self.assertEqual(home_guards.rollback_changes(
            {"tasks": [2, "a"], "host_sessions": [0, "b"], "gone": [1, "c"]},
            marker), ([], []))


class JournalTempTest(GuardCase):
    def dead_pid(self):
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        return p.pid

    def test_leftover_journal_temp_does_not_block(self):
        """What a run killed inside its first journal write leaves: the
        destination with the lock file and migration.json.tmp-<dead pid>."""
        os.makedirs(self.new)
        open(os.path.join(self.new, ".migration.lock"), "w").close()
        tmp = os.path.join(self.new, "%s.tmp-%d" % (home.JOURNAL,
                                                     self.dead_pid()))
        with open(tmp, "w") as f:
            f.write('{"from": "%s", "steps": []' % self.old)  # cut short
        self.assertEqual(hm.status(self.env)["state"], "old")
        self.assertEqual(hm.dest_state(self.new, self.old), ("empty", []))
        d = json.loads(self.pm("--json", "home", "migrate", "--dry-run")
                       .stdout)
        self.assertEqual(d["problems"], [])
        self.pm("home", "migrate")
        self.assertFalse(os.path.exists(tmp))
        self.assertEqual(hm.status(self.env)["state"], "migrated")

    def test_temp_of_a_live_writer_still_counts(self):
        os.makedirs(self.new)
        name = "%s.tmp-%d" % (home.JOURNAL, os.getpid())  # this test: alive
        open(os.path.join(self.new, name), "w").close()
        other = "notes.json.tmp-%d" % self.dead_pid()  # not pm's
        open(os.path.join(self.new, other), "w").close()
        self.assertEqual(hm.dest_state(self.new, self.old),
                         ("busy", sorted([name, other])))
        r = self.pm("home", "migrate", rc=2)
        self.assertIn("is not empty", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.old,
                                                     home.POINTER)))


if __name__ == "__main__":
    unittest.main()
