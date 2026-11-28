import os
import pathlib
import sqlite3
import tempfile
import unittest
from unittest import mock

from pmtool import db


class DBTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.tmp.name) / "sub" / "pm.db"
        self.env = mock.patch.dict(os.environ, {"PM_DB": str(self.path)})
        self.env.start()
        self.conn = db.connect(self.path)

    def tearDown(self):
        self.conn.close()
        self.env.stop()
        self.tmp.cleanup()

    def project(self, name="proj", **kw):
        return db.upsert_project(self.conn, name, **kw)


class TestHelpers(DBTestCase):
    def test_db_path_env(self):
        self.assertEqual(db.db_path(), self.path)

    def test_db_path_default(self):
        # Never the real home: what db_path picks depends on which folders
        # exist there (see docs/storage.md, "Where pm's files live").
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, {"HOME": home}, clear=True):
            home = pathlib.Path(home).resolve()
            # A fresh install uses the ServicePM home.
            self.assertEqual(pathlib.Path(db.db_path()).resolve(),
                             home / ".servicepm" / "pm.db")
            # Data still in the old home, not migrated: pm keeps using it.
            old = home / ".claude" / "pm"
            old.mkdir(parents=True)
            (old / "pm.db").write_bytes(b"")
            self.assertEqual(pathlib.Path(db.db_path()).resolve(),
                             old / "pm.db")

    def test_connect_creates_dirs_and_pragmas(self):
        self.assertTrue(self.path.exists())
        self.assertEqual(
            self.conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        self.assertEqual(
            self.conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_connect_default_uses_env(self):
        conn = db.connect()
        try:
            self.assertEqual(db.list_projects(conn), [])
        finally:
            conn.close()

    def test_migrate_twice_is_noop(self):
        v = db.migrate(self.conn)
        self.assertEqual(v, len(db.MIGRATIONS))
        self.project()
        db.add_task(self.conn, "proj", "a", "A")
        self.conn.close()
        self.conn = db.connect(self.path)
        self.assertEqual(db.migrate(self.conn), v)
        self.assertEqual(db.migrate(self.conn), v)
        self.assertEqual(len(db.list_tasks(self.conn)), 1)
        tables = {r[0] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"projects", "tasks", "task_deps", "events"} <= tables)

    def test_now_format(self):
        self.assertRegex(db.now(), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_slugify(self):
        self.assertEqual(db.slugify("Hello, World!"), "hello-world")
        self.assertEqual(db.slugify("  a__b--c  "), "a-b-c")
        self.assertEqual(db.slugify("Ünïcode Stuff"), "n-code-stuff")
        long = db.slugify("word " * 30)
        self.assertLessEqual(len(long), 48)
        self.assertFalse(long.endswith("-"))
        self.assertRegex(long, r"^[a-z0-9-]+$")

    def test_task_id(self):
        self.assertEqual(db.task_id("p", "s"), "p--s")


class TestProjects(DBTestCase):
    def test_upsert_create_and_update(self):
        p = self.project(goal="g", base="main", prefers_pr=True)
        self.assertEqual(p["goal"], "g")
        self.assertEqual(p["prefers_pr"], 1)
        self.assertIsInstance(p, dict)
        p2 = self.project(goal="g2")
        self.assertEqual(p2["goal"], "g2")
        self.assertEqual(p2["base"], "main")
        evs = db.list_events(self.conn, "proj")
        self.assertEqual([e["kind"] for e in evs], ["project", "project"])
        self.assertEqual(evs[0]["data"]["changes"]["goal"],
                         {"old": "g", "new": "g2"})

    def test_unknown_field(self):
        with self.assertRaises(ValueError):
            self.project(nope=1)
        self.assertIsNone(db.get_project(self.conn, "proj"))

    def test_get_and_list(self):
        self.assertIsNone(db.get_project(self.conn, "x"))
        self.project("b")
        self.project("a")
        self.assertEqual([p["name"] for p in db.list_projects(self.conn)],
                         ["a", "b"])


class TestTasks(DBTestCase):
    def setUp(self):
        super().setUp()
        self.project()

    def test_add_and_get(self):
        t = db.add_task(self.conn, "proj", "first", "First", detail="d",
                        priority="P0", owner="worker", depends_on=["x"])
        self.assertEqual(t["id"], "proj--first")
        self.assertEqual(t["status"], "backlog")
        self.assertEqual(t["depends_on"], ["x"])
        self.assertEqual(db.get_task(self.conn, "proj", "first"), t)
        self.assertIsNone(db.get_task(self.conn, "proj", "nope"))
        ev = db.list_events(self.conn, task_id="proj--first")
        self.assertEqual(ev[0]["kind"], "task_add")

    def test_add_missing_project(self):
        with self.assertRaises(ValueError):
            db.add_task(self.conn, "ghost", "a", "A")

    def test_add_duplicate_slug(self):
        db.add_task(self.conn, "proj", "a", "A")
        with self.assertRaises(ValueError):
            db.add_task(self.conn, "proj", "a", "Again")
        # same slug in another project is fine
        self.project("other")
        db.add_task(self.conn, "other", "a", "A")

    def test_add_enum_validation(self):
        with self.assertRaisesRegex(ValueError, "priority"):
            db.add_task(self.conn, "proj", "a", "A", priority="P9")
        with self.assertRaisesRegex(ValueError, "owner"):
            db.add_task(self.conn, "proj", "a", "A", owner="bob")
        self.assertEqual(db.list_tasks(self.conn), [])

    def test_list_tasks_order_and_filter(self):
        db.add_task(self.conn, "proj", "c", "C", priority="P2")
        db.add_task(self.conn, "proj", "a", "A", priority="P1")
        db.add_task(self.conn, "proj", "b", "B", priority="P0")
        db.add_task(self.conn, "proj", "d", "D", priority="P1")
        self.project("other")
        db.add_task(self.conn, "other", "z", "Z", priority="P0")
        slugs = [t["slug"] for t in db.list_tasks(self.conn, "proj")]
        self.assertEqual(slugs, ["b", "a", "d", "c"])
        self.assertEqual(len(db.list_tasks(self.conn)), 5)
        db.update_task(self.conn, "proj", "a", status="done")
        self.assertEqual(
            [t["slug"] for t in db.list_tasks(self.conn, "proj", "done")],
            ["a"])
        self.assertIn("depends_on", db.list_tasks(self.conn)[0])
        with self.assertRaises(ValueError):
            db.list_tasks(self.conn, status="weird")

    def test_update_fields_and_events(self):
        t0 = db.add_task(self.conn, "proj", "a", "A")
        with mock.patch.object(db, "now", return_value="2099-01-01T00:00:00Z"):
            t = db.update_task(self.conn, "proj", "a", title="A2",
                               branch="pm/a", notes="n")
        self.assertEqual(t["title"], "A2")
        self.assertEqual(t["branch"], "pm/a")
        self.assertEqual(t["updated"], "2099-01-01T00:00:00Z")
        self.assertEqual(t["created"], t0["created"])
        ev = db.list_events(self.conn, task_id="proj--a", limit=1)[0]
        self.assertEqual(ev["kind"], "update")
        self.assertEqual(ev["data"]["changes"]["title"],
                         {"old": "A", "new": "A2"})
        self.assertEqual(set(ev["data"]["changes"]),
                         {"title", "branch", "notes"})

    def test_update_status_event(self):
        db.add_task(self.conn, "proj", "a", "A")
        before = len(db.list_events(self.conn))
        db.update_task(self.conn, "proj", "a", status="in_progress",
                       owner="worker")
        evs = db.list_events(self.conn)
        self.assertEqual(len(evs), before + 1)
        self.assertEqual(evs[0]["kind"], "status")
        self.assertEqual(evs[0]["data"]["from"], "backlog")
        self.assertEqual(evs[0]["data"]["to"], "in_progress")

    def test_update_enum_validation(self):
        db.add_task(self.conn, "proj", "a", "A")
        for field, bad in (("status", "doing"), ("priority", "P3"),
                           ("owner", "me")):
            with self.assertRaisesRegex(ValueError, field):
                db.update_task(self.conn, "proj", "a", **{field: bad})
        with self.assertRaises(ValueError):
            db.update_task(self.conn, "proj", "a", colour="red")
        t = db.get_task(self.conn, "proj", "a")
        self.assertEqual((t["status"], t["priority"], t["owner"]),
                         ("backlog", "P1", "pm"))

    def test_update_missing(self):
        with self.assertRaises(KeyError):
            db.update_task(self.conn, "proj", "nope", title="x")

    def test_update_depends_on(self):
        db.add_task(self.conn, "proj", "a", "A", depends_on=["x"])
        t = db.update_task(self.conn, "proj", "a", depends_on=["y", "z"])
        self.assertEqual(t["depends_on"], ["y", "z"])
        ev = db.list_events(self.conn, limit=1)[0]
        self.assertEqual(ev["kind"], "update")
        self.assertIn("depends_on", ev["data"]["changes"])
        with self.assertRaises(ValueError):
            db.update_task(self.conn, "proj", "a", depends_on=["a"])

    def test_delete_task_cascades_deps(self):
        db.add_task(self.conn, "proj", "a", "A", depends_on=["b", "c"])
        db.delete_task(self.conn, "proj", "a")
        self.assertIsNone(db.get_task(self.conn, "proj", "a"))
        n = self.conn.execute("SELECT COUNT(*) FROM task_deps").fetchone()[0]
        self.assertEqual(n, 0)
        self.assertEqual(db.list_events(self.conn, limit=1)[0]["kind"],
                         "task_delete")
        with self.assertRaises(KeyError):
            db.delete_task(self.conn, "proj", "a")

    def test_project_delete_cascades_tasks(self):
        db.add_task(self.conn, "proj", "a", "A", depends_on=["b"])
        with self.conn:
            self.conn.execute("DELETE FROM projects WHERE name = 'proj'")
        self.assertEqual(db.list_tasks(self.conn), [])
        n = self.conn.execute("SELECT COUNT(*) FROM task_deps").fetchone()[0]
        self.assertEqual(n, 0)

    def test_check_constraints_in_schema(self):
        db.add_task(self.conn, "proj", "a", "A")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "UPDATE tasks SET status = 'bogus' WHERE id = 'proj--a'")
        self.conn.rollback()


class TestReady(DBTestCase):
    def setUp(self):
        super().setUp()
        self.project()

    def ready(self):
        return [t["slug"] for t in db.ready_tasks(self.conn, "proj")]

    def test_dependency_readiness(self):
        db.add_task(self.conn, "proj", "base", "Base")
        db.add_task(self.conn, "proj", "needs-base", "N", depends_on=["base"])
        db.add_task(self.conn, "proj", "needs-ghost", "G",
                    depends_on=["ghost"])
        self.assertEqual(self.ready(), ["base"])  # undone + missing deps
        db.update_task(self.conn, "proj", "base", status="in_progress")
        self.assertEqual(self.ready(), [])
        db.update_task(self.conn, "proj", "base", status="done")
        self.assertEqual(self.ready(), ["needs-base"])
        db.add_task(self.conn, "proj", "ghost", "Ghost")
        self.assertEqual(self.ready(), ["needs-base", "ghost"])
        db.update_task(self.conn, "proj", "ghost", status="done")
        self.assertEqual(self.ready(), ["needs-base", "needs-ghost"])

    def test_deleted_dep_is_not_done(self):
        db.add_task(self.conn, "proj", "base", "Base")
        db.add_task(self.conn, "proj", "x", "X", depends_on=["base"])
        db.update_task(self.conn, "proj", "base", status="done")
        self.assertEqual(self.ready(), ["x"])
        db.delete_task(self.conn, "proj", "base")
        self.assertEqual(self.ready(), [])

    def test_owner_you_excluded(self):
        db.add_task(self.conn, "proj", "mine", "M", owner="you")
        db.add_task(self.conn, "proj", "theirs", "T", owner="worker")
        self.assertEqual(self.ready(), ["theirs"])

    def test_priority_order(self):
        db.add_task(self.conn, "proj", "p2", "x", priority="P2")
        db.add_task(self.conn, "proj", "p1a", "x", priority="P1")
        db.add_task(self.conn, "proj", "p0", "x", priority="P0")
        db.add_task(self.conn, "proj", "p1b", "x", priority="P1")
        db.add_task(self.conn, "proj", "blocked", "x", priority="P0")
        db.update_task(self.conn, "proj", "blocked", status="blocked")
        self.assertEqual(self.ready(), ["p0", "p1a", "p1b", "p2"])

    def test_other_project_ignored(self):
        self.project("other")
        db.add_task(self.conn, "other", "a", "A")
        self.assertEqual(self.ready(), [])


class TestEvents(DBTestCase):
    def test_log_and_list(self):
        i1 = db.log_event(self.conn, "p", "note", data={"msg": "hi"})
        i2 = db.log_event(self.conn, "p", "note", task_id="p--a")
        db.log_event(self.conn, "q", "note")
        self.assertGreater(i2, i1)
        evs = db.list_events(self.conn, "p")
        self.assertEqual([e["id"] for e in evs], [i2, i1])
        self.assertEqual(evs[1]["data"], {"msg": "hi"})
        self.assertEqual(evs[0]["data"], {})
        self.assertEqual(len(db.list_events(self.conn, task_id="p--a")), 1)
        self.assertEqual(len(db.list_events(self.conn, limit=2)), 2)
        self.assertEqual(len(db.list_events(self.conn)), 3)

    def test_every_write_logs_event(self):
        db.upsert_project(self.conn, "p")
        db.add_task(self.conn, "p", "a", "A")
        db.update_task(self.conn, "p", "a", notes="x")
        db.update_task(self.conn, "p", "a", status="done")
        db.delete_task(self.conn, "p", "a")
        kinds = [e["kind"] for e in db.list_events(self.conn, "p")]
        self.assertEqual(kinds, ["task_delete", "status", "update",
                                 "task_add", "project"])

    def test_write_is_committed(self):
        db.upsert_project(self.conn, "p")
        db.add_task(self.conn, "p", "a", "A")
        other = db.connect(self.path)
        try:
            self.assertIsNotNone(db.get_task(other, "p", "a"))
            self.assertEqual(len(db.list_events(other, "p")), 2)
        finally:
            other.close()


class TestEventsSince(DBTestCase):
    def setUp(self):
        super().setUp()
        self.ids = [
            db.log_event(self.conn, "p", "a"),
            db.log_event(self.conn, "q", "b"),
            db.log_event(self.conn, "p", "c", task_id="p--x"),
            db.log_event(self.conn, "p", "d"),
            db.log_event(self.conn, "q", "e", task_id="q--y"),
            db.log_event(self.conn, "p", "f", task_id="p--x"),
        ]

    def ids_of(self, evs):
        return [e["id"] for e in evs]

    def test_since_oldest_first(self):
        i = self.ids
        self.assertEqual(self.ids_of(db.list_events(self.conn, since=i[1])),
                         i[2:])
        self.assertEqual(self.ids_of(db.list_events(self.conn, since=0)), i)
        self.assertEqual(db.list_events(self.conn, since=i[-1]), [])

    def test_without_since_unchanged(self):
        self.assertEqual(self.ids_of(db.list_events(self.conn)),
                         self.ids[::-1])
        self.assertEqual(self.ids_of(db.list_events(self.conn, limit=2)),
                         self.ids[:-3:-1])

    def test_since_with_project_and_task(self):
        i = self.ids
        self.assertEqual(
            self.ids_of(db.list_events(self.conn, "p", since=i[0])),
            [i[2], i[3], i[5]])
        self.assertEqual(
            self.ids_of(db.list_events(self.conn, "q", since=i[1])), [i[4]])
        self.assertEqual(
            self.ids_of(db.list_events(self.conn, task_id="p--x",
                                       since=i[2])), [i[5]])
        self.assertEqual(
            self.ids_of(db.list_events(self.conn, "p", task_id="p--x",
                                       since=0)), [i[2], i[5]])

    def test_since_limit_and_more(self):
        i = self.ids
        evs = db.list_events(self.conn, since=i[0], limit=2)
        self.assertEqual(self.ids_of(evs), [i[1], i[2]])
        # limit + 1 probe, as the server does, to compute "more"
        self.assertEqual(len(db.list_events(self.conn, since=i[3],
                                            limit=3)), 2)
        self.assertEqual(len(db.list_events(self.conn, since=i[2],
                                            limit=3)), 3)
        self.assertEqual(len(db.list_events(self.conn, since=0,
                                            limit=None)), 6)

    def test_since_validation(self):
        for bad in (-1, "3", 1.5, True, False):
            with self.assertRaises(ValueError):
                db.list_events(self.conn, since=bad)

    def test_latest_event_id(self):
        self.assertEqual(db.latest_event_id(self.conn), self.ids[-1])
        self.assertEqual(db.latest_event_id(self.conn, "p"), self.ids[5])
        self.assertEqual(db.latest_event_id(self.conn, "q"), self.ids[4])
        self.assertEqual(db.latest_event_id(self.conn, "none"), 0)

    def test_latest_event_id_empty(self):
        self.conn.execute("DELETE FROM events")
        self.assertEqual(db.latest_event_id(self.conn), 0)


class TestMigrationV2(unittest.TestCase):
    def test_v1_db_migrates_in_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "old.db"
            old = sqlite3.connect(str(path))
            old.executescript("BEGIN;\n" + db.MIGRATIONS[0]
                              + "\nPRAGMA user_version = 1;\nCOMMIT;")
            old.execute("INSERT INTO projects (name, goal, prefers_pr, updated)"
                        " VALUES ('legacy', 'keep me', 1, '2024-01-01T00:00:00Z')")
            old.execute("INSERT INTO tasks (id, project, slug, title, created,"
                        " updated) VALUES ('legacy--t', 'legacy', 't', 'T',"
                        " 'x', 'x')")
            old.commit()
            old.close()

            conn = db.connect(path)
            try:
                self.assertEqual(
                    conn.execute("PRAGMA user_version").fetchone()[0],
                    len(db.MIGRATIONS))
                p = db.get_project(conn, "legacy")
                self.assertEqual((p["goal"], p["prefers_pr"], p["auto_merge"]),
                                 ("keep me", 1, 1))
                self.assertEqual((p["max_workers"], p["worker_model"]),
                                 (6, "opus"))
                self.assertEqual(db.get_task(conn, "legacy", "t")["title"], "T")
                db.upsert_project(conn, "legacy", auto_merge=False)
                self.assertEqual(db.get_project(conn, "legacy")["auto_merge"], 0)
            finally:
                conn.close()

    def test_new_project_defaults_auto_merge_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(pathlib.Path(tmp) / "n.db")
            try:
                self.assertEqual(db.upsert_project(conn, "p")["auto_merge"], 1)
                self.assertEqual(db.upsert_project(
                    conn, "q", auto_merge=0)["auto_merge"], 0)
                p = db.upsert_project(conn, "r", max_workers="3",
                                      worker_model=" sonnet ")
                self.assertEqual((p["max_workers"], p["worker_model"]),
                                 (3, "sonnet"))
                for bad in (0, -1, True, 2.5, "x", None):
                    with self.assertRaises(ValueError):
                        db.upsert_project(conn, "r", max_workers=bad)
                for bad in ("", "  ", None, 3):
                    with self.assertRaises(ValueError):
                        db.upsert_project(conn, "r", worker_model=bad)
            finally:
                conn.close()

if __name__ == "__main__":
    unittest.main()
