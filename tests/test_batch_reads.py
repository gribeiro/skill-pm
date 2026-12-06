"""Batched task reads (db-batch-task-reads; docs/db-spike.md follow-ups 3
to 5, docs/storage.md "Reading many tasks").

- The board's task and squad lists, ``pm status``, ``pm next`` and ``pm
  task list`` give, byte for byte, what they gave before the change: the
  golden files in tests/fixtures/batch_reads/ were captured from main's
  code on the board of tests/batch_reads_fixture.py. Regenerate them only
  on purpose, when an output is meant to change:
  ``PM_BATCH_READS_REGEN=1 python3 scripts/run_tests.py test_batch_reads``.
- Statement budgets: the reads take a fixed number of SQL statements
  whatever the number of tasks, so an N+1 (a query per task, added by a
  feature or a plugin) fails here, naming the query that repeated.
- One snapshot per read (``db.read_tx``), the v13 index and its plans, and
  the board keeping its archived tasks until they change (poll.js).
"""

import collections
import contextlib
import difflib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
import http.client
from datetime import datetime, timezone
from unittest import mock

from pmtool import archive, cli, db, plugin_trust, server
from tests import batch_reads_fixture as fx
from tests import board_files
from tests import migration_rows

GOLDEN = os.path.join(os.path.dirname(__file__), "fixtures", "batch_reads")
NOW = datetime(2026, 3, 1, 12, 0, 0, tzinfo=timezone.utc)
# Agent markers from their one source of truth, plus the worker variables.
AGENT_VARS = plugin_trust.AGENT_ENVS + (
    "PM_WORKER_TASK", "PM_WORKER_RUN", "PM_WORKER_MODEL")
NODE = shutil.which("node")
# Statements a read may take for 200 tasks: the brief's budget.
BUDGET = 15


