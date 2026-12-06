"""The roadmap store (roadmap-store; pmtool/roadmap.py, roadmap_cli.py,
routes/roadmap.py, docs/roadmap.md).

- Migration v16: additive and idempotent, a v15 database with data
  upgrades untouched.
- Every ``pm roadmap`` command with and without ``--json``.
- Every state transition, the no-op cases and each refusal of a state.
- Who may do what, cell by cell (you, the product owner run, the PM, a
  worker, the request assistant, a squad lead), with hosts on and off; the
  owner run outside ``pm roadmap`` (no sprints, no tasks).
- A planted secret in the vision, the dialogue and item text is masked in
  ``pm roadmap show`` (text and JSON), the API, the events and the DB.
- The board API: every route, its errors, the page token.
"""

import contextlib
import io
import json
import os
import re
import sqlite3
import tempfile
import unittest
from unittest import mock

from pmtool import cli, db, hosts, pm_gate, plugin_trust, roadmap as rm
from pmtool import project_rename, secret_columns
from tests import migration_rows
from tests.test_server import ServerTestCase

MARKERS = tuple(plugin_trust.AGENT_ENVS) + tuple(hosts.SESSION_ENVS.values()) \
    + tuple(hosts.PID_ENVS.values()) + (
        "PM_WORKER_TASK", "PM_WORKER_RUN", "PM_REQUEST", hosts.SQUAD_ENV,
        hosts.ENABLE_ENV, hosts.PARENT_ENV, hosts.ROADMAP_ENV)

ACTORS = {
    "user": {},
    "owner": {"PM_AGENT": "1", hosts.ROADMAP_ENV: "demo"},
    "pm": {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "cc-pm-0001"},
    "other": {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "cc-other-0002"},
    "worker": {"PM_AGENT": "1", "PM_WORKER_TASK": "t1"},
    "assistant": {"PM_AGENT": "1", "PM_REQUEST": "demo:1"},
    "lead": {"PM_AGENT": "1", "CLAUDECODE": "1",
             "CLAUDE_CODE_SESSION_ID": "lead-0005", hosts.SQUAD_ENV: "api"},
}
QUESTIONS = {"questions": [{"header": "Order", "question": "Which first?",
                            "options": [{"label": "Offline"},
                                        {"label": "Phone"}]}]}
ANSWERS = {"answers": [{"selected": ["Offline"]}]}
SECRET = "ghp_PLANT%sXabcdefghijklmnopqrstuvwxyz0123"
REFUSED = ("is for ", "only proposes")


def clean_env(extra=None, hosts_on=False):
    env = {k: v for k, v in os.environ.items() if k not in MARKERS}
    if hosts_on:
        env[hosts.ENABLE_ENV] = "1"
    env.update(extra or {})
    return env


def v16_index():
    for i, step in enumerate(db.MIGRATIONS):
        if isinstance(step, str) and "CREATE TABLE IF NOT EXISTS roadmaps" \
                in step:
            return i
    raise AssertionError("no v16 step")


class Base(unittest.TestCase):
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
        self.plain = os.path.join(self.tmp, "plain")
        os.makedirs(self.plain)
        cwd = os.getcwd()
        os.chdir(self.plain)
        self.addCleanup(os.chdir, cwd)
        self.conn = db.connect(self.dbfile)
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "demo", goal="g")
        db.add_sprint(self.conn, "demo", "S20", goal="first")

    def run_as(self, who, *argv, hosts_on=False, stdin=""):
        env = clean_env(ACTORS[who] if isinstance(who, str) else who,
                        hosts_on)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch("sys.stdin", io.StringIO(stdin)), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = cli.main(["-p", "demo"] + list(argv))
        return rc, out.getvalue(), err.getvalue()

    def ok(self, who, *argv, **kw):
        rc, out, err = self.run_as(who, *argv, **kw)
        self.assertEqual(rc, 0, "pm %s as %s: %s" % (argv, who, err))
        self.assertNotIn("Traceback", err)
        return out

    def j(self, who, *argv, **kw):
        return json.loads(self.ok(who, "--json", *argv, **kw))

    def refuse(self, who, *argv, **kw):
        rc, out, err = self.run_as(who, *argv, **kw)
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(err.startswith("pm: error: "), err)
        self.assertNotIn("Traceback", err)
        return err

    def events(self):
        return [(r[0], json.loads(r[1])) for r in self.conn.execute(
            "SELECT kind, data FROM events WHERE kind LIKE 'roadmap_%'"
            " ORDER BY id")]

    def item(self, iid):
        return rm.get_item(self.conn, "demo", iid)


# ---------------------------------------------------------------- migration

