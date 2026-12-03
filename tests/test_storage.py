"""v7 storage foundations: the migration, the storage modules (comments,
sprint_updates, views, prefs, inbox, models, requests_store), the prefs
API (GET/PUT /api/prefs) and ``pm prefs``."""
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from unittest import mock

from pmtool import (comments, db, inbox, models, prefs, requests_store,
                    sprint_updates, views)
from tests import migration_rows
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase

NEW_TABLES = ("comments", "sprint_updates", "views", "favourites",
              "inbox_state", "inbox_seen", "prefs", "models", "requests",
              "request_messages")


def v7_index():
    for i, step in enumerate(db.MIGRATIONS):
        sql = step if isinstance(step, str) else step[0]
        if "CREATE TABLE comments" in sql:
            return i
    raise AssertionError("no v7 migration")


class DBCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.conn = db.connect(os.path.join(self._tmp.name, "pm.db"))
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "alpha")
        db.upsert_project(self.conn, "beta")
        db.add_task(self.conn, "alpha", "api", "Build the API")
        db.add_task(self.conn, "alpha", "ui", "Build the UI")
        db.add_task(self.conn, "beta", "docs", "Docs")

    def events(self, kind):
        return [e for e in db.list_events(self.conn, None, limit=1000)
                if e["kind"] == kind]

    def count(self, table):
        return self.conn.execute("SELECT COUNT(*) FROM %s" % table) \
            .fetchone()[0]


# ---------------------------------------------------------------- migration

class TestMigrationV7(unittest.TestCase):
    def test_is_v7_one_step_and_additive(self):
        idx = v7_index()
        self.assertEqual(idx, 6)
        self.assertGreaterEqual(len(db.MIGRATIONS), 7)  # v8+ append
        sql = db.MIGRATIONS[idx]
        self.assertIsInstance(sql, str)
        self.assertNotRegex(sql, r"(?i)\b(DROP|DELETE FROM|UPDATE \w+ SET)\b")
        self.assertNotRegex(sql, r"(?i)ALTER TABLE \w+ (RENAME|DROP)")

    def test_v6_db_with_data_upgrades(self):
        idx = v7_index()
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "v6.db"
            old = sqlite3.connect(str(path))
            old.row_factory = sqlite3.Row
            old.execute("PRAGMA foreign_keys = ON")
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:idx]):
                self.assertEqual(db.migrate(old), 6)
                db.upsert_project(old, "legacy", worker_model="sonnet")
                db.upsert_project(old, "other", worker_model="my-model")
                for i in range(60):
                    db.add_task(old, "legacy", "t%d" % i, "T%d" % i,
                                labels=["bug"] if i % 2 else ())
                db.update_task(old, "legacy", "t1", status="done",
                               depends_on=["t0"])
                db.add_sprint(old, "legacy", "S1")
            events = old.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            tasks_before = migration_rows.take(old, "tasks", order="id")
            old.close()

            conn = db.connect(path)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version")
                                 .fetchone()[0], len(db.MIGRATIONS))
                self.assertEqual(migration_rows.now(conn, tasks_before),
                                 tasks_before.rows)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM events")
                                 .fetchone()[0], events)
                self.assertEqual(db.get_task(conn, "legacy", "t1")
                                 ["depends_on"], ["t0"])
                self.assertEqual(db.get_project(conn, "legacy")
                                 ["archive_after_days"], 14)
                names = [m["name"] for m in models.list_models(conn)]
                self.assertEqual(names, ["haiku", "my-model", "opus",
                                         "sonnet"])
                for t in NEW_TABLES:
                    conn.execute("SELECT * FROM %s" % t)
                self.assertEqual(conn.execute("PRAGMA foreign_key_check")
                                 .fetchall(), [])
                self.assertEqual(conn.execute("PRAGMA integrity_check")
                                 .fetchone()[0], "ok")
                comments.add_comment(conn, "legacy", "t3", "hello")
            finally:
                conn.close()
            conn = db.connect(path)  # second connect: no-op
            try:
                self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
                self.assertEqual(len(models.list_models(conn)), 4)
                self.assertEqual(len(comments.list_comments(
                    conn, "legacy", "t3")), 1)
            finally:
                conn.close()

    def test_fresh_db_seeds_claude_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect(os.path.join(tmp, "pm.db"))
            try:
                ms = {m["name"]: m for m in models.list_models(conn)}
                self.assertEqual(sorted(ms), ["haiku", "opus", "sonnet"])
                for m in ms.values():
                    self.assertEqual((m["provider"], m["runner"],
                                      m["model_id"], m["enabled"],
                                      m["has_key"], m["key_hint"]),
                                     ("anthropic", "agent", m["name"], True,
                                      False, ""))
                # The default worker_model is a registered model.
                db.upsert_project(conn, "p")
                self.assertIsNotNone(models.get_model(
                    conn, db.get_project(conn, "p")["worker_model"]))
            finally:
                conn.close()