class BoardCase(unittest.TestCase):
    """A temp store (``PM_DB``, ``PM_HOME``), no agent variables, plugins
    off, a cwd that is no repository."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.dbfile = os.path.join(self.tmp, "pm.db")
        env = {k: v for k, v in os.environ.items() if k not in AGENT_VARS}
        env.update(PM_DB=self.dbfile, PM_HOME=self.tmp, PM_NO_PLUGINS="1",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        cwd = os.getcwd()
        os.chdir(plain)
        self.addCleanup(os.chdir, cwd)

    def build(self, n=40, clock=None):
        conn = db.connect(self.dbfile)
        try:
            with (clock or fx.clock(NOW)) as jump:
                fx.build(conn, n, jump=jump)
        finally:
            conn.close()


# ------------------------------------------------------------ outputs

class TestOutputsAsBefore(BoardCase):
    def test_outputs_match_the_golden_files(self):
        with fx.clock(NOW) as jump:
            conn = db.connect(self.dbfile)
            fx.build(conn, 40, jump=jump)
            conn.close()
            got = fx.capture(self.dbfile)
        if os.environ.get("PM_BATCH_READS_REGEN") == "1":  # on purpose only
            os.makedirs(GOLDEN, exist_ok=True)
            for name, text in got.items():
                with open(os.path.join(GOLDEN, name), "w",
                          encoding="utf-8") as f:
                    f.write(text)
            self.skipTest("golden files regenerated")
        self.assertEqual(sorted(got), sorted(os.listdir(GOLDEN)),
                         "a call was added or removed: regenerate on purpose")
        for name, text in got.items():
            with self.subTest(output=name):
                with open(os.path.join(GOLDEN, name), encoding="utf-8") as f:
                    want = f.read()
                if text != want:
                    diff = "".join(list(difflib.unified_diff(
                        want.splitlines(True), text.splitlines(True),
                        "golden/" + name, "now/" + name))[:60])
                    self.fail("%s changed (if on purpose, regenerate: see "
                              "this module's docstring):\n%s" % (name, diff))

    def test_the_fixture_covers_what_the_change_touches(self):
        path = os.path.join(GOLDEN, "api_tasks_archived.json")
        with open(path, encoding="utf-8") as f:
            data = json.loads(f.read().split("\n", 1)[1])
        tasks = data["tasks"]
        self.assertGreater(data["archived_count"], 3)
        self.assertTrue(any(t["status"] == "done" and not t["archived"]
                            for t in tasks))
        for key in ("children", "duplicate_of", "duplicates", "related",
                    "depends_on", "labels", "comment_count"):
            self.assertTrue(any(t[key] for t in tasks), key)
        with open(os.path.join(GOLDEN, "next.json"), encoding="utf-8") as f:
            nxt = json.loads(f.read().split("\n", 1)[1])
        self.assertEqual(nxt["waiting_on_integration"], {"t013": ["t011"]})
        self.assertEqual(nxt["ready_to_close"], ["t001"])


# ------------------------------------------------------------ budgets

_LIT = re.compile(r"'(?:[^']|'')*'|\b\d+(?:\.\d+)?\b")


def norm(sql):
    return " ".join(_LIT.sub("?", sql).split())


@contextlib.contextmanager
def counting():
    """Every SQL statement run on a ``db.connect`` connection opened
    inside the block (the board server's and ``pm``'s)."""
    seen = []
    real = db.connect

    def connect(path=None):
        conn = real(path)
        conn.set_trace_callback(seen.append)
        return conn
    with mock.patch.object(db, "connect", connect):
        yield seen


def repeated(seen):
    """``(count, statement)`` of the statement run most often."""
    if not seen:
        return 0, ""
    sql, n = collections.Counter(norm(s) for s in seen).most_common(1)[0]
    return n, sql


class TestStatementBudget(BoardCase):
    """The same calls on a board of 50 and of 200 tasks: each takes the
    same number of statements (a query per task shows as a difference),
    and the board's refresh takes under :data:`BUDGET`."""

    API = (("GET /api/tasks (refresh)",
            "/api/tasks?project=alpha&archived=0&sig=1"),
           ("GET /api/tasks?archived=only",
            "/api/tasks?project=alpha&archived=only&sig=1"),
           ("GET /api/tasks?archived=1", "/api/tasks?project=alpha&archived=1"),
           ("GET /api/tasks (all projects)", "/api/tasks?archived=0&sig=1"),
           ("GET /api/tasks?squad=web",
            "/api/tasks?project=alpha&squad=web&archived=0&sig=1"),
           ("GET /api/squads", "/api/squads?project=alpha"),
           ("GET /api/squads?sprint=s2", "/api/squads?project=alpha&sprint=s2"))
    CLI = (("pm status", ["status", "--project", "alpha"]),
           ("pm status --archived", ["status", "--project", "alpha",
                                     "--archived"]),
           ("pm status --all", ["status", "--all"]),
           ("pm next", ["next", "--project", "alpha"]),
           ("pm task list", ["task", "list", "--project", "alpha"]),
           ("pm task list --all", ["task", "list", "--project", "alpha",
                                   "--all"]))
    # What a read may take beyond the board's refresh budget: none grows
    # with the tasks, but these do more than list them.
    # pm status: +2 for squad messages (open lead questions, and the lead
    # messages waiting on the PM: one statement each, whatever the size);
    # +1 for a change of the roadmap's order waiting on the PM (needs_pm's
    # roadmap_order: one statement when nothing moved); +3 for idle worker
    # slots (needs_pm's idle_slots: the slots and the hold, ready tasks,
    # open runs; pmtool/idle_slots.py); +2 for saved-job sources (source
    # proposals waiting on the PM, and the project row they read: one
    # statement each, whatever the size).
    LOOSE = {"pm status": 58, "pm status --archived": 58,
             # Per project and per sprint lookup, not per task:
             "GET /api/tasks (all projects)": 20,
             "GET /api/tasks?squad=web": 20,
             "GET /api/squads?sprint=s2": 20,
             # +2: the leads' facts for their state (their start, stop and
             # wake events; launch claims and pending wakes), one statement
             # each for every squad (pmtool/squad_state.py); +1: the squads'
             # board actions and their last results, one statement for every
             # squad (pmtool/squad_actions.py); +1: the squads' types, one
             # statement for every squad (pmtool/squad_type_use.py); +1:
             # the model registry for the leads' hosts, one statement for
             # every squad (pmtool/squad_lead_codex.py; their lead-model
             # settings come with the board actions' statement, and the
             # project row is read once for both rollups).
             "GET /api/squads": 20}

    def counts(self, n, plugins=False):
        """``{call: statements}`` on a fresh board of ``n`` tasks."""
        self.dbfile = os.path.join(self.tmp, "pm-%d.db" % n)
        os.environ["PM_DB"] = self.dbfile
        if plugins:
            os.environ.pop("PM_NO_PLUGINS", None)
        self.build(n)
        out = {}
        srv = server.BoardServer("127.0.0.1", 0, db_path=self.dbfile)
        srv.quiet = True
        th = threading.Thread(target=srv.serve_forever, args=(0.05,),
                              daemon=True)
        th.start()
        try:
            for label, path in self.API:
                self.get(srv, path)  # warm: migrations, caches
                runs = []
                for _ in range(2):  # the fewer: a cache may expire once
                    with counting() as seen:
                        status = self.get(srv, path)
                    self.assertEqual(status, 200, label)
                    runs.append(list(seen))
                out[label] = min(runs, key=len)
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(5)
        for label, argv in self.CLI:
            extra = [] if plugins else ["--no-plugins"]
            runs = []
            for _ in range(2):
                with counting() as seen, \
                        contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(io.StringIO()):
                    rc = cli.main(["--json"] + argv + extra)
                self.assertEqual(rc, 0, label)
                runs.append(list(seen))
            out[label] = min(runs, key=len)
        conn = db.connect(self.dbfile)
        seen = []
        conn.set_trace_callback(seen.append)
        db.list_tasks(conn, "alpha")
        conn.close()
        out["db.list_tasks"] = seen
        return out

    @staticmethod
    def get(srv, path):
        c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=30)
        c.request("GET", path, headers={"Host": "127.0.0.1:%d" % srv.port})
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def check(self, plugins):
        small, big = self.counts(50, plugins), self.counts(200, plugins)
        for label in big:
            with self.subTest(call=label):
                a, b = small[label], big[label]
                grew = collections.Counter(norm(s) for s in b)
                grew.subtract(collections.Counter(norm(s) for s in a))
                sql, extra = grew.most_common(1)[0]
                self.assertEqual(
                    len(b), len(a),
                    "%s: %d statements for 200 tasks, %d for 50: this one "
                    "ran %d more times, a query per task (batch it: "
                    "docs/storage.md, \"Reading many tasks\"):\n  %s"
                    % (label, len(b), len(a), extra, sql))
                budget = self.LOOSE.get(label, BUDGET)
                if not label.startswith("pm ") or label in self.LOOSE:
                    n, top = repeated(b)
                    self.assertLess(
                        len(b), budget,
                        "%s: %d statements for 200 tasks (budget %d); the "
                        "most repeated (%d times):\n  %s"
                        % (label, len(b), budget, n, top))

    def test_reads_take_a_fixed_number_of_statements(self):
        self.check(plugins=False)

    def test_with_the_built_in_plugins_too(self):
        self.check(plugins=True)

    def test_the_message_names_the_query_that_repeated(self):
        # A feature that reads something per task fails with its query.
        real = db._task_dicts

        def per_task(conn, rows):
            out = real(conn, rows)
            for t in out:
                conn.execute("SELECT COUNT(*) FROM comments WHERE task_id = ?",
                             (t["id"],)).fetchone()
            return out
        with mock.patch.object(db, "_task_dicts", per_task):
            with self.assertRaises(AssertionError) as cm:
                small, big = self.counts(50), self.counts(200)
                label = "db.list_tasks"
                grew = collections.Counter(norm(s) for s in big[label])
                grew.subtract(collections.Counter(norm(s)
                                                  for s in small[label]))
                sql, extra = grew.most_common(1)[0]
                self.assertEqual(len(big[label]), len(small[label]),
                                 "ran %d more times:\n  %s" % (extra, sql))
        self.assertIn("SELECT COUNT(*) FROM comments WHERE task_id = ?",
                      str(cm.exception))
        self.assertIn("ran 150 more times", str(cm.exception))


