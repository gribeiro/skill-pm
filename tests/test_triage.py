"""The triage queue: the v9 migration, pmtool/triage.py's rules, the
``pm triage`` CLI, the /api/triage routes, the project rename coverage and
the board's Triage page modules."""

import json
import pathlib
import re
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from pmtool import comments, db, project_rename, triage
from tests import board_files
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase


def v9_index():
    for i, step in enumerate(db.MIGRATIONS):
        sql = step if isinstance(step, str) else step[0]
        if "CREATE TABLE triage" in sql:
            return i
    raise AssertionError("no v9 migration")


class TestMigrationV9(unittest.TestCase):
    def test_is_v9_and_additive(self):
        idx = v9_index()
        self.assertEqual(idx, 8)
        sql = db.MIGRATIONS[idx]
        self.assertIsInstance(sql, str)
        self.assertNotRegex(sql, r"(?i)\b(DROP|DELETE FROM|UPDATE \w+ SET)\b")
        self.assertNotRegex(sql, r"(?i)ALTER TABLE")

    def test_v8_db_with_data_upgrades(self):
        idx = v9_index()
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "v8.db"
            old = sqlite3.connect(str(path))
            old.row_factory = sqlite3.Row
            old.execute("PRAGMA foreign_keys = ON")
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:idx]):
                self.assertEqual(db.migrate(old), 8)
                db.upsert_project(old, "legacy")
                for i in range(40):
                    db.add_task(old, "legacy", "t%d" % i, "T%d" % i,
                                detail="d%d" % i, labels=["x"])
                db.update_task(old, "legacy", "t1", status="done",
                               depends_on=["t0"])
                old.execute("UPDATE tasks SET parent = 'legacy--t0' WHERE"
                            " id = 'legacy--t2'")
                old.commit()
                # db.delete_task works on a v8 DB (no triage table yet).
                db.delete_task(old, "legacy", "t39")
            events = old.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            before = [dict(r) for r in old.execute(
                "SELECT * FROM tasks ORDER BY id")]
            old.close()

            conn = db.connect(path)
            try:
                self.assertEqual(conn.execute("PRAGMA user_version")
                                 .fetchone()[0], len(db.MIGRATIONS))
                # Columns added after v9 (v10: rank, v15: model, size)
                # aren't compared.
                self.assertEqual([{k: r[k] for k in r.keys()
                                   if k not in ("rank", "model", "size")}
                                  for r in conn.execute(
                                      "SELECT * FROM tasks ORDER BY id")],
                                 before)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM events")
                                 .fetchone()[0], events)
                self.assertEqual(conn.execute("PRAGMA foreign_key_check")
                                 .fetchall(), [])
                self.assertEqual(conn.execute("PRAGMA integrity_check")
                                 .fetchone()[0], "ok")
                idx_names = {r[1] for r in conn.execute(
                    "PRAGMA index_list(triage)")}
                self.assertTrue({"idx_triage_project", "idx_triage_from",
                                 "idx_triage_task"} <= idx_names)
                self.assertEqual(db.get_task(conn, "legacy", "t2")["parent"],
                                 "t0")
                item = triage.add_item(conn, "legacy", "Found", "detail",
                                       from_task="t3")
                self.assertEqual(item["from_task"], "t3")
            finally:
                conn.close()
            conn = db.connect(path)  # second connect: no-op
            try:
                self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
                self.assertEqual(len(triage.list_items(conn, "legacy")), 1)
                self.assertEqual(len(db.list_tasks(conn, "legacy")), 39)
            finally:
                conn.close()