class Migration(unittest.TestCase):
    def test_v16_is_additive_and_idempotent(self):
        idx = v16_index()
        self.assertEqual(idx, 15)
        sql = db.MIGRATIONS[idx]
        self.assertNotRegex(sql, r"(?i)\b(DROP|DELETE FROM|UPDATE \w+ SET|"
                                 r"ALTER TABLE|INSERT)\b")
        for stmt in re.findall(r"(?i)\bCREATE (?:UNIQUE )?(?:TABLE|INDEX)"
                               r"\s+(?:IF NOT EXISTS\s+)?\w+", sql):
            self.assertIn("IF NOT EXISTS", stmt.upper())

    def test_v15_db_with_data_upgrades_untouched(self):
        idx = v16_index()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "v15.db")
            old = sqlite3.connect(path, factory=db.Connection)
            old.row_factory = sqlite3.Row
            old.execute("PRAGMA foreign_keys = ON")
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:idx]):
                self.assertEqual(db.migrate(old), 15)
                db.upsert_project(old, "legacy", goal="g")
                db.add_task(old, "legacy", "t1", "Task one", detail="d")
                db.add_sprint(old, "legacy", "S1", goal="first")
                old.execute("INSERT INTO requests (project, body, created,"
                            " updated) VALUES ('legacy', 'hi', 'x', 'x')")
                old.commit()
            tables = [r[0] for r in old.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND"
                " name NOT LIKE 'sqlite_%' ORDER BY name")]
            self.assertNotIn("roadmaps", tables)
            before = [migration_rows.take(old, t) for t in tables]
            old.close()
            conn = db.connect(path)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version")
                                 .fetchone()[0], len(db.MIGRATIONS))
                for snap in before:
                    self.assertEqual(migration_rows.now(conn, snap),
                                     snap.rows, snap.table)
                # Running the step again (a half-applied copy) is harmless.
                conn.executescript(db.MIGRATIONS[idx])
                self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
                self.assertEqual(rm.view(conn, "legacy")["items"], [])
                rm.add_item(conn, "legacy", "Goal one")
                self.assertEqual(len(rm.view(conn, "legacy")["items"]), 1)
                # Deleting a project still works and takes its roadmap.
                conn.execute("DELETE FROM events")
                conn.execute("DELETE FROM requests")
                conn.execute("DELETE FROM tasks")
                conn.execute("DELETE FROM sprints")
                conn.execute("DELETE FROM projects WHERE name = 'legacy'")
                conn.commit()
                self.assertEqual(conn.execute(
                    "SELECT COUNT(*) FROM roadmap_items").fetchone()[0], 0)
            finally:
                conn.close()

    def test_registries_know_the_tables(self):
        for t in ("roadmaps", "roadmap_messages", "roadmap_items"):
            self.assertIn(t, project_rename.TABLES)
            self.assertIn(t, secret_columns.COLUMNS)
        self.assertIn(("roadmap_messages", "body"), secret_columns.JSON)


# ---------------------------------------------------------------- commands

