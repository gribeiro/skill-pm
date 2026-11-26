import pathlib
import sqlite3
import tempfile
import unittest
from unittest import mock

from pmtool import db, squads


def squads_migration_index():
    """Index in MIGRATIONS of the squads migration (found, not hardcoded)."""
    for i, step in enumerate(db.MIGRATIONS):
        sql = step if isinstance(step, str) else step[0]
        if "CREATE TABLE IF NOT EXISTS squads" in sql:
            return i
    raise AssertionError("squads migration not found")


def make_v3_db(path):
    """A v3 DB (the first three migrations, sprints included) with sprints
    data: two backfilled from task notes plus one added at v3."""
    old = sqlite3.connect(str(path))
    old.row_factory = sqlite3.Row
    with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:2]):
        db.migrate(old)
    ts = "2024-01-01T00:00:00Z"
    old.execute("INSERT INTO projects (name, updated) VALUES ('legacy', ?)",
                (ts,))
    for slug, status, notes in (("a", "done", "Sprint 1: Core"),
                                ("b", "backlog", "Sprint 2: Polish"),
                                ("t", "backlog", "")):
        old.execute(
            "INSERT INTO tasks (id, project, slug, title, status, notes,"
            " created, updated) VALUES (?, 'legacy', ?, ?, ?, ?, ?, ?)",
            ("legacy--" + slug, slug, slug.upper(), status, notes, ts, ts))
    old.commit()
    with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:3]):
        assert db.migrate(old) == 3
    old.execute(
        "INSERT INTO sprints (project, name, goal, status, position, created,"
        " updated) VALUES ('legacy', 'Later', 'someday', 'planned', 9, ?, ?)",
        (ts, ts))
    old.execute("UPDATE tasks SET sprint = 'Later' WHERE id = 'legacy--t'")
    old.commit()
    old.close()


class SquadsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conn = db.connect(pathlib.Path(self.tmp.name) / "pm.db")
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p", goal="ship it")

    def events(self, kind="squad"):
        """Events of ``kind``, oldest first."""
        return [e for e in reversed(db.list_events(self.conn, "p",
                                                   limit=None))
                if e["kind"] == kind]


class TestMigration(unittest.TestCase):
    def test_squads_is_v4_after_sprints(self):
        self.assertEqual(squads_migration_index(), 3)
        self.assertIn("CREATE TABLE sprints", db.MIGRATIONS[2][0])

    def test_v3_db_with_sprints_upgrades_to_v4(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "v3.db"
            make_v3_db(path)
            conn = db.connect(path)
            try:
                self.assertEqual(
                    conn.execute("PRAGMA user_version").fetchone()[0],
                    len(db.MIGRATIONS))
                self.assertEqual(
                    [(s["name"], s["goal"], s["status"], s["position"])
                     for s in db.list_sprints(conn, "legacy")],
                    [("Sprint 1", "Core", "closed", 1),
                     ("Sprint 2", "Polish", "active", 2),
                     ("Later", "someday", "planned", 9)])
                self.assertEqual(
                    {t["slug"]: (t["sprint"], t["squad"])
                     for t in db.list_tasks(conn, "legacy")},
                    {"a": ("Sprint 1", None), "b": ("Sprint 2", None),
                     "t": ("Later", None)})
                squads.add_squad(conn, "legacy", "api")
                db.update_task(conn, "legacy", "b", squad="api")
                t = db.get_task(conn, "legacy", "b")
                self.assertEqual((t["sprint"], t["squad"]),
                                 ("Sprint 2", "api"))
                self.assertEqual(
                    [r["slug"] for r in db.ready_tasks(conn, "legacy",
                                                       squad="api")], ["b"])
            finally:
                conn.close()

    def test_previous_version_db_migrates(self):
        idx = squads_migration_index()
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "old.db"
            old = sqlite3.connect(str(path))
            old.row_factory = sqlite3.Row
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:idx]):
                db.migrate(old)
            old.execute("INSERT INTO projects (name, updated)"
                        " VALUES ('legacy', 'x')")
            old.execute("INSERT INTO tasks (id, project, slug, title, created,"
                        " updated) VALUES ('legacy--t', 'legacy', 't', 'T',"
                        " 'x', 'x')")
            old.commit()
            self.assertEqual(
                old.execute("PRAGMA user_version").fetchone()[0], idx)
            old.close()

            conn = db.connect(path)
            try:
                self.assertEqual(
                    conn.execute("PRAGMA user_version").fetchone()[0],
                    len(db.MIGRATIONS))
                t = db.get_task(conn, "legacy", "t")
                self.assertEqual((t["title"], t["squad"]), ("T", None))
                sq = squads.add_squad(conn, "legacy", "api")
                self.assertEqual(
                    (sq["status"], sq["max_workers"], sq["worker_model"],
                     sq["scope"], sq["goal"], sq["lead_pid"],
                     sq["lead_session"]),
                    ("idle", 3, "opus", [], "", None, None))
                db.update_task(conn, "legacy", "t", squad="api")
                self.assertEqual(db.get_task(conn, "legacy", "t")["squad"],
                                 "api")
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute("UPDATE squads SET status = 'bogus'")
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(
                        "INSERT INTO squads (project, name, created, updated)"
                        " VALUES ('legacy', 'api', 'x', 'x')")
                # Cascades with the project.
                conn.execute("DELETE FROM projects WHERE name = 'legacy'")
                self.assertEqual(squads.list_squads(conn, "legacy"), [])
            finally:
                conn.close()


