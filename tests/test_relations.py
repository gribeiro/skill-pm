"""Sub-tasks and relations: the v8 migration, pmtool/relations.py's rules,
the CLI (pm task add/update --parent, pm task relate/unrelate, pm next,
pm status), duplicates left out of delivered work, the API routes and the
board's static wiring (relations.js, relation-picker.js)."""
import json
import os
import pathlib
import re
import sqlite3
import subprocess
import tempfile
import unittest
from unittest import mock

from pmtool import burnup, db, qa, relations, runs, stats
from tests import board_files
from tests.repo_template import init_repo
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase


def v8_index():
    for i, step in enumerate(db.MIGRATIONS):
        sql = step if isinstance(step, str) else step[0]
        if "CREATE TABLE task_relations" in sql:
            return i
    raise AssertionError("no v8 migration")


class TestMigrationV8(unittest.TestCase):
    def test_is_v8_and_additive(self):
        idx = v8_index()
        self.assertEqual(idx, 7)
        sql = db.MIGRATIONS[idx]
        self.assertIsInstance(sql, str)
        self.assertNotRegex(sql, r"(?i)\b(DROP|DELETE FROM|UPDATE \w+ SET)\b")
        self.assertNotRegex(sql, r"(?i)ALTER TABLE \w+ (RENAME|DROP)")

    def test_v7_db_with_data_upgrades(self):
        idx = v8_index()
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "v7.db"
            old = sqlite3.connect(str(path))
            old.row_factory = sqlite3.Row
            old.execute("PRAGMA foreign_keys = ON")
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:idx]):
                self.assertEqual(db.migrate(old), 7)
                db.upsert_project(old, "legacy")
                for i in range(130):
                    db.add_task(old, "legacy", "t%d" % i, "T%d" % i,
                                detail="d%d" % i)
                db.update_task(old, "legacy", "t1", status="done",
                               depends_on=["t0"])
                # A pre-v8 task dict has empty relation fields.
                t = db.get_task(old, "legacy", "t1")
                self.assertEqual((t["parent"], t["children"], t["related"]),
                                 (None, [], []))
                db.delete_task(old, "legacy", "t129")
            events = old.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            before = [dict(r) for r in old.execute(
                "SELECT * FROM tasks ORDER BY id")]
            old.close()

            conn = db.connect(path)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version")
                                 .fetchone()[0], len(db.MIGRATIONS))
                # Columns added after v8 (v10: rank, v15: model, size)
                # aren't compared.
                after = [{k: r[k] for k in r.keys()
                          if k not in ("rank", "model", "size")}
                         for r in conn.execute(
                             "SELECT * FROM tasks ORDER BY id")]
                self.assertEqual([dict(r, parent=None) for r in before],
                                 after)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM events")
                                 .fetchone()[0], events)
                self.assertEqual(conn.execute("PRAGMA foreign_key_check")
                                 .fetchall(), [])
                self.assertEqual(conn.execute("PRAGMA integrity_check")
                                 .fetchone()[0], "ok")
                t1 = db.get_task(conn, "legacy", "t1")
                self.assertEqual((t1["depends_on"], t1["detail"], t1["parent"],
                                  t1["progress"]), (["t0"], "d1", None, None))
                relations.set_parent(conn, "legacy", "t2", "t3")
            finally:
                conn.close()
            conn = db.connect(path)  # second connect: no-op
            try:
                self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
                self.assertEqual(db.get_task(conn, "legacy", "t2")["parent"],
                                 "t3")
                self.assertEqual(len(db.list_tasks(conn, "legacy")), 129)
            finally:
                conn.close()


