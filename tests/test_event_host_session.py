"""Events name the host session that wrote them (events.host_session,
migration 20; pmtool/event_host.py) and refused PM claims are logged
(role_refused; pmtool/claim_refusals.py). docs/hosts.md, "Events name
their host session" and "Refused claims"."""

import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from pmtool import (claim_refusals, cli, db, event_host, hosts,
                    project_rename, secret_columns)
from tests.board_files import served
from tests.test_hosts import ACTORS, Clock, clean_env

PM_ID = "cc-pm-0001"


class HostEventCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.dbfile = os.path.join(self.tmp, "pm.db")
        p = mock.patch.dict(os.environ, {
            "PM_DB": self.dbfile, "PM_HOME": os.path.join(self.tmp, "home"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        p.start()
        self.addCleanup(p.stop)
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        cwd = os.getcwd()
        os.chdir(plain)
        self.addCleanup(os.chdir, cwd)
        c = mock.patch.object(hosts, "_clock", Clock())
        c.start()
        self.addCleanup(c.stop)
        # Another test in this process may have built a board server.
        b = mock.patch.object(event_host, "_board", False)
        b.start()
        self.addCleanup(b.stop)
        self.conn = db.connect(self.dbfile)
        self.addCleanup(self.conn.close)
        with mock.patch.dict(os.environ, clean_env(active=False),
                             clear=True):
            db.upsert_project(self.conn, "demo", goal="g")

    def run_as(self, who, *argv, **extra):
        env = dict(ACTORS[who] if isinstance(who, str) else who, **extra)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, clean_env(env), clear=True), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = cli.main(["-p", "demo"] + list(argv))
        return rc, out.getvalue(), err.getvalue()

    def last(self, kind):
        r = self.conn.execute(
            "SELECT host_session, data FROM events WHERE kind = ? ORDER BY"
            " id DESC LIMIT 1", (kind,)).fetchone()
        return (r[0], json.loads(r[1])) if r else None

    def kinds(self, kind):
        return [(r[0], json.loads(r[1])) for r in self.conn.execute(
            "SELECT host_session, data FROM events WHERE kind = ? ORDER BY"
            " id", (kind,))]


class EventHostSessionTest(HostEventCase):
    def test_each_writer(self):
        rc, _, err = self.run_as("user", "task", "add", "by-user", "U")
        self.assertEqual(rc, 0, err)
        self.assertIsNone(self.last("task_add")[0])
        self.run_as("pm", "task", "add", "by-pm", "P")
        self.assertEqual(self.last("task_add")[0], "claude-code:cc-pm-00")
        self.run_as("codex", "task", "add", "by-codex", "C")
        self.assertEqual(self.last("task_add")[0], "codex:cx-threa")
        self.run_as("agy", "task", "add", "by-agy", "A")
        self.assertEqual(self.last("task_add")[0], "antigravity:ag-conv-")
        for who in ("lead", "worker", "assistant"):
            self.run_as(who, "comment", "add", "by-user", "--author",
                        "worker", "hi from " + who)
            self.assertIsNone(self.last("comment_add")[0], who)
        # A host session with no usable id: its kind only.
        self.run_as({"ANTIGRAVITY_AGENT": "1"}, "task", "add", "anon", "X")
        self.assertEqual(self.last("task_add")[0], "antigravity")

    def test_subagent_names_its_parent(self):
        self.run_as("codex", "status")            # the parent is recorded
        sub = {"CODEX_THREAD_ID": "cx-sub-0042",
               hosts.PARENT_ENV: "codex:cx-thread-0003"}
        rc, _, err = self.run_as(sub, "task", "add", "by-sub", "S")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.last("task_add")[0],
                         "codex:cx-threa/cx-sub-0")
        # A parent that ran nothing here is ignored: the session as itself.
        bad = {"CODEX_THREAD_ID": "cx-sub-0043",
               hosts.PARENT_ENV: "codex:cx-unknown-9"}
        self.run_as(bad, "task", "add", "by-bad", "B")
        self.assertEqual(self.last("task_add")[0], "codex:cx-sub-0")

    def test_recorded_with_hosts_off_too(self):
        self.run_as("pm", "task", "add", "off", "O", PM_HOSTS="0")
        self.assertEqual(self.last("task_add")[0], "claude-code:cc-pm-00")

    def test_board_process_writes_for_the_user(self):
        with mock.patch.dict(os.environ, clean_env(ACTORS["pm"]),
                             clear=True):
            event_host.board_process()
            db.add_task(self.conn, "demo", "from-board", "B")
        self.assertIsNone(self.last("task_add")[0])

    def test_run_start_names_its_host(self):
        self.run_as("user", "task", "add", "t1", "T")
        self.run_as("codex", "run", "start", "t1", "--as-subagent")
        self.assertEqual(self.last("run_start")[0], "codex:cx-threa")
        rows = db.list_events(self.conn, "demo", limit=1)
        self.assertEqual(rows[0]["host_session"], "codex:cx-threa")
        self.assertEqual(event_host.parse("codex:cx-threa/cx-sub-0"),
                         {"host": "codex", "session": "cx-sub-0",
                          "parent": "cx-threa"})
        self.assertEqual(event_host.parse("codex"),
                         {"host": "codex", "session": None, "parent": None})
        self.assertIsNone(event_host.parse(None))

    def test_never_fails_an_event(self):
        with mock.patch.object(event_host, "_writer",
                               side_effect=RuntimeError("boom")):
            db.add_task(self.conn, "demo", "still", "S")
        self.assertIsNone(self.last("task_add")[0])

    def test_column_is_covered(self):
        self.assertIn("host_session", secret_columns.COLUMNS["events"])
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(events)")]
        self.assertIn("host_session", cols)
        self.assertNotIn("host_session",
                         project_rename.suspicious(self.conn, "events"))


class EventHostMigrationTest(unittest.TestCase):
    def test_an_old_database_upgrades(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "pm.db")
        # The step that adds the column (later steps may follow it).
        n = next(i for i, m in enumerate(db.MIGRATIONS)
                 if isinstance(m, str) and "host_session" in m)
        with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:n]):
            c = db.connect(path)
            db.upsert_project(c, "demo", goal="g")   # logs without it
            db.add_task(c, "demo", "a", "A")
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],
                             n)
            c.close()
        c = db.connect(path)
        self.addCleanup(c.close)
        self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],
                         len(db.MIGRATIONS))
        old = c.execute("SELECT kind, host_session FROM events ORDER BY id"
                        ).fetchall()
        self.assertEqual([tuple(r) for r in old],
                         [("project", None), ("task_add", None)])
        with mock.patch.dict(os.environ, clean_env(ACTORS["codex"]),
                             clear=True), \
                mock.patch.object(event_host, "_board", False):
            db.add_task(c, "demo", "b", "B")
        self.assertEqual(c.execute(
            "SELECT host_session FROM events ORDER BY id DESC LIMIT 1"
        ).fetchone()[0], "codex:cx-threa")

    def test_other_errors_still_raise(self):
        c = sqlite3.connect(":memory:")
        c.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, ts, project,"
                  " task_id, kind, data)")
        db._log(c, "demo", "k")        # pre-v20 shape: written without it
        self.assertEqual(c.execute("SELECT kind FROM events").fetchone()[0],
                         "k")
        c.execute("DROP TABLE events")
        with self.assertRaises(sqlite3.OperationalError):
            db._log(c, "demo", "k")


