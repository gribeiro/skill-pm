"""Milestones (sprint-milestones): the v11 migration, pmtool/milestones.py
(validation, one event per write, progress maths with the pm stats rule for
duplicates), ``pm milestone`` and the wrapped sprint/status commands, the
/api/milestones routes, project rename and secret masking coverage, and the
board's static wiring (milestones.js, settings-milestones.js, the Sprint
picker's second line)."""

import json
import pathlib
import sqlite3
import tempfile
import unittest
from datetime import date
from unittest import mock

from pmtool import (db, milestones as ms, project_rename, relations,
                    text_mask)
from pmtool import doctor_cli
from tests import board_files
from tests import migration_rows
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase
from tests.test_text_mask import planted

TODAY = date(2026, 11, 27)


def v11_index():
    for i, step in enumerate(db.MIGRATIONS):
        sql = step if isinstance(step, str) else step[0]
        if "CREATE TABLE milestones" in sql:
            return i
    raise AssertionError("no v11 migration")


def events(conn, kind):
    return [json.loads(r[0]) for r in conn.execute(
        "SELECT data FROM events WHERE kind = ? ORDER BY id", (kind,))]


def count_events(conn):
    return conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]


# ---------------------------------------------------------------- migration

class TestMigrationV11(unittest.TestCase):
    def test_is_v11_and_additive(self):
        idx = v11_index()
        self.assertEqual(idx, 10)
        sql = db.MIGRATIONS[idx]
        self.assertIsInstance(sql, str)
        self.assertNotRegex(sql, r"(?i)\b(DROP|DELETE FROM|UPDATE \w+ SET)\b")
        self.assertIn("ALTER TABLE sprints ADD COLUMN milestone_id INTEGER",
                      sql)
        self.assertIn("ON DELETE SET NULL", sql)

    def test_v10_db_with_data_upgrades_and_a_second_connect_is_a_no_op(self):
        idx = v11_index()
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "v10.db"
            old = sqlite3.connect(str(path))
            old.row_factory = sqlite3.Row
            old.execute("PRAGMA foreign_keys = ON")
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:idx]):
                self.assertEqual(db.migrate(old), 10)
                db.upsert_project(old, "legacy", goal="g")
                db.add_sprint(old, "legacy", "S1", goal="first")
                db.add_sprint(old, "legacy", "S2")
                db.start_sprint(old, "legacy", "S1")
                for i in range(5):
                    db.add_task(old, "legacy", "t%d" % i, "T%d" % i,
                                sprint="S1")
                db.update_task(old, "legacy", "t0", status="done")
            before_tasks = migration_rows.take(old, "tasks", order="id")
            before_sprints = migration_rows.take(old, "sprints", order="id")
            n_events = count_events(old)
            old.close()

            conn = db.connect(path)
            try:
                self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
                self.assertEqual(migration_rows.now(conn, before_tasks),
                                 before_tasks.rows)
                self.assertIn("milestone_id",
                              migration_rows.added(conn, before_sprints))
                self.assertEqual([r[0] for r in conn.execute(
                    "SELECT milestone_id FROM sprints ORDER BY id")],
                    [None, None])
                self.assertEqual(migration_rows.now(conn, before_sprints),
                                 before_sprints.rows)
                self.assertEqual(count_events(conn), n_events)
                self.assertEqual(conn.execute("PRAGMA integrity_check")
                                 .fetchone()[0], "ok")
                self.assertEqual(conn.execute(
                    "PRAGMA foreign_key_check").fetchall(), [])
                cols = [r[1] for r in conn.execute(
                    "PRAGMA table_info(milestones)")]
                self.assertEqual(cols, ["id", "project", "name", "goal",
                                        "target", "status", "position",
                                        "created", "updated", "closed"])
                ms.add_milestone(conn, "legacy", "Launch")
                ms.set_sprint_milestone(conn, "legacy", "S1", "Launch")
            finally:
                conn.close()
            conn = db.connect(path)  # second connect: no-op
            try:
                self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
                p = ms.progress(conn, "legacy", "Launch")
                self.assertEqual(p["tasks"], {"done": 1, "total": 5,
                                              "duplicates": 0})
            finally:
                conn.close()


# ---------------------------------------------------------------- storage