class TestCrud(SquadsTestCase):
    def test_add_get_list(self):
        sq = squads.add_squad(self.conn, "p", "API Team", goal="HTTP",
                              scope=("src/api/*", "./src/shared/"),
                              max_workers="2", worker_model=" sonnet ")
        self.assertEqual(sq["name"], "api-team")
        self.assertEqual(sq["scope"], ["src/api/*", "src/shared/"])
        self.assertEqual((sq["max_workers"], sq["worker_model"], sq["goal"]),
                         (2, "sonnet", "HTTP"))
        self.assertEqual(squads.get_squad(self.conn, "p", "API Team")["id"],
                         sq["id"])
        squads.add_squad(self.conn, "p", "ui")
        self.assertEqual([s["name"] for s in squads.list_squads(self.conn,
                                                                "p")],
                         ["api-team", "ui"])
        self.assertIsNone(squads.get_squad(self.conn, "p", "nope"))
        ev = self.events()
        self.assertEqual(len(ev), 2)
        self.assertEqual(ev[-1]["data"]["action"], "create")

    def test_add_validation(self):
        squads.add_squad(self.conn, "p", "api")
        bad = [dict(name="api"), dict(name="!!!"), dict(name=""),
               dict(name="x", scope="src/*"), dict(name="x", scope=[""]),
               dict(name="x", scope=[3]), dict(name="x", max_workers=0),
               dict(name="x", worker_model="")]
        for kw in bad:
            with self.assertRaises(ValueError, msg=kw):
                squads.add_squad(self.conn, "p", **kw)
        with self.assertRaises(ValueError):
            squads.add_squad(self.conn, "nosuch", "x")

    def test_update(self):
        squads.add_squad(self.conn, "p", "api")
        sq = squads.update_squad(self.conn, "p", "api", status="running",
                                 lead_session="sess-1", lead_pid=123,
                                 scope=["src/api/**"], goal="g",
                                 max_workers=5, worker_model="haiku")
        self.assertEqual((sq["status"], sq["lead_session"], sq["lead_pid"],
                          sq["scope"], sq["goal"], sq["max_workers"],
                          sq["worker_model"]),
                         ("running", "sess-1", 123, ["src/api/**"], "g", 5,
                          "haiku"))
        ev = self.events()[-1]
        self.assertEqual(ev["data"]["action"], "update")
        self.assertEqual(ev["data"]["changes"]["status"],
                         {"old": "idle", "new": "running"})
        n = len(self.events())
        squads.update_squad(self.conn, "p", "api", status="running")
        self.assertEqual(len(self.events()), n, "no-op update logs nothing")
        sq = squads.update_squad(self.conn, "p", "api", lead_session="",
                                 lead_pid=None)
        self.assertEqual((sq["lead_session"], sq["lead_pid"]), (None, None))

    def test_update_validation(self):
        squads.add_squad(self.conn, "p", "api")
        for kw in (dict(status="bogus"), dict(scope="src/*"),
                   dict(scope=["ok", None]), dict(lead_pid=-1),
                   dict(lead_pid="12"), dict(max_workers=0),
                   dict(created="x"), dict(lead_session=5)):
            with self.assertRaises(ValueError, msg=kw):
                squads.update_squad(self.conn, "p", "api", **kw)
        with self.assertRaises(KeyError):
            squads.update_squad(self.conn, "p", "nope", goal="x")


