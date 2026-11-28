"""Manual order (task-manual-order): the v10 migration (tasks.rank),
pmtool/ranking.py's maths, ``pm task update --before/--after/--top/
--bottom``, ``pm next``'s tie-break, the manual order in ``pm task list``
and ``pm status``, POST /api/tasks/<project>/<slug>/rank and the board's
wiring (manual-order.js, manual-order-drag.js)."""

import json
import pathlib
import re
import sqlite3
import tempfile
import unittest
from unittest import mock

from pmtool import db, prefs, project_rename, ranking
from tests import board_files
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase


def v10_index():
    for i, step in enumerate(db.MIGRATIONS):
        sql = step if isinstance(step, str) else step[0]
        if "ADD COLUMN rank" in sql:
            return i
    raise AssertionError("no v10 migration")


def order(conn, project="p", status=None):
    return [t["slug"] for t in ranking.by_rank(
        db.list_tasks(conn, project, status=status))]


def manual(conn, project="p"):
    prefs.set_pref(conn, "project", ranking.PREF_KEY,
                   {"v": 1, "order": "manual"}, project=project)


class TestMigrationV10(unittest.TestCase):
    def test_is_v10_and_additive(self):
        idx = v10_index()
        self.assertEqual(idx, 9)
        sql, fn = db.MIGRATIONS[idx]
        self.assertTrue(callable(fn))
        self.assertNotRegex(sql, r"(?i)\b(DROP|DELETE FROM|UPDATE \w+ SET)\b")
        self.assertRegex(sql, r"ALTER TABLE tasks ADD COLUMN rank REAL")

    def test_v9_db_with_data_upgrades_keeping_todays_order(self):
        idx = v10_index()
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "v9.db"
            old = sqlite3.connect(str(path))
            old.row_factory = sqlite3.Row
            old.execute("PRAGMA foreign_keys = ON")
            with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:idx]):
                self.assertEqual(db.migrate(old), 9)
                db.upsert_project(old, "legacy")
                db.upsert_project(old, "other")
                pris = ["P2", "P1", "P0", "P1", "P2", "P0"]
                for i in range(30):
                    db.add_task(old, "legacy", "t%02d" % i, "T%d" % i,
                                priority=pris[i % len(pris)])
                    old.execute("UPDATE tasks SET created = ? WHERE id = ?",
                                ("2026-01-01T00:00:%02dZ" % (59 - i),
                                 db.task_id("legacy", "t%02d" % i)))
                db.add_task(old, "other", "solo", "Solo")
                db.update_task(old, "legacy", "t03", status="done")
                old.commit()
                today = [t["slug"] for t in db.list_tasks(old, "legacy")]
                ready = [t["slug"] for t in db.ready_tasks(old, "legacy")]
            events = old.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            before = [dict(r) for r in old.execute(
                "SELECT * FROM tasks ORDER BY id")]
            old.close()

            conn = db.connect(path)
            try:
                self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
                after = [dict(r) for r in conn.execute(
                    "SELECT * FROM tasks ORDER BY id")]
                # (v15's model and size aren't compared either.)
                self.assertEqual([{k: v for k, v in r.items()
                                   if k not in ("rank", "model", "size")}
                                  for r in after], before)
                # Nothing moves: rank order is today's (priority, created).
                self.assertEqual(order(conn, "legacy"), today)
                self.assertEqual(order(conn, "other"), ["solo"])
                self.assertEqual([t["slug"] for t in
                                  db.ready_tasks(conn, "legacy")], ready)
                ranks = [t["rank"] for t in ranking.by_rank(
                    db.list_tasks(conn, "legacy"))]
                self.assertEqual(ranks, [(i + 1) * ranking.STEP
                                         for i in range(30)])
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM events")
                                 .fetchone()[0], events)
                self.assertEqual(conn.execute("PRAGMA integrity_check")
                                 .fetchone()[0], "ok")
                self.assertIn("idx_tasks_rank", {r[1] for r in conn.execute(
                    "PRAGMA index_list(tasks)")})
                ranking.move_to_top(conn, "legacy", today[-1])
            finally:
                conn.close()
            conn = db.connect(path)  # second connect: no-op
            try:
                self.assertEqual(db.migrate(conn), len(db.MIGRATIONS))
                self.assertEqual(order(conn, "legacy")[0], today[-1])
                self.assertEqual(len(db.list_tasks(conn, "legacy")), 30)
            finally:
                conn.close()

    def test_project_rename_knows_the_schema(self):
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        schema = project_rename.schema_plan(conn)  # raises on unknowns
        self.assertNotIn("rank", schema["tasks"])
        self.assertIn("rank", [r[1] for r in conn.execute(
            "PRAGMA table_info(tasks)")])