class Case(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p")
        db.upsert_project(self.conn, "q")
        for s in ("S1", "S2", "S3", "S4"):
            db.add_sprint(self.conn, "p", s)


class TestWrites(Case):
    def test_add_validates_and_logs_one_event(self):
        n = count_events(self.conn)
        m = ms.add_milestone(self.conn, "p", "  Launch   v1 ", goal=" Ship ",
                             target="2026-12-15")
        self.assertEqual((m["name"], m["goal"], m["target"], m["status"],
                          m["position"]), ("Launch v1", "Ship", "2026-12-15",
                                           "open", 1))
        self.assertEqual(count_events(self.conn), n + 1)
        self.assertEqual(events(self.conn, "milestone_add"),
                         [{"milestone": "Launch v1", "goal": "Ship",
                           "target": "2026-12-15"}])
        self.assertEqual(ms.add_milestone(self.conn, "p", "B")["position"], 2)
        for bad, msg in (("", "empty"), ("-", "reserved"), ("All", "reserved"),
                         ("!!", "letter or digit"), ("x" * 81, "longer"),
                         ("launch v1", "already exists|clashes"),
                         ("Launch-v1", "clashes")):
            with self.subTest(name=bad):
                with self.assertRaisesRegex(ValueError, msg):
                    ms.add_milestone(self.conn, "p", bad)
        for bad in ("2026-13-01", "tomorrow", "2026-1-5", "2026-02-30"):
            with self.subTest(target=bad):
                with self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
                    ms.add_milestone(self.conn, "p", "T " + bad, target=bad)
        with self.assertRaisesRegex(ValueError, "unknown project"):
            ms.add_milestone(self.conn, "nope", "X")
        # Same name in another project is fine.
        ms.add_milestone(self.conn, "q", "Launch v1")
        self.assertEqual(count_events(self.conn), n + 3)

    def test_agent_text_is_masked_user_text_is_kept(self):
        secret, mark = planted(1)
        a = ms.add_milestone(self.conn, "p", "Agent", goal="key " + secret)
        self.assertNotIn(mark, a["goal"])
        self.assertIn(text_mask.MASK, a["goal"])
        u = ms.add_milestone(self.conn, "p", "User", goal="key " + secret,
                             writer=text_mask.USER)
        self.assertIn(mark, u["goal"])
        # Event data is masked for both.
        self.assertNotIn(mark, json.dumps(events(self.conn, "milestone_add")))
        out = ms.update_milestone(self.conn, "p", "User", goal="again "
                                  + secret)
        self.assertNotIn(mark, out["goal"])

    def test_update_writes_only_changes(self):
        ms.add_milestone(self.conn, "p", "A", target="2026-12-01")
        ms.add_milestone(self.conn, "p", "B")
        n = count_events(self.conn)
        same = ms.update_milestone(self.conn, "p", "A", new_name="A",
                                   target="2026-12-01")
        self.assertEqual(same["changed"], [])
        self.assertEqual(count_events(self.conn), n)
        out = ms.update_milestone(self.conn, "p", "a", new_name="Alpha",
                                  target="")
        self.assertEqual((out["name"], out["target"], out["changed"]),
                         ("Alpha", None, ["name", "target"]))
        self.assertEqual(events(self.conn, "milestone_update")[-1],
                         {"milestone": "Alpha", "from": "A", "target": None,
                          "changed": ["name", "target"]})
        with self.assertRaisesRegex(ValueError, "already exists"):
            ms.update_milestone(self.conn, "p", "Alpha", new_name="B")
        with self.assertRaises(KeyError):
            ms.update_milestone(self.conn, "p", "Nope", goal="x")
        self.assertEqual(count_events(self.conn), n + 1)

    def test_sprints_join_close_reopen_remove(self):
        ms.add_milestone(self.conn, "p", "M")
        s = ms.set_sprint_milestone(self.conn, "p", "S1", "m")
        self.assertIsNotNone(s["milestone_id"])
        ms.set_sprint_milestone(self.conn, "p", "S2", "M")
        n = count_events(self.conn)
        ms.set_sprint_milestone(self.conn, "p", "S2", "M")  # no change
        self.assertEqual(count_events(self.conn), n)
        with self.assertRaises(KeyError):
            ms.set_sprint_milestone(self.conn, "p", "S3", "Nope")
        with self.assertRaises(KeyError):
            ms.set_sprint_milestone(self.conn, "p", "Nope", "M")
        # Closing with open sprints is refused, unless forced.
        with self.assertRaisesRegex(ValueError, r"2 open sprints \(S1, S2\)"):
            ms.close_milestone(self.conn, "p", "M")
        db.start_sprint(self.conn, "p", "S1")
        db.close_sprint(self.conn, "p", "S1")
        with self.assertRaisesRegex(ValueError, r"1 open sprint \(S2\)"):
            ms.close_milestone(self.conn, "p", "M")
        m = ms.close_milestone(self.conn, "p", "M", force=True)
        self.assertEqual(m["status"], "closed")
        self.assertIsNotNone(m["closed"])
        self.assertEqual(events(self.conn, "milestone_close")[-1],
                         {"milestone": "M", "forced": True,
                          "open_sprints": ["S2"]})
        with self.assertRaisesRegex(ValueError, "already closed"):
            ms.close_milestone(self.conn, "p", "M")
        with self.assertRaisesRegex(ValueError, "closed; reopen"):
            ms.set_sprint_milestone(self.conn, "p", "S3", "M")
        ms.set_sprint_milestone(self.conn, "p", "S2", None)  # leaving is ok
        m = ms.reopen_milestone(self.conn, "p", "M")
        self.assertEqual((m["status"], m["closed"]), ("open", None))
        with self.assertRaisesRegex(ValueError, "already open"):
            ms.reopen_milestone(self.conn, "p", "M")
        ms.set_sprint_milestone(self.conn, "p", "S3", "M")
        out = ms.remove_milestone(self.conn, "p", "M")
        self.assertEqual(out["sprints"], ["S1", "S3"])
        self.assertEqual([s["milestone_id"] for s in
                          db.list_sprints(self.conn, "p")], [None] * 4)
        self.assertIsNone(ms.get_milestone(self.conn, "p", "M"))
        self.assertEqual(events(self.conn, "sprint_milestone")[0],
                         {"sprint": "S1", "milestone": "M", "from": None})

    def test_deleting_the_project_cascades(self):
        ms.add_milestone(self.conn, "p", "M")
        ms.set_sprint_milestone(self.conn, "p", "S1", "M")
        with self.conn:
            self.conn.execute("DELETE FROM projects WHERE name = 'p'")
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM milestones").fetchone()[0], 0)


class TestProgress(Case):
    def test_tasks_and_sprints_counted_as_pm_stats_does(self):
        ms.add_milestone(self.conn, "p", "M", target="2026-12-15")
        ms.add_milestone(self.conn, "p", "Empty", target="2026-11-20")
        for s in ("S1", "S2", "S3"):
            ms.set_sprint_milestone(self.conn, "p", s, "M")
        db.start_sprint(self.conn, "p", "S1")
        for i, (sprint, status) in enumerate([
                ("S1", "done"), ("S1", "done"), ("S1", "backlog"),
                ("S2", "in_progress"), ("S2", "done"), ("S3", "backlog"),
                ("S4", "done"), (None, "done")]):
            db.add_task(self.conn, "p", "t%d" % i, "T", sprint=sprint)
            db.update_task(self.conn, "p", "t%d" % i, status=status)
        # A duplicate: neither delivered nor in scope (pm stats' rule).
        db.add_task(self.conn, "p", "dup", "Dup", sprint="S2")
        relations.relate(self.conn, "p", "dup", "duplicate", "t3")
        # Closing S1 carries t2 to S2: it counts once, where it is now.
        db.close_sprint(self.conn, "p", "S1")
        p = ms.progress(self.conn, "p", "M", today=TODAY)
        self.assertEqual(p["tasks"], {"done": 3, "total": 6, "duplicates": 1})
        self.assertEqual(p["ratio"], 0.5)
        self.assertEqual(p["sprint_counts"], {"closed": 1, "total": 3})
        self.assertEqual(p["sprints"], [
            {"name": "S1", "status": "closed", "done": 2, "total": 2},
            {"name": "S2", "status": "planned", "done": 1, "total": 3},
            {"name": "S3", "status": "planned", "done": 0, "total": 1}])
        self.assertEqual((p["days_left"], p["overdue"]), (18, False))
        self.assertEqual(ms.summary(p),
                         "M (open): 1 of 3 sprints closed, 3 of 6 tasks done "
                         "(50%); target 2026-12-15, in 18 days")
        e = ms.progress(self.conn, "p", "Empty", today=TODAY)
        self.assertEqual((e["ratio"], e["days_left"], e["overdue"]),
                         (None, -7, True))
        self.assertEqual(ms.summary(e), "Empty (open): 0 of 0 sprints "
                         "closed, 0 of 0 tasks done; target 2026-11-20, 7 "
                         "days overdue")
        # The pm stats totals over the same sprints agree.
        from pmtool import stats
        st = stats.stats(self.conn, "p", "*")
        mine = [g for g in st["sprints"] if g["name"] in ("S1", "S2", "S3")]
        self.assertEqual((sum(g["done"] for g in mine),
                          sum(g["total"] for g in mine)), (3, 6))
        # A closed milestone is never overdue; the list is open first.
        ms.close_milestone(self.conn, "p", "Empty")
        self.assertFalse(ms.progress(self.conn, "p", "Empty",
                                     today=TODAY)["overdue"])
        ms.add_milestone(self.conn, "p", "Later")
        self.assertEqual([x["name"] for x in ms.progress(self.conn, "p")],
                         ["M", "Later", "Empty"])
        self.assertEqual(ms.progress(self.conn, "q"), [])
        self.assertEqual(ms.progress_of_sprint(self.conn, "p", "S2")["name"],
                         "M")
        self.assertIsNone(ms.progress_of_sprint(self.conn, "p", "S4"))

    def test_target_words(self):
        base = {"target": "2026-12-01", "status": "open"}
        for days, want in ((0, ", due today"), (1, ", in 1 day"),
                           (-1, ", 1 day overdue"), (None, "")):
            with self.subTest(days=days):
                self.assertEqual(ms.target_text(dict(base, days_left=days)),
                                 "target 2026-12-01" + want)
        self.assertEqual(ms.target_text({"target": None}), "")


# ---------------------------------------------------------------- CLI

class TestCLI(CLITestCase):
    def test_commands(self):
        G = ("-p", "demo")
        self.ok(*G, "milestone", "add", "Launch", "--goal", "Ship it",
                "--target", "2099-01-01")
        out = self.ok(*G, "sprint", "add", "S1", "--milestone", "launch")
        self.assertIn("added sprint S1 (planned) in milestone Launch", out)
        self.ok(*G, "sprint", "add", "S2", "--milestone", "Launch")
        self.ok(*G, "sprint", "add", "S3")
        self.ok(*G, "sprint", "start", "S1")
        self.ok(*G, "task", "add", "a", "A")
        self.ok(*G, "task", "add", "b", "B")
        self.ok(*G, "task", "move", "a", "done")
        out = self.ok(*G, "status")
        lines = out.splitlines()
        self.assertEqual(lines[0], "S1 (active)")
        self.assertRegex(lines[1], r"^Milestone Launch \(open\): 0 of 2 "
                         r"sprints closed, 1 of 2 tasks done \(50%\); target "
                         r"2099-01-01, in \d+ days$")
        data = self.j(*G, "status")
        self.assertEqual((data["milestone"]["name"],
                          data["milestone"]["tasks"]),
                         ("Launch", {"done": 1, "total": 2, "duplicates": 0}))
        self.assertIsNone(self.j(*G, "status", "--sprint", "S3")["milestone"])
        # --sprint all: the active sprint's milestone.
        self.assertEqual(self.j(*G, "status", "--sprint", "all")
                         ["milestone"]["name"], "Launch")
        out = self.ok(*G, "sprint", "list")
        self.assertEqual(out.splitlines()[1:], [
            "  S1 (active)  2 task(s), 1 done",
            "  S2 (planned)  0 task(s), 0 done",
            "No milestone:",
            "  S3 (planned)  0 task(s), 0 done"])
        self.assertTrue(out.startswith("Milestone Launch (open): 0 of 2"))
        data = self.j(*G, "sprint", "list")
        self.assertEqual([(s["name"], s["milestone"]) for s in
                          data["sprints"]],
                         [("S1", "Launch"), ("S2", "Launch"), ("S3", None)])
        self.assertEqual([m["name"] for m in data["milestones"]], ["Launch"])
        self.assertIn("  milestone: Launch (open)",
                      self.ok(*G, "sprint", "show", "S1"))
        self.assertIsNone(self.j(*G, "sprint", "show", "S3")["milestone"])
        out = self.ok(*G, "milestone", "show", "Launch")
        self.assertIn("  goal: Ship it", out)
        self.assertIn("  S1 (active): 1 of 2 done", out)
        _, err = self.pm_fail(*G, "milestone", "close", "Launch")
        self.assertIn("still has 2 open sprints (S1, S2)", err)
        self.ok(*G, "milestone", "update", "Launch", "--name", "Launch 1",
                "--target", "-")
        self.assertIsNone(self.j(*G, "milestone", "show", "Launch 1")
                          ["target"])
        _, err = self.pm_fail(*G, "milestone", "update", "Launch 1")
        self.assertIn("nothing to change", err)
        self.assertIn("S3 is in milestone Launch 1",
                      self.ok(*G, "sprint", "set", "S3", "--milestone",
                              "Launch 1"))
        self.assertIn("S3 is in no milestone",
                      self.ok(*G, "sprint", "set", "S3", "--milestone", "-"))
        out = self.ok(*G, "milestone", "close", "Launch 1", "--force")
        self.assertTrue(out.startswith("closed milestone Launch 1 (closed)"))
        _, err = self.pm_fail(*G, "sprint", "add", "S9", "--milestone",
                              "Launch 1")
        self.assertIn("is closed; reopen it first", err)
        _, err = self.pm_fail(*G, "sprint", "add", "S9", "--milestone", "No")
        self.assertIn("no milestone 'No'", err)
        self.assertNotIn("S9", [s["name"] for s in
                                self.j(*G, "sprint", "list")["sprints"]])
        self.ok(*G, "milestone", "reopen", "Launch 1")
        self.assertEqual([m["status"] for m in self.j(
            *G, "milestone", "list", "--open")["milestones"]], ["open"])
        out = self.ok(*G, "milestone", "remove", "Launch 1")
        self.assertEqual(out.strip(), "removed milestone Launch 1; S1, S2 now "
                         "in no milestone")
        self.assertEqual(self.ok(*G, "milestone", "list").strip(),
                         "no milestones")
        # No milestones: pm sprint list is as before.
        self.assertTrue(self.ok(*G, "sprint", "list").startswith(
            "S1 (active)  2 task(s), 1 done"))
        _, err = self.pm_fail(*G, "milestone", "add", "X", "--target",
                              "soon")
        self.assertIn("YYYY-MM-DD", err)

    def test_status_all_and_squads_are_untouched(self):
        self.ok("-p", "demo", "milestone", "add", "M")
        self.assertNotIn("milestone", self.j("status", "--all"))


# ---------------------------------------------------------------- API

class TestAPI(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        self.addCleanup(conn.close)
        db.upsert_project(conn, "alpha")
        db.add_sprint(conn, "alpha", "S1")
        db.add_sprint(conn, "alpha", "S2")
        db.start_sprint(conn, "alpha", "S1")
        db.add_task(conn, "alpha", "a", "A", sprint="S1")
        db.update_task(conn, "alpha", "a", status="done")
        db.add_task(conn, "alpha", "b", "B", sprint="S1")
        self.conn = conn

    def test_list_add_update_close_reopen(self):
        self.assertEqual(self.get("/api/milestones/alpha"),
                         {"project": "alpha", "milestones": []})
        secret, mark = planted(2)
        m = self.post("/api/milestones/alpha", {
            "name": "Launch", "target": "2026-12-15",
            "goal": "as typed " + secret}, 201)
        self.assertIn(mark, m["goal"])  # the user's text, stored as typed
        self.assertEqual((m["status"], m["tasks"], m["sprint_counts"]),
                         ("open", {"done": 0, "total": 0, "duplicates": 0},
                          {"closed": 0, "total": 0}))
        ms.set_sprint_milestone(self.conn, "alpha", "S1", "Launch")
        ms.set_sprint_milestone(self.conn, "alpha", "S2", "Launch")
        rows = self.get("/api/milestones/alpha")["milestones"]
        self.assertEqual(rows[0]["tasks"], {"done": 1, "total": 2,
                                            "duplicates": 0})
        self.assertEqual([s["name"] for s in rows[0]["sprints"]],
                         ["S1", "S2"])
        # /api/sprints carries the column.
        sp = self.get("/api/sprints?project=alpha")["sprints"]
        self.assertEqual({s["milestone_id"] for s in sp}, {m["id"]})
        base = "/api/milestones/alpha/%d" % m["id"]
        out = self.post(base, {"name": "Launch 1", "target": ""})
        self.assertEqual((out["name"], out["target"], out["changed"]),
                         ("Launch 1", None, ["name", "target"]))
        self.assertEqual(self.post(base, {"name": "Launch 1"})["changed"], [])
        msg = self.post(base + "/close", {}, 409)
        self.assertIn("2 open sprints: S1, S2", msg["error"])
        out = self.post(base + "/close", {"force": True})
        self.assertEqual(out["status"], "closed")
        self.assertEqual(self.post(base + "/close", {}, 400)["error"],
                         "milestone 'Launch 1' is already closed")
        self.assertEqual(self.post(base + "/reopen", {})["status"], "open")

    def test_errors(self):
        p = "/api/milestones/alpha"
        self.assertEqual(self.post(p, {"name": " "}, 400)["field"], "name")
        self.assertEqual(self.post(p, {"name": "X", "target": "soon"},
                                   400)["field"], "target")
        self.assertEqual(self.post(p, {"name": "X", "goal": "g" * 5000},
                                   400)["field"], "goal")
        self.assertEqual(self.post(p, {"name": 3}, 400)["field"], "name")
        self.assertIn("unknown field", self.post(p, {"name": "X", "sprint":
                                                      "S1"}, 400)["error"])
        self.post(p, {"name": "X"}, 201)
        err = self.post(p, {"name": "x"}, 400)
        self.assertEqual(err["field"], "name")
        self.post(p + "/999", {"name": "Y"}, 404)
        self.post(p + "/abc/close", {}, 404)
        self.get("/api/milestones/nope", 404)
        mid = self.get(p)["milestones"][0]["id"]
        self.post("%s/%d" % (p, mid), {}, 400)
        self.post("%s/%d/close" % (p, mid), {"force": "yes"}, 400)

    def test_writes_have_the_origin_guard(self):
        resp, _ = self.request("POST", "/api/milestones/alpha",
                               body={"name": "Evil"},
                               headers={"Origin": "http://evil.example"})
        self.assertEqual(resp.status, 403)
        self.assertEqual(ms.list_milestones(self.conn, "alpha"), [])


# ---------------------------------------------------------------- coverage

class TestRenameAndMasking(CLITestCase):
    def test_project_rename_carries_milestones(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        schema = project_rename.schema_plan(conn)  # raises on unknowns
        self.assertEqual(schema["milestones"], {"project": project_rename.PROJECT})
        self.assertEqual(schema["sprints"]["milestone_id"], project_rename.KEEP)
        db.upsert_project(conn, "demo")
        db.add_sprint(conn, "demo", "S1")
        ms.add_milestone(conn, "demo", "Launch")
        ms.set_sprint_milestone(conn, "demo", "S1", "Launch")
        self.ok("project", "rename", "demo", "svc", "--db-only")
        p = ms.progress(conn, "svc", "Launch")
        self.assertEqual([s["name"] for s in p["sprints"]], ["S1"])
        self.assertEqual(ms.list_milestones(conn, "demo"), [])

    def test_registry_and_doctor(self):
        for fn in ("add_milestone", "update_milestone", "close_milestone",
                   "reopen_milestone", "remove_milestone",
                   "set_sprint_milestone"):
            self.assertIn("pmtool.milestones." + fn, text_mask.WRITERS)
        texts = {t: x for t, x, _, _ in doctor_cli.TABLES}
        self.assertEqual(texts["milestones"], ("name", "goal"))
        conn = db.connect()
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo")
        secret, mark = planted(3)
        ms.add_milestone(conn, "demo", "M", goal="k\n" + secret,
                         writer=text_mask.USER)
        found = [f for f in doctor_cli.scan(conn) if f["table"] ==
                 "milestones"]
        self.assertEqual([(f["column"], f["project"]) for f in found],
                         [("goal", "demo")])


# ---------------------------------------------------------------- board

class TestBoardWiring(unittest.TestCase):
    def test_features_and_files(self):
        feats = board_files.features()
        self.assertEqual(feats["milestones"][:2], ("milestones.js", 550))
        self.assertEqual(feats["settings-milestones"][:2],
                         ("settings-milestones.js", 551))
        for hook in ("bind: bind", "onEvents: onEvents", "render: render"):
            self.assertIn(hook, feats["milestones"][2])
        for name in ("milestones.js", "settings-milestones.js"):
            src = board_files.read(name)
            self.assertTrue(src.startswith("// PM local board: "))
            self.assertLessEqual(len(src.splitlines()), 400)
        self.assertIn("css/550-milestones.css", board_files.page())

    def test_strip_picker_and_settings(self):
        js = board_files.read("milestones.js")
        self.assertIn('"/api/milestones/" + enc(project)', js)
        self.assertIn('goal.before(line)', js)  # above the goal
        self.assertIn('setAttribute("role", "progressbar")', js)
        self.assertIn('"aria-valuetext"', js)
        for kind in ("milestone_add", "milestone_update", "milestone_close",
                     "milestone_reopen", "milestone_remove",
                     "sprint_milestone"):
            self.assertRegex(js, r'eventKind\("%s", \{ board: false, '
                             r'sentence: ' % kind)
        self.assertIn("Overdue: target was ", js)
        picker = board_files.read("sprint-picker.js")
        self.assertIn("export function sprintMilestone(fn)", picker)
        # Grouped by milestone (board-fixes-s12), not a second line.
        self.assertIn("export function groupByMilestone(rows)", picker)
        self.assertIn("arrange: groupByMilestone", picker)
        combo = board_files.read("combobox.js")
        self.assertIn("return o.arrange ? o.arrange(rows) : rows;", combo)
        st = board_files.read("settings-milestones.js")
        self.assertRegex(st, r'settingsSection\(\{ id: "milestones", title: '
                         r'"Milestones", order: 15')
        self.assertIn('"/close", { force: force }', st)
        # The header is not touched by this feature.
        css = board_files.read("css/550-milestones.css")
        self.assertNotIn("header", css)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
        self.assertIn("/* contrast: blocked on error-soft text: the Overdue "
                      "badge */", css)

    def test_words_in_node(self):
        import os
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        core = ('export function feature() {}\nexport function eventKind() {}\n'
                'export function eventKindSpec() { return null; }\n'
                'export var $ = () => null, SPRINT_PREFIX = "s:", state = {}, api = null, enc = encodeURIComponent;\n'
                'export function el() { return {}; }\n')
        picker = 'export var pickers = {};\nexport function sprintMilestone() {}\n'
        run = r'''
const M = await import("./milestones.js");
const m = (o) => Object.assign({ name: "L", status: "open", tasks: { done: 31, total: 58 },
                                 sprint_counts: { closed: 2, total: 4 } }, o);
console.log(JSON.stringify([
  M.progressText(m({})), M.percent(m({})), M.percent(m({ tasks: { done: 0, total: 0 } })),
  M.progressText(m({ tasks: { done: 1, total: 1 }, sprint_counts: { closed: 0, total: 1 } })),
  M.targetWords(m({ target: "2026-12-15", days_left: 18 })).text.replace(/Target .*?,/, "Target D,"),
  M.targetWords(m({ target: "2026-11-20", days_left: -7 })),
  M.targetWords(m({ target: "2026-11-27", days_left: 0 })).text.endsWith(", today"),
  M.targetWords(m({ target: "2026-11-20", days_left: -7, status: "closed" })).overdue,
  M.targetWords(m({ target: null }))]));
'''
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        src = board_files.read("milestones.js").replace(
            'from "/core.js"', 'from "./core.js"').replace(
            'from "/sprint-picker.js"', 'from "./sprint-picker.js"').replace(
            'from "/meta-line.js"', 'from "./meta-line.js"')
        meta = board_files.read("meta-line.js").replace('from "/core.js"', 'from "./core.js"')
        for name, text in (("milestones.js", src), ("core.js", core), ("meta-line.js", meta),
                           ("sprint-picker.js", picker), ("run.mjs", run),
                           ("package.json", '{"type": "module"}')):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([node, os.path.join(tmp, "run.mjs")],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out[0], "2 of 4 sprints closed, 31 of 58 tasks done")
        self.assertEqual(out[1:3], ["53%", ""])
        self.assertEqual(out[3], "0 of 1 sprint closed, 1 of 1 task done")
        self.assertEqual(out[4], "Target D, in 18 days")
        self.assertTrue(out[5]["overdue"])
        self.assertRegex(out[5]["text"], r"^Overdue: target was .+, 7 days ago$")
        self.assertEqual(out[6:], [True, False, None])


if __name__ == "__main__":
    unittest.main()