# ---------------------------------------------------------------- comments

class TestComments(DBCase):
    def test_crud_and_events(self):
        c = comments.add_comment(self.conn, "alpha", "api", "  First!  ")
        self.assertEqual((c["body"], c["author"], c["slug"], c["edited"]),
                         ("First!", "you", "api", None))
        comments.add_comment(self.conn, "alpha", "api", "ok", author="pm")
        comments.add_comment(self.conn, "alpha", "ui", "x", author="worker")
        self.assertEqual([x["body"] for x in comments.list_comments(
            self.conn, "alpha", "api")], ["First!", "ok"])
        self.assertEqual(comments.comment_counts(self.conn, "alpha"),
                         {"api": 2, "ui": 1})
        e = comments.edit_comment(self.conn, "alpha", c["id"], "Edited")
        self.assertEqual(e["body"], "Edited")
        self.assertIsNotNone(e["edited"])
        comments.delete_comment(self.conn, "alpha", c["id"])
        with self.assertRaises(KeyError):
            comments.get_comment(self.conn, "alpha", c["id"])
        self.assertEqual(len(self.events("comment_add")), 3)
        self.assertEqual(len(self.events("comment_edit")), 1)
        self.assertEqual(len(self.events("comment_delete")), 1)
        self.assertEqual(self.events("comment_add")[-1]["task_id"],
                         "alpha--api")

    def test_validation(self):
        for bad in ("", "   ", "x" * (16 * 1024 + 1), 5, "a\x00b"):
            with self.assertRaises(ValueError):
                comments.add_comment(self.conn, "alpha", "api", bad)
        with self.assertRaises(ValueError):
            comments.add_comment(self.conn, "alpha", "api", "x",
                                 author="assistant")
        with self.assertRaises(KeyError):
            comments.add_comment(self.conn, "alpha", "nope", "x")
        with self.assertRaises(KeyError):
            comments.add_comment(self.conn, "nope", "api", "x")
        c = comments.add_comment(self.conn, "alpha", "api", "line\nbreak")
        self.assertEqual(c["body"], "line\nbreak")
        # Another project can't reach it.
        with self.assertRaises(KeyError):
            comments.delete_comment(self.conn, "beta", c["id"])

    def test_task_drop_removes_comments_favourites_inbox(self):
        comments.add_comment(self.conn, "alpha", "api", "a")
        comments.add_comment(self.conn, "alpha", "api", "b")
        comments.add_comment(self.conn, "alpha", "ui", "keep")
        views.add_favourite(self.conn, "alpha", "task", "api")
        views.add_favourite(self.conn, "alpha", "task", "ui")
        inbox.mark_read(self.conn, "alpha", "task:api:review")
        inbox.snooze(self.conn, "alpha", "task:api", "2030-01-01T00:00:00Z")
        inbox.mark_read(self.conn, "alpha", "task:ui")
        db.delete_task(self.conn, "alpha", "api")
        self.assertEqual(self.count("comments"), 1)
        self.assertEqual([f["ref"] for f in views.list_favourites(
            self.conn, "alpha")], ["ui"])
        self.assertEqual(list(inbox.inbox_state(self.conn, "alpha")
                              ["items"]), ["task:ui"])
        ev = self.events("task_delete")[0]["data"]
        self.assertEqual((ev["comments"], ev["favourites"],
                          ev["inbox_items"]), (2, 1, 2))

    def test_cli_task_drop_cascades(self):
        # Also via a connection without foreign keys: delete_task is explicit.
        comments.add_comment(self.conn, "alpha", "api", "a")
        self.conn.execute("PRAGMA foreign_keys = OFF")
        db.delete_task(self.conn, "alpha", "api")
        self.assertEqual(self.count("comments"), 0)


# ---------------------------------------------------------------- sprints

