import json
import os

from pmtool import board, db
from tests.test_cli import CLITestCase

OLD = "2020-01-01T00:00:00Z"
FUTURE = "2099-01-01T00:00:00Z"


def tdoc(project, slug, version=1, **data):
    d = {"project": project, "title": slug.upper(), "detail": "",
         "status": "backlog", "priority": "P1", "depends_on": [],
         "owner": "pm", "branch": "", "notes": "", "sprint": "",
         "squad": "", "updated": OLD}
    d.update(data)
    return {"id": "%s--%s" % (project, slug), "data": d, "version": version,
            "updatedAt": "x"}


def pdoc(project, version=1, **data):
    d = {"goal": "", "base": "", "test_cmd": "", "conventions": "",
         "prefers_pr": False, "auto_merge": True, "max_workers": 6,
         "worker_model": "opus", "updated": OLD}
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
                docs.setdefault(w["collection"], []).append(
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
        self.pm_fail(*self.P, "board", "export")

    def test_export_needs_versions(self):
        self.ok(*self.P, "task", "add", "a", "A")
        doc = tdoc("demo", "a", title="old")
        del doc["version"]
        _, err = self.pm_fail(*self.P, "board", "export", "--board",
                           self.write([doc]))
        self.assertIn("version", err)


class ExportOutDirTest(BoardTestCase):
    def setUp(self):
        super().setUp()
        self.ok(*self.P, "project", "set", "--goal", "ship \u2713")
        self.ok(*self.P, "task", "add", "a", "A", "--detail", "x" * 5000)
        self.ok(*self.P, "task", "add", "b", "B", "--dep", "a")

    def test_files_match_inline_data(self):
        inline = self.j(*self.P, "board", "export")
        d = os.path.join(self.tmp, "out")
        out = self.j(*self.P, "board", "export", "--out-dir", d)
        self.assertEqual(out["out_dir"], os.path.abspath(d))
        self.assertEqual(out["counts"], inline["counts"])
        self.assertEqual(len(out["batches"]), len(inline["batches"]))
        for want, got in zip(self.writes(inline), self.writes(out)):
            self.assertNotIn("data", got)
            path = got.pop("file_path")
            self.assertTrue(os.path.isabs(path))
            self.assertEqual(path, os.path.join(
                os.path.abspath(d), want["collection"],
                want["doc_id"] + ".json"))
            with open(path, encoding="utf-8") as f:
                self.assertEqual(json.load(f), want.pop("data"))
            self.assertEqual(got, want)
        self.assertNotIn("out_dir", inline)

    def test_relative_out_dir_is_absolute(self):
        cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, cwd)
        out = self.j(*self.P, "board", "export", "--out-dir", "rel")
        self.assertEqual(os.path.realpath(out["out_dir"]),
                         os.path.realpath(os.path.join(self.tmp, "rel")))
        for w in self.writes(out):
            self.assertTrue(os.path.isabs(w["file_path"]))
            self.assertTrue(os.path.isfile(w["file_path"]))

    def test_deletes_and_versions_unchanged(self):
        state = self.board_from_export(self.j(*self.P, "board", "export"),
                                       version=4)
        state["tasks"].append(tdoc("demo", "gone", version=7))
        self.ok(*self.P, "task", "update", "b", "--notes", "n")
        f = self.write(state)
        d = os.path.join(self.tmp, "out")
        out = self.j(*self.P, "board", "export", "--board", f,
                     "--out-dir", d)
        by = {w["doc_id"]: w for w in self.writes(out)}
        self.assertEqual(set(by), {"demo--b", "demo--gone"})
        self.assertEqual(by["demo--gone"], {
            "op": "delete", "collection": "tasks", "doc_id": "demo--gone",
            "if_version": 7})
        self.assertEqual(by["demo--b"]["if_version"], 4)
        self.assertEqual(sorted(os.listdir(os.path.join(d, "tasks"))),
                         ["demo--b.json"])
        self.assertFalse(os.path.exists(os.path.join(d, "projects")))

    def test_chunking(self):
        c = self.conn()
        for i in range(120):
            db.add_task(c, "demo", "t%03d" % i, "T %d" % i)
        d = os.path.join(self.tmp, "out")
        out = self.j(*self.P, "board", "export", "--out-dir", d)
        self.assertEqual([len(b) for b in out["batches"]], [50, 50, 23])
        self.assertEqual(len(os.listdir(os.path.join(d, "tasks"))), 122)

    def test_non_empty_dir_refused_unless_force(self):
        d = os.path.join(self.tmp, "out")
        os.makedirs(d)
        with open(os.path.join(d, "stale.json"), "w") as f:
            f.write("{}")
        _, err = self.pm_fail(*self.P, "board", "export", "--out-dir", d)
        self.assertIn("not empty", err)
        self.assertEqual(os.listdir(d), ["stale.json"])
        out = self.j(*self.P, "board", "export", "--out-dir", d, "--force")
        self.assertEqual(out["counts"]["set"], 3)
        for w in self.writes(out):
            self.assertTrue(os.path.isfile(w["file_path"]))
        # An existing empty dir is fine without --force.
        e = os.path.join(self.tmp, "empty")
        os.makedirs(e)
        self.j(*self.P, "board", "export", "--out-dir", e)

    def test_out_dir_is_a_file(self):
        f = self.write({}, name="afile")
        self.pm_fail(*self.P, "board", "export", "--out-dir", f, "--force")

    def test_force_needs_out_dir(self):
        self.pm_fail(*self.P, "board", "export", "--force")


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
        self.pm_fail("-p", "other", "project", "show")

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
        self.pm_fail(*self.P, "task", "show", "c")  # dry run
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
            _, err = self.pm_fail(*self.P, "board", "import", self.write(bad))
            self.assertIn("board", err)
        _, err = self.pm_fail(*self.P, "board", "import",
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
                       "prefers_pr": True, "auto_merge": True,
                       "max_workers": 6, "worker_model": "opus",
                       "updated": "2025-06-01T12:00:00Z"}})
        self.pm_fail(*self.P, "project", "show")  # dry run created nothing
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