class RelTestCase(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p")
        db.upsert_project(self.conn, "q")
        for s in ("feat", "a", "b", "c", "x"):
            db.add_task(self.conn, "p", s, s.upper(), detail="detail " + s)
        db.add_task(self.conn, "q", "other", "Other")

    def t(self, slug):
        return db.get_task(self.conn, "p", slug)

    def kinds(self, slug):
        return [e["kind"] for e in db.list_events(
            self.conn, "p", task_id=db.task_id("p", slug))]


class TestParent(RelTestCase):
    def test_children_progress_and_events(self):
        relations.set_parent(self.conn, "p", "a", "feat")
        relations.set_parent(self.conn, "p", "b", "feat")
        db.update_task(self.conn, "p", "a", status="done")
        f = self.t("feat")
        self.assertEqual(f["children"], [
            {"slug": "a", "title": "A", "status": "done"},
            {"slug": "b", "title": "B", "status": "backlog"}])
        self.assertEqual(f["progress"], {"done": 1, "total": 2})
        self.assertEqual(self.t("a")["parent"], "feat")
        self.assertIsNone(self.t("a")["progress"])
        self.assertEqual(self.kinds("b")[0], "parent_set")
        ev = db.list_events(self.conn, "p", task_id="p--b")[0]
        self.assertEqual(ev["data"], {"parent": "feat", "old": None})
        # Setting the same parent again logs nothing.
        n = len(self.kinds("b"))
        relations.set_parent(self.conn, "p", "b", "feat")
        self.assertEqual(len(self.kinds("b")), n)
        relations.set_parent(self.conn, "p", "b", None)
        self.assertIsNone(self.t("b")["parent"])
        self.assertEqual(self.t("feat")["progress"], {"done": 1, "total": 1})

    def test_rules(self):
        relations.set_parent(self.conn, "p", "a", "feat")
        cases = [("feat", "feat", "own parent"),
                 ("feat", "a", "sub-task of feat, so it can't be its parent"),
                 ("feat", "x", "has sub-tasks"),
                 ("b", "a", "one level deep")]
        for slug, parent, msg in cases:
            with self.subTest(slug=slug, parent=parent):
                with self.assertRaises(ValueError) as cm:
                    relations.set_parent(self.conn, "p", slug, parent)
                self.assertIn(msg, str(cm.exception))
        with self.assertRaises(KeyError):  # other project: unknown here
            relations.set_parent(self.conn, "p", "b", "other")
        with self.assertRaises(KeyError):
            relations.check_parent(self.conn, "p", None, "nope")

    def test_next_skips_parent_with_open_children(self):
        relations.set_parent(self.conn, "p", "a", "feat")
        ready = [t["slug"] for t in db.ready_tasks(self.conn, "p")]
        self.assertNotIn("feat", ready)
        self.assertIn("a", ready)
        db.update_task(self.conn, "p", "a", status="done")
        tasks = db.list_tasks(self.conn, "p")
        self.assertEqual(relations.ready_to_close(tasks), ["feat"])
        db.update_task(self.conn, "p", "feat", status="done")  # by hand
        self.assertEqual(relations.ready_to_close(db.list_tasks(
            self.conn, "p")), [])

    def test_drop_parent_orphans_children(self):
        relations.set_parent(self.conn, "p", "a", "feat")
        relations.set_parent(self.conn, "p", "b", "feat")
        relations.relate(self.conn, "p", "feat", "related", "c")
        db.delete_task(self.conn, "p", "feat")
        self.assertIsNone(self.t("a")["parent"])
        self.assertEqual(self.t("c")["related"], [])
        ev = db.list_events(self.conn, "p", task_id="p--a")[0]
        self.assertEqual(ev["kind"], "parent_set")
        self.assertEqual(ev["data"]["reason"], "parent dropped")
        drop = db.list_events(self.conn, "p", task_id="p--feat")[0]
        self.assertEqual((drop["kind"], drop["data"]["children"],
                          drop["data"]["relations"]), ("task_delete", 2, 1))
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM task_relations").fetchone()[0], 0)


class TestRelations(RelTestCase):
    def test_related_is_symmetric_and_stored_once(self):
        relations.relate(self.conn, "p", "b", "related", "a")
        relations.relate(self.conn, "p", "a", "related", "b")  # no-op
        self.assertEqual(self.t("a")["related"], ["b"])
        self.assertEqual(self.t("b")["related"], ["a"])
        self.assertEqual([tuple(r) for r in self.conn.execute(
            "SELECT task_id, other_id FROM task_relations")],
            [("p--a", "p--b")])
        out = relations.unrelate(self.conn, "p", "a", "b")
        self.assertEqual(out["removed"], [{"kind": "related", "task": "a",
                                           "other": "b"}])
        self.assertEqual(self.t("b")["related"], [])
        with self.assertRaises(KeyError):
            relations.unrelate(self.conn, "p", "a", "b")

    def test_duplicate_moves_to_done_and_keeps_detail(self):
        db.update_task(self.conn, "p", "a", notes="was started")
        t = relations.relate(self.conn, "p", "a", "duplicate", "b")
        self.assertEqual((t["status"], t["detail"], t["duplicate_of"]),
                         ("done", "detail a", "b"))
        self.assertEqual(t["notes"], "was started\nDuplicate of b")
        self.assertEqual(self.t("b")["duplicates"], ["a"])
        self.assertEqual(self.kinds("a")[:2], ["status", "relation_add"])
        ev = db.list_events(self.conn, "p", task_id="p--b")[0]
        self.assertEqual((ev["kind"], ev["data"]), ("relation_add", {
            "kind": "duplicate", "other": "a", "role": "original"}))
        # Un-marking leaves the status alone.
        relations.unrelate(self.conn, "p", "a", "b", kind="duplicate")
        t = self.t("a")
        self.assertEqual((t["status"], t["duplicate_of"]), ("done", None))
        self.assertEqual(self.kinds("a")[0], "relation_remove")
        self.assertEqual(self.kinds("b")[0], "relation_remove")

    def test_duplicate_rules(self):
        relations.relate(self.conn, "p", "a", "duplicate", "b")
        for slug, kind, other, msg in [
                ("a", "related", "a", "itself"),
                ("a", "duplicate", "c", "already a duplicate of b"),
                ("c", "duplicate", "a", "mark c a duplicate of b instead"),
                ("c", "nope", "a", "invalid relation")]:
            with self.subTest(slug=slug, other=other):
                with self.assertRaises(ValueError) as cm:
                    relations.relate(self.conn, "p", slug, kind, other)
                self.assertIn(msg, str(cm.exception))

    def test_open_run_blocks_unless_forced(self):
        runs.start_run(self.conn, "p", "a")
        with self.assertRaises(ValueError) as cm:
            relations.relate(self.conn, "p", "a", "duplicate", "b")
        self.assertIn("unfinished worker run", str(cm.exception))
        self.assertIn("--force", str(cm.exception))
        self.assertEqual(self.t("a")["status"], "backlog")
        t = relations.relate(self.conn, "p", "a", "duplicate", "b",
                             force=True)
        self.assertEqual(t["status"], "done")

    def test_unmerged_branch_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            init_repo(repo)

            def git(*a):
                subprocess.run(["git", "-C", repo] + list(a), check=True,
                               capture_output=True)
            pathlib.Path(repo, "f").write_text("1")
            git("add", "f")
            git("commit", "-qm", "base")
            git("checkout", "-qb", "pm/a")
            pathlib.Path(repo, "f").write_text("2")
            git("commit", "-qam", "work")
            git("checkout", "-q", "main")
            why = relations.duplicate_blockers(self.conn, "p", self.t("a"),
                                               repo)
            self.assertEqual(why, ["branch pm/a has 1 commit not merged "
                                   "into main"])
            self.assertEqual(relations.duplicate_blockers(
                self.conn, "p", self.t("b"), repo), [])
            with self.assertRaises(ValueError):
                relations.relate(self.conn, "p", "a", "duplicate", "b",
                                 repo=repo)
            git("merge", "-q", "pm/a")
            self.assertEqual(relations.duplicate_blockers(
                self.conn, "p", self.t("a"), repo), [])


class TestDuplicatesAreNotDelivered(RelTestCase):
    def test_stats_retro_burnup_qa(self):
        db.add_sprint(self.conn, "p", "S1")
        for s in ("a", "b", "c"):
            db.update_task(self.conn, "p", s, sprint="S1")
        db.start_sprint(self.conn, "p", "S1")
        db.update_task(self.conn, "p", "b", status="in_progress")
        db.update_task(self.conn, "p", "b", status="done")
        relations.relate(self.conn, "p", "a", "duplicate", "b")

        tot = stats.stats(self.conn, "p", "S1")["totals"]
        self.assertEqual((tot["done"], tot["total"], tot["duplicates"]),
                         (1, 2, 1))
        bu = burnup.burnup(self.conn, "p", "S1")
        self.assertEqual(bu["totals"], {"scope": 2, "started": 1,
                                        "completed": 1})
        retro = db.close_sprint(self.conn, "p", "S1")
        self.assertEqual((retro["done"], retro["duplicates"],
                          retro["carried"]), (["b"], ["a"], ["c"]))

        # A retro stored before v8 named the duplicate under done.
        s = db.get_sprint(self.conn, "p", "S1")
        self.conn.execute("UPDATE sprints SET retro = ? WHERE id = ?",
                          (json.dumps(dict(retro, done=["a", "b"])), s["id"]))
        self.conn.commit()
        with mock.patch.object(qa, "settings", return_value={
                "enabled": True, "squad": "qa", "scope": ["tests/qa/**"]}):
            plan = qa.plan_after_close(self.conn, "p", "S1")
        self.assertEqual(plan["delivered"], ["b"])


class TestCLI(CLITestCase):
    def test_parent_relate_status(self):
        P = ("-p", "demo")
        self.ok(*P, "task", "add", "feat", "Feature")
        out = self.ok(*P, "task", "add", "a", "Part A", "--parent", "feat")
        self.assertIn("part of feat", out)
        self.ok(*P, "task", "add", "b", "Part B")
        t = self.j(*P, "task", "update", "b", "--parent", "feat")
        self.assertEqual(t["parent"], "feat")
        _, err = self.pm_fail(*P, "task", "add", "c", "C", "--parent", "a")
        self.assertIn("one level deep", err)
        rc, _, _ = self.run_pm(*P, "task", "show", "c")
        self.assertEqual(rc, 2)  # refused before the task was added
        nxt = [t["slug"] for t in self.j(*P, "next")["tasks"]]
        self.assertEqual(sorted(nxt), ["a", "b"])
        self.ok(*P, "task", "move", "a", "done")
        self.ok(*P, "task", "move", "b", "done")
        st = self.j(*P, "status")
        self.assertEqual(st["ready_to_close"], ["feat"])
        self.assertIn("Ready to close (all sub-tasks done): feat",
                      self.ok(*P, "status"))
        show = self.ok(*P, "task", "show", "feat")
        self.assertIn("sub-tasks (2 of 2 done): a (done), b (done)", show)
        t = self.j(*P, "task", "update", "b", "--parent", "-")
        self.assertIsNone(t["parent"])

        self.ok(*P, "task", "add", "dup", "Dup", "--detail", "keep me")
        out = self.ok(*P, "task", "relate", "dup", "duplicate", "feat")
        self.assertIn("marked dup a duplicate of feat", out)
        t = self.j(*P, "task", "show", "dup")
        self.assertEqual((t["status"], t["detail"], t["duplicate_of"]),
                         ("done", "keep me", "feat"))
        self.ok(*P, "task", "relate", "a", "related", "b")
        self.assertEqual(self.j(*P, "task", "show", "b")["related"], ["a"])
        out = self.ok(*P, "task", "unrelate", "b", "a")
        self.assertIn("no longer related", out)
        _, err = self.pm_fail(*P, "task", "unrelate", "b", "a")
        self.assertIn("not related", err)
        _, err = self.pm_fail(*P, "task", "relate", "a", "related", "a")
        self.assertIn("itself", err)


class TestRoutes(ServerTestCase):
    def test_parent_and_links(self):
        t = self.post("/api/relations/alpha/ui/parent", {"parent": "api"})
        self.assertEqual(t["parent"], "api")
        api = self.get("/api/tasks/alpha/api")["task"]
        self.assertEqual(api["progress"], {"done": 0, "total": 1})
        resp, data = self.request("POST", "/api/relations/alpha/api/parent",
                                  body={"parent": "ui"})
        self.assertEqual(resp.status, 400)
        self.assertEqual(json.loads(data)["field"], "parent")
        t = self.post("/api/relations/alpha/ui/parent", {"parent": ""})
        self.assertIsNone(t["parent"])

        t = self.post("/api/relations/alpha/ui", {"kind": "related",
                                                  "other": "api"})
        self.assertEqual(t["related"], ["api"])
        resp, data = self.request(
            "DELETE", "/api/relations/alpha/ui/api?kind=related")
        self.assertEqual(resp.status, 200, data)
        self.assertEqual(json.loads(data)["removed"][0]["kind"], "related")
        self.error("DELETE", "/api/relations/alpha/ui/api", 404)

        # A duplicate with an unfinished run: 409 with the reasons, then force.
        rc, _, err = self.pm("-p", "alpha", "run", "start", "ui")
        self.assertEqual(rc, 0, err)
        resp, data = self.request("POST", "/api/relations/alpha/ui",
                                  body={"kind": "duplicate", "other": "api"})
        self.assertEqual(resp.status, 409, data)
        self.assertEqual(json.loads(data)["blockers"],
                         ["ui has an unfinished worker run"])
        t = self.post("/api/relations/alpha/ui", {
            "kind": "duplicate", "other": "api", "force": True})
        self.assertEqual((t["status"], t["duplicate_of"]), ("done", "api"))
        ev = self.get("/api/events?project=alpha&limit=5")["events"]
        self.assertIn({"kind": "duplicate", "other": "api",
                       "source": "local-board"},
                      [e["data"] for e in ev if e["kind"] == "relation_add"])

    def test_create_with_parent(self):
        t = self.post("/api/tasks", {"project": "alpha", "title": "Child",
                                     "parent": "api"}, status=201)
        self.assertEqual(t["parent"], "api")
        resp, data = self.request("POST", "/api/tasks", body={
            "project": "alpha", "title": "Orphan", "parent": "nope"})
        self.assertEqual(resp.status, 400)
        self.assertEqual(json.loads(data)["field"], "parent")
        self.assertIsNone(self.get("/api/tasks/alpha/child")["task"]
                          ["duplicate_of"])
        resp, _ = self.request("GET", "/api/tasks/alpha/orphan")
        self.assertEqual(resp.status, 404)

    def test_writes_need_the_origin_guard(self):
        resp, _ = self.request("POST", "/api/relations/alpha/ui/parent",
                               body={"parent": "api"},
                               headers={"Origin": "http://evil.example"})
        self.assertEqual(resp.status, 403)


class TestStatic(unittest.TestCase):
    def test_modules_and_hooks(self):
        js = board_files.read("relations.js")
        self.assertTrue(js.startswith("// PM local board:"))
        self.assertRegex(js, r'feature\(\{ name: "relations", order: 27\d')
        self.assertIn("renderRelations", board_files.read("deps.js"))
        for text in ("Sub-tasks", "Parent", "Duplicate of", "Duplicates",
                     "Related", "New sub-task", "Add existing task",
                     "Mark as duplicate", "Mark anyway", " done", "Part of "):
            self.assertIn(text, js)
        for kind in ("parent_set", "relation_add", "relation_remove"):
            self.assertRegex(js, r'eventKind\("%s", \{ task: true, sentence:'
                             % kind)
        picker = board_files.read("relation-picker.js")
        for attr in ('"combobox"', '"listbox"', '"option"',
                     "aria-activedescendant", '"Escape"', '"ArrowDown"'):
            self.assertIn(attr, picker)
        self.assertIn("270-relations.css", " ".join(
            re.findall(r'href="([^"]+)"', board_files.page())))
        for name in ("relations.js", "relation-picker.js"):
            self.assertLessEqual(board_files.read(name).count("\n"), 400)
        self.assertIn("fields", board_files.read("create.js"))


if __name__ == "__main__":
    unittest.main()