class TestSprintUpdates(DBCase):
    def test_crud(self):
        db.add_sprint(self.conn, "alpha", "S1")
        db.add_sprint(self.conn, "alpha", "S2")
        a = sprint_updates.add_sprint_update(self.conn, "alpha", "S1",
                                             "on-track", "fine")
        b = sprint_updates.add_sprint_update(self.conn, "alpha", "S1",
                                             "at-risk", author="you")
        sprint_updates.add_sprint_update(self.conn, "alpha", "S2",
                                         "off-track", "bad")
        self.assertEqual(a["author"], "pm")
        self.assertEqual(b["body"], "")
        self.assertEqual([u["id"] for u in sprint_updates.list_sprint_updates(
            self.conn, "alpha", "S1")], [b["id"], a["id"]])
        self.assertEqual(len(sprint_updates.list_sprint_updates(
            self.conn, "alpha")), 3)
        self.assertEqual(sprint_updates.latest_sprint_update(
            self.conn, "alpha", "S1")["health"], "at-risk")
        sprint_updates.delete_sprint_update(self.conn, "alpha", b["id"])
        self.assertEqual(sprint_updates.latest_sprint_update(
            self.conn, "alpha", "S1")["id"], a["id"])
        self.assertEqual(len(self.events("sprint_update")), 3)
        self.assertEqual(len(self.events("sprint_update_delete")), 1)

    def test_validation(self):
        db.add_sprint(self.conn, "alpha", "S1")
        with self.assertRaises(ValueError):
            sprint_updates.add_sprint_update(self.conn, "alpha", "S1", "ok")
        with self.assertRaises(KeyError):
            sprint_updates.add_sprint_update(self.conn, "alpha", "nope",
                                             "on-track")
        with self.assertRaises(ValueError):
            sprint_updates.add_sprint_update(self.conn, "alpha", "S1",
                                             "on-track", "x" * 20000)
        self.assertIsNone(sprint_updates.latest_sprint_update(
            self.conn, "alpha", "S1"))


# ---------------------------------------------------------------- views

class TestViews(DBCase):
    def test_crud_and_favourites(self):
        v = views.add_view(self.conn, "alpha", "  My  P0s ",
                           {"pri": ["P1", "P0", "P0"], "q": "api",
                            "labels": ["Bug"], "needs_you": True})
        self.assertEqual(v["name"], "My P0s")
        self.assertEqual(v["definition"], {"pri": ["P0", "P1"], "q": "api",
                                           "labels": ["bug"],
                                           "needs_you": True})
        self.assertEqual(v["position"], 1)
        w = views.add_view(self.conn, "alpha", "Mine", {"owner": ["you"]})
        self.assertEqual(w["position"], 2)
        views.add_view(self.conn, "beta", "Mine", {})  # unique per project
        with self.assertRaises(ValueError):
            views.add_view(self.conn, "alpha", "mine".title(), {})
        u = views.update_view(self.conn, "alpha", w["id"], name="Yours",
                              position=0)
        self.assertEqual([x["name"] for x in views.list_views(
            self.conn, "alpha")], ["Yours", "My P0s"])
        self.assertEqual(u["definition"], {"owner": ["you"]})
        with self.assertRaises(ValueError):
            views.update_view(self.conn, "alpha", w["id"], name="My P0s")

        views.add_favourite(self.conn, "alpha", "view", v["id"])
        views.add_favourite(self.conn, "alpha", "task", "api")
        views.add_favourite(self.conn, "alpha", "task", "api")  # idempotent
        self.assertTrue(views.is_favourite(self.conn, "alpha", "view",
                                           v["id"]))
        self.assertEqual([(f["kind"], f["ref"]) for f in views.list_favourites(
            self.conn, "alpha")], [("view", str(v["id"])), ("task", "api")])
        views.add_favourite(self.conn, "alpha", "task", "api", position=0)
        self.assertEqual(views.list_favourites(self.conn, "alpha")[0]["ref"],
                         "api")
        views.delete_view(self.conn, "alpha", v["id"])
        self.assertEqual([f["ref"] for f in views.list_favourites(
            self.conn, "alpha")], ["api"])
        self.assertTrue(views.remove_favourite(self.conn, "alpha", "task",
                                               "api"))
        self.assertFalse(views.remove_favourite(self.conn, "alpha", "task",
                                                "api"))
        for kind in ("view_add", "view_update", "view_delete",
                     "favourite_add", "favourite_move", "favourite_remove"):
            self.assertTrue(self.events(kind), kind)

    def test_definition_validation(self):
        for bad in ([], "x", {"nope": 1}, {"pri": ["P9"]}, {"pri": "P0"},
                    {"q": 3}, {"q": "x" * 201}, {"needs_you": "yes"},
                    {"labels": ["!!"]}):
            with self.assertRaises(ValueError, msg=repr(bad)):
                views.add_view(self.conn, "alpha", "v", bad)
        self.assertEqual(views.clean_definition({"sprint": None,
                                                 "squad": ""}),
                         {"sprint": None, "squad": ""})
        for bad in ("", "  ", "x" * 65, "a\x01"):
            with self.assertRaises(ValueError):
                views.add_view(self.conn, "alpha", bad, {})
        with self.assertRaises(KeyError):
            views.add_view(self.conn, "nope", "v", {})
        with self.assertRaises(KeyError):
            views.add_favourite(self.conn, "alpha", "task", "nope")
        with self.assertRaises(KeyError):
            views.add_favourite(self.conn, "alpha", "view", 999)
        with self.assertRaises(ValueError):
            views.add_favourite(self.conn, "alpha", "sprint", "x")