class Commands(Base):
    def test_every_command_with_and_without_json(self):
        out = self.ok("user", "roadmap", "show")
        self.assertIn("Roadmap of demo", out)
        self.assertIn("Vision: none yet", out)
        self.assertIn("Goals: none yet", out)
        v = self.j("user", "roadmap", "show")
        self.assertEqual((v["project"], v["vision"], v["items"],
                          v["messages"], v["questions"], v["updated"]),
                         ("demo", "", [], [], None, None))
        self.assertEqual(v["counts"], {"proposed": 0, "approved": 0,
                                       "planned": 0, "removed": 0})

        self.assertEqual(self.ok("user", "roadmap", "vision", "Go offline"),
                         "vision saved (10 characters)\n")
        v = self.j("user", "roadmap", "vision", "-", stdin="Offline\nfirst")
        self.assertEqual(v["vision"], "Offline\nfirst")
        self.assertTrue(v["vision_updated"])

        self.assertIn("said in the roadmap dialogue (message 1)",
                      self.ok("user", "roadmap", "say", "hello"))
        d = self.j("owner", "roadmap", "say", "I see two goals")
        self.assertEqual((d["message"]["author"], d["message"]["kind"],
                          d["message"]["body"], d["message"]["data"]),
                         ("owner", "text", "I see two goals", None))
        self.assertEqual(len(d["roadmap"]["messages"]), 2)

        self.assertIn("asked round 1 of questions; end your turn now",
                      self.ok("owner", "roadmap", "ask", "--data",
                              json.dumps(QUESTIONS)))
        v = self.j("user", "roadmap", "show")
        self.assertEqual(v["questions"]["round"], 1)
        self.assertIn("Waiting on your answers to round 1",
                      self.ok("user", "roadmap", "show"))
        d = self.j("user", "roadmap", "answer", "--data",
                   json.dumps(ANSWERS))
        self.assertEqual(d["message"]["data"]["answers"][0]["selected"],
                         ["Offline"])
        self.assertIsNone(d["roadmap"]["questions"])
        qfile = os.path.join(self.tmp, "q.json")
        with open(qfile, "w") as f:
            json.dump(QUESTIONS, f)
        d = self.j("owner", "roadmap", "ask", "--file", qfile)
        self.assertEqual(d["message"]["data"]["round"], 2)
        self.assertIn("answered round 2 of questions", self.ok(
            "user", "roadmap", "answer", "--file", "-",
            stdin=json.dumps(ANSWERS)))

        self.assertIn("added roadmap item #1 at position 1: Offline board",
                      self.ok("user", "roadmap", "item", "add",
                              "Offline board", "--goal", "Read offline",
                              "--rationale", "trains"))
        d = self.j("owner", "roadmap", "item", "add", "Phone layout",
                   "--at", "1")
        self.assertEqual((d["item"]["id"], d["item"]["position"],
                          d["item"]["proposed_by"], d["item"]["state"]),
                         (2, 1, "owner", "proposed"))
        self.assertEqual(self.item(1)["position"], 2)

        self.assertIn("updated roadmap item #2", self.ok(
            "user", "roadmap", "item", "update", "2", "--goal", "390 px"))
        d = self.j("owner", "roadmap", "item", "update", "#2", "--title",
                   "Phone first")
        self.assertEqual((d["item"]["title"], d["item"]["goal"],
                          d["item"]["edited_by"]),
                         ("Phone first", "390 px", "owner"))

        self.assertIn("roadmap item #1 is now at position 1",
                      self.ok("user", "roadmap", "item", "move", "1", "--up"))
        d = self.j("user", "roadmap", "item", "move", "1", "--to", "9")
        self.assertEqual(d["item"]["position"], 2)
        d = self.j("user", "roadmap", "item", "move", "1", "--to", "1")
        self.assertEqual(d["item"]["position"], 1)

        self.assertIn("approved #1, #2",
                      self.ok("user", "roadmap", "approve", "1", "2"))
        self.assertIn("back to proposed: #2",
                      self.ok("user", "roadmap", "unapprove", "2"))
        d = self.j("user", "roadmap", "approve", "2")
        self.assertEqual([i["state"] for i in d["items"]], ["approved"])
        d = self.j("user", "roadmap", "unapprove", "2")
        self.assertEqual([i["state"] for i in d["items"]], ["proposed"])

        self.assertIn("removed roadmap item #2 (pm roadmap item restore 2 "
                      "brings it back)",
                      self.ok("user", "roadmap", "item", "remove", "2"))
        self.assertIn("Removed: #2 Phone first",
                      self.ok("user", "roadmap", "show"))
        self.assertIn("restored roadmap item #2 as proposed, at position 2",
                      self.ok("user", "roadmap", "item", "restore", "2"))
        d = self.j("user", "roadmap", "item", "remove", "2")
        self.assertEqual((d["item"]["state"], d["item"]["position"]),
                         ("removed", None))
        d = self.j("user", "roadmap", "item", "restore", "2")
        self.assertEqual((d["item"]["state"], d["item"]["position"]),
                         ("proposed", 2))

        self.assertIn("roadmap item #1 planned as sprint S20", self.ok(
            "pm", "roadmap", "planned", "1", "--sprint", "S20"))
        self.ok("user", "roadmap", "approve", "2")
        # One roadmap goal per sprint (section 17): S20 holds #1.
        self.assertIn("Sprint S20 already holds roadmap goal #1 (Offline "
                      "board)", self.refuse("user", "roadmap", "planned",
                                            "2", "--sprint", "S20"))
        db.add_sprint(self.conn, "demo", "S21", goal="second")
        d = self.j("user", "roadmap", "planned", "2", "--sprint", "S21")
        self.assertEqual((d["item"]["state"], d["item"]["sprint"],
                          d["item"]["sprint_status"]),
                         ("planned", "S21", "planned"))

        out = self.ok("user", "roadmap", "show")
        for line in ("Vision (updated ", "Offline\n  first", "Dialogue:",
                     "you (", "owner (", "owner asked, round 1",
                     "Order: Which first? [Offline / Phone]",
                     "you answered Order: Offline",
                     "Goals, in order (0 proposed, 0 approved, 2 planned):",
                     " 1. #1 [planned as sprint S20] Offline board  "
                     "(proposed by you)",
                     "      goal: Read offline", "      why: trains",
                     " 2. #2 [planned as sprint S21] Phone first  (proposed "
                     "by the product owner)\n"):
            self.assertIn(line, out)
        v = self.j("user", "roadmap", "show")
        self.assertEqual(v["counts"], {"proposed": 0, "approved": 0,
                                       "planned": 2, "removed": 0})
        self.assertEqual(set(v["items"][0]), {
            "id", "position", "title", "goal", "rationale", "proposed_by",
            "edited_by", "state", "sprint", "sprint_status", "tasks",
            "task_count", "approved_at", "planned_at", "created",
            "updated", "pm_ack", "pm_waiting",
            "progress"})  # tasks, task_count: roadmap-handoff; progress: section 17;
        # pm_ack, pm_waiting: roadmap-docs-e2e (docs/roadmap.md, section 14)
        self.assertEqual(set(v), {"project", "vision", "vision_updated",
                                  "messages", "questions", "items",
                                  "counts", "created", "updated",
                                  "run",  # run: roadmap-owner-run
                                  "pm_order",  # roadmap-reorder-pm
                                  "shared_sprints"})  # section 17

    def test_errors(self):
        self.refuse("user", "roadmap", "item", "update", "1", "--title", "x")
        self.ok("user", "roadmap", "item", "add", "A")
        self.assertIn("nothing to change", self.refuse(
            "user", "roadmap", "item", "update", "1"))
        self.assertIn("invalid roadmap item id", self.refuse(
            "user", "roadmap", "approve", "abc"))
        self.assertIn("no questions are waiting", self.refuse(
            "user", "roadmap", "answer", "--data", json.dumps(ANSWERS)))
        self.assertIn("not valid JSON", self.refuse(
            "owner", "roadmap", "ask", "--data", "{"))
        self.assertIn("2 to 4 options", self.refuse(
            "owner", "roadmap", "ask", "--data", json.dumps(
                {"questions": [{"header": "x", "question": "y",
                                "options": [{"label": "a"}]}]})))
        self.assertIn("title must not be empty", self.refuse(
            "user", "roadmap", "item", "add", "  "))
        self.assertIn("longer than 120", self.refuse(
            "user", "roadmap", "item", "add", "x" * 121))
        rc, out, err = self.run_as("user", "--json", "roadmap", "approve",
                                   "9")
        self.assertEqual(rc, 2)
        self.assertIn("no roadmap item #9", json.loads(out)["error"])
        with mock.patch.dict(os.environ, {}):
            rc, _, err = self.run_as("user", "-p", "nope", "roadmap",
                                     "show")
        self.assertIn("unknown project", err)