class AutoMergeBoardTest(BoardTestCase):
    def test_project_set_show_auto_merge(self):
        p = self.j(*self.P, "project", "set", "--goal", "g")
        self.assertIs(p["auto_merge"], True)
        p = self.j(*self.P, "project", "set", "--no-auto-merge")
        self.assertIs(p["auto_merge"], False)
        self.assertIs(self.j(*self.P, "project", "show")["auto_merge"], False)
        self.assertIn("auto_merge: no", self.ok(*self.P, "project", "show"))
        p = self.j(*self.P, "project", "set", "--auto-merge")
        self.assertIs(p["auto_merge"], True)

    def test_export_includes_auto_merge(self):
        self.ok(*self.P, "project", "set", "--no-auto-merge")
        out = self.j(*self.P, "board", "export")
        proj = [w for w in self.writes(out) if w["collection"] == "projects"]
        self.assertIs(proj[0]["data"]["auto_merge"], False)

    def test_import_creates_project_with_auto_merge(self):
        f = self.write({"projects": [pdoc("demo", auto_merge=False,
                                          updated="2025-01-01T00:00:00Z")]})
        out = self.j(*self.P, "board", "import", f, "--apply")
        self.assertIs(out["changes"][0]["fields"]["auto_merge"], False)
        self.assertIs(self.j(*self.P, "project", "show")["auto_merge"], False)

    def test_import_board_toggle_newer(self):
        self.ok(*self.P, "project", "set", "--goal", "g")
        f = self.write({"projects": [pdoc("demo", auto_merge=False,
                                          updated=FUTURE)]})
        out = self.j(*self.P, "board", "import", f)
        self.assertEqual(out["changes"], [{
            "doc_id": "demo", "action": "update_project",
            "fields": {"auto_merge": {"old": True, "new": False}}}])
        self.assertIs(self.j(*self.P, "project", "show")["auto_merge"], True)
        self.j(*self.P, "board", "import", f, "--apply")
        p = self.j(*self.P, "project", "show")
        self.assertIs(p["auto_merge"], False)
        self.assertEqual(p["goal"], "g")

    def test_import_board_toggle_older_ignored(self):
        self.ok(*self.P, "project", "set", "--goal", "g")
        f = self.write({"projects": [pdoc("demo", auto_merge=False)]})
        self.assertEqual(self.j(*self.P, "board", "import", f)["changes"], [])
        f = self.write({"projects": [pdoc("demo", auto_merge="nope",
                                          updated=FUTURE)]})
        out = self.j(*self.P, "board", "import", f)
        self.assertEqual(out["changes"], [])
        self.assertTrue(any("auto_merge" in w for w in out["warnings"]))


