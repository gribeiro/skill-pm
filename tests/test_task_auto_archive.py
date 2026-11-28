"""Auto-archive (pmtool/archive.py): done tasks older than the project's
archive_after_days are hidden from pm status, pm task list and the board's
Done lane; nothing is deleted and history (stats, retros) still counts them."""
import json
import re
import time
import unittest

from pmtool import archive, db, stats
from tests import board_files
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase

NOW = "2026-03-01T12:00:00Z"


def days_ago(n):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ",
                         time.gmtime(time.time() - n * 86400))


def backdate(conn, project, slug, ts):
    """Move a task's status events and updated time to ``ts``."""
    tid = db.task_id(project, slug)
    with conn:
        conn.execute("UPDATE events SET ts = ? WHERE task_id = ? AND "
                     "kind = 'status'", (ts, tid))
        conn.execute("UPDATE tasks SET updated = ? WHERE id = ?", (ts, tid))


class ArchiveRuleTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p")
        for s in ("old", "new", "open"):
            db.add_task(self.conn, "p", s, s.title())
        db.update_task(self.conn, "p", "old", status="done")
        db.update_task(self.conn, "p", "new", status="done")
        backdate(self.conn, "p", "old", "2026-02-01T00:00:00Z")
        backdate(self.conn, "p", "new", "2026-02-25T00:00:00Z")

    def task(self, slug):
        return db.get_task(self.conn, "p", slug)

    def proj(self):
        return db.get_project(self.conn, "p")

    def test_default_period_is_14_days(self):
        self.assertEqual(14, self.proj()["archive_after_days"])
        self.assertTrue(archive.is_archived(self.task("old"), self.proj(),
                                            NOW, conn=self.conn))
        self.assertFalse(archive.is_archived(self.task("new"), self.proj(),
                                             NOW, conn=self.conn))
        self.assertFalse(archive.is_archived(self.task("open"), self.proj(),
                                             NOW, conn=self.conn))

    def test_done_time_is_last_move_to_done_not_updated(self):
        # An edit after the move doesn't make the task recent again.
        with self.conn:
            self.conn.execute("UPDATE tasks SET updated = ? WHERE slug = 'old'",
                              ("2026-02-28T00:00:00Z",))
        self.assertTrue(archive.is_archived(self.task("old"), self.proj(),
                                            NOW, conn=self.conn))

    def test_falls_back_to_updated_without_events(self):
        with self.conn:
            self.conn.execute("DELETE FROM events WHERE kind = 'status'")
        self.assertTrue(archive.is_archived(self.task("old"), self.proj(),
                                            NOW, conn=self.conn))
        self.assertFalse(archive.is_archived(self.task("new"), self.proj(),
                                             NOW, conn=self.conn))

    def test_zero_means_never_and_period_is_per_project(self):
        db.upsert_project(self.conn, "p", archive_after_days=0)
        self.assertEqual(set(), archive.archived_ids(
            self.conn, db.list_tasks(self.conn, "p"), NOW))
        db.upsert_project(self.conn, "p", archive_after_days=3)
        db.upsert_project(self.conn, "q", archive_after_days=60)
        db.add_task(self.conn, "q", "x", "X")
        db.update_task(self.conn, "q", "x", status="done")
        backdate(self.conn, "q", "x", "2026-02-01T00:00:00Z")
        ids = archive.archived_ids(self.conn, db.list_tasks(self.conn), NOW)
        self.assertEqual({"p--old", "p--new"}, ids)

    def test_reopening_unarchives(self):
        db.update_task(self.conn, "p", "old", status="backlog")
        self.assertFalse(archive.is_archived(self.task("old"), self.proj(),
                                             NOW, conn=self.conn))
        db.update_task(self.conn, "p", "old", status="done")  # done now
        self.assertFalse(archive.is_archived(self.task("old"), self.proj(),
                                             NOW, conn=self.conn))

    def test_select_modes(self):
        tasks = db.list_tasks(self.conn, "p")
        kept, n = archive.select(self.conn, [dict(t) for t in tasks], "0", NOW)
        self.assertEqual((["new", "open"], 1), (sorted(t["slug"] for t in kept), n))
        self.assertNotIn("archived", kept[0])
        kept, n = archive.select(self.conn, [dict(t) for t in tasks], "only", NOW)
        self.assertEqual(["old"], [t["slug"] for t in kept])
        kept, n = archive.select(self.conn, [dict(t) for t in tasks], "1", NOW)
        self.assertEqual({"old": True, "new": False, "open": False},
                         {t["slug"]: t["archived"] for t in kept})
        with self.assertRaises(ValueError):
            archive.select(self.conn, tasks, "yes")


