import json
import os
import pathlib
import sqlite3
import tempfile
import unittest

from pmtool import board, db
from tests.test_board import BoardTestCase, tdoc
from tests.test_db import DBTestCase

TS = "2024-01-01T00:00:00Z"


def make_v2_db(path):
    """A v2 DB seeded with tasks whose notes name sprints."""
    old = sqlite3.connect(str(path))
    old.executescript("BEGIN;\n" + db.MIGRATIONS[0] + db.MIGRATIONS[1]
                      + "\nPRAGMA user_version = 2;\nCOMMIT;")
    for proj in ("legacy", "other"):
        old.execute("INSERT INTO projects (name, updated) VALUES (?, ?)",
                    (proj, TS))
    rows = [
        ("legacy", "a", "done", "Sprint 1: Core API"),
        ("legacy", "b", "done", "Sprint 1: Core API\nmerged"),
        ("legacy", "c", "done", "Sprint 2: Polish"),
        ("legacy", "d", "backlog", "Sprint 2: Polish the UI"),
        ("legacy", "e", "backlog", "Sprint 3: Docs"),
        ("legacy", "f", "backlog", "no sprint here"),
        ("legacy", "g", "backlog", "see Sprint 4: not at start"),
        ("other", "x", "done", "Sprint 1: Only"),
    ]
    for proj, slug, status, notes in rows:
        old.execute(
            "INSERT INTO tasks (id, project, slug, title, status, notes,"
            " created, updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("%s--%s" % (proj, slug), proj, slug, slug.upper(), status,
             notes, TS, TS))
    old.commit()
    old.close()