class SnapshotTest(BoardTestCase):
    def listing(self):
        d = os.path.join(self.tmp, "listing")
        docs = {"tasks": [tdoc("demo", "a", status="done"),
                          tdoc("demo", "b", depends_on=["a"])],
                "projects": [pdoc("demo", goal="ship")]}
        for coll, items in docs.items():
            os.makedirs(os.path.join(d, coll))
            for doc in items:
                with open(os.path.join(d, coll, doc["id"] + ".json"),
                          "w") as f:
                    json.dump(doc["data"], f)
        return d, docs

    def test_snapshot_stdout_and_import(self):
        d, docs = self.listing()
        vs = ["--version", "demo--a=3", "--version", "demo--b=7",
              "--version", "demo=2"]
        out = json.loads(self.ok("board", "snapshot", d, *vs))
        self.assertEqual(out["projects"], [{"id": "demo", "version": 2,
                                            "data": docs["projects"][0]["data"]}])
        self.assertEqual([(t["id"], t["version"]) for t in out["tasks"]],
                         [("demo--a", 3), ("demo--b", 7)])
        self.assertEqual(out["tasks"][1]["data"], docs["tasks"][1]["data"])
        self.assertEqual(self.j("board", "snapshot", d, *vs), out)

        target = os.path.join(self.tmp, "board.json")
        res = self.j("board", "snapshot", d, *vs, "-o", target)
        self.assertEqual(res["counts"], {"tasks": 2, "projects": 1,
                                         "sprints": 0})
        with open(target) as f:
            self.assertEqual(json.load(f), out)
        self.j(*self.P, "board", "import", target, "--apply")
        self.assertEqual(self.j(*self.P, "task", "show", "b")["depends_on"],
                         ["a"])
        exp = self.j(*self.P, "board", "export", "--board", target)
        self.assertEqual(exp["counts"]["unchanged"], 3)

    def test_snapshot_missing_version(self):
        d, _ = self.listing()
        out, err = self.pm_fail("board", "snapshot", d, "--version",
                                "demo--a=3", "--version", "demo=1")
        self.assertIn("demo--b", err)
        self.assertNotIn("demo--a", err)

    def test_snapshot_bad_input(self):
        d, _ = self.listing()
        all_v = ["--version", "demo--a=3", "--version", "demo--b=7",
                 "--version", "demo=2"]
        out, err = self.pm_fail("board", "snapshot", d, *all_v,
                                "--version", "ghost=1")
        self.assertIn("ghost", err)
        out, err = self.pm_fail("board", "snapshot", d, "--version", "x")
        self.assertIn("ID=N", err)
        out, err = self.pm_fail("board", "snapshot", d, "--version", "x=y")
        self.assertIn("integer", err)
        out, err = self.pm_fail("board", "snapshot",
                                os.path.join(self.tmp, "nope"))
        self.assertIn("does not exist", err)
        with open(os.path.join(d, "tasks", "demo--a.json"), "w") as f:
            f.write("{bad")
        out, err = self.pm_fail("board", "snapshot", d, *all_v)
        self.assertIn("not valid JSON", err)

    def test_snapshot_empty_collections(self):
        d = os.path.join(self.tmp, "empty")
        os.makedirs(os.path.join(d, "projects"))
        self.assertEqual(self.j("board", "snapshot", d),
                         {"tasks": [], "projects": [], "sprints": []})