# ---------------------------------------------------------------- states

class States(Base):
    def add(self, title="A", by=rm.YOU):
        return rm.add_item(self.conn, "demo", title, by=by)

    def test_every_transition(self):
        a, b, c = self.add("A"), self.add("B", rm.OWNER), self.add("C")
        self.assertEqual([a["position"], b["position"], c["position"]],
                         [1, 2, 3])
        # proposed -> approved -> proposed -> approved
        self.assertEqual(rm.approve(self.conn, "demo", [1])[0]["state"],
                         "approved")
        self.assertTrue(self.item(1)["approved_at"])
        self.assertEqual(rm.unapprove(self.conn, "demo", [1])[0]["state"],
                         "proposed")
        self.assertIsNone(self.item(1)["approved_at"])
        rm.approve(self.conn, "demo", [1])
        # approved -> planned
        it = rm.mark_planned(self.conn, "demo", 1, "S20")
        self.assertEqual((it["state"], it["sprint"], it["position"]),
                         ("planned", "S20", 1))
        self.assertTrue(it["planned_at"])
        # proposed -> removed -> proposed (last)
        it = rm.remove_item(self.conn, "demo", 2)
        self.assertEqual((it["state"], it["position"]), ("removed", None))
        self.assertEqual(self.item(3)["position"], 2)
        it = rm.restore_item(self.conn, "demo", 2)
        self.assertEqual((it["state"], it["position"]), ("proposed", 3))
        # approved -> removed (the approval goes with it)
        rm.approve(self.conn, "demo", [3])
        it = rm.remove_item(self.conn, "demo", 3)
        self.assertEqual((it["state"], it["approved_at"]), ("removed", None))
        kinds = [(k, d["action"], d.get("from"), d["state"])
                 for k, d in self.events() if k == "roadmap_item"]
        self.assertEqual(kinds, [
            ("roadmap_item", "add", None, "proposed"),
            ("roadmap_item", "add", None, "proposed"),
            ("roadmap_item", "add", None, "proposed"),
            ("roadmap_item", "approve", "proposed", "approved"),
            ("roadmap_item", "unapprove", "approved", "proposed"),
            ("roadmap_item", "approve", "proposed", "approved"),
            ("roadmap_item", "planned", "approved", "planned"),
            ("roadmap_item", "remove", "proposed", "removed"),
            ("roadmap_item", "restore", "removed", "proposed"),
            ("roadmap_item", "approve", "proposed", "approved"),
            ("roadmap_item", "remove", "approved", "removed")])

    def test_no_change_logs_nothing(self):
        self.add("A")
        rm.approve(self.conn, "demo", [1])
        n = len(self.events())
        rm.approve(self.conn, "demo", [1])
        rm.unapprove(self.conn, "demo", [1])
        rm.unapprove(self.conn, "demo", [1])
        self.assertEqual(len(self.events()), n + 1)
        rm.update_item(self.conn, "demo", 1, title="A")
        rm.move_item(self.conn, "demo", 1, to=1)
        rm.set_vision(self.conn, "demo", "")
        self.assertEqual(len(self.events()), n + 1)
        rm.approve(self.conn, "demo", [1])
        rm.mark_planned(self.conn, "demo", 1, "S20")
        n = len(self.events())
        rm.mark_planned(self.conn, "demo", 1, "S20")
        self.assertEqual(len(self.events()), n)

    def test_refused_states(self):
        self.add("A"), self.add("B"), self.add("C")
        rm.approve(self.conn, "demo", [1])
        rm.mark_planned(self.conn, "demo", 1, "S20")
        rm.remove_item(self.conn, "demo", 3)
        cases = [
            (rm.update_item, (1,), {"title": "x"}, "already planned"),
            (rm.update_item, (3,), {"title": "x"}, "restore it first"),
            (rm.remove_item, (1,), {}, "already planned"),
            (rm.remove_item, (3,), {}, "restore it first"),
            (rm.restore_item, (2,), {}, "isn't removed"),
            (rm.unapprove, ([1],), {}, "can't be unapproved"),
            (rm.approve, ([2, 3],), {}, "restore it first"),
            (rm.move_item, (3,), {"to": 1}, "restore it first"),
            (rm.mark_planned, (2, "S20"), {}, "proposed, not approved"),
            (rm.mark_planned, (3, "S20"), {}, "restore it first"),
            (rm.mark_planned, (1, "S21"), {}, "planned again"),
        ]
        for fn, args, kw, words in cases:
            with self.subTest(fn=fn.__name__, args=args):
                with self.assertRaises(ValueError) as e:
                    fn(self.conn, "demo", *args, **kw)
                self.assertIn(words, str(e.exception))
        # All or none: B stayed proposed though it came first.
        self.assertEqual(self.item(2)["state"], "proposed")
        rm.approve(self.conn, "demo", [2])
        with self.assertRaises(KeyError):
            rm.mark_planned(self.conn, "demo", 2, "Nope")
        db.add_sprint(self.conn, "demo", "Old", goal="x")
        self.conn.execute("UPDATE sprints SET status = 'closed' WHERE name ="
                          " 'Old'")
        self.conn.commit()
        with self.assertRaisesRegex(ValueError, "closed"):
            rm.mark_planned(self.conn, "demo", 2, "Old")

    def test_limits_and_order(self):
        with mock.patch.object(rm, "MAX_ITEMS", 2):
            self.add("A"), self.add("B")
            with self.assertRaisesRegex(ValueError, "at most 2"):
                self.add("C")
            rm.remove_item(self.conn, "demo", 1)
            self.add("C")
            with self.assertRaisesRegex(ValueError, "at most 2"):
                rm.restore_item(self.conn, "demo", 1)
        items = rm.view(self.conn, "demo")["items"]
        self.assertEqual([(i["id"], i["position"]) for i in items],
                         [(2, 1), (3, 2), (1, None)])
        rm.move_item(self.conn, "demo", 3, by_step=-1)
        self.assertEqual([i["id"] for i in rm.approved_items(
            self.conn, "demo")], [])
        rm.approve(self.conn, "demo", [2, 3])
        self.assertEqual([i["id"] for i in rm.approved_items(
            self.conn, "demo")], [3, 2])

    def test_a_lost_race_writes_nothing(self):
        self.add("A")
        it = self.item(1)
        rm.approve(self.conn, "demo", [1])
        with self.assertRaises(db.Conflict):
            with db.write_tx(self.conn):
                rm._set_state(self.conn, "demo", it, "removed", "remove",
                              rm.YOU)
        self.assertEqual(self.item(1)["state"], "approved")

    def test_pending_questions(self):
        rm.ask(self.conn, "demo", QUESTIONS)
        with self.assertRaisesRegex(ValueError, "still waits"):
            rm.ask(self.conn, "demo", QUESTIONS)
        rm.say(self.conn, "demo", "the owner says more", by=rm.OWNER)
        self.assertEqual(rm.view(self.conn, "demo")["questions"]["round"], 1)
        rm.say(self.conn, "demo", "Offline, obviously")  # you, in words
        self.assertIsNone(rm.view(self.conn, "demo")["questions"])
        m = rm.ask(self.conn, "demo", QUESTIONS)
        self.assertEqual(m["data"]["round"], 2)
        with self.assertRaisesRegex(ValueError, "isn't an option|not an "
                                                "option"):
            rm.answer(self.conn, "demo", {"answers": [{"selected": ["X"]}]})
        rm.answer(self.conn, "demo", ANSWERS)
        ev = [d for k, d in self.events() if k == "roadmap_message"]
        self.assertEqual([(d["author"], d["kind"]) for d in ev], [
            ("owner", "questions"), ("owner", "text"), ("you", "text"),
            ("owner", "questions"), ("you", "answers")])
        self.assertEqual(ev[0]["preview"], "Which first?")
        self.assertEqual(ev[-1]["preview"], "Order: Offline")