class TestMigrationV3(unittest.TestCase):
    def test_v2_db_backfills_sprints(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "v2.db"
            make_v2_db(path)
            conn = db.connect(path)
            try:
                self.assertEqual(
                    conn.execute("PRAGMA user_version").fetchone()[0],
                    len(db.MIGRATIONS))
                sprints = db.list_sprints(conn, "legacy")
                self.assertEqual(
                    [(s["name"], s["goal"], s["status"], s["position"])
                     for s in sprints],
                    [("Sprint 1", "Core API", "closed", 1),
                     ("Sprint 2", "Polish", "active", 2),
                     ("Sprint 3", "Docs", "planned", 3)])
                self.assertIsNotNone(sprints[0]["closed"])
                self.assertIsNotNone(sprints[1]["started"])
                self.assertIsNone(sprints[2]["started"])
                got = {t["slug"]: t["sprint"]
                       for t in db.list_tasks(conn, "legacy")}
                self.assertEqual(got, {"a": "Sprint 1", "b": "Sprint 1",
                                       "c": "Sprint 2", "d": "Sprint 2",
                                       "e": "Sprint 3", "f": None,
                                       "g": None})
                # Notes are left alone.
                self.assertEqual(db.get_task(conn, "legacy", "b")["notes"],
                                 "Sprint 1: Core API\nmerged")
                # A project whose only sprint is done has nothing active.
                self.assertEqual(
                    [(s["name"], s["status"])
                     for s in db.list_sprints(conn, "other")],
                    [("Sprint 1", "closed")])
                self.assertIsNone(db.active_sprint(conn, "other"))
                self.assertEqual(db.active_sprint(conn, "legacy")["name"],
                                 "Sprint 2")
                self.assertEqual([t["slug"] for t in
                                  db.ready_tasks(conn, "legacy")], ["d"])
                kinds = [e["kind"] for e in db.list_events(conn, "legacy")]
                self.assertEqual(kinds.count("sprint_add"), 3)
                self.assertEqual(kinds.count("sprint_start"), 1)
            finally:
                conn.close()
            # Reconnecting does not re-run the backfill.
            conn = db.connect(path)
            try:
                self.assertEqual(len(db.list_sprints(conn, "legacy")), 3)
            finally:
                conn.close()

    def test_fresh_db_has_sprints_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(pathlib.Path(tmp) / "n.db")
            try:
                cols = [r[1] for r in conn.execute("PRAGMA table_info(tasks)")]
                self.assertIn("sprint", cols)
                db.upsert_project(conn, "p")
                self.assertEqual(db.list_sprints(conn, "p"), [])
            finally:
                conn.close()


class TestSprintAPI(DBTestCase):
    def setUp(self):
        super().setUp()
        self.project("p")

    def test_add_get_list(self):
        s1 = db.add_sprint(self.conn, "p", "Sprint 1", goal="core")
        db.add_sprint(self.conn, "p", "Sprint 2")
        self.assertEqual((s1["status"], s1["position"], s1["goal"]),
                         ("planned", 1, "core"))
        self.assertEqual(s1["retro"], {})
        self.assertEqual([s["name"] for s in db.list_sprints(self.conn, "p")],
                         ["Sprint 1", "Sprint 2"])
        self.assertIsNone(db.get_sprint(self.conn, "p", "nope"))
        self.assertIsNone(db.active_sprint(self.conn, "p"))
        for bad in ("", "  ", "all", "*", "!!!"):
            with self.assertRaises(ValueError):
                db.add_sprint(self.conn, "p", bad)
        with self.assertRaises(ValueError):
            db.add_sprint(self.conn, "p", "Sprint 1")
        with self.assertRaises(ValueError):  # same doc-id slug
            db.add_sprint(self.conn, "p", "sprint-1")
        with self.assertRaises(ValueError):
            db.add_sprint(self.conn, "ghost", "S")

    def test_one_active(self):
        db.add_sprint(self.conn, "p", "A")
        db.add_sprint(self.conn, "p", "B")
        s = db.start_sprint(self.conn, "p", "A")
        self.assertEqual(s["status"], "active")
        self.assertIsNotNone(s["started"])
        self.assertEqual(db.start_sprint(self.conn, "p", "A")["id"], s["id"])
        with self.assertRaisesRegex(ValueError, "'A' is already active"):
            db.start_sprint(self.conn, "p", "B")
        with self.assertRaises(KeyError):
            db.start_sprint(self.conn, "p", "C")
        db.close_sprint(self.conn, "p", "A")
        with self.assertRaisesRegex(ValueError, "closed"):
            db.start_sprint(self.conn, "p", "A")
        self.assertEqual(db.start_sprint(self.conn, "p", "B")["status"],
                         "active")

    def test_task_sprint_field(self):
        db.add_sprint(self.conn, "p", "A")
        t = db.add_task(self.conn, "p", "t", "T", sprint="A")
        self.assertEqual(t["sprint"], "A")
        self.assertIsNone(db.add_task(self.conn, "p", "u", "U")["sprint"])
        with self.assertRaises(KeyError):
            db.add_task(self.conn, "p", "v", "V", sprint="nope")
        self.assertIsNone(db.update_task(self.conn, "p", "t",
                                         sprint="")["sprint"])
        self.assertEqual(db.update_task(self.conn, "p", "t",
                                        sprint="A")["sprint"], "A")
        db.close_sprint(self.conn, "p", "A", carry_to="")
        with self.assertRaisesRegex(ValueError, "closed"):
            db.update_task(self.conn, "p", "u", sprint="A")

    def test_ready_tasks_scoping(self):
        db.add_sprint(self.conn, "p", "A")
        db.add_sprint(self.conn, "p", "B")
        db.add_task(self.conn, "p", "a1", "A1", sprint="A")
        db.add_task(self.conn, "p", "b1", "B1", sprint="B")
        db.add_task(self.conn, "p", "n1", "N1")
        ready = lambda **kw: [t["slug"] for t in
                              db.ready_tasks(self.conn, "p", **kw)]
        # No active sprint: everything.
        self.assertEqual(ready(), ["a1", "b1", "n1"])
        db.start_sprint(self.conn, "p", "A")
        self.assertEqual(ready(), ["a1"])
        self.assertEqual(ready(sprint="*"), ["a1", "b1", "n1"])
        self.assertEqual(ready(sprint="B"), ["b1"])
        with self.assertRaises(KeyError):
            ready(sprint="nope")

    def _set_ts(self, slug, kind, to, ts):
        tid = db.task_id("p", slug)
        self.conn.execute(
            "UPDATE events SET ts = ? WHERE task_id = ? AND kind = ?"
            " AND json_extract(data, '$.to') = ?", (ts, tid, kind, to))
        self.conn.commit()

    def test_close_retro_and_carry_over(self):
        db.add_sprint(self.conn, "p", "S1", goal="core")
        db.add_sprint(self.conn, "p", "S2")
        db.add_sprint(self.conn, "p", "S3")
        db.start_sprint(self.conn, "p", "S1")
        self.conn.execute("UPDATE sprints SET started = ? WHERE name = 'S1'",
                          ("2024-01-01T00:00:00Z",))
        self.conn.commit()
        for slug in ("fast", "slow", "redo", "stuck", "open", "noreview"):
            db.add_task(self.conn, "p", slug, slug, sprint="S1")
        db.add_task(self.conn, "p", "elsewhere", "E", sprint="S2")
        up = lambda slug, st: db.update_task(self.conn, "p", slug, status=st)
        for slug in ("fast", "slow", "redo"):
            up(slug, "in_progress")
        up("fast", "done")
        up("slow", "review")
        up("slow", "done")
        # redo: review sent it back, then it was done.
        up("redo", "review")
        up("redo", "backlog")
        up("redo", "in_progress")
        up("redo", "done")
        # noreview: started, then reset without a review -> not rework.
        up("noreview", "in_progress")
        up("noreview", "backlog")
        # stuck: reviewed (pm review event), then sent back and blocked.
        up("stuck", "in_progress")
        db.log_event(self.conn, "p", "review", db.task_id("p", "stuck"), {})
        up("stuck", "backlog")
        up("stuck", "blocked")
        # Cycle times: fast 100s, slow 300s; redo's first start to last done.
        self._set_ts("fast", "status", "in_progress", "2024-01-02T00:00:00Z")
        self._set_ts("fast", "status", "done", "2024-01-02T00:01:40Z")
        self._set_ts("slow", "status", "in_progress", "2024-01-02T00:00:00Z")
        self._set_ts("slow", "status", "done", "2024-01-02T00:05:00Z")
        self._set_ts("redo", "status", "in_progress", "2024-01-02T00:00:00Z")
        self._set_ts("redo", "status", "done", "2024-01-02T00:10:00Z")

        retro = db.close_sprint(self.conn, "p", "S1")
        self.assertEqual(retro["done"], ["fast", "slow", "redo"])
        self.assertEqual(sorted(retro["carried"]),
                         ["noreview", "open", "stuck"])
        self.assertEqual(retro["rework"], ["redo", "stuck"])
        self.assertEqual(retro["blocked"], ["stuck"])
        self.assertEqual(retro["cycle_time_avg_s"], (100 + 300 + 600) // 3)
        self.assertEqual((retro["sprint"], retro["goal"],
                          retro["carried_to"]), ("S1", "core", "S2"))

        s1 = db.get_sprint(self.conn, "p", "S1")
        self.assertEqual(s1["status"], "closed")
        self.assertIsNotNone(s1["closed"])
        self.assertEqual(s1["retro"], retro)
        sprint_of = {t["slug"]: t["sprint"]
                     for t in db.list_tasks(self.conn, "p")}
        for slug in ("fast", "slow", "redo"):
            self.assertEqual(sprint_of[slug], "S1")
        for slug in ("noreview", "open", "stuck", "elsewhere"):
            self.assertEqual(sprint_of[slug], "S2")
        self.assertEqual(db.get_task(self.conn, "p", "stuck")["status"],
                         "blocked")
        ev = db.list_events(self.conn, "p", limit=1)[0]
        self.assertEqual(ev["kind"], "sprint_close")
        self.assertEqual(ev["data"]["done"], retro["done"])
        with self.assertRaisesRegex(ValueError, "already closed"):
            db.close_sprint(self.conn, "p", "S1")

    def test_close_carry_to_options(self):
        for n in ("A", "B", "C"):
            db.add_sprint(self.conn, "p", n)
        db.add_task(self.conn, "p", "t", "T", sprint="A")
        with self.assertRaisesRegex(ValueError, "itself"):
            db.close_sprint(self.conn, "p", "A", carry_to="A")
        with self.assertRaises(KeyError):
            db.close_sprint(self.conn, "p", "A", carry_to="nope")
        r = db.close_sprint(self.conn, "p", "A", carry_to="C")
        self.assertEqual(r["carried_to"], "C")
        self.assertEqual(db.get_task(self.conn, "p", "t")["sprint"], "C")
        with self.assertRaisesRegex(ValueError, "closed"):
            db.close_sprint(self.conn, "p", "C", carry_to="A")
        # Last planned sprint gone: unfinished work becomes unscheduled.
        db.close_sprint(self.conn, "p", "B")
        r = db.close_sprint(self.conn, "p", "C")
        self.assertEqual((r["carried"], r["carried_to"]), (["t"], None))
        self.assertIsNone(db.get_task(self.conn, "p", "t")["sprint"])
        self.assertIsNone(r["cycle_time_avg_s"])

    def test_close_prefers_later_planned_sprint(self):
        db.add_sprint(self.conn, "p", "Early", position=1)
        db.add_sprint(self.conn, "p", "Now", position=2)
        db.add_sprint(self.conn, "p", "Later", position=3)
        db.add_task(self.conn, "p", "t", "T", sprint="Now")
        self.assertEqual(db.close_sprint(self.conn, "p", "Now")["carried_to"],
                         "Later")


class TestSprintCLI(BoardTestCase):
    def test_sprint_commands(self):
        P = self.P
        out = self.j(*P, "sprint", "add", "Sprint 1", "--goal", "Core")
        self.assertEqual((out["name"], out["status"]), ("Sprint 1", "planned"))
        self.ok(*P, "sprint", "add", "Sprint 2", "--goal", "Polish")
        self.pm_fail(*P, "sprint", "add", "Sprint 1")
        self.pm_fail(*P, "sprint", "show")  # nothing active yet
        self.pm_fail(*P, "sprint", "close")
        # No active sprint: new tasks are unscheduled.
        self.assertIsNone(self.j(*P, "task", "add", "loose", "L")["sprint"])
        self.assertEqual(self.j(*P, "sprint", "start", "Sprint 1")["status"],
                         "active")
        out, err = self.pm_fail(*P, "sprint", "start", "Sprint 2")
        self.assertIn("already active", err)
        self.assertEqual(self.j(*P, "task", "add", "a", "A")["sprint"],
                         "Sprint 1")
        self.assertEqual(self.j(*P, "task", "add", "b", "B", "--sprint",
                                "Sprint 2")["sprint"], "Sprint 2")
        self.assertIsNone(self.j(*P, "task", "add", "c", "C", "--sprint",
                                 "")["sprint"])
        self.pm_fail(*P, "task", "add", "d", "D", "--sprint", "nope")
        self.assertEqual(self.j(*P, "task", "update", "c", "--sprint",
                                "Sprint 1")["sprint"], "Sprint 1")
        self.assertIsNone(self.j(*P, "task", "update", "loose", "--sprint",
                                 "")["sprint"])
        self.ok(*P, "task", "move", "a", "in_progress")
        self.ok(*P, "task", "move", "a", "done")

        lst = self.j(*P, "sprint", "list")
        self.assertEqual([(s["name"], s["status"]) for s in lst["sprints"]],
                         [("Sprint 1", "active"), ("Sprint 2", "planned")])
        self.assertEqual(lst["sprints"][0]["counts"]["done"], 1)
        self.assertEqual(lst["unscheduled"], ["loose"])

        show = self.j(*P, "sprint", "show")
        self.assertEqual(show["name"], "Sprint 1")
        self.assertEqual(sorted(t["slug"] for t in show["tasks"]), ["a", "c"])
        self.assertEqual(show["counts"]["backlog"], 1)
        text = self.ok(*P, "sprint", "show", "Sprint 2")
        self.assertIn("Sprint 2 (planned): Polish", text)
        self.pm_fail(*P, "sprint", "show", "nope")

        retro = self.j(*P, "sprint", "close")
        self.assertEqual((retro["done"], retro["carried"],
                          retro["carried_to"]), (["a"], ["c"], "Sprint 2"))
        for k in ("rework", "blocked", "cycle_time_avg_s"):
            self.assertIn(k, retro)
        self.assertEqual(self.j(*P, "task", "show", "c")["sprint"],
                         "Sprint 2")
        self.ok(*P, "sprint", "start", "Sprint 2")
        text = self.ok(*P, "sprint", "close", "Sprint 2", "--carry-to", "")
        self.assertIn("closed Sprint 2: Polish", text)
        self.assertIn("Carried over: ", text)
        self.assertIn("carried to: unscheduled", text)
        self.assertIsNone(self.j(*P, "task", "show", "c")["sprint"])
        self.assertIn("Done: a", self.ok(*P, "sprint", "show", "Sprint 1"))

    def test_next_and_status_scoping(self):
        P = self.P
        self.ok(*P, "sprint", "add", "S1", "--goal", "first increment")
        self.ok(*P, "sprint", "add", "S2")
        self.ok(*P, "task", "add", "a", "A", "--sprint", "S1")
        self.ok(*P, "task", "add", "b", "B", "--sprint", "S2")
        self.ok(*P, "task", "add", "n", "N")
        # No active sprint: all tasks.
        self.assertEqual([t["slug"] for t in self.j(*P, "next")["tasks"]],
                         ["a", "b", "n"])
        st = self.j(*P, "status")
        self.assertIsNone(st["sprint"])
        self.assertEqual(st["total"], 3)

        self.ok(*P, "sprint", "start", "S1")
        nxt = self.j(*P, "next")
        self.assertEqual([t["slug"] for t in nxt["tasks"]], ["a"])
        self.assertEqual(nxt["sprint"]["name"], "S1")
        self.assertEqual([t["slug"] for t in
                          self.j(*P, "next", "--sprint", "all")["tasks"]],
                         ["a", "b", "n"])
        self.assertEqual([t["slug"] for t in
                          self.j(*P, "next", "--sprint", "S2")["tasks"]],
                         ["b"])
        self.pm_fail(*P, "next", "--sprint", "nope")

        st = self.j(*P, "status")
        self.assertEqual((st["sprint"]["name"], st["total"], st["ready"]),
                         ("S1", 1, ["a"]))
        text = self.ok(*P, "status")
        self.assertEqual(text.splitlines()[0], "S1 (active): first increment")
        self.assertIn("demo: ", text.splitlines()[1])
        self.assertIn("Ready: a", text)
        st = self.j(*P, "status", "--sprint", "all")
        self.assertEqual((st["sprint"], st["total"]), (None, 3))
        self.assertEqual(st["active_sprint"]["name"], "S1")
        self.assertIn("All sprints (active: S1",
                      self.ok(*P, "status", "--sprint", "all"))
        st = self.j(*P, "status", "--sprint", "S2")
        self.assertEqual((st["sprint"]["name"], st["ready"]), ("S2", ["b"]))
        out, err = self.pm_fail("status", "--all", "--sprint", "S1")
        self.assertIn("--sprint", err)


class TestSprintBoard(BoardTestCase):
    def setup_sprints(self):
        P = self.P
        self.ok(*P, "sprint", "add", "Sprint 1", "--goal", "Core")
        self.ok(*P, "sprint", "add", "Sprint 2")
        self.ok(*P, "sprint", "start", "Sprint 1")
        self.ok(*P, "task", "add", "a", "A")
        self.ok(*P, "task", "add", "b", "B", "--sprint", "")

    def test_export_includes_sprints(self):
        self.setup_sprints()
        out = self.j(*self.P, "board", "export")
        self.assertEqual(out["counts"], {"set": 5, "delete": 0,
                                         "unchanged": 0})
        by = {w["doc_id"]: w for w in self.writes(out)}
        self.assertEqual(by["demo--a"]["data"]["sprint"], "Sprint 1")
        self.assertEqual(by["demo--b"]["data"]["sprint"], "")
        sp = by["demo--sprint-1"]
        self.assertEqual(sp["collection"], "sprints")
        self.assertEqual(sorted(sp["data"]), sorted(board.SPRINT_DOC_FIELDS))
        self.assertEqual((sp["data"]["project"], sp["data"]["name"],
                          sp["data"]["goal"], sp["data"]["status"],
                          sp["data"]["position"], sp["data"]["closed"]),
                         ("demo", "Sprint 1", "Core", "active", 1, ""))
        self.assertTrue(sp["data"]["started"])
        self.assertEqual(by["demo--sprint-2"]["data"]["status"], "planned")

        # Against the board it produced: nothing to do; a removed sprint
        # doc on the board is deleted; other projects' are left alone.
        state = self.board_from_export(out, version=4)
        self.assertEqual(len(state["sprints"]), 2)
        state["sprints"].append({"id": "demo--old", "version": 9, "data": {
            "project": "demo", "name": "Old", "position": 0}})
        state["sprints"].append({"id": "other--s", "version": 2, "data": {
            "project": "other", "name": "S", "position": 1}})
        again = self.j(*self.P, "board", "export", "--board",
                       self.write(state))
        self.assertEqual(again["counts"], {"set": 0, "delete": 1,
                                           "unchanged": 5})
        self.assertEqual(self.writes(again), [{
            "op": "delete", "collection": "sprints", "doc_id": "demo--old",
            "if_version": 9}])

    def sdoc(self, name, version=1, **data):
        d = {"project": "demo", "name": name, "goal": "", "status": "planned",
             "position": 9, "started": "", "closed": "", "updated": OLD_TS}
        d.update(data)
        return {"id": db.sprint_doc_id("demo", name), "data": d,
                "version": version}

    def test_import_sprint_changes(self):
        self.setup_sprints()
        future = "2099-01-01T00:00:00Z"
        f = self.write({
            "tasks": [tdoc("demo", "a", sprint="Sprint 2", updated=future),
                      tdoc("demo", "b", sprint="Board Sprint",
                           updated=future),
                      tdoc("demo", "new", sprint="Board Sprint",
                           updated=future),
                      tdoc("demo", "bad", sprint="Ghost", updated=future)],
            "sprints": [self.sdoc("Board Sprint", goal="from board",
                                  position=5),
                        self.sdoc("Second Active", status="active",
                                  position=6)]})
        out = self.j(*self.P, "board", "import", f)
        acts = [(c["action"], c["doc_id"]) for c in out["changes"]]
        self.assertIn(("create_sprint", "demo--board-sprint"), acts)
        self.assertTrue(any("Ghost" in w for w in out["warnings"]))
        self.assertTrue(any("already active" in w for w in out["warnings"]))
        self.j(*self.P, "board", "import", f, "--apply")

        sprints = {s["name"]: s for s in
                   self.j(*self.P, "sprint", "list")["sprints"]}
        self.assertEqual(sprints["Board Sprint"]["goal"], "from board")
        self.assertEqual(sprints["Board Sprint"]["position"], 5)
        self.assertEqual(sprints["Second Active"]["status"], "planned")
        self.assertEqual(sprints["Sprint 1"]["status"], "active")
        show = lambda s: self.j(*self.P, "task", "show", s)["sprint"]
        self.assertEqual(show("a"), "Sprint 2")
        self.assertEqual(show("b"), "Board Sprint")
        self.assertEqual(show("new"), "Board Sprint")
        self.assertIsNone(show("bad"))

    def test_import_db_newer_sprint_kept(self):
        self.setup_sprints()
        f = self.write({"tasks": [tdoc("demo", "a", sprint="Sprint 2",
                                       updated=OLD_TS)]})
        self.j(*self.P, "board", "import", f, "--apply")
        self.assertEqual(self.j(*self.P, "task", "show", "a")["sprint"],
                         "Sprint 1")
        # A board doc without a sprint field changes nothing.
        doc = tdoc("demo", "a", status="review",
                   updated="2099-01-01T00:00:00Z")
        del doc["data"]["sprint"]
        out = self.j(*self.P, "board", "import", self.write({"tasks": [doc]}))
        self.assertEqual([list(c["fields"]) for c in out["changes"]],
                         [["status"]])

    def test_import_fresh_db_keeps_closed_sprint_tasks(self):
        f = self.write({
            "projects": [], "tasks": [tdoc("demo", "old", status="done",
                                           sprint="Past")],
            "sprints": [self.sdoc("Past", status="closed", position=1,
                                  closed="2024-02-01T00:00:00Z"),
                        self.sdoc("Now", status="active", position=2)]})
        self.j(*self.P, "board", "import", f, "--apply")
        lst = self.j(*self.P, "sprint", "list")["sprints"]
        self.assertEqual([(s["name"], s["status"]) for s in lst],
                         [("Past", "closed"), ("Now", "active")])
        self.assertEqual(lst[0]["closed"], "2024-02-01T00:00:00Z")
        self.assertEqual(self.j(*self.P, "task", "show", "old")["sprint"],
                         "Past")

    def test_bare_list_shape_with_sprints(self):
        tasks, projects = board.parse_board(
            [tdoc("demo", "a"), self.sdoc("S"), {"id": "demo", "data": {}}])
        b = board.parse_board([tdoc("demo", "a"), self.sdoc("S")])
        self.assertEqual(list(tasks), ["demo--a"])
        self.assertEqual(list(projects), ["demo"])
        self.assertEqual(list(b.sprints), ["demo--s"])

    def test_snapshot_with_sprints(self):
        self.setup_sprints()
        d = os.path.join(self.tmp, "listing")
        exp = self.j(*self.P, "board", "export")
        versions = []
        for w in self.writes(exp):
            cdir = os.path.join(d, w["collection"])
            os.makedirs(cdir, exist_ok=True)
            with open(os.path.join(cdir, w["doc_id"] + ".json"), "w") as f:
                json.dump(w["data"], f)
            versions += ["--version", "%s=2" % w["doc_id"]]
        target = os.path.join(self.tmp, "board.json")
        res = self.j("board", "snapshot", d, *versions, "-o", target)
        self.assertEqual(res["counts"], {"tasks": 2, "projects": 1,
                                         "sprints": 2})
        self.assertIn("2 sprint(s)", self.ok("board", "snapshot", d,
                                             *versions, "-o", target))
        with open(target) as f:
            snap = json.load(f)
        self.assertEqual(sorted(s["id"] for s in snap["sprints"]),
                         ["demo--sprint-1", "demo--sprint-2"])
        out, err = self.pm_fail("board", "snapshot", d, *versions[:-2])
        self.assertIn("no --version", err)
        again = self.j(*self.P, "board", "export", "--board", target)
        self.assertEqual(again["counts"], {"set": 0, "delete": 0,
                                           "unchanged": 5})
        self.assertEqual(self.j(*self.P, "board", "import", target)["changes"],
                         [])


OLD_TS = "2020-01-01T00:00:00Z"

if __name__ == "__main__":
    unittest.main()