# ------------------------------------------------------------ snapshot

class TestOneSnapshot(BoardCase):
    """A write committed between two of a read's queries is not half seen:
    every task, its deps and its relations come from one moment."""

    def race(self, read):
        """Run ``read(conn)`` while another connection, as the read starts
        on the deps (after it read the task rows), moves t003 to review
        and drops its deps. Returns (result, before)."""
        self.build()
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        before = db.get_task(conn, "alpha", "t003")
        self.assertEqual((before["status"], before["depends_on"]),
                         ("backlog", ["t001"]))
        done = []

        def trace(sql):
            if not done and sql.startswith("SELECT task_id, dep_id FROM"):
                done.append(1)
                other = db.connect(self.dbfile)
                try:
                    db.update_task(other, "alpha", "t003", status="review",
                                   depends_on=[])
                finally:
                    other.close()
        conn.set_trace_callback(trace)
        out = read(conn)
        conn.set_trace_callback(None)
        self.assertTrue(done, "the write never ran")
        after = db.get_task(conn, "alpha", "t003")
        self.assertEqual((after["status"], after["depends_on"]),
                         ("review", []))
        return out, before

    def test_list_tasks(self):
        tasks, before = self.race(lambda c: db.list_tasks(c, "alpha"))
        t = [x for x in tasks if x["slug"] == "t003"][0]
        self.assertEqual((t["status"], t["depends_on"]),
                         (before["status"], before["depends_on"]))

    def test_without_the_snapshot_the_race_shows(self):
        # What the test above guards: without read_tx the task's row and
        # its deps come from two moments.
        with mock.patch.object(db, "read_tx",
                               lambda conn: contextlib.nullcontext(conn)):
            tasks, before = self.race(lambda c: db.list_tasks(c, "alpha"))
        t = [x for x in tasks if x["slug"] == "t003"][0]
        self.assertEqual((t["status"], t["depends_on"]), ("backlog", []))

    def test_status(self):
        # pm status reads tasks, archived flags and ready tasks in one.
        def status(conn):
            ctx = mock.Mock(conn=conn, project="alpha")
            with mock.patch.object(cli, "_scope",
                                   return_value=(None, None)):
                return cli._status_data(ctx, mock.Mock(archived=False))
        data, before = self.race(status)
        col = [t for t in data["columns"]["backlog"] if t["slug"] == "t003"]
        self.assertEqual(col[0]["depends_on"], ["t001"])

    def test_inside_a_write_tx_it_joins_it(self):
        self.build()
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        with self.assertRaises(RuntimeError):
            with db.write_tx(conn):
                db.add_task(conn, "alpha", "new-one", "New")
                self.assertIn("new-one", [t["slug"] for t in
                                          db.list_tasks(conn, "alpha")])
                raise RuntimeError("roll back")
        # read_tx didn't commit the outer transaction.
        self.assertIsNone(db.get_task(conn, "alpha", "new-one"))
        self.assertFalse(conn.in_transaction)

    def test_a_failed_read_ends_its_transaction(self):
        self.build()
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        with self.assertRaises(ValueError):
            with db.read_tx(conn):
                db.list_tasks(conn, "alpha")
                raise ValueError("x")
        self.assertFalse(conn.in_transaction)
        db.add_task(conn, "alpha", "after", "After")  # not locked out


