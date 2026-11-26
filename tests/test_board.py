import json
import os

from pmtool import board, db
from tests.test_cli import CLITestCase

OLD = "2020-01-01T00:00:00Z"
FUTURE = "2099-01-01T00:00:00Z"


def tdoc(project, slug, version=1, **data):
    d = {"project": project, "title": slug.upper(), "detail": "",
         "status": "backlog", "priority": "P1", "depends_on": [],
         "owner": "pm", "branch": "", "notes": "", "updated": OLD}
    d.update(data)
    return {"id": "%s--%s" % (project, slug), "data": d, "version": version,
            "updatedAt": "x"}


def pdoc(project, version=1, **data):
    d = {"goal": "", "base": "", "test_cmd": "", "conventions": "",
         "prefers_pr": False, "updated": OLD}
    d.update(data)
    return {"id": project, "data": d, "version": version}


class BoardTestCase(CLITestCase):
    def setUp(self):
        super().setUp()
        self.P = ("-p", "demo")

    def write(self, obj, name="board.json"):
        path = os.path.join(self.tmp, name)
        with open(path, "w") as f:
            if isinstance(obj, str):
                f.write(obj)
            else:
                json.dump(obj, f)
        return path

    def conn(self):
        c = db.connect(self.dbfile)
        self.addCleanup(c.close)
        return c

    def writes(self, out):
        return [w for b in out["batches"] for w in b]

    def board_from_export(self, out, version=1):
        """What the board would hold after applying an export's writes."""
        docs = {"tasks": [], "projects": []}
        for w in self.writes(out):
            if w["op"] == "set":
                docs[w["collection"]].append(
                    {"id": w["doc_id"], "data": w["data"],
                     "version": version})
        return docs