# ---------------------------------------------------------------- who

# (argv, rule) per actor in WHO: A allowed, R refused.
WHO = ("user", "owner", "pm", "worker", "assistant", "lead")
CELLS = [
    (["roadmap", "show"], "AAAAAA"),
    (["roadmap", "vision", "v"], "ARRRRR"),
    (["roadmap", "say", "hi"], "AARRRR"),
    (["roadmap", "ask", "--data", json.dumps(QUESTIONS)], "RARRRR"),
    (["roadmap", "answer", "--data", json.dumps(ANSWERS)], "ARRRRR"),
    (["roadmap", "item", "add", "T"], "AARRRR"),
    (["roadmap", "item", "update", "1", "--title", "X"], "AARRRR"),
    (["roadmap", "item", "move", "1", "--to", "1"], "ARRRRR"),
    (["roadmap", "approve", "1"], "ARRRRR"),
    (["roadmap", "unapprove", "2"], "ARRRRR"),
    (["roadmap", "planned", "2", "--sprint", "S20"], "ARARRR"),
    (["roadmap", "item", "remove", "1"], "ARRRRR"),
    (["roadmap", "item", "restore", "3"], "ARRRRR"),
]


class WhoMayDoWhat(Base):
    def setUp(self):
        super().setUp()
        for t in ("One", "Two", "Three"):
            rm.add_item(self.conn, "demo", t)
        rm.approve(self.conn, "demo", [2])
        rm.remove_item(self.conn, "demo", 3)

    def test_every_cell(self):
        for argv, rule in CELLS:
            for who, want in zip(WHO, rule):
                with self.subTest(cmd=" ".join(argv), who=who):
                    rc, out, err = self.run_as(who, *argv)
                    self.assertNotIn("Traceback", err)
                    refused = any(w in err for w in REFUSED)
                    if want == "R":
                        self.assertEqual(rc, 2, err)
                        self.assertTrue(refused, err)
                    else:
                        self.assertFalse(refused, err)

    def test_an_agent_approving_is_refused_in_plain_words(self):
        n = len(self.events())
        for who in ("worker", "assistant", "lead", "owner"):
            err = self.refuse(who, "roadmap", "approve", "1")
            self.assertIn("`pm roadmap approve` is for you, and this is ",
                          err)
            self.assertIn("only the user approves a goal", err)
        self.assertIn("this is a pm worker run", self.refuse(
            "worker", "roadmap", "approve", "1"))
        # A host session: the PM, or one that isn't, with hosts on.
        rc, _, _ = self.run_as("pm", "pm", "claim", hosts_on=True)
        self.assertEqual(rc, 0)
        self.assertIn("this is the PM", self.refuse("pm", "roadmap",
                                                  "approve", "1",
                                                  hosts_on=True))
        self.assertIn("isn't the PM of demo", self.refuse(
            "other", "roadmap", "approve", "1", hosts_on=True))
        self.assertEqual(self.item(1)["state"], "proposed")
        self.assertEqual(len(self.events()), n)

    def test_the_owner_never_creates_sprints_or_tasks(self):
        for argv in (["sprint", "add", "S99", "--goal", "x"],
                     ["task", "add", "t9", "Do it"],
                     ["task", "move", "t9", "done"],
                     ["sprint", "start", "S20"],
                     ["roadmap", "planned", "2", "--sprint", "S20"],
                     ["request", "add", "make a sprint"]):
            with self.subTest(argv=argv):
                err = self.refuse("owner", *argv)
                self.assertTrue(any(w in err for w in REFUSED), err)
        self.assertIsNone(db.get_sprint(self.conn, "demo", "S99"))
        self.assertEqual(db.list_tasks(self.conn, "demo"), [])
        self.assertIn("never creates sprints or tasks", self.refuse(
            "owner", "sprint", "add", "S99"))
        for argv in (["status"], ["task", "list"], ["sprint", "list"],
                     ["sprint", "show", "S20"], ["kb", "search", "x"],
                     ["roadmap", "show"]):
            with self.subTest(argv=argv):
                self.ok("owner", *argv)

    def test_the_owner_edits_only_proposed_goals_of_its_project(self):
        err = self.refuse("owner", "roadmap", "item", "update", "2",
                        "--title", "X")
        self.assertIn("only the user changes an approved goal", err)
        err = self.refuse(dict(ACTORS["owner"], PM_ROADMAP="other"),
                        "roadmap", "say", "hi")
        self.assertIn("is for project 'other'", err)
        # PM_ROADMAP alone, even without PM_AGENT, is the owner.
        self.refuse({hosts.ROADMAP_ENV: "demo"}, "roadmap", "approve", "1")
        self.assertEqual(hosts.detect(clean_env(ACTORS["owner"]))["role"],
                         "owner")

    def test_the_pm_plans_only_approved_goals(self):
        err = self.refuse("pm", "roadmap", "planned", "1", "--sprint", "S20")
        self.assertIn("roadmap item #1 is proposed, not approved", err)
        self.assertIn("doesn't propose goals", self.refuse(
            "pm", "roadmap", "item", "add", "Mine"))
        # With hosts on: the PM may; a session that isn't the PM may not.
        self.assertEqual(self.run_as("pm", "pm", "claim",
                                     hosts_on=True)[0], 0)
        self.assertIn("is for the PM", self.refuse(
            "other", "roadmap", "planned", "2", "--sprint", "S20",
            hosts_on=True))
        out = self.ok("pm", "roadmap", "planned", "2", "--sprint", "S20",
                      hosts_on=True)
        self.assertIn("planned as sprint S20", out)
        self.assertEqual([d["by"] for k, d in self.events()
                          if d.get("action") == "planned"], ["pm"])

    def test_the_store_checks_by_too(self):
        with self.assertRaises(rm.Refused):
            rm.approve(self.conn, "demo", [1], by=rm.OWNER)
        with self.assertRaises(rm.Refused):
            rm.add_item(self.conn, "demo", "x", by=rm.AGENT)
        with self.assertRaises(rm.Refused):
            rm.mark_planned(self.conn, "demo", 2, "S20", by=rm.OWNER)

    def test_owner_reads_are_these_commands(self):
        parser = cli.build_parser([], plugins=True)
        lines = (["status"], ["orient"], ["next"], ["log"],
                 ["project", "show"], ["project", "list"], ["task", "list"],
                 ["task", "show", "x"], ["sprint", "list"],
                 ["sprint", "show", "S"], ["milestone", "list"],
                 ["milestone", "show", "x"], ["kb", "list"],
                 ["kb", "show", "x"], ["kb", "search", "x"], ["kb", "brief"],
                 ["pm", "status"], ["skill", "list"], ["skill", "show", "x"],
                 ["skill", "history"], ["skill", "result", "1"],
                 ["skill", "schedule", "show", "x"],
                 ["skill", "schedule", "history", "x"],
                 ["skill", "schedule", "status"], ["source", "list"],
                 ["source", "status", "x"], ["source", "show", "x"])
        found = {pm_gate.handler_name(parser.parse_args(a).func)
                 for a in lines}
        self.assertEqual(found, set(pm_gate.OWNER_READS))