# ---------------------------------------------------------------- prefs

class TestPrefs(DBCase):
    def test_merge_and_unset(self):
        prefs.set_pref(self.conn, "global", "board.density", "comfy")
        prefs.set_pref(self.conn, "global", "theme", {"accent": "blue"})
        prefs.set_pref(self.conn, "project", "board.density", "compact",
                       project="alpha")
        self.assertEqual(prefs.get_prefs(self.conn, "alpha"),
                         {"board.density": "compact",
                          "theme": {"accent": "blue"}})
        self.assertEqual(prefs.get_prefs(self.conn, "beta")["board.density"],
                         "comfy")
        self.assertEqual(prefs.get_pref(self.conn, "x", "alpha", 7), 7)
        view = prefs.prefs_view(self.conn, "alpha")
        self.assertEqual(view["overrides"], {"board.density": "compact"})
        prefs.set_pref(self.conn, "project", "board.density", None,
                       project="alpha")
        self.assertEqual(prefs.get_pref(self.conn, "board.density", "alpha"),
                         "comfy")
        self.assertFalse(prefs.unset_pref(self.conn, "project",
                                          "board.density", "alpha"))
        # Unchanged value: no event.
        n = len(self.events("pref_set"))
        prefs.set_pref(self.conn, "global", "theme", {"accent": "blue"})
        self.assertEqual(len(self.events("pref_set")), n)
        self.assertEqual(n, 3)
        self.assertEqual(len(self.events("pref_unset")), 1)
        glob = [e for e in self.events("pref_set")
                if e["data"]["scope"] == "global"]
        self.assertTrue(all(e["project"] == "" for e in glob))

    def test_validation(self):
        for key in ("", "A", "a b", "x" * 65, "ü", None):
            with self.assertRaises(ValueError):
                prefs.set_pref(self.conn, "global", key, 1)
        with self.assertRaises(ValueError):
            prefs.set_pref(self.conn, "team", "k", 1)
        with self.assertRaises(ValueError):
            prefs.set_pref(self.conn, "global", "k", 1, project="alpha")
        with self.assertRaises(ValueError):
            prefs.set_pref(self.conn, "project", "k", 1)
        with self.assertRaises(KeyError):
            prefs.set_pref(self.conn, "project", "k", 1, project="nope")
        with self.assertRaises(ValueError):
            prefs.set_pref(self.conn, "global", "k", "x" * (16 * 1024))
        with self.assertRaises(ValueError):
            prefs.set_pref(self.conn, "global", "k", float("nan"))
        with self.assertRaises(ValueError):
            prefs.set_pref(self.conn, "global", "k", {1, 2})
        big = "x" * 1000
        prefs.set_pref(self.conn, "global", "k", big)
        self.assertEqual(self.events("pref_set")[0]["data"]["bytes"], 1002)


# ---------------------------------------------------------------- inbox