class TestTasks(SquadsTestCase):
    def setUp(self):
        super().setUp()
        squads.add_squad(self.conn, "p", "api")
        squads.add_squad(self.conn, "p", "ui")

    def test_add_and_update_task_squad(self):
        t = db.add_task(self.conn, "p", "a", "A", squad="API")
        self.assertEqual(t["squad"], "api")
        self.assertEqual(db.add_task(self.conn, "p", "b", "B")["squad"], None)
        with self.assertRaises(ValueError):
            db.add_task(self.conn, "p", "c", "C", squad="nope")
        self.assertIsNone(db.get_task(self.conn, "p", "c"))
        t = db.update_task(self.conn, "p", "a", squad="ui")
        self.assertEqual(t["squad"], "ui")
        ev = db.list_events(self.conn, "p", task_id=t["id"], limit=1)[0]
        self.assertEqual(ev["data"]["changes"]["squad"],
                         {"old": "api", "new": "ui"})
        self.assertIsNone(db.update_task(self.conn, "p", "a",
                                         squad="")["squad"])
        with self.assertRaises(ValueError):
            db.update_task(self.conn, "p", "a", squad="nope")

    def test_assign(self):
        db.add_task(self.conn, "p", "a", "A")
        self.assertEqual(squads.assign(self.conn, "p", "a", "api")["squad"],
                         "api")
        self.assertIsNone(squads.assign(self.conn, "p", "a", None)["squad"])
        with self.assertRaises(KeyError):
            squads.assign(self.conn, "p", "zz", "api")
        with self.assertRaises(ValueError):
            squads.assign(self.conn, "p", "a", "nope")

    def test_ready_tasks_filter(self):
        db.add_task(self.conn, "p", "a", "A", squad="api")
        db.add_task(self.conn, "p", "b", "B", squad="ui")
        db.add_task(self.conn, "p", "c", "C")
        db.add_task(self.conn, "p", "d", "D", squad="api", depends_on=["c"])
        db.add_task(self.conn, "p", "e", "E", squad="api", owner="you")

        def slugs(**kw):
            return [t["slug"] for t in db.ready_tasks(self.conn, "p", **kw)]
        self.assertEqual(slugs(), ["a", "b", "c"])
        self.assertEqual(slugs(squad=None), ["a", "b", "c"])
        self.assertEqual(slugs(squad="api"), ["a"])
        self.assertEqual(slugs(squad="ui"), ["b"])
        self.assertEqual(slugs(squad=""), ["c"])
        self.assertEqual(slugs(squad="nope"), [])
        db.update_task(self.conn, "p", "c", status="done")
        self.assertEqual(slugs(squad="api"), ["a", "d"])

    def test_remove(self):
        db.add_task(self.conn, "p", "a", "A", squad="api")
        db.add_task(self.conn, "p", "b", "B", squad="api")
        db.update_task(self.conn, "p", "b", status="done")
        with self.assertRaises(ValueError) as cm:
            squads.remove_squad(self.conn, "p", "api")
        self.assertIn("a", str(cm.exception))
        self.assertIsNotNone(squads.get_squad(self.conn, "p", "api"))
        r = squads.remove_squad(self.conn, "p", "api", force=True)
        self.assertEqual(r["unassigned"], ["a", "b"])
        self.assertIsNone(squads.get_squad(self.conn, "p", "api"))
        self.assertIsNone(db.get_task(self.conn, "p", "a")["squad"])
        self.assertIsNone(db.get_task(self.conn, "p", "b")["squad"])
        ev = self.events()[-1]
        self.assertEqual((ev["data"]["action"], ev["data"]["force"]),
                         ("remove", True))
        # Only done tasks: no force needed.
        db.add_task(self.conn, "p", "c", "C", squad="ui")
        db.update_task(self.conn, "p", "c", status="done")
        self.assertEqual(squads.remove_squad(self.conn, "p", "ui")
                         ["unassigned"], ["c"])
        # Empty squad.
        squads.add_squad(self.conn, "p", "x")
        self.assertEqual(squads.remove_squad(self.conn, "p", "x")
                         ["unassigned"], [])
        with self.assertRaises(KeyError):
            squads.remove_squad(self.conn, "p", "x")