class TriageCase(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p")
        db.upsert_project(self.conn, "q")
        for s in ("api", "ui", "done-one"):
            db.add_task(self.conn, "p", s, s.upper(), detail="d " + s)
        db.update_task(self.conn, "p", "done-one", status="done")
        db.add_sprint(self.conn, "p", "S1")
        db.add_sprint(self.conn, "p", "S2")
        db.start_sprint(self.conn, "p", "S1")

    def add(self, title="Picker on Squads", **kw):
        kw.setdefault("detail", "It shows on /squads")
        return triage.add_item(self.conn, "p", title, **kw)

    def kinds(self):
        return [e["kind"] for e in db.list_events(self.conn, "p", limit=500)
                if e["kind"].startswith("triage_")]


class TestAdd(TriageCase):
    def test_add_and_validation(self):
        it = self.add(source="worker", from_task="api", labels=["UX", "bug"],
                      priority="P1")
        self.assertEqual((it["status"], it["source"], it["from_task"],
                          it["from_task_title"], it["labels"],
                          it["suggested_priority"], it["task"]),
                         ("new", "worker", "api", "API", ["bug", "ux"], "P1",
                          None))
        self.assertEqual(self.kinds(), ["triage_add"])
        for kw, err in (({"detail": ""}, ValueError),
                        ({"source": "robot"}, ValueError),
                        ({"priority": "P9"}, ValueError),
                        ({"labels": ["!"]}, ValueError),
                        ({"from_task": "nope"}, KeyError)):
            with self.subTest(kw=kw), self.assertRaises(err):
                self.add(**kw)
        with self.assertRaises(ValueError):
            self.add(title="  ")
        with self.assertRaises(KeyError):
            triage.add_item(self.conn, "zz", "T", "d")
        with self.assertRaises(KeyError):  # another project's item
            triage.get_item(self.conn, "q", it["id"])
        self.assertEqual(self.kinds(), ["triage_add"])  # failures log nothing
        self.assertEqual(triage.new_count(self.conn, "p"), 1)
        self.assertEqual(triage.new_count(self.conn, "nope"), 0)


class TestAccept(TriageCase):
    def test_defaults(self):
        it = self.add(from_task="api", labels=["ux"])
        out = triage.accept(self.conn, "p", it["id"])
        t = out["task"]
        self.assertEqual((t["slug"], t["title"], t["detail"], t["priority"],
                          t["sprint"], t["labels"], t["status"]),
                         ("picker-on-squads", "Picker on Squads",
                          "It shows on /squads", "P2", None,
                          ["triaged", "ux"], "backlog"))
        self.assertEqual(t["notes"], "From triage #%d (found during api)"
                         % it["id"])
        item = out["item"]
        self.assertEqual((item["status"], item["task"], item["task_title"]),
                         ("accepted", "picker-on-squads", "Picker on Squads"))
        ev = db.list_events(self.conn, "p", limit=1)[0]
        self.assertEqual((ev["kind"], ev["task_id"], ev["data"]["by"]),
                         ("triage_accept", t["id"], "pm"))
        # A second item with the same title gets a free slug.
        it2 = self.add(priority="P0")
        t2 = triage.accept(self.conn, "p", it2["id"])["task"]
        self.assertEqual((t2["slug"], t2["priority"]),
                         ("picker-on-squads-2", "P0"))
        with self.assertRaises(ValueError):  # decided already
            triage.accept(self.conn, "p", it["id"])

    def test_edited_fields_and_errors(self):
        it = self.add(labels=["ux"])
        for kw in ({"sprint": "nope"}, {"parent": "nope"}, {"slug": "api"},
                   {"title": ""}, {"priority": "P7"}):
            with self.subTest(kw=kw), self.assertRaises((KeyError,
                                                         ValueError)):
                triage.accept(self.conn, "p", it["id"], **kw)
        self.assertEqual(len(db.list_tasks(self.conn, "p")), 3)  # none added
        self.assertEqual(triage.get_item(self.conn, "p", it["id"])["status"],
                         "new")
        out = triage.accept(self.conn, "p", it["id"], slug="hide-picker",
                            title="Hide the picker", detail="new detail",
                            priority="P1", sprint="S2", labels=["bug"],
                            parent="api", by="you")
        t = out["task"]
        self.assertEqual((t["slug"], t["title"], t["detail"], t["priority"],
                          t["sprint"], t["labels"], t["parent"]),
                         ("hide-picker", "Hide the picker", "new detail", "P1",
                          "S2", ["bug", "triaged"], "api"))
        add = [e for e in db.list_events(self.conn, "p", limit=20)
               if e["kind"] == "task_add"][0]
        self.assertEqual(add["data"]["source"], "local-board")


class TestDecisions(TriageCase):
    def test_decline_needs_a_reason(self):
        it = self.add()
        for bad in ("", "   ", None):
            with self.assertRaises(ValueError):
                triage.decline(self.conn, "p", it["id"], bad)
        d = triage.decline(self.conn, "p", it["id"], "Not a bug")
        self.assertEqual((d["status"], d["reason"]), ("declined", "Not a bug"))
        with self.assertRaises(ValueError):
            triage.snooze(self.conn, "p", it["id"], "1h")
        d = triage.reopen(self.conn, "p", it["id"])
        self.assertEqual((d["status"], d["reason"]), ("new", ""))
        self.assertEqual(self.kinds(), ["triage_reopen", "triage_decline",
                                        "triage_add"])

    def test_duplicate_comments_on_an_open_task_only(self):
        it = self.add(from_task="ui")
        out = triage.duplicate(self.conn, "p", it["id"], "api", by="you")
        self.assertEqual((out["item"]["status"], out["item"]["task"]),
                         ("duplicate", "api"))
        c = comments.list_comments(self.conn, "p", "api")
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0]["author"], "you")
        self.assertIn("It shows on /squads", c[0]["body"])
        self.assertIn("found during ui", c[0]["body"])
        it2 = self.add("Another")
        out = triage.duplicate(self.conn, "p", it2["id"], "done-one")
        self.assertIsNone(out["comment"])
        self.assertEqual(comments.list_comments(self.conn, "p", "done-one"),
                         [])
        with self.assertRaises(KeyError):
            triage.duplicate(self.conn, "p", self.add("x")["id"], "nope")

    def test_snooze_wakes_on_read(self):
        it = self.add()
        d = triage.snooze(self.conn, "p", it["id"], "2h")
        self.assertEqual(d["status"], "snoozed")
        self.assertEqual(triage.new_count(self.conn, "p"), 0)
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)) \
            .strftime("%Y-%m-%dT%H:%M:%SZ")
        self.conn.execute("UPDATE triage SET snoozed_until = ?", (past,))
        d = triage.get_item(self.conn, "p", it["id"])
        self.assertEqual((d["status"], d["stored_status"], d["woke"]),
                         ("new", "snoozed", True))
        self.assertEqual(triage.new_count(self.conn, "p"), 1)
        # Until the next planned sprint starts.
        d = triage.snooze(self.conn, "p", it["id"], "next-sprint")
        self.assertEqual((d["status"], d["snoozed_until"]),
                         ("snoozed", "sprint:S2"))
        db.close_sprint(self.conn, "p", "S1")
        db.start_sprint(self.conn, "p", "S2")
        self.assertEqual(triage.get_item(self.conn, "p", it["id"])["status"],
                         "new")
        with self.assertRaises(ValueError):  # no planned sprint left
            triage.snooze(self.conn, "p", it["id"], "next-sprint")

    def test_parse_until(self):
        now = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
        p = lambda s: triage.parse_until(self.conn, "p", s, now=now)
        self.assertEqual(p("90m"), "2026-11-26T13:30:00Z")
        self.assertEqual(p("2d"), "2026-11-28T12:00:00Z")
        self.assertEqual(p("2026-12-01T09:00:00Z"), "2026-12-01T09:00:00Z")
        self.assertRegex(p("2026-12-01"), r"^2026-12-0[12]T\d\d:00:00Z$")
        self.assertRegex(p("tomorrow"), r"^2026-11-2[78]T\d\d:00:00Z$")
        self.assertEqual(p("next-sprint"), "sprint:S2")
        for bad in ("", "soon", "2026-11-01T00:00:00Z", "2026-02-30", "0h"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                p(bad)

    def test_reopen_rules(self):
        it = self.add()
        triage.accept(self.conn, "p", it["id"])
        with self.assertRaises(ValueError):
            triage.reopen(self.conn, "p", it["id"])
        # Its task dropped: the item may come back.
        db.delete_task(self.conn, "p", "picker-on-squads")
        d = triage.get_item(self.conn, "p", it["id"])
        self.assertEqual((d["status"], d["task"]), ("accepted", None))
        self.assertEqual(triage.reopen(self.conn, "p", it["id"])["status"],
                         "new")
        self.assertEqual(triage.reopen(self.conn, "p", it["id"])["status"],
                         "new")  # already new: no-op, no event
        self.assertEqual(self.kinds().count("triage_reopen"), 1)


class TestDeletes(TriageCase):
    def test_dropping_a_task_clears_links(self):
        it = self.add(from_task="ui")
        dup = self.add("dup")
        triage.duplicate(self.conn, "p", dup["id"], "ui")
        db.delete_task(self.conn, "p", "ui")
        self.assertIsNone(triage.get_item(self.conn, "p", it["id"])
                          ["from_task"])
        d = triage.get_item(self.conn, "p", dup["id"])
        self.assertEqual((d["status"], d["task"]), ("duplicate", None))
        ev = [e for e in db.list_events(self.conn, "p", limit=5)
              if e["kind"] == "task_delete"][0]
        self.assertEqual(ev["data"]["triage_items"], 2)
        # Without foreign keys the explicit clear still works.
        self.conn.execute("PRAGMA foreign_keys = OFF")
        it3 = self.add(from_task="api")
        db.delete_task(self.conn, "p", "api")
        self.assertIsNone(triage.get_item(self.conn, "p", it3["id"])
                          ["from_task"])

    def test_project_rename_covers_triage(self):
        self.assertEqual(project_rename.TABLES["triage"],
                         {"project": project_rename.PROJECT,
                          "from_task": project_rename.TASK,
                          "task_id": project_rename.TASK})
        it = self.add(from_task="ui")
        dup = self.add("dup")
        triage.duplicate(self.conn, "p", dup["id"], "api")
        self.assertIn("triage", project_rename.schema_plan(self.conn))
        db.rename_project(self.conn, "p", "renamed")
        rows = [dict(r) for r in self.conn.execute(
            "SELECT project, from_task, task_id FROM triage ORDER BY id")]
        self.assertEqual(rows, [
            {"project": "renamed", "from_task": "renamed--ui",
             "task_id": None},
            {"project": "renamed", "from_task": None,
             "task_id": "renamed--api"}])
        self.assertEqual(triage.get_item(self.conn, "renamed",
                                         it["id"])["from_task"], "ui")


class TestCLI(CLITestCase):
    def test_flow(self):
        P = ("-p", "demo")
        self.ok(*P, "task", "add", "api", "Build the API")
        self.ok(*P, "sprint", "add", "S2")
        it = self.j(*P, "triage", "add", "Picker on Squads", "--detail",
                    "shows on /squads", "--from", "api", "--label", "ux",
                    "--priority", "P1", "--source", "worker")
        self.assertEqual((it["id"], it["source"], it["from_task"]),
                         (1, "worker", "api"))
        _, err = self.pm_fail(*P, "triage", "add", "No detail")
        self.assertIn("--detail", err)
        self.assertIn("#1 [P1] new  Picker on Squads",
                      self.ok(*P, "triage", "list"))
        self.assertEqual(self.j(*P, "status")["triage"], {"new": 1})
        self.assertIn("Triage: 1 new", self.ok(*P, "status"))
        out = self.j(*P, "triage", "accept", "#1", "--sprint", "S2",
                     "--label", "bug")
        self.assertEqual((out["task"]["slug"], out["task"]["sprint"],
                          out["task"]["labels"]),
                         ("picker-on-squads", "S2", ["bug", "triaged", "ux"]))
        self.assertEqual(self.j(*P, "status")["triage"], {"new": 0})
        self.ok(*P, "triage", "add", "Flaky", "--detail", "1 in 5")
        out = self.ok(*P, "triage", "duplicate", "2", "api")
        self.assertIn("added to api as a comment", out)
        self.ok(*P, "triage", "add", "C", "--detail", "c")
        _, err = self.pm_fail(*P, "triage", "decline", "3")
        self.assertIn("--reason", err)
        self.assertIn("declined #3: nah",
                      self.ok(*P, "triage", "decline", "3", "--reason", "nah"))
        self.ok(*P, "triage", "reopen", "3")
        self.assertIn("until sprint S2 starts", self.ok(
            *P, "triage", "snooze", "3", "--until", "next-sprint"))
        _, err = self.pm_fail(*P, "triage", "snooze", "3", "--until", "soon")
        self.assertIn("--until takes", err)
        data = self.j(*P, "triage", "list", "--status", "all")
        self.assertEqual([i["status"] for i in data["items"]],
                         ["snoozed", "duplicate", "accepted"])
        self.assertEqual(data["counts"]["accepted"], 1)
        self.assertIn("found during: api", self.ok(*P, "triage", "show", "1"))
        _, err = self.pm_fail(*P, "triage", "show", "99")
        self.assertIn("no triage item", err)
        _, err = self.pm_fail(*P, "triage", "show", "x")
        self.assertIn("invalid triage item id", err)


class TestRoutes(ServerTestCase):
    def test_flow(self):
        it = self.post("/api/triage/alpha", {
            "title": "Picker on Squads", "detail": "shows on /squads",
            "from": "api", "labels": ["ux"], "priority": "P1"}, status=201)
        self.assertEqual((it["source"], it["from_task"]), ("you", "api"))
        resp, data = self.request("POST", "/api/triage/alpha", body={
            "title": "x", "detail": "y", "from": "nope"})
        self.assertEqual((resp.status, json.loads(data)["field"]),
                         (400, "from"))
        resp, data = self.request("POST", "/api/triage/alpha", body={
            "title": "x"})
        self.assertEqual((resp.status, json.loads(data)["field"]),
                         (400, "title"))  # detail is empty
        view = self.get("/api/triage/alpha")
        self.assertEqual((view["counts"]["new"], len(view["items"]),
                          view["next_sprint"]), (1, 1, None))
        self.error("GET", "/api/triage/nope", 404)
        resp, _ = self.request("GET", "/api/triage/alpha?status=bogus")
        self.assertEqual(resp.status, 400)
        resp, _ = self.request("GET", "/api/triage/alpha/99")
        self.assertEqual(resp.status, 404)
        resp, _ = self.request("POST", "/api/triage/alpha/99/decline",
                               body={"reason": "x"})
        self.assertEqual(resp.status, 404)

        iid = it["id"]
        resp, data = self.request("POST", "/api/triage/alpha/%d/decline"
                                  % iid, body={"reason": ""})
        self.assertEqual((resp.status, json.loads(data)["field"]),
                         (400, "reason"))
        resp, data = self.request("POST", "/api/triage/alpha/%d/accept" % iid,
                                  body={"sprint": "nope"})
        self.assertEqual((resp.status, json.loads(data)["field"]),
                         (400, "sprint"))
        resp, data = self.request("POST", "/api/triage/alpha/%d/accept" % iid,
                                  body={"slug": "api"})
        self.assertEqual((resp.status, json.loads(data)["field"]),
                         (400, "slug"))
        out = self.post("/api/triage/alpha/%d/accept" % iid, {
            "title": "Hide the picker", "priority": "P0", "sprint": "",
            "labels": ["bug"], "parent": "api", "slug": ""})
        self.assertEqual((out["task"]["slug"], out["task"]["priority"],
                          out["task"]["parent"], out["task"]["labels"],
                          out["item"]["status"]),
                         ("hide-the-picker", "P0", "api", ["bug", "triaged"],
                          "accepted"))
        ev = self.get("/api/events?project=alpha&limit=3")["events"]
        acc = [e for e in ev if e["kind"] == "triage_accept"][0]
        self.assertEqual(acc["data"]["by"], "you")

        it2 = self.post("/api/triage/alpha", {"title": "Dup",
                                              "detail": "same"}, status=201)
        resp, data = self.request("POST", "/api/triage/alpha/%d/duplicate"
                                  % it2["id"], body={"task": "nope"})
        self.assertEqual((resp.status, json.loads(data)["field"]),
                         (400, "task"))
        out = self.post("/api/triage/alpha/%d/duplicate" % it2["id"],
                        {"task": "ui"})
        self.assertEqual(out["comment"]["author"], "you")
        it3 = self.post("/api/triage/alpha", {"title": "Later",
                                              "detail": "z"}, status=201)
        out = self.post("/api/triage/alpha/%d/snooze" % it3["id"],
                        {"until": "1h"})
        self.assertEqual(out["status"], "snoozed")
        resp, data = self.request("POST", "/api/triage/alpha/%d/snooze"
                                  % it3["id"], body={"until": "next-sprint"})
        self.assertEqual((resp.status, json.loads(data)["field"]),
                         (400, "until"))
        out = self.post("/api/triage/alpha/%d/reopen" % it3["id"], {})
        self.assertEqual(out["status"], "new")
        view = self.get("/api/triage/alpha?status=all")
        self.assertEqual(view["counts"], {"new": 1, "accepted": 1,
                                          "declined": 0, "duplicate": 1,
                                          "snoozed": 0})

    def test_writes_need_the_origin_guard(self):
        resp, _ = self.request("POST", "/api/triage/alpha",
                               body={"title": "x", "detail": "y"},
                               headers={"Origin": "http://evil.example"})
        self.assertEqual(resp.status, 403)

    def test_page_route(self):
        for path in ("/triage", "/triage/", "/triage?project=alpha"):
            resp, html = self.request("GET", path)
            self.assertEqual(resp.status, 200, path)
            self.assertIn(b"<html", html)


class TestStatic(unittest.TestCase):
    def test_modules(self):
        feats = board_files.features()
        for name, order in (("triage", 320), ("triage-forms", 321),
                            ("triage-pane", 322)):
            self.assertEqual(feats[name][:2], (name + ".js", order))
            js = board_files.read(name + ".js")
            self.assertTrue(js.startswith("// PM local board:"))
            self.assertLessEqual(js.count("\n"), 400)
        js = board_files.read("triage.js")
        for kind in ("triage_accept", "triage_duplicate"):
            self.assertRegex(js, r'eventKind\("%s", \{ task: true, sentence:'
                             % kind)
        for kind in ("triage_add", "triage_decline", "triage_snooze",
                     "triage_reopen"):
            self.assertRegex(js, r'eventKind\("%s", \{ board: false, '
                             r'sentence:' % kind)
        for text in ('"Go to Triage"', '"Triage"', 'k === "1"', 'k === "2"',
                     'k === "3"', 'k === "h"', 'goKey("t", "Triage", openTriage);', "registerCommand",
                     '$("requests-toggle")', "syncChildren"):
            self.assertIn(text, js)
        forms = board_files.read("triage-forms.js")
        self.assertIn('from "/relation-picker.js"', forms)
        for text in ("Create task", "Why decline it?", "For 1 hour",
                     "Until tomorrow, 9:00", "No sprint (the PM plans it)"):
            self.assertIn(text, forms)
        self.assertIn('view: "triage"', board_files.read("route.js"))
        page = board_files.page()
        self.assertIn("320-triage.css", " ".join(
            re.findall(r'href="([^"]+)"', page)))
        self.assertIn("Open Triage", page)
        self.assertIn("Triage page", page)
        css = board_files.read("css/320-triage.css")
        self.assertIn("html.view-triage", css)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")


if __name__ == "__main__":
    unittest.main()