class ExportTest(BoardTestCase):
    def test_export_fresh_board(self):
        self.ok(*self.P, "project", "set", "--goal", "ship", "--prefers-pr")
        self.ok(*self.P, "task", "add", "a", "A", "--priority", "P0")
        self.ok(*self.P, "task", "add", "b", "B", "--dep", "a")
        out = self.j(*self.P, "board", "export")
        self.assertEqual(out["project"], "demo")
        self.assertEqual(out["counts"], {"set": 3, "delete": 0,
                                         "unchanged": 0})
        ws = self.writes(out)
        self.assertEqual(len(out["batches"]), 1)
        for w in ws:
            self.assertEqual(w["op"], "set")
            self.assertNotIn("if_version", w)
        proj = [w for w in ws if w["collection"] == "projects"][0]
        self.assertEqual(proj["doc_id"], "demo")
        self.assertEqual(sorted(proj["data"]), sorted(
            board.PROJECT_DOC_FIELDS))
        self.assertIs(proj["data"]["prefers_pr"], True)
        self.assertEqual(proj["data"]["goal"], "ship")
        b = [w for w in ws if w["doc_id"] == "demo--b"][0]
        self.assertEqual(b["collection"], "tasks")
        self.assertEqual(sorted(b["data"]), sorted(board.TASK_DOC_FIELDS))
        self.assertEqual(b["data"]["depends_on"], ["a"])
        self.assertEqual(b["data"]["project"], "demo")
        self.assertRegex(b["data"]["updated"],
                         r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        # Text output is JSON too.
        self.assertEqual(json.loads(self.ok(*self.P, "board", "export")),
                         out)

    def test_export_with_board_state(self):
        self.ok(*self.P, "project", "set", "--goal", "ship")
        self.ok(*self.P, "task", "add", "a", "A")
        self.ok(*self.P, "task", "add", "b", "B")
        first = self.j(*self.P, "board", "export")
        state = self.board_from_export(first, version=3)
        # b changed in the DB since; c is new; gone was removed from the DB.
        self.ok(*self.P, "task", "update", "b", "--notes", "changed")
        self.ok(*self.P, "task", "add", "c", "C")
        state["tasks"].append(tdoc("demo", "gone", version=7))
        state["tasks"].append(tdoc("other", "x", version=2))
        state["projects"].append(pdoc("other", version=5))
        out = self.j(*self.P, "board", "export", "--board",
                     self.write(state))
        self.assertEqual(out["counts"], {"set": 2, "delete": 1,
                                         "unchanged": 2})
        by = {w["doc_id"]: w for w in self.writes(out)}
        self.assertEqual(set(by), {"demo--b", "demo--c", "demo--gone"})
        self.assertEqual(by["demo--b"]["if_version"], 3)
        self.assertEqual(by["demo--b"]["data"]["notes"], "changed")
        self.assertNotIn("if_version", by["demo--c"])
        self.assertEqual(by["demo--gone"], {
            "op": "delete", "collection": "tasks", "doc_id": "demo--gone",
            "if_version": 7})

    def test_export_detects_any_field_difference(self):
        self.ok(*self.P, "task", "add", "a", "A")
        state = self.board_from_export(self.j(*self.P, "board", "export"))
        state["tasks"][0]["data"]["detail"] = "board text"
        state["projects"][0]["data"]["prefers_pr"] = True
        out = self.j(*self.P, "board", "export", "--board",
                     self.write(state))
        self.assertEqual(out["counts"], {"set": 2, "delete": 0,
                                         "unchanged": 0})
        self.assertTrue(all(w["if_version"] == 1 for w in self.writes(out)))

    def test_chunking(self):
        c = self.conn()
        db.upsert_project(c, "demo")
        for i in range(120):
            db.add_task(c, "demo", "t%03d" % i, "T %d" % i)
        out = self.j(*self.P, "board", "export")
        self.assertEqual([len(b) for b in out["batches"]], [50, 50, 21])
        self.assertEqual(out["counts"]["set"], 121)  # 120 tasks + brief

    def test_export_unknown_project(self):
        self.fail(*self.P, "board", "export")

    def test_export_needs_versions(self):
        self.ok(*self.P, "task", "add", "a", "A")
        doc = tdoc("demo", "a", title="old")
        del doc["version"]
        _, err = self.fail(*self.P, "board", "export", "--board",
                           self.write([doc]))
        self.assertIn("version", err)


class ImportTest(BoardTestCase):
    def setUp(self):
        super().setUp()
        self.ok(*self.P, "project", "set", "--goal", "ship")
        self.ok(*self.P, "task", "add", "a", "A")
        self.ok(*self.P, "task", "add", "b", "B")

    def test_board_newer_status_change(self):
        f = self.write({"tasks": [
            tdoc("demo", "a", status="done", owner="you", updated=FUTURE),
            tdoc("demo", "b", status="backlog", updated=FUTURE)]})
        out = self.j(*self.P, "board", "import", f)
        self.assertFalse(out["apply"])
        self.assertEqual(out["changes"], [
            {"doc_id": "demo--a", "action": "update",
             "fields": {"status": {"old": "backlog", "new": "done"},
                        "owner": {"old": "pm", "new": "you"}}}])
        # Dry run changed nothing.
        self.assertEqual(self.j(*self.P, "task", "show", "a")["status"],
                         "backlog")
        out = self.j(*self.P, "board", "import", f, "--apply")
        self.assertTrue(out["apply"])
        t = self.j(*self.P, "task", "show", "a")
        self.assertEqual((t["status"], t["owner"]), ("done", "you"))
        kinds = [e["kind"] for e in t["events"]]
        self.assertIn("board_import", kinds)
        self.assertIn("status", kinds)
        ev = [e for e in t["events"] if e["kind"] == "board_import"][0]
        self.assertEqual(ev["data"]["fields"]["status"]["new"], "done")
        # Re-importing is now a no-op.
        self.assertEqual(self.j(*self.P, "board", "import", f)["changes"],
                         [])

    def test_board_millisecond_timestamp(self):
        f = self.write([tdoc("demo", "a", status="review",
                             updated="2099-01-01T00:00:00.123Z")])
        out = self.j(*self.P, "board", "import", f)
        self.assertEqual(out["changes"][0]["fields"]["status"]["new"],
                         "review")

    def test_db_newer_ignored(self):
        f = self.write([tdoc("demo", "a", status="done", priority="P0",
                             updated=OLD)])
        out = self.j(*self.P, "board", "import", f, "--apply")
        self.assertEqual(out["changes"], [])
        self.assertEqual(self.j(*self.P, "task", "show", "a")["status"],
                         "backlog")

    def test_other_projects_ignored(self):
        f = self.write([tdoc("other", "z", updated=FUTURE),
                        pdoc("other", goal="theirs")])
        out = self.j(*self.P, "board", "import", f, "--apply")
        self.assertEqual(out["changes"], [])
        self.fail("-p", "other", "project", "show")

    def test_creates_missing_tasks(self):
        f = self.write({"tasks": [
            tdoc("demo", "c", title="Cee", detail="d", priority="P0",
                 owner="worker", status="in_progress", branch="pm/c",
                 notes="n", depends_on=["a", "d", "nope"]),
            tdoc("demo", "d", title="Dee")], "projects": []})
        out = self.j(*self.P, "board", "import", f)
        self.assertEqual([(c["doc_id"], c["action"]) for c in out["changes"]],
                         [("demo--c", "create"), ("demo--d", "create")])
        self.assertEqual(out["changes"][0]["fields"]["depends_on"],
                         ["a", "d"])
        self.assertTrue(any("nope" in w for w in out["warnings"]))
        self.fail(*self.P, "task", "show", "c")  # dry run
        self.j(*self.P, "board", "import", f, "--apply")
        c = self.j(*self.P, "task", "show", "c")
        for k, v in (("title", "Cee"), ("detail", "d"), ("priority", "P0"),
                     ("owner", "worker"), ("status", "in_progress"),
                     ("branch", "pm/c"), ("notes", "n"),
                     ("depends_on", ["a", "d"]), ("updated", OLD)):
            self.assertEqual(c[k], v, k)
        self.assertIn("board_import", [e["kind"] for e in c["events"]])

    def test_malformed_files(self):
        for bad in ("not json", '"str"', '{"foo": []}', '{"tasks": {}}',
                    '[{"data": {}}]', '[{"id": "demo--a"}]',
                    '[{"id": "demo--a", "data": {}, "version": "1"}]', "[1]"):
            _, err = self.fail(*self.P, "board", "import", self.write(bad))
            self.assertIn("board", err)
        _, err = self.fail(*self.P, "board", "import",
                           os.path.join(self.tmp, "missing.json"))
        self.assertIn("cannot read", err)


class FreshImportTest(BoardTestCase):
    def board(self):
        return {"projects": [
            pdoc("demo", version=4, goal="ship it", base="main",
                 test_cmd="make test", conventions="pep8", prefers_pr=True,
                 updated="2025-06-01T12:00:00Z"),
            pdoc("other", version=2)],
            "tasks": [
                tdoc("demo", "a", version=2, status="done", priority="P0",
                     owner="worker", branch="pm/a", notes="merged",
                     updated="2025-06-01T12:00:01Z"),
                tdoc("demo", "b", version=5, depends_on=["a"],
                     detail="x", updated="2025-06-02T00:00:00Z"),
                tdoc("other", "z", version=9)]}

    def test_creates_project_brief(self):
        f = self.write(self.board())
        out = self.j(*self.P, "board", "import", f)
        self.assertEqual(out["changes"][0], {
            "doc_id": "demo", "action": "create_project",
            "fields": {"goal": "ship it", "base": "main",
                       "test_cmd": "make test", "conventions": "pep8",
                       "prefers_pr": True,
                       "updated": "2025-06-01T12:00:00Z"}})
        self.fail(*self.P, "project", "show")  # dry run created nothing
        self.j(*self.P, "board", "import", f, "--apply")
        p = self.j(*self.P, "project", "show")
        self.assertEqual((p["goal"], p["prefers_pr"]), ("ship it", True))
        events = self.j(*self.P, "log", "--limit", "100")["events"]
        bi = [e for e in events if e["kind"] == "board_import"]
        self.assertEqual(len(bi), 3)

    def test_round_trip(self):
        state = self.board()
        f = self.write(state)
        self.j(*self.P, "board", "import", f, "--apply")
        out = self.j(*self.P, "board", "export", "--board", f)
        self.assertEqual(out["counts"], {"set": 0, "delete": 0,
                                         "unchanged": 3})
        self.assertEqual(self.writes(out), [])

    def test_bare_list_shape(self):
        state = self.board()
        f = self.write(state["projects"] + state["tasks"])
        out = self.j(*self.P, "board", "import", f)
        self.assertEqual([c["action"] for c in out["changes"]],
                         ["create_project", "create", "create"])

    def test_tasks_without_brief_warn(self):
        f = self.write([tdoc("demo", "a")])
        out = self.j(*self.P, "board", "import", f, "--apply")
        self.assertTrue(any("brief" in w for w in out["warnings"]))
        self.assertEqual(self.j(*self.P, "task", "show", "a")["title"], "A")