# ------------------------------------------------------------ v13

def v13_index():
    for i, step in enumerate(db.MIGRATIONS):
        sql = step if isinstance(step, str) else step[0]
        if "idx_events_kind" in sql:
            return i
    raise AssertionError("no v13 migration")


def plan(conn, sql, args=()):
    return " / ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN "
                                                 + sql, args))


class TestMigration13(BoardCase):
    def test_v13_is_additive_and_idempotent(self):
        idx = v13_index()
        self.assertEqual(idx, 12)
        sql = db.MIGRATIONS[idx]
        self.assertIsInstance(sql, str)
        self.assertNotRegex(sql, r"(?i)\b(DROP|DELETE FROM|UPDATE \w+ SET|"
                                 r"ALTER TABLE|CREATE TABLE)\b")
        stmts = re.findall(r"(?i)\bCREATE (?:UNIQUE )?INDEX\b[^;]*", sql)
        self.assertEqual(len(stmts), 1)
        self.assertIn("IF NOT EXISTS", stmts[0].upper())

    def test_v12_db_with_data_upgrades_untouched(self):
        idx = v13_index()
        path = os.path.join(self.tmp, "v12.db")
        old = sqlite3.connect(path, factory=db.Connection)
        old.row_factory = sqlite3.Row
        old.execute("PRAGMA foreign_keys = ON")
        with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:idx]):
            self.assertEqual(db.migrate(old), 12)
            db.upsert_project(old, "legacy", goal="g")
            db.add_task(old, "legacy", "t1", "Task one", detail="d")
            db.update_task(old, "legacy", "t1", status="done")
        before = [migration_rows.take(old, t)
                  for t in ("projects", "tasks", "events")]
        old.close()
        conn = db.connect(path)
        try:
            self.assertEqual(conn.execute("PRAGMA user_version")
                             .fetchone()[0], len(db.MIGRATIONS))
            for snap in before:
                self.assertEqual(migration_rows.now(conn, snap), snap.rows,
                                 snap.table)
            self.assertEqual(conn.execute(
                "SELECT sql FROM sqlite_master WHERE name = "
                "'idx_events_kind'").fetchone()[0],
                "CREATE INDEX idx_events_kind ON events(project, kind, id)")
            # Running the step again (a half-applied copy) is harmless.
            conn.executescript(db.MIGRATIONS[idx])
            self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
            self.assertEqual(db.status_history(conn, "legacy")
                             ["legacy--t1"][-1][1], "done")
        finally:
            conn.close()

    def test_plans_use_it(self):
        self.build()
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        seen = []
        conn.set_trace_callback(seen.append)
        db.push_paused(conn, "alpha")
        archive.last_done(conn, "alpha", ["alpha--t000"])
        db.status_history(conn, project="alpha")
        conn.set_trace_callback(None)
        for sql in seen:
            with self.subTest(sql=norm(sql)[:80]):
                self.assertRegex(plan(conn, sql),
                                 r"USING (COVERING )?INDEX idx_events_kind")

    def test_the_events_poll_is_no_worse(self):
        # The board's 2 s poll (GET /api/events?since=): by project and id,
        # as before the index; the global pref kinds may use the new one.
        self.build()
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        from pmtool import prefs
        seen = []
        conn.set_trace_callback(seen.append)
        db.list_events(conn, "alpha", limit=201, since=5, skip_kinds=["x"],
                       global_kinds=prefs.EVENT_KINDS)
        conn.set_trace_callback(None)
        p = plan(conn, seen[-1])
        self.assertIn("SEARCH events USING INDEX idx_events_project "
                      "(project=? AND id>?)", p)
        self.assertNotIn("SCAN events", p)