class RankCase(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p")
        db.upsert_project(self.conn, "q")

    def add(self, *slugs, priority="P1"):
        for s in slugs:
            db.add_task(self.conn, "p", s, s.upper(), priority=priority)

    def rank_events(self):
        return [e for e in db.list_events(self.conn, "p", limit=1000)
                if e["kind"] == "task_rank"]


class TestRankingMaths(RankCase):
    def test_new_task_goes_to_the_bottom_of_its_priority_group(self):
        self.add("a", "b")
        self.add("z", priority="P0")
        self.add("y", priority="P2")
        self.add("c")
        self.assertEqual(order(self.conn), ["z", "a", "b", "c", "y"])
        # After a manual move it still goes after the last of its group.
        ranking.move_before(self.conn, "p", "y", "a")
        self.add("d")
        self.assertEqual(order(self.conn), ["z", "y", "a", "b", "c", "d"])
        self.add("x", priority="P0")
        self.assertEqual(order(self.conn)[:2], ["z", "x"])

    def test_one_row_write_and_one_event_per_move(self):
        self.add("a", "b", "c", "d")
        before = {t["slug"]: t for t in db.list_tasks(self.conn, "p")}
        out = ranking.move_before(self.conn, "p", "d", "b")
        self.assertEqual(out["moved"], ["d"])
        self.assertEqual(out["rebalanced"], 0)
        self.assertEqual(order(self.conn), ["a", "d", "b", "c"])
        after = {t["slug"]: t for t in db.list_tasks(self.conn, "p")}
        changed = [s for s in after if after[s]["rank"] != before[s]["rank"]]
        self.assertEqual(changed, ["d"])
        # A reorder isn't an edit: "Last updated" order doesn't see it.
        self.assertEqual(after["d"]["updated"], before["d"]["updated"])
        ev = self.rank_events()
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["task_id"], "p--d")
        self.assertEqual(ev[0]["data"]["rank"], after["d"]["rank"])
        self.assertEqual(ev[0]["data"]["before"], "b")
        self.assertEqual(ev[0]["data"]["from"], before["d"]["rank"])

    def test_many_inserts_between_the_same_two_cards_rebalance(self):
        self.add("a", "b")
        rebalanced = 0
        for i in range(80):
            s = "n%02d" % i
            self.add(s)
            out = ranking.move_after(self.conn, "p", s, "a")
            self.assertEqual(out["moved"], [s])
            rebalanced += bool(out["rebalanced"])
            ranks = [t["rank"] for t in ranking.by_rank(
                db.list_tasks(self.conn, "p"))]
            self.assertEqual(len(set(ranks)), len(ranks))
        # Each new one went right after a, before the one before it.
        self.assertEqual(order(self.conn), ["a"] + ["n%02d" % i for i in
                                                    range(79, -1, -1)] + ["b"])
        self.assertGreaterEqual(rebalanced, 2)
        self.assertLess(rebalanced, 10)  # rare: about one per 20 inserts
        ranks = [t["rank"] for t in ranking.by_rank(
            db.list_tasks(self.conn, "p"))]
        self.assertTrue(all(y - x >= ranking.MIN_GAP
                            for x, y in zip(ranks, ranks[1:])))
        flagged = [e for e in self.rank_events() if e["data"].get(
            "rebalanced")]
        self.assertEqual(len(flagged), rebalanced)
        self.assertEqual(len(self.rank_events()), 80)

    def test_rebalance_keeps_the_order(self):
        self.add("a", "b", "c")
        ranking.move_to_top(self.conn, "p", "c")
        self.conn.execute("UPDATE tasks SET rank = rank / 1e9")
        self.conn.commit()
        was = order(self.conn)
        with self.conn:
            ranking.rebalance(self.conn, "p")
        self.assertEqual(order(self.conn), was)
        self.assertEqual([t["rank"] for t in ranking.by_rank(
            db.list_tasks(self.conn, "p"))], [1024.0, 2048.0, 3072.0])

    def test_status_change_keeps_the_relative_place(self):
        self.add("a", "b", "c", "d")
        db.update_task(self.conn, "p", "a", status="in_progress")
        db.update_task(self.conn, "p", "c", status="in_progress")
        ranking.move_to_top(self.conn, "p", "c")  # top of In progress
        self.assertEqual(order(self.conn, status="in_progress"), ["c", "a"])
        db.update_task(self.conn, "p", "b", status="in_progress")
        self.assertEqual(order(self.conn, status="in_progress"),
                         ["c", "a", "b"])
        self.assertEqual(order(self.conn, status="backlog"), ["d"])
        # A priority change keeps the rank too.
        db.update_task(self.conn, "p", "b", priority="P0")
        self.assertEqual(order(self.conn, status="in_progress"),
                         ["c", "a", "b"])

    def test_top_and_bottom_of_a_lane(self):
        self.add("a", "b", "c")
        db.update_task(self.conn, "p", "b", status="review")
        ranking.move_to_bottom(self.conn, "p", "a")
        self.assertEqual(order(self.conn, status="backlog"), ["c", "a"])
        ranking.move_to_top(self.conn, "p", "a")
        self.assertEqual(order(self.conn, status="backlog"), ["a", "c"])
        # Already there, or alone in its lane: nothing written.
        n = len(self.rank_events())
        self.assertEqual(ranking.move_to_top(self.conn, "p", "a")["moved"], [])
        self.assertEqual(ranking.move_to_top(self.conn, "p", "b")["moved"], [])
        self.assertEqual(ranking.move_before(self.conn, "p", "a", "c")
                         ["moved"], [])
        self.assertEqual(len(self.rank_events()), n)
        self.assertEqual(ranking.position(self.conn, "p", "c"), (2, 2))

    def test_group_moves_keep_their_order(self):
        self.add("a", "b", "c", "d", "e")
        out = ranking.move(self.conn, "p", ["e", "b"], before="a")
        self.assertEqual(out["moved"], ["e", "b"])
        self.assertEqual(order(self.conn), ["e", "b", "a", "c", "d"])
        ranking.move(self.conn, "p", ["e", "b"], bottom=True)
        self.assertEqual(order(self.conn), ["a", "c", "d", "e", "b"])
        ev = self.rank_events()
        self.assertEqual(len(ev), 4)
        self.assertEqual(ev[0]["data"]["group"], ["e", "b"])

    def test_refusals(self):
        self.add("a", "b")
        db.add_task(self.conn, "q", "other", "Other")
        with self.assertRaisesRegex(ValueError, "next to itself"):
            ranking.move_before(self.conn, "p", "a", "a")
        with self.assertRaisesRegex(KeyError, "no task 'other'"):
            ranking.move_before(self.conn, "p", "a", "other")
        with self.assertRaisesRegex(KeyError, "no task 'nope'"):
            ranking.move_after(self.conn, "p", "nope", "a")
        with self.assertRaisesRegex(ValueError, "exactly one"):
            ranking.move(self.conn, "p", ["a"], before="b", top=True)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            ranking.move(self.conn, "p", ["a"])
        with self.assertRaisesRegex(ValueError, "twice"):
            ranking.move(self.conn, "p", ["a", "a"], top=True)
        self.assertEqual(self.rank_events(), [])

    def test_next_breaks_priority_ties_by_rank(self):
        self.add("a", "b", "c")
        self.add("urgent", priority="P0")
        self.add("later", priority="P2")
        ranking.move_to_top(self.conn, "p", "later")
        ranking.move_before(self.conn, "p", "c", "a")
        self.assertEqual([t["slug"] for t in db.ready_tasks(self.conn, "p")],
                         ["urgent", "c", "a", "b", "later"])

    def test_is_manual_follows_the_board_pref(self):
        self.assertFalse(ranking.is_manual(self.conn, "p"))
        manual(self.conn)
        self.assertTrue(ranking.is_manual(self.conn, "p"))
        self.assertFalse(ranking.is_manual(self.conn, "q"))
        prefs.set_pref(self.conn, "global", ranking.PREF_KEY,
                       {"order": "manual"})
        self.assertTrue(ranking.is_manual(self.conn, "q"))
        self.assertFalse(ranking.is_manual(self.conn, "missing"))