class TestScope(SquadsTestCase):
    def setUp(self):
        super().setUp()
        squads.add_squad(self.conn, "p", "api", scope=["src/api/*", "docs/api"])
        squads.add_squad(self.conn, "p", "core", scope=["src/*"])
        squads.add_squad(self.conn, "p", "web", scope=["*.html"])

    def which(self, path):
        return squads.squad_of_path(self.conn, "p", path)

    def test_matching(self):
        self.assertEqual(self.which("src/api/handlers/x.py"), "api")
        self.assertEqual(self.which("./src/api/x.py"), "api")
        self.assertEqual(self.which("src/lib/x.py"), "core")
        self.assertEqual(self.which("docs/api/index.md"), "api")
        self.assertEqual(self.which("docs/api"), "api")
        self.assertIsNone(self.which("docs/apiary/x"))
        self.assertIsNone(self.which("README.md"))
        self.assertEqual(self.which("index.html"), "web")
        # Longest pattern wins: "*.html" (6 chars) over "src/*" (5).
        self.assertEqual(self.which("src/x.html"), "web")

    def test_ambiguity(self):
        squads.add_squad(self.conn, "p", "ui", scope=["src/*"])
        with self.assertRaises(ValueError) as cm:
            self.which("src/lib/x.py")
        msg = str(cm.exception)
        self.assertIn("core", msg)
        self.assertIn("ui", msg)
        # The longer pattern still resolves unambiguously.
        self.assertEqual(self.which("src/api/x.py"), "api")

    def test_no_squads(self):
        self.assertIsNone(squads.squad_of_path(self.conn, "other", "src/x"))


class TestRollup(SquadsTestCase):
    def test_rollup(self):
        squads.add_squad(self.conn, "p", "ui", goal="pages")
        squads.add_squad(self.conn, "p", "api", goal="http")
        db.add_task(self.conn, "p", "a", "A", squad="api")
        db.add_task(self.conn, "p", "b", "B", squad="api")
        db.add_task(self.conn, "p", "c", "C", squad="api", owner="you")
        db.add_task(self.conn, "p", "d", "D", squad="ui")
        db.add_task(self.conn, "p", "e", "E")
        db.add_task(self.conn, "p", "f", "F")
        db.update_task(self.conn, "p", "b", status="in_progress")
        db.update_task(self.conn, "p", "d", status="blocked")
        db.update_task(self.conn, "p", "f", status="done")

        rows = squads.rollup(self.conn, "p")
        self.assertEqual([r["name"] for r in rows],
                         ["api", "ui", "(supervisor)"])
        api, ui, sup = rows
        self.assertEqual(api["counts"], {"backlog": 2, "in_progress": 1,
                                         "review": 0, "blocked": 0,
                                         "done": 0})
        self.assertEqual((api["goal"], api["status"], api["needs_you"],
                          api["ready"], api["in_progress"],
                          api["open_total"], api["supervisor"]),
                         ("http", "idle", 1, ["a"], ["b"], 3, False))
        # d is blocked with owner pm: an escalation, not needs-you.
        self.assertEqual((ui["needs_you"], ui["needs_you_tasks"],
                          ui["escalations"], ui["escalation_tasks"],
                          ui["ready"]), (0, [], 1, ["d"], []))
        self.assertEqual((sup["goal"], sup["status"], sup["supervisor"],
                          sup["counts"]["done"], sup["ready"],
                          sup["needs_you"]),
                         ("ship it", None, True, 1, ["e"], 0))

    def test_rollup_empty(self):
        rows = squads.rollup(self.conn, "p")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], squads.SUPERVISOR)
        self.assertEqual(rows[0]["open_total"], 0)


if __name__ == "__main__":
    unittest.main()