class TestInbox(DBCase):
    def test_state(self):
        st = inbox.inbox_state(self.conn, "alpha")
        self.assertEqual((st["last_seen"], st["last_event_id"], st["items"]),
                         (None, 0, {}))
        r = inbox.mark_read(self.conn, "alpha", "task:api:review")
        self.assertEqual(r["task_id"], "alpha--api")
        self.assertIsNotNone(r["read_at"])
        inbox.mark_read(self.conn, "alpha", "task:api:review")  # no-op
        self.assertEqual(len(self.events("inbox_read")), 1)
        s = inbox.snooze(self.conn, "alpha", "event:12",
                         "2030-01-01T09:00:00Z")
        self.assertIsNone(s["task_id"])
        self.assertIsNone(inbox.snooze(self.conn, "alpha", "event:12", None))
        self.assertIsNone(inbox.mark_read(self.conn, "alpha",
                                          "task:api:review", read=False))
        inbox.mark_read(self.conn, "alpha", "task:ui")
        self.assertTrue(inbox.clear_item(self.conn, "alpha", "task:ui"))
        self.assertFalse(inbox.clear_item(self.conn, "alpha", "task:ui"))
        self.assertEqual(inbox.inbox_state(self.conn, "alpha")["items"], {})
        latest = db.latest_event_id(self.conn, "alpha")
        seen = inbox.set_last_seen(self.conn, "alpha")
        self.assertEqual(seen["last_event_id"], latest)
        st = inbox.inbox_state(self.conn, "alpha")
        self.assertEqual(st["last_event_id"], latest)
        inbox.set_last_seen(self.conn, "alpha", 3)
        self.assertEqual(inbox.inbox_state(self.conn, "alpha")
                         ["last_event_id"], 3)

    def test_validation(self):
        for key in ("", "a b", "x" * 201, 5):
            with self.assertRaises(ValueError):
                inbox.mark_read(self.conn, "alpha", key)
        with self.assertRaises(KeyError):
            inbox.mark_read(self.conn, "alpha", "task:nope")
        with self.assertRaises(KeyError):
            inbox.mark_read(self.conn, "nope", "event:1")
        with self.assertRaises(ValueError):
            inbox.snooze(self.conn, "alpha", "event:1", "tomorrow")
        with self.assertRaises(ValueError):
            inbox.set_last_seen(self.conn, "alpha", -1)


# ---------------------------------------------------------------- models

class TestModels(DBCase):
    def test_no_column_can_hold_a_key(self):
        cols = [r["name"] for r in self.conn.execute(
            "PRAGMA table_info(models)")]
        self.assertIn("has_key", cols)
        self.assertIn("key_hint", cols)
        self.assertIn("api_key_env", cols)
        risky = [c for c in cols if any(w in c for w in (
            "key", "secret", "token", "password", "credential"))]
        self.assertEqual(sorted(risky), ["api_key_env", "has_key",
                                         "key_hint"])
        # key_hint holds at most 4 characters, even bypassing the module.
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("UPDATE models SET key_hint = 'sk-abcdef'"
                              " WHERE name = 'opus'")
        # The scheduler has a SHA-256 digest column for its tick token.
        for invalid_digest in ("abcd", "g" * 64):
            with self.assertRaises(sqlite3.IntegrityError):
                self.conn.execute("UPDATE skill_scheduler SET tick_token_hash = ?",
                                  (invalid_digest,))
        # No column of any table is a key store (prefs.key is a pref name).
        for (table,) in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"):
            for r in self.conn.execute("PRAGMA table_info(%s)" % table):
                if (table, r["name"]) == ("skill_scheduler", "tick_token_hash"):
                    continue
                self.assertNotRegex(
                    r["name"], r"(?i)api_key$|secret|token|password")

    def test_crud(self):
        m = models.add_model(self.conn, "gpt", "openai", "gpt-5",
                             api_key_env="OPENAI_API_KEY", runner="codex",
                             options={"effort": "high"})
        self.assertEqual((m["options"], m["enabled"], m["has_key"]),
                         ({"effort": "high"}, True, False))
        with self.assertRaises(ValueError):
            models.add_model(self.conn, "gpt", "openai")
        u = models.update_model(self.conn, "gpt", enabled=False,
                                base_url="https://api.example.com/v1")
        self.assertFalse(u["enabled"])
        self.assertEqual([x["name"] for x in models.list_models(
            self.conn, enabled=False)], ["gpt"])
        k = models.set_key_state(self.conn, "gpt", True, "wxyz")
        self.assertEqual((k["has_key"], k["key_hint"]), (True, "wxyz"))
        with self.assertRaises(ValueError):
            models.set_key_state(self.conn, "gpt", True, "abcde")
        with self.assertRaises(ValueError):
            models.set_key_state(self.conn, "gpt", False, "wxyz")
        models.delete_model(self.conn, "gpt")
        self.assertIsNone(models.get_model(self.conn, "gpt"))
        with self.assertRaises(KeyError):
            models.delete_model(self.conn, "gpt")
        for kind in ("model_add", "model_update", "model_key",
                     "model_delete"):
            evs = self.events(kind)
            self.assertTrue(evs, kind)
            self.assertEqual(evs[0]["project"], "")
        self.assertNotIn("wxyz", json.dumps(self.events("model_key")))

    def test_validation(self):
        for args, kw in ((("bad name", "openai"), {}),
                         (("x", "azure"), {}),
                         (("x", "openai"), {"api_key_env": "lower"}),
                         (("x", "openai"), {"base_url": "ftp://x"}),
                         (("x", "openai"), {"options": []}),
                         (("x", "openai"), {"api_key": "sk-1"})):
            with self.assertRaises(ValueError, msg=repr((args, kw))):
                models.add_model(self.conn, *args, **kw)

    def test_delete_in_use_refused(self):
        with self.assertRaises(ValueError) as cm:
            models.delete_model(self.conn, "opus")  # alpha's worker_model
        self.assertIn("project alpha", str(cm.exception))
        db.upsert_project(self.conn, "alpha", worker_model="sonnet")
        db.upsert_project(self.conn, "beta", worker_model="sonnet")
        from pmtool import squads
        squads.add_squad(self.conn, "alpha", "api", worker_model="opus")
        with self.assertRaises(ValueError) as cm:
            models.delete_model(self.conn, "opus")
        self.assertIn("squad alpha/api", str(cm.exception))
        models.delete_model(self.conn, "haiku")
        self.assertIsNotNone(models.get_model(self.conn, "opus"))