class WorkerSettingsBoardTest(BoardTestCase):
    def test_project_set_show(self):
        p = self.j(*self.P, "project", "set", "--goal", "g")
        self.assertEqual((p["max_workers"], p["worker_model"]), (6, "opus"))
        p = self.j(*self.P, "project", "set", "--max-workers", "8",
                   "--worker-model", "sonnet")
        self.assertEqual((p["max_workers"], p["worker_model"]),
                         (8, "sonnet"))
        p = self.j(*self.P, "project", "show")
        self.assertEqual((p["max_workers"], p["worker_model"], p["goal"]),
                         (8, "sonnet", "g"))
        text = self.ok(*self.P, "project", "show")
        self.assertIn("max_workers: 8", text)
        self.assertIn("worker_model: sonnet", text)

    def test_project_set_invalid(self):
        out, err = self.pm_fail(*self.P, "project", "set", "--max-workers", "0")
        self.assertIn("max_workers", err)
        out, err = self.pm_fail(*self.P, "project", "set", "--max-workers", "x")
        out, err = self.pm_fail(*self.P, "project", "set", "--worker-model", " ")
        self.assertIn("worker_model", err)

    def test_export_includes_worker_settings(self):
        self.ok(*self.P, "project", "set", "--max-workers", "3",
                "--worker-model", "haiku")
        out = self.j(*self.P, "board", "export")
        proj = [w for w in self.writes(out) if w["collection"] == "projects"]
        self.assertEqual(proj[0]["data"]["max_workers"], 3)
        self.assertEqual(proj[0]["data"]["worker_model"], "haiku")

    def test_import_creates_project_with_worker_settings(self):
        f = self.write({"projects": [pdoc("demo", max_workers=2,
                                          worker_model="sonnet")]})
        out = self.j(*self.P, "board", "import", f, "--apply")
        fields = out["changes"][0]["fields"]
        self.assertEqual((fields["max_workers"], fields["worker_model"]),
                         (2, "sonnet"))
        p = self.j(*self.P, "project", "show")
        self.assertEqual((p["max_workers"], p["worker_model"]), (2, "sonnet"))

    def test_import_board_edit_newer(self):
        self.ok(*self.P, "project", "set", "--goal", "g")
        f = self.write({"projects": [pdoc("demo", max_workers=10,
                                          worker_model="sonnet",
                                          updated=FUTURE)]})
        out = self.j(*self.P, "board", "import", f, "--apply")
        self.assertEqual(out["changes"], [{
            "doc_id": "demo", "action": "update_project",
            "fields": {"max_workers": {"old": 6, "new": 10},
                       "worker_model": {"old": "opus", "new": "sonnet"}}}])
        p = self.j(*self.P, "project", "show")
        self.assertEqual((p["max_workers"], p["worker_model"]),
                         (10, "sonnet"))

    def test_import_invalid_values_warn(self):
        self.ok(*self.P, "project", "set", "--goal", "g")
        f = self.write({"projects": [pdoc("demo", max_workers=0,
                                          worker_model="", updated=FUTURE)]})
        out = self.j(*self.P, "board", "import", f, "--apply")
        self.assertEqual(out["changes"], [])
        self.assertTrue(any("max_workers" in w for w in out["warnings"]))
        self.assertTrue(any("worker_model" in w for w in out["warnings"]))
        p = self.j(*self.P, "project", "show")
        self.assertEqual((p["max_workers"], p["worker_model"]), (6, "opus"))