# ------------------------------------------------------------ archived

class TestArchivedSignature(BoardCase):
    """``/api/tasks?sig=1``: every mode gives the same fingerprint of the
    archived tasks in scope, and it moves when one of them changes, so the
    board's copy (poll.js) is refetched exactly then."""

    def setUp(self):
        super().setUp()
        self.build()
        self.srv = server.BoardServer("127.0.0.1", 0, db_path=self.dbfile)
        self.srv.quiet = True
        th = threading.Thread(target=self.srv.serve_forever, args=(0.05,),
                              daemon=True)
        th.start()

        def stop():
            self.srv.shutdown()
            self.srv.server_close()
            th.join(5)
        self.addCleanup(stop)
        # Archived as the fixture's clock left them (NOW).
        p = mock.patch.object(archive, "_now",
                              lambda t, real=archive._now:
                              NOW if t is None else real(t))
        p.start()
        self.addCleanup(p.stop)
        self.conn = db.connect(self.dbfile)
        self.addCleanup(self.conn.close)

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=30)
        c.request("GET", path, headers={"Host": "127.0.0.1:%d"
                                        % self.srv.port})
        r = c.getresponse()
        body = json.loads(r.read())
        c.close()
        self.assertEqual(r.status, 200, body)
        return body

    def sig(self, scope="project=alpha"):
        sigs = {m: self.get("/api/tasks?%s&archived=%s&sig=1" % (scope, m))
                ["archived_sig"] for m in ("0", "1", "only")}
        self.assertEqual(len(set(sigs.values())), 1, sigs)
        return sigs["0"]

    def test_every_mode_and_scope_agrees(self):
        for scope in ("project=alpha", "project=alpha&squad=web",
                      "project=alpha&squad=(supervisor)", "project=beta"):
            with self.subTest(scope=scope):
                self.sig(scope)
        sig = self.get("/api/tasks?archived=0&sig=1")["archived_sig"]
        self.assertEqual(sig, self.get("/api/tasks?archived=only&sig=1")
                         ["archived_sig"])

    def test_refresh_sends_only_the_others(self):
        a = self.get("/api/tasks?project=alpha&archived=0&sig=1")
        b = self.get("/api/tasks?project=alpha&archived=1")
        self.assertEqual(a["archived_count"], b["archived_count"])
        self.assertGreater(a["archived_count"], 0)
        want = [dict(t) for t in b["tasks"] if not t["archived"]]
        for t in want:
            del t["archived"]
        self.assertEqual(a["tasks"], want)
        self.assertEqual(int(a["archived_sig"].split(":")[0]),
                         a["archived_count"])

    def archived_slug(self):
        only = self.get("/api/tasks?project=alpha&archived=only")["tasks"]
        return [t for t in only if not t["duplicate_of"]][0]["slug"]

    def test_it_moves_when_an_archived_task_changes(self):
        from pmtool import comments, relations
        slug = self.archived_slug()
        steps = (
            ("a comment", lambda: comments.add_comment(
                self.conn, "alpha", slug, "Later note")),
            ("a link", lambda: relations.relate(
                self.conn, "alpha", "t025", "related", slug)),
            ("a new sub-task", lambda: relations.set_parent(
                self.conn, "alpha", "t026", slug)),
            ("its rank", lambda: self.conn.execute(
                "UPDATE tasks SET rank = rank + 0.5 WHERE id = ?",
                (db.task_id("alpha", slug),)) and self.conn.commit()),
            ("an edit", lambda: db.update_task(self.conn, "alpha", slug,
                                               notes="edited")),
            ("reopened", lambda: db.update_task(self.conn, "alpha", slug,
                                                status="review")))
        sig = self.sig()
        for what, step in steps:
            with self.subTest(change=what):
                step()
                new = self.sig()
                self.assertNotEqual(new, sig)
                sig = new

    def test_it_stays_when_only_other_tasks_change(self):
        sig = self.sig()
        for slug in ("t031", "t032"):
            db.update_task(self.conn, "alpha", slug, notes="busy")
        db.update_task(self.conn, "alpha", "t033", status="review")
        self.assertEqual(self.sig(), sig)