# ---------------------------------------------------------------- requests

class TestRequests(DBCase):
    def test_crud(self):
        r = requests_store.add_request(self.conn, "alpha", "Add dark mode")
        self.assertEqual((r["status"], r["task_slugs"], r["reply"]),
                         ("new", [], ""))
        requests_store.add_request(self.conn, "alpha", "Second")
        requests_store.add_message(self.conn, "alpha", r["id"], "more info")
        requests_store.add_message(self.conn, "alpha", r["id"], "on it",
                                   author="assistant")
        u = requests_store.update_request(
            self.conn, "alpha", r["id"], status="planned", reply="Added 2",
            task_slugs=["Dark Mode", "dark-mode", "toggle"],
            session_id="sess-1", pid=4242, cost_usd=0.25)
        self.assertEqual(u["task_slugs"], ["dark-mode", "toggle"])
        self.assertEqual(u["cost_usd"], 0.25)
        full = requests_store.get_request(self.conn, "alpha", r["id"],
                                          messages=True)
        self.assertEqual([m["author"] for m in full["messages"]],
                         ["you", "assistant"])
        self.assertEqual(len(requests_store.list_requests(
            self.conn, "alpha", status="new")), 1)
        self.assertEqual(requests_store.list_requests(self.conn, "beta"), [])
        with self.assertRaises(KeyError):
            requests_store.get_request(self.conn, "beta", r["id"])
        requests_store.delete_request(self.conn, "alpha", r["id"])
        self.assertEqual(self.count("request_messages"), 0)
        for kind in ("request_add", "request_message", "request_update",
                     "request_delete"):
            self.assertTrue(self.events(kind), kind)

    def test_validation(self):
        r = requests_store.add_request(self.conn, "alpha", "x")
        for kw in ({"status": "done"}, {"pid": 0}, {"cost_usd": -1},
                   {"task_slugs": "a"}, {"task_slugs": ["t%d" % i
                                                       for i in range(51)]},
                   {"reply": "x" * (32 * 1024 + 1)}, {"nope": 1}):
            with self.assertRaises(ValueError, msg=repr(kw)):
                requests_store.update_request(self.conn, "alpha", r["id"],
                                              **kw)
        with self.assertRaises(ValueError):
            requests_store.add_request(self.conn, "alpha", "")
        with self.assertRaises(KeyError):
            requests_store.add_request(self.conn, "nope", "x")
        with self.assertRaises(ValueError):
            requests_store.add_message(self.conn, "alpha", r["id"], "x",
                                       author="worker")