class ArchiveCLITest(CLITestCase):
    def setUp(self):
        super().setUp()
        self.P = ["-p", "demo"]
        self.ok(*self.P, "project", "set", "--goal", "g")
        for s in ("old", "new", "open"):
            self.ok(*self.P, "task", "add", s, s.title())
        self.ok(*self.P, "task", "move", "old", "done")
        self.ok(*self.P, "task", "move", "new", "done")
        c = db.connect()
        self.addCleanup(c.close)
        backdate(c, "demo", "old", days_ago(30))

    def test_project_set_and_show(self):
        self.assertIn("archive done tasks after: 14 days",
                      self.ok(*self.P, "project", "show"))
        d = self.j(*self.P, "project", "set", "--archive-after", "45")
        self.assertEqual(45, d["archive_after_days"])
        self.assertIn("archive done tasks after: never",
                      self.ok(*self.P, "project", "set", "--archive-after", "0"))
        _, err = self.pm_fail(*self.P, "project", "set", "--archive-after", "-1")
        self.assertIn("archive_after_days", err)

    def test_status_leaves_archived_out(self):
        d = self.j(*self.P, "status")
        self.assertEqual(["new"], [t["slug"] for t in d["columns"]["done"]])
        self.assertEqual(1, d["counts"]["done"])
        self.assertEqual(1, d["archived"])
        text = self.ok(*self.P, "status")
        self.assertIn("Done: new\n", text + "\n")
        self.assertIn("Archived: 1 done task left out (pm status --archived "
                      "shows them)", text)
        d = self.j(*self.P, "status", "--archived")
        self.assertEqual({"old", "new"},
                         {t["slug"] for t in d["columns"]["done"]})
        self.assertNotIn("Archived:", self.ok(*self.P, "status", "--archived"))
        # --all (every project) still works and is not affected.
        self.assertIn("all projects", self.ok("status", "--all"))

    def test_task_list_modes(self):
        d = self.j(*self.P, "task", "list")
        self.assertEqual(["new", "open"], sorted(t["slug"] for t in d["tasks"]))
        self.assertEqual(1, d["archived"])
        self.assertIn("1 archived done task left out",
                      self.ok(*self.P, "task", "list"))
        d = self.j(*self.P, "task", "list", "--archived")
        self.assertEqual(["old"], [t["slug"] for t in d["tasks"]])
        self.assertTrue(d["tasks"][0]["archived"])
        d = self.j(*self.P, "task", "list", "--all")
        self.assertEqual(3, len(d["tasks"]))
        self.pm_fail(*self.P, "task", "list", "--all", "--archived")

    def test_task_show_says_archived(self):
        d = self.j(*self.P, "task", "show", "old")
        self.assertTrue(d["archived"])
        self.assertEqual(14, d["archive_after_days"])
        self.assertIn("archived: done ", self.ok(*self.P, "task", "show", "old"))
        self.assertFalse(self.j(*self.P, "task", "show", "new")["archived"])
        self.assertNotIn("archived:", self.ok(*self.P, "task", "show", "new"))

    def test_reopen_and_next_unaffected(self):
        self.ok(*self.P, "task", "move", "old", "backlog")
        self.assertEqual(0, self.j(*self.P, "status")["archived"])
        self.assertIn("old", [t["slug"] for t in self.j(*self.P, "next")["tasks"]])

    def test_history_still_counts_archived(self):
        c = db.connect()
        self.addCleanup(c.close)
        self.assertEqual(2, stats.stats(c, "demo")["totals"]["done"])


class ArchiveAPITest(ServerTestCase):
    def setUp(self):
        super().setUp()
        c = db.connect()
        self.addCleanup(c.close)
        db.update_task(c, "alpha", "api", status="done")
        db.update_task(c, "alpha", "ui", status="done")
        backdate(c, "alpha", "api", days_ago(20))

    def test_default_leaves_archived_out(self):
        d = self.get("/api/tasks?project=alpha")
        self.assertEqual(["ui"], [t["slug"] for t in d["tasks"]])
        self.assertEqual(1, d["archived_count"])

    def test_include_and_only(self):
        d = self.get("/api/tasks?project=alpha&archived=1")
        self.assertEqual({"api": True, "ui": False},
                         {t["slug"]: t["archived"] for t in d["tasks"]})
        self.assertEqual(1, d["archived_count"])
        d = self.get("/api/tasks?archived=only")
        self.assertEqual(["api"], [t["slug"] for t in d["tasks"]])
        self.assertEqual(0, self.get("/api/tasks?project=beta")["archived_count"])
        self.error("GET", "/api/tasks?archived=yes", 400)

    def test_task_by_slug_works_for_archived(self):
        self.assertTrue(self.get("/api/tasks/alpha/api")["task"]["archived"])
        self.assertFalse(self.get("/api/tasks/alpha/ui")["task"]["archived"])
        # A board edit's answer says it too.
        t = self.post("/api/tasks/alpha/api", {"priority": "P2"},
                      headers={"Origin": "http://" + self.host})
        self.assertTrue(t["archived"])

    def test_settings_period(self):
        self.post("/api/projects/alpha", {"archive_after_days": 0},
                  headers={"Origin": "http://" + self.host})
        self.assertEqual(0, self.get("/api/tasks?project=alpha")["archived_count"])


class ArchiveBoardFilesTest(unittest.TestCase):
    def test_feature_module(self):
        js = board_files.read("archive.js")
        self.assertIn('feature({ name: "archive", order: 340', js)
        # Archived tasks are loaded once per scope, not on every refresh
        # (db-batch-task-reads; tests/test_batch_reads.py runs it).
        self.assertIn("archived=0&sig=1", board_files.read("poll.js"))
        self.assertIn("archived=only&sig=1",
                      board_files.read("archive-cache.js"))
        board = board_files.read("board.js")
        self.assertIn("inSprint.filter(archiveListed)", board)
        self.assertIn("archiveNote()", board)
        self.assertIn("ui.archiveListed", board_files.read("filter.js"))
        for text in ('" archived"', '" in closed sprints hidden"',
                     '"Include archived"', '"Archived"', "sessionStorage"):
            self.assertIn(text, js)

    def test_styles(self):
        css = board_files.css()
        for sel in (".lane-archived", "label.archive-filter", ".archived-badge"):
            self.assertIn(sel, css)
        own = board_files.read("css/340-archive.css")
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", own))


if __name__ == "__main__":
    unittest.main()