CORE_STUB = """
export var state = {gen: 1};
export var calls = [], replies = {};
export function feature() {}
export function api(method, path) {
  calls.push(path);
  var r = replies[path];
  return r instanceof Error ? Promise.reject(r) : Promise.resolve(JSON.parse(JSON.stringify(r)));
}
"""
POLL_RUN = r"""
import { withArchived } from "./cache.mjs";
import { calls, replies } from "./core.mjs";
const T = (id, pri, created, extra) => Object.assign({id: "demo--" + id, slug: id, project: "demo", priority: pri, created: created}, extra || {});
const out = {};
const q = "?project=demo", only = "/api/tasks" + q + "&archived=only&sig=1";
const fresh = {tasks: [T("b", "P1", "2"), T("d", "P2", "1")], archived_count: 2, archived_sig: "2:aa"};
replies[only] = {tasks: [T("a", "P0", "9", {archived: true}), T("c", "P1", "3", {archived: true})], archived_sig: "2:aa"};
const ids = (d) => d.tasks.map((t) => t.slug).join("");
out.first = ids(await withArchived(q, fresh, 1)); out.firstCalls = calls.splice(0);
out.again = ids(await withArchived(q, fresh, 1)); out.againCalls = calls.splice(0);
// One archived task reopened: the refresh has it, the copy is refetched.
replies[only] = {tasks: [T("a", "P0", "9", {archived: true})], archived_sig: "1:bb"};
out.changed = ids(await withArchived(q, {tasks: [T("c", "P1", "3"), T("b", "P1", "2")], archived_count: 1, archived_sig: "1:bb"}, 1));
out.changedCalls = calls.splice(0);
// A stale copy never doubles a task the refresh has.
out.dedupe = ids(await withArchived(q, {tasks: [T("a", "P0", "9")], archived_count: 1, archived_sig: "1:bb"}, 1));
out.none = ids(await withArchived(q, {tasks: [T("b", "P1", "2")], archived_count: 0, archived_sig: "0:0"}, 1));
out.noneCalls = calls.splice(0);
// Another scope (a squad) has its own copy.
const sq = q + "&squad=web", sqOnly = "/api/tasks" + sq + "&archived=only&sig=1";
replies[sqOnly] = {tasks: [T("e", "P2", "5", {archived: true})], archived_sig: "1:cc"};
out.squad = ids(await withArchived(sq, {tasks: [], archived_count: 1, archived_sig: "1:cc"}, 1));
out.squadCalls = calls.splice(0);
// A failed fetch keeps the scope's copy and asks again next time.
replies[sqOnly] = new Error("offline");
out.failed = ids(await withArchived(sq, {tasks: [], archived_count: 2, archived_sig: "2:dd"}, 1));
calls.splice(0);
out.failedAgain = (await withArchived(sq, {tasks: [], archived_count: 2, archived_sig: "2:dd"}, 1), calls.splice(0).length);
console.log(JSON.stringify(out));
"""