# ---------------------------------------------------------------- projects

class TestArchiveAfterDays(DBCase):
    def test_field(self):
        self.assertEqual(db.get_project(self.conn, "alpha")
                         ["archive_after_days"], 14)
        p = db.upsert_project(self.conn, "alpha", archive_after_days="30")
        self.assertEqual(p["archive_after_days"], 30)
        db.upsert_project(self.conn, "alpha", archive_after_days=0)
        for bad in (-1, 3651, "x", True, 1.5):
            with self.assertRaises(ValueError):
                db.upsert_project(self.conn, "alpha", archive_after_days=bad)


# ---------------------------------------------------------------- server

class TestPrefsAPI(ServerTestCase):
    def put(self, body, status=200, **kw):
        resp, data = self.request("PUT", "/api/prefs", body=body, **kw)
        self.assertEqual(resp.status, status, data)
        return json.loads(data)

    def test_get_put_merge(self):
        self.assertEqual(self.get("/api/prefs"),
                         {"project": None, "global": {}, "overrides": {},
                          "prefs": {}})
        self.put({"scope": "global", "key": "board.density",
                  "value": "comfy"})
        out = self.put({"scope": "project", "project": "alpha",
                        "key": "board.density", "value": "compact"})
        self.assertEqual(out["prefs"], {"board.density": "compact"})
        self.assertEqual(self.get("/api/prefs?project=beta")["prefs"],
                         {"board.density": "comfy"})
        got = self.get("/api/prefs?project=alpha")
        self.assertEqual((got["global"], got["overrides"]),
                         ({"board.density": "comfy"},
                          {"board.density": "compact"}))
        out = self.put({"scope": "project", "project": "alpha",
                        "key": "board.density", "value": None})
        self.assertEqual(out["prefs"], {"board.density": "comfy"})
        self.put({"scope": "global", "key": "j", "value": [1, {"a": True}]})
        self.assertEqual(self.get("/api/prefs")["prefs"]["j"],
                         [1, {"a": True}])

    def test_errors(self):
        self.error("GET", "/api/prefs?project=nope", 404)
        for body in ({"scope": "global", "key": "BAD", "value": 1},
                     {"scope": "team", "key": "k", "value": 1},
                     {"scope": "global", "key": "k"},
                     {"scope": "global", "key": "k", "value": 1,
                      "extra": 1},
                     {"scope": "global", "project": "alpha", "key": "k",
                      "value": 1},
                     {"scope": "project", "key": "k", "value": 1},
                     {"scope": "project", "project": 5, "key": "k",
                      "value": 1},
                     {"scope": "global", "key": "k",
                      "value": "x" * (16 * 1024)}):
            self.put(body, 400)
        self.put({"scope": "project", "project": "nope", "key": "k",
                  "value": 1}, 404)
        self.put(["not", "an", "object"], 400)

    def test_write_guards(self):
        body = {"scope": "global", "key": "k", "value": 1}
        self.put(body, 403, headers={"Origin": "http://evil.example"})
        self.put(body, 200, headers={"Origin": "http://%s" % self.host})
        self.put(body, 415, headers={"Content-Type": "text/plain"})
        self.put(b"x" * (64 * 1024 + 1), 413)
        self.put(body, 400, host="evil.example:80")
        self.assertEqual(self.get("/api/prefs")["prefs"], {"k": 1})

    def test_methods_and_allow(self):
        resp, _ = self.request("POST", "/api/prefs",
                               body={"scope": "global"})
        self.assertEqual((resp.status, resp.getheader("Allow")),
                         (405, "GET, HEAD, PUT"))
        for path, allow in (("/api/tasks/alpha/api", "GET, HEAD, POST"),
                            ("/api/tasks", "GET, HEAD, POST"),
                            ("/api/projects", "GET, HEAD"),
                            ("/api/events", "GET, HEAD")):
            resp, data = self.request("PUT", path, body={"x": 1})
            self.assertEqual((resp.status, resp.getheader("Allow")),
                             (405, allow), (path, data))
        resp, _ = self.request("POST", "/api/projects", body={"x": 1})
        self.assertEqual(resp.getheader("Allow"), "GET, HEAD")
        resp, _ = self.request("DELETE", "/api/prefs")
        self.assertEqual((resp.status, resp.getheader("Allow")),
                         (405, "GET, HEAD, PUT"))
        resp, _ = self.request("DELETE", "/api/tasks/alpha/api")
        self.assertEqual(resp.getheader("Allow"), "GET, HEAD, POST")
        resp, _ = self.request("DELETE", "/")
        self.assertEqual(resp.getheader("Allow"), "GET, HEAD")
        self.error("PUT", "/api/nope", 404, body={"x": 1})
        self.error("PUT", "/index.html", 404, body={"x": 1})
        resp, data = self.request("HEAD", "/api/prefs")
        self.assertEqual((resp.status, data), (200, b""))