class RoleRefusedTest(HostEventCase):
    def setUp(self):
        super().setUp()
        rc, _, err = self.run_as("pm", "pm", "claim")
        self.assertEqual(rc, 0, err)

    def test_explicit_and_implicit_refusals_once_per_window(self):
        rc, _, _ = self.run_as("other", "pm", "claim")
        self.assertEqual(rc, 1)
        got = self.kinds("role_refused")
        self.assertEqual(len(got), 1)
        hs, d = got[0]
        self.assertEqual(hs, "claude-code:cc-other")
        self.assertEqual((d["host"], d["session"], d["pm_host"],
                          d["pm_session"], d["implicit"]),
                         ("claude-code", "cc-other-0002", "claude-code",
                          PM_ID, False))
        self.assertIn("holds it", d["reason"])
        # The same session again, and a PM-only command: still one event.
        self.run_as("other", "pm", "claim")
        rc, _, _ = self.run_as("other", "sprint", "add", "S1")
        rc, _, _ = self.run_as("other", "sprint", "start", "S1")
        self.assertEqual(rc, 2)
        self.assertEqual(len(self.kinds("role_refused")), 1)
        # Another session is its own event; implicit this time.
        rc, _, _ = self.run_as("codex", "sprint", "start", "S1")
        self.assertEqual(rc, 2)
        got = self.kinds("role_refused")
        self.assertEqual([d["session"] for _, d in got],
                         ["cc-other-0002", "cx-thread-0003"])
        self.assertTrue(got[1][1]["implicit"])
        # No pm_* event for a refusal: those are the role's changes.
        self.assertEqual([r[0] for r in self.conn.execute(
            "SELECT kind FROM events WHERE kind LIKE 'pm\\_%' ESCAPE '\\'")],
            ["pm_claim"])

    def test_window_passes(self):
        self.run_as("other", "pm", "claim")
        self.conn.execute("UPDATE events SET ts = '2000-01-01T00:00:00Z'"
                          " WHERE kind = 'role_refused'")
        self.conn.commit()
        self.run_as("other", "pm", "claim")
        self.assertEqual(len(self.kinds("role_refused")), 2)

    def test_anonymous_session_refused(self):
        anon = {"ANTIGRAVITY_AGENT": "1"}   # a host session with no id
        rc, _, err = self.run_as(anon, "sprint", "add", "S2")
        rc, _, err = self.run_as(anon, "sprint", "start", "S2")
        self.assertEqual(rc, 2, err)
        hs, d = self.last("role_refused")
        self.assertEqual(hs, "antigravity")
        self.assertEqual((d["host"], d["session"], d["pm_session"]),
                         ("antigravity", None, PM_ID))
        self.assertIn("no session id", d["reason"])

    def test_winner_logs_no_refusal(self):
        self.run_as("pm", "pm", "claim")       # held
        self.run_as("pm", "sprint", "add", "S3")
        self.run_as("pm", "sprint", "start", "S3")
        self.assertEqual(self.kinds("role_refused"), [])

    def test_a_broken_log_never_fails_the_claim(self):
        with mock.patch.object(db, "_log", side_effect=sqlite3.Error("x")):
            self.assertFalse(claim_refusals.log(
                self.conn, "demo", "codex", "s", None, "r", False))

    def test_board_sentence(self):
        js = served("hosts-refused.js")
        self.assertIn('eventKind("role_refused"', js)
        self.assertIn('feature({ name: "hosts-refused"', js)
        self.assertLessEqual(len(js.splitlines()), 400)


if __name__ == "__main__":
    unittest.main()