class TestBoardKeepsArchivedTasks(unittest.TestCase):
    def test_refresh_wiring(self):
        poll = board_files.read("poll.js")
        self.assertIn('"archived=0&sig=1").then(function (data) {\n'
                      '      return ui.withArchived ? ui.withArchived(tq, '
                      'data, gen) : data;', poll)
        self.assertNotIn("archived=1", poll)
        self.assertIn('ui: { withArchived: withArchived }',
                      board_files.read("archive-cache.js"))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_with_archived(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        cache = board_files.read("archive-cache.js") \
            .replace('from "/core.js"', 'from "./core.mjs"')
        for name, text in (("cache.mjs", cache), ("core.mjs", CORE_STUB),
                           ("run.mjs", POLL_RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        only = "/api/tasks?project=demo&archived=only&sig=1"
        # Merged in the server's order: priority, then age.
        self.assertEqual(out["first"], "abcd")
        self.assertEqual(out["firstCalls"], [only])
        self.assertEqual((out["again"], out["againCalls"]), ("abcd", []))
        self.assertEqual((out["changed"], out["changedCalls"]),
                         ("abc", [only]))
        self.assertEqual(out["dedupe"], "a")
        self.assertEqual((out["none"], out["noneCalls"]), ("b", []))
        self.assertEqual((out["squad"], out["squadCalls"]),
                         ("e", ["/api/tasks?project=demo&squad=web&archived=only&sig=1"]))
        self.assertEqual(out["failed"], "e")
        self.assertEqual(out["failedAgain"], 1)


if __name__ == "__main__":
    unittest.main()