class TestCLI(CLITestCase):
    P = ("-p", "demo")

    def setUp(self):
        super().setUp()
        for s in ("a", "b", "c", "d"):
            self.ok(*self.P, "task", "add", s, s.upper())
        self.ok(*self.P, "task", "add", "hot", "Hot", "--priority", "P0")

    def slugs(self, *argv):
        return [t["slug"] for t in self.j(*self.P, *argv)["tasks"]]

    def test_update_places_the_task(self):
        out = self.ok(*self.P, "task", "update", "d", "--before", "a")
        self.assertIn("position 2 of 5 in Backlog", out)
        self.assertEqual(self.slugs("next"), ["hot", "d", "a", "b", "c"])
        self.ok(*self.P, "task", "update", "a", "--after", "c")
        self.assertEqual(self.slugs("next"), ["hot", "d", "b", "c", "a"])
        self.ok(*self.P, "task", "update", "c", "--top")
        self.ok(*self.P, "task", "update", "d", "--bottom", "--title", "D2")
        # pm next keeps priority first: hot (P0) stays above c.
        self.assertEqual(self.slugs("next"), ["hot", "c", "b", "a", "d"])
        t = self.j(*self.P, "task", "show", "d")
        self.assertEqual(t["title"], "D2")
        self.assertEqual([e["kind"] for e in t["events"]][:2],
                         ["task_rank", "update"])

    def test_refusals(self):
        _, err = self.pm_fail(*self.P, "task", "update", "a", "--before", "a")
        self.assertIn("next to itself", err)
        _, err = self.pm_fail(*self.P, "task", "update", "a", "--after", "zz")
        self.assertIn("no task 'zz'", err)
        rc, _, err = self.run_pm(*self.P, "task", "update", "a", "--top",
                                 "--before", "b")
        self.assertNotEqual(rc, 0)
        self.assertIn("not allowed with", err)

    def test_list_and_status_follow_manual_order(self):
        self.ok(*self.P, "task", "update", "hot", "--bottom")
        self.ok(*self.P, "task", "update", "c", "--top")
        # Not manual: priority, then created, as before.
        self.assertEqual(self.slugs("task", "list"),
                         ["hot", "a", "b", "c", "d"])
        conn = db.connect()
        self.addCleanup(conn.close)
        manual(conn, "demo")
        self.assertEqual(self.slugs("task", "list"),
                         ["c", "a", "b", "d", "hot"])
        self.ok(*self.P, "task", "move", "b", "review")
        cols = self.j(*self.P, "status")["columns"]
        self.assertEqual([t["slug"] for t in cols["backlog"]],
                         ["c", "a", "d", "hot"])
        text = self.ok(*self.P, "status")
        self.assertLess(text.index("] c "), text.index("] hot "))
        # pm next still puts P0 first.
        self.assertEqual(self.slugs("next")[0], "hot")