# ---------------------------------------------------------------- CLI

class TestPrefsCLI(CLITestCase):
    def test_get_set_unset(self):
        self.run_pm("-p", "demo", "project", "set", "--goal", "g")
        code, out, _ = self.run_pm("-p", "demo", "prefs", "set",
                                   "board.density", '"compact"')
        self.assertEqual(code, 0, out)
        self.run_pm("-p", "demo", "prefs", "set", "--global", "theme",
                    "dark")
        self.run_pm("-p", "demo", "prefs", "set", "--global", "n", "3")
        code, out, _ = self.run_pm("-p", "demo", "--json", "prefs", "get")
        data = json.loads(out)
        self.assertEqual(data["prefs"], {"board.density": "compact",
                                         "theme": "dark", "n": 3})
        code, out, _ = self.run_pm("-p", "demo", "--json", "prefs", "get",
                                   "theme")
        self.assertEqual(json.loads(out)["source"], "global")
        code, out, _ = self.run_pm("-p", "demo", "prefs", "unset",
                                   "board.density")
        self.assertEqual(code, 0)
        code, out, _ = self.run_pm("-p", "demo", "prefs", "get",
                                   "board.density")
        self.assertIn("unset", out)
        code, _, err = self.run_pm("-p", "demo", "prefs", "set", "Bad", "1")
        self.assertEqual(code, 2)
        code, _, err = self.run_pm("-p", "demo", "prefs", "set", "k", "null")
        self.assertEqual(code, 2)
        code, _, err = self.run_pm("-p", "ghost", "prefs", "set", "k", "1")
        self.assertEqual(code, 2)
        self.assertIn("unknown project", err)


# ---------------------------------------------------------------- feed

FEED_RUN = """
import { describeEvent } from "./feed.mjs";
const ev = (kind, data, task_id) => ({kind, project: "p", task_id, data});
console.log(JSON.stringify([
  describeEvent(ev("comment_add", {author: "pm", preview: "Looks good"}, "p--x"), "X"),
  describeEvent(ev("sprint_update", {sprint: "S1", health: "at-risk"}), ""),
  describeEvent(ev("favourite_add", {kind: "task", ref: "x"}, "p--x"), "X"),
  describeEvent(ev("pref_set", {scope: "project", key: "board.density"}), ""),
  describeEvent(ev("inbox_snooze", {key: "event:1", until: null}), ""),
  describeEvent(ev("request_update", {request: 3, changes: {status: {old: "new", new: "planned"}}}), ""),
]));
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestFeedSentences(unittest.TestCase):
    def test_new_kinds_read_as_sentences(self):
        from tests import test_feed_board_edit as fe
        with tempfile.TemporaryDirectory() as tmp:
            src = (fe.read("feed.js")
                   .replace('from "/core.js"', 'from "./core.mjs"')
                   .replace('from "/runs.js"', 'from "./runs.mjs"'))
            for name, text in (("feed.mjs", src), ("core.mjs", fe.CORE_STUB),
                               ("runs.mjs", fe.RUNS_STUB),
                               ("run.mjs", FEED_RUN)):
                with open(os.path.join(tmp, name), "w",
                          encoding="utf-8") as f:
                    f.write(text)
            res = subprocess.run(["node", os.path.join(tmp, "run.mjs")],
                                 capture_output=True, text=True, timeout=30)
            self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), [
            "The PM commented on X: Looks good",
            "S1 update: At risk",  # a word, not the stored value (leftovers-s15-fix-round)
            "Favourited X",
            "Preference board.density set",
            "Inbox item unsnoozed",
            "Request 3 updated: planned"])


if __name__ == "__main__":
    unittest.main()