# ---------------------------------------------------------------- masking

class Masking(Base):
    def test_a_planted_secret_is_masked_everywhere(self):
        s = {k: SECRET % n for n, k in enumerate(
            ("vision", "say", "owner", "ask", "add", "goal", "why",
             "update", "answer"))}
        # pm run by an agent, or with no terminal: masked.
        self.ok("user", "roadmap", "vision", "Vision " + s["vision"])
        self.ok("user", "roadmap", "say", "Say " + s["say"])
        self.ok("owner", "roadmap", "say", "Owner " + s["owner"])
        q = json.loads(json.dumps(QUESTIONS))
        q["questions"][0]["question"] = "Which? " + s["ask"]
        self.ok("owner", "roadmap", "ask", "--data", json.dumps(q))
        self.ok("user", "roadmap", "answer", "--data", json.dumps(
            {"answers": [{"selected": [], "other": "O " + s["answer"]}]}))
        self.ok("owner", "roadmap", "item", "add", "T " + s["add"],
                "--goal", "G " + s["goal"], "--rationale", "R " + s["why"])
        self.ok("user", "roadmap", "item", "update", "1", "--goal",
                "U " + s["update"])
        marks = ["PLANT%dX" % n for n in range(len(s))]
        outputs = {
            "show": self.ok("user", "roadmap", "show"),
            "show --json": self.ok("user", "--json", "roadmap", "show"),
            "log": self.ok("user", "--json", "log", "--limit", "100"),
            "db": "\n".join(str(tuple(r)) for t in (
                "roadmaps", "roadmap_messages", "roadmap_items", "events")
                for r in self.conn.execute("SELECT * FROM %s" % t)),
        }
        for where, text in outputs.items():
            for m in marks:
                self.assertNotIn(m, text, where)
        self.assertIn("[masked]", outputs["show"])
        v = rm.view(self.conn, "demo")
        self.assertIn("[masked]", v["vision"])
        self.assertIn("[masked]", v["items"][0]["title"])
        self.assertIn("[masked]", v["messages"][2]["data"]["questions"][0]
                      ["question"])