class TestAPI(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        for s in ("c", "d"):
            db.add_task(conn, "alpha", s, s.upper())
        conn.close()
        # alpha: api (P0), ui, c, d

    def path(self, slug, project="alpha"):
        return "/api/tasks/%s/%s/rank" % (project, slug)

    def alpha(self, status=None):
        conn = db.connect()
        self.addCleanup(conn.close)
        return order(conn, "alpha", status)

    def refuse(self, slug, body, status):
        resp, data = self.request("POST", self.path(slug), body=body)
        self.assertEqual(resp.status, status, data)
        return json.loads(data)

    def test_before_after_top_bottom(self):
        out = self.post(self.path("d"), {"before": "ui"})
        self.assertEqual(out["moved"], ["d"])
        self.assertEqual(out["tasks"][0]["slug"], "d")
        self.assertIn("rank", out["tasks"][0])
        self.assertIn("archived", out["tasks"][0])
        self.assertEqual(self.alpha(), ["api", "d", "ui", "c"])
        self.post(self.path("api"), {"after": "c"})
        self.post(self.path("c"), {"top": True})
        self.assertEqual(self.alpha(), ["c", "d", "ui", "api"])
        self.assertEqual(self.post(self.path("api"), {"bottom": True})
                         ["moved"], [])
        ev = self.get("/api/events?project=alpha&limit=5")["events"]
        self.assertEqual(ev[-1]["kind"], "task_rank")
        self.assertEqual(ev[-1]["data"]["source"], "local-board")

    def test_status_and_position_in_one_request(self):
        self.post("/api/tasks/alpha/api", {"status": "review"})
        out = self.post(self.path("d"), {"status": "review",
                                         "before": "api"})
        self.assertEqual(out["tasks"][0]["status"], "review")
        self.assertEqual(self.alpha("review"), ["d", "api"])
        out = self.post(self.path("c"), {"status": "review", "bottom": True})
        self.assertEqual(self.alpha("review"), ["d", "api", "c"])
        kinds = [e["kind"] for e in self.get(
            "/api/events?project=alpha&limit=3")["events"]]
        self.assertEqual(kinds, ["status", "board_edit", "task_rank"])

    def test_group(self):
        out = self.post(self.path("d"), {"group": ["api"], "before": "ui",
                                         "status": "backlog"})
        self.assertEqual(out["moved"], ["d", "api"])
        self.assertEqual(self.alpha(), ["d", "api", "ui", "c"])

    def test_refusals(self):
        self.assertEqual(self.refuse("d", {"before": "zz"}, 400)["field"],
                         "before")
        self.assertEqual(self.refuse("d", {"after": "d"}, 400)["field"],
                         "after")
        self.assertIn("exactly one", self.refuse("d", {}, 400)["error"])
        self.assertIn("exactly one", self.refuse(
            "d", {"top": True, "after": "c"}, 400)["error"])
        self.assertEqual(self.refuse("d", {"top": "yes"}, 400)["field"], "top")
        self.assertEqual(self.refuse("d", {"top": True, "status": "nope"},
                                   400)["field"], "status")
        self.assertEqual(self.refuse("d", {"top": True, "group": "c"},
                                   400)["field"], "group")
        self.assertIn("unknown field", self.refuse(
            "d", {"top": True, "rank": 3}, 400)["error"])
        self.refuse("zz", {"top": True}, 404)
        # A refused move changes nothing, status included.
        self.refuse("d", {"status": "review", "before": "zz"}, 400)
        self.assertEqual(self.alpha("review"), [])
        # Writes get the Origin guard.
        resp, _ = self.request("POST", self.path("d"), body={"top": True},
                               headers={"Origin": "http://evil.example"})
        self.assertEqual(resp.status, 403)


class TestBoardWiring(unittest.TestCase):
    def setUp(self):
        self.js = board_files.read("manual-order.js")
        self.drag = board_files.read("manual-order-drag.js")

    def test_modules_are_features(self):
        feats = board_files.features()
        self.assertEqual(feats["manual-order"][:2], ("manual-order.js", 390))
        self.assertEqual(feats["manual-order-drag"][:2],
                         ("manual-order-drag.js", 391))
        self.assertIn("onEvents: onEvents", feats["manual-order"][2])

    def test_manual_is_an_order_by_option(self):
        self.assertIn('ORDERS.push("manual");', self.js)
        self.assertIn('ORDER_LABEL.manual = "Manual";', self.js)
        self.assertIn("COMPARE.manual = function", self.js)
        # The hooks it uses (one-line exports).
        self.assertRegex(board_files.read("display.js"),
                         r"(?m)^export var COMPARE = \{")
        ui = board_files.read("display-ui.js")
        self.assertRegex(ui, r"(?m)^export var ORDER_LABEL = \{")
        self.assertRegex(ui, r"(?m)^export var DIR_LABEL = \{")
        self.assertIn("manual-order.js", board_files.MODULES)

    def test_events_are_quiet_task_kinds(self):
        self.assertIn('eventKind("task_rank", { task: true });', self.js)
        self.assertIn('eventKind("task_rank", { quiet: true });', self.js)
        self.assertIn('e.kind !== "task_rank"', self.js)
        self.assertIn("e.data.rebalanced", self.js)

    def test_keys_menu_undo_and_drag(self):
        self.assertIn('"Move to top"', self.js)
        self.assertIn('"Move to bottom"', self.js)
        self.assertIn("moveAction(endAction(true));", self.js)
        self.assertIn("undoable(msg, function () { return putBack(undo); }",
                      self.js)
        self.assertIn('" to position " + (list.indexOf(id) + 1) + " of "',
                      self.js)
        self.assertIn('"Switch to Manual order to arrange cards"', self.js)
        self.assertIn('"/rank"', self.js)
        self.assertIn('window.addEventListener("drop", onDrop, true);',
                      self.drag)
        self.assertIn("selectedIds()", self.drag)
        page = board_files.page()
        self.assertIn("Move the card one place up or down (Manual order)",
                      page)
        self.assertIn(".rank-line", board_files.css())

    def test_files_stay_small(self):
        for name in ("manual-order.js", "manual-order-drag.js", "display.js",
                     "display-ui.js"):
            with self.subTest(name=name):
                self.assertLessEqual(
                    board_files.read(name).count("\n"), 400)


if __name__ == "__main__":
    unittest.main()