class Api(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.add_sprint(conn, "alpha", "S20", goal="x")
        conn.close()

    def test_every_route(self):
        v = self.get("/api/roadmap/alpha")
        self.assertEqual((v["project"], v["items"]), ("alpha", []))
        v = self.request("PUT", "/api/roadmap/alpha/vision",
                         body={"vision": "Offline"})
        self.assertEqual(v[0].status, 200, v[1])
        self.assertEqual(json.loads(v[1])["vision"], "Offline")
        d = self.post("/api/roadmap/alpha/messages", {"body": "hi"}, 201)
        self.assertEqual((d["message"]["author"], d["message"]["kind"]),
                         ("you", "text"))
        rm.ask(self._conn(), "alpha", QUESTIONS)
        d = self.post("/api/roadmap/alpha/answers",
                      {"answers": [{"selected": ["Phone"], "other": ""}]},
                      201)
        self.assertEqual(d["message"]["kind"], "answers")
        d = self.post("/api/roadmap/alpha/items",
                      {"title": "A", "goal": "g", "rationale": "r"}, 201)
        self.assertEqual((d["item"]["id"], d["item"]["proposed_by"]),
                         (1, "you"))
        self.post("/api/roadmap/alpha/items", {"title": "B", "at": 1}, 201)
        d = self.post("/api/roadmap/alpha/items/1", {"title": "A2"})
        self.assertEqual((d["item"]["title"], d["item"]["edited_by"]),
                         ("A2", "you"))
        d = self.post("/api/roadmap/alpha/items/1/move", {"by": -1})
        self.assertEqual(d["item"]["position"], 1)
        d = self.post("/api/roadmap/alpha/approve", {"ids": [1, 2]})
        self.assertEqual([i["state"] for i in d["items"]],
                         ["approved", "approved"])
        d = self.post("/api/roadmap/alpha/unapprove", {"ids": [2]})
        self.assertEqual(d["roadmap"]["counts"]["approved"], 1)
        resp, data = self.request("DELETE", "/api/roadmap/alpha/items/2")
        self.assertEqual(resp.status, 200, data)
        self.assertEqual(json.loads(data)["item"]["state"], "removed")
        d = self.post("/api/roadmap/alpha/items/2/restore", {})
        self.assertEqual(d["item"]["state"], "proposed")
        kinds = [e["kind"] for e in self.get(
            "/api/events?project=alpha&limit=100")["events"]]
        self.assertEqual(kinds.count("roadmap_item"), 9)
        self.assertIn("roadmap_vision", kinds)
        self.assertEqual(kinds.count("roadmap_message"), 3)

    def bad(self, method, path, body, status=400):
        resp, data = self.request(method, path, body=body)
        self.assertEqual(resp.status, status, data)
        out = json.loads(data)
        self.assertIsInstance(out["error"], str)
        return out["error"]

    def _conn(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        return conn

    def test_errors(self):
        self.error("GET", "/api/roadmap/nope", 404)
        self.assertIn("no roadmap item #9", self.error(
            "POST", "/api/roadmap/alpha/approve", 404, body={"ids": [9]}))
        resp, data = self.request("POST", "/api/roadmap/alpha/approve",
                                  body={"ids": "1"})
        self.assertEqual((resp.status, json.loads(data)["field"]),
                         (400, "ids"))
        self.bad("POST", "/api/roadmap/alpha/items",
                 {"title": ""})
        self.bad("POST", "/api/roadmap/alpha/items",
                 {"title": "x", "state": "approved"})
        self.bad("POST", "/api/roadmap/alpha/messages", {})
        self.assertIn("no questions", self.bad(
            "POST", "/api/roadmap/alpha/answers", {"answers": []}))
        self.post("/api/roadmap/alpha/items", {"title": "A"}, 201)
        self.bad("POST", "/api/roadmap/alpha/items/1/move",
                 {"to": 1, "by": 1})
        self.bad("POST", "/api/roadmap/alpha/items/1/move",
                 {"by": 2})
        self.bad("POST", "/api/roadmap/alpha/items/1", {})
        # The page token is required for every write.
        self.error("POST", "/api/roadmap/alpha/items", 403,
                   body={"title": "B"}, headers={"X-PM-Token": None})
        self.assertEqual(len(self.get("/api/roadmap/alpha")["items"]), 1)

    def test_board_text_is_stored_as_typed_and_events_are_masked(self):
        secret = SECRET % 7
        self.post("/api/roadmap/alpha/items", {"title": "T " + secret}, 201)
        self.assertIn(secret, self.get("/api/roadmap/alpha")["items"][0]
                      ["title"])
        events = json.dumps(self.get("/api/events?project=alpha")["events"])
        self.assertNotIn("PLANT7X", events)
        self.assertIn("[masked]", events)


if __name__ == "__main__":
    unittest.main()
