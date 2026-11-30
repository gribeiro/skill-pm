"""One roadmap goal per sprint, and what a planned goal counts
(roadmap-goal-per-sprint-and-leftovers; pmtool/roadmap_one_goal.py,
docs/roadmap.md section 17).

- ``pm roadmap planned`` (and :func:`roadmap.mark_planned`, the only write
  that gives a goal its sprint) refuses a second goal for a sprint, in a
  plain sentence naming the sprint, the goal it holds and what to do.
- Rows from before the rule are left alone: ``shared_sprints`` (the
  roadmap read and ``pm roadmap show``) lists them, read only.
- A planned goal's ``progress`` is its sprint's tasks plus the ones filed
  for it, each once; a goal sharing an old sprint counts only its own.
- The PM-last-checked wording is true under the once-a-minute write limit
  (static/request-wait.js; run with node).
- The Chrome checks (PM_BROWSER_TESTS=1): the Roadmap's planned rows show
  done/total and the shared note at 1440, 1024 and 390 with no horizontal
  overflow; the board's run chip is in sentence case and breaks only
  between its phrases."""

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from pmtool import db, roadmap as rm, roadmap_one_goal as one
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_request_wait_board import NODE
from tests.test_roadmap import Base
from tests.test_server import ServerTestCase


def plan_as_before_the_rule(conn, project, iid, sprint):
    """Plan goal ``iid`` into ``sprint`` the way an old database could hold
    it (a second goal in a sprint): straight into the row, as no command
    may any more, then the run order is synced as a plan would."""
    from pmtool import roadmap_order
    with db.write_tx(conn):
        conn.execute("UPDATE roadmap_items SET state = 'planned', sprint = ?,"
                     " planned_at = ?, updated = ? WHERE project = ? AND"
                     " id = ?", (sprint, db.now(), db.now(), project,
                                 int(iid)))
        roadmap_order.sync(conn, project)


class Seeded(Base):
    """#1 Offline board and #2 Phone first approved, #3 Teams proposed;
    sprint S20 (Base) and S21."""

    def setUp(self):
        super().setUp()
        rm.add_item(self.conn, "demo", "Offline board")
        rm.add_item(self.conn, "demo", "Phone first")
        rm.add_item(self.conn, "demo", "Teams")
        rm.approve(self.conn, "demo", [1, 2])
        db.add_sprint(self.conn, "demo", "S21", goal="second")


class TestTheRule(Seeded):
    def test_a_second_goal_is_refused_in_plain_words(self):
        rm.mark_planned(self.conn, "demo", 1, "S20")
        n = len(self.events())
        err = self.refuse("pm", "roadmap", "planned", "2", "--sprint", "S20")
        self.assertEqual(err.strip(), "pm: error: " + (
            "Sprint S20 already holds roadmap goal #1 (Offline board), and a "
            "sprint holds one roadmap goal: plan goal #2 into its own sprint "
            "(pm sprint add NAME --goal ..., then pm roadmap planned 2 "
            "--sprint NAME)"))
        # The user at a terminal is held to it too.
        self.refuse("user", "roadmap", "planned", "2", "--sprint", "S20")
        self.assertEqual(self.item(2)["state"], "approved")
        self.assertEqual(len(self.events()), n)
        # Its own sprint is fine, and the same sprint again is no change.
        self.assertIn("planned as sprint S21", self.ok(
            "pm", "roadmap", "planned", "2", "--sprint", "S21"))
        self.assertEqual(rm.mark_planned(self.conn, "demo", 1, "S20")
                         ["sprint"], "S20")

    def test_the_store_refuses_too(self):
        rm.mark_planned(self.conn, "demo", 1, "S20")
        with self.assertRaises(ValueError) as e:
            rm.mark_planned(self.conn, "demo", 2, "S20", by=rm.YOU)
        self.assertIn("already holds roadmap goal #1", str(e.exception))

    def test_a_sprint_freed_by_its_delete_takes_a_goal_again(self):
        from pmtool import sprint_delete
        rm.mark_planned(self.conn, "demo", 1, "S21")
        sprint_delete.delete_sprint(self.conn, "demo", "S21")
        self.assertEqual(self.item(1)["state"], "approved")
        rm.mark_planned(self.conn, "demo", 2, "S20")
        self.assertEqual(self.item(2)["sprint"], "S20")


class TestOldRows(Seeded):
    def test_the_check_lists_them_and_changes_nothing(self):
        rm.mark_planned(self.conn, "demo", 1, "S20")
        self.assertEqual(one.shared_sprints(self.conn, "demo"), [])
        plan_as_before_the_rule(self.conn, "demo", 2, "S20")
        before = self.conn.execute(
            "SELECT * FROM roadmap_items ORDER BY id").fetchall()
        n = len(self.events())
        self.assertEqual(one.shared_sprints(self.conn, "demo"), [
            {"sprint": "S20", "sprint_status": "planned", "items": [1, 2]}])
        v = self.j("user", "roadmap", "show")
        self.assertEqual(v["shared_sprints"], [
            {"sprint": "S20", "sprint_status": "planned", "items": [1, 2]}])
        self.assertIn("Planned before the one-goal-per-sprint rule, left as "
                      "they are: Sprint S20 holds goals #1 and #2. Their "
                      "cards count only the tasks filed for each goal.",
                      self.ok("user", "roadmap", "show"))
        self.assertEqual([tuple(r) for r in self.conn.execute(
            "SELECT * FROM roadmap_items ORDER BY id")],
            [tuple(r) for r in before])
        self.assertEqual(len(self.events()), n)

    def test_no_line_when_every_sprint_holds_one(self):
        rm.mark_planned(self.conn, "demo", 1, "S20")
        self.assertNotIn("one-goal-per-sprint",
                         self.ok("user", "roadmap", "show"))


class TestProgress(Seeded):
    def add(self, slug, sprint, roadmap=None, status=None):
        argv = ["task", "add", slug, slug.title(), "--sprint", sprint]
        if roadmap:
            argv += ["--roadmap", str(roadmap)]
        self.ok("pm", *argv)
        if status:
            db.update_task(self.conn, "demo", slug, status=status)

    def test_a_goal_alone_counts_its_sprint_once(self):
        rm.mark_planned(self.conn, "demo", 1, "S20")
        self.add("a", "S20", roadmap=1, status="done")
        self.add("b", "S20")
        self.add("c", "S20", status="done")
        self.add("d", "S20", roadmap=1)
        db.update_task(self.conn, "demo", "d", sprint="S21")  # moved: keeps its link
        it = self.item(1)
        self.assertEqual((it["tasks"], it["task_count"]), (["a", "d"], 2))
        self.assertEqual(it["progress"], {"done": 2, "total": 4,
                                          "shared_with": []})
        self.assertIn("      tasks: 2/4 done", self.ok("user", "roadmap",
                                                       "show"))
        # Before it is planned only what was filed for it counts.
        self.assertEqual(self.item(2)["progress"],
                         {"done": 0, "total": 0, "shared_with": []})

    def test_a_done_duplicate_is_left_out(self):
        rm.mark_planned(self.conn, "demo", 1, "S20")
        self.add("a", "S20", status="done")
        self.add("b", "S20")
        self.ok("pm", "task", "relate", "b", "duplicate", "a")
        self.assertEqual(self.item(1)["progress"]["total"], 1)

    def test_a_shared_old_sprint_counts_each_goals_own(self):
        rm.mark_planned(self.conn, "demo", 1, "S20")
        plan_as_before_the_rule(self.conn, "demo", 2, "S20")
        self.add("a", "S20", roadmap=1, status="done")
        self.add("b", "S20", roadmap=2)
        self.add("c", "S20")                 # nobody's: counted for neither
        one_, two = self.item(1), self.item(2)
        self.assertEqual(one_["progress"], {"done": 1, "total": 1,
                                            "shared_with": [2]})
        self.assertEqual(two["progress"], {"done": 0, "total": 1,
                                           "shared_with": [1]})
        self.assertIn("      tasks: 1/1 done (filed for this goal; its "
                      "sprint is shared with #2)",
                      self.ok("user", "roadmap", "show"))


class TestTheRead(ServerTestCase):
    def test_the_api_gives_progress_and_shared_sprints(self):
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        db.add_sprint(conn, "alpha", "S1")
        for t in ("A", "B"):
            rm.add_item(conn, "alpha", t)
        rm.approve(conn, "alpha", [1, 2])
        rm.mark_planned(conn, "alpha", 1, "S1")
        db.update_task(conn, "alpha", "api", sprint="S1")
        resp, body = self.request("GET", "/api/roadmap/alpha")
        self.assertEqual(resp.status, 200, body)
        d = json.loads(body)
        self.assertEqual(d["shared_sprints"], [])
        self.assertEqual(d["items"][0]["progress"],
                         {"done": 0, "total": 1, "shared_with": []})
        plan_as_before_the_rule(conn, "alpha", 2, "S1")
        d = json.loads(self.request("GET", "/api/roadmap/alpha")[1])
        self.assertEqual(d["shared_sprints"][0]["items"], [1, 2])
        self.assertEqual(d["items"][0]["progress"]["shared_with"], [2])


class TestStatic(unittest.TestCase):
    def test_rows_show_done_of_total_and_the_shared_note(self):
        js = board_files.read("roadmap-rows.js")
        self.assertIn('return c.done + "/" + plural(c.total, "task") + " done";', js)
        self.assertIn('"Shares its sprint with goal"', js)
        self.assertIn("taskDone(e.item, e.sprint)", board_files.read("roadmap-list.js"))

    def test_run_chip_is_sentence_case_and_breaks_between_phrases(self):
        js = board_files.read("runs.js")
        for text in ('"Running, run "', '"Last run failed"', '"Rework "'):
            self.assertIn(text, js)
        css = board_files.read("css/812-run-chip-fit.css")
        self.assertIn("white-space: nowrap", css)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(")

    def test_the_design_note_records_the_casing(self):
        from tests.changelog_entry import ROOT
        with open(os.path.join(ROOT, "docs", "design", "pass-2.md"), encoding="utf-8") as f:
            doc = f.read()
        self.assertIn("Run chip casing (decided", doc)

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("one roadmap goal", entry("roadmap-goal-per-sprint-and-leftovers"))


# What the check line says, from static/request-wait.js under node.
CHECK = r"""
import { waitTexts } from "./request-wait.mjs";
var now = Date.parse("2026-11-28T12:00:00Z"), m = 60000;
function at(min) { return new Date(now - min * m).toISOString(); }
var running = { state: "running", last_seen: at(0.1) };
function r(since, checked) { return { pm_heard: "waiting", pm_waiting: { since: at(since) }, pm_checked: at(checked), pm_session: running }; }
console.log(JSON.stringify({
  fresh: waitTexts(r(4, 0.5), now).check,
  older: waitTexts(r(4, 2), now).check,
  // Written 30 s before the wait began: a later check within that minute
  // may be unrecorded, so it is not "none since".
  hidden: waitTexts(r(4, 4.5), now).check,
  hidden_note: waitTexts(r(4, 4.5), now).note,
  before: waitTexts(r(4, 6), now).check,
}));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestCheckWording(unittest.TestCase):
    def test_the_line_is_true_under_the_write_limit(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        files = {"core.mjs": "export function el() {}\nexport function api() {}\n"
                             "export function enc(s) { return s; }\nexport function feature() {}\n",
                 "request-wait.mjs": board_files.read("request-wait.js").replace('from "/core.js"', 'from "./core.mjs"'),
                 "run.mjs": CHECK}
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], cwd=tmp, capture_output=True, text=True,
                             timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        o = json.loads(res.stdout)
        self.assertEqual(o["fresh"], "The PM checked in the last minute")
        self.assertEqual(o["older"], "The PM last checked 2 min ago")
        self.assertEqual(o["hidden"], "The PM last checked 4 min ago")
        # Not surely seen: it still says when the PM reads it.
        self.assertIn("reads this at its next check", o["hidden_note"])
        self.assertEqual(o["before"], "No PM session has checked since you sent this")
        from pmtool import request_waiting
        self.assertEqual(request_waiting.CHECK_EVERY_S, 60)
        self.assertIn("var CHECK_EVERY = 60000;", files["request-wait.mjs"])


# ------------------------------------------------------------ Chrome

OVERFLOW = "document.documentElement.scrollWidth - document.documentElement.clientWidth"


def seed_roadmap(conn):
    """A planned goal alone in its sprint with tasks, and an old sprint
    holding two goals (planned before the rule)."""
    p = "demo"
    for name in ("Roadmap one", "Roadmap shared"):
        if db.get_sprint(conn, p, name) is None:
            db.add_sprint(conn, p, name, goal=name)
    a = rm.add_item(conn, p, "Phones first", goal="Every view at 390 px.")
    b = rm.add_item(conn, p, "Offline board", goal="Read without the server.")
    c = rm.add_item(conn, p, "Shared boards", goal="Two people, one board.")
    rm.approve(conn, p, [a["id"], b["id"], c["id"]])
    rm.mark_planned(conn, p, a["id"], "Roadmap one")
    rm.mark_planned(conn, p, b["id"], "Roadmap shared")
    plan_as_before_the_rule(conn, p, c["id"], "Roadmap shared")
    for i, slug in enumerate(("rm-one-a", "rm-one-b", "rm-one-c")):
        db.add_task(conn, p, slug, "Roadmap task %d" % i, sprint="Roadmap one")
    db.update_task(conn, p, "rm-one-a", status="done")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestOneGoalInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=30, prepare=seed_roadmap)

    def roadmap(self, w, phone=False):
        b = self.b
        if phone:
            b.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=844, deviceScaleFactor=1, mobile=True)
        else:
            b.size(w, 900)
        b.open("/roadmap?project=demo")
        b.wait("document.body.innerText.includes('Phones first')", 10)
        time.sleep(0.5)

    def row_text(self, title):
        return self.b.js("[...document.querySelectorAll('.rm-item.is-planned')].filter(n => "
                         "n.querySelector('.rm-title').textContent === %s).map(n => n.innerText)[0] || ''"
                         % json.dumps(title))

    def test_planned_rows_at_three_widths(self):
        for w in (1440, 1024, 390):
            with self.subTest(width=w):
                self.roadmap(w, phone=w == 390)
                one_ = self.row_text("Phones first")
                self.assertIn("1/3 tasks done", one_)
                shared = self.row_text("Offline board")
                self.assertIn("No tasks yet", shared)
                self.assertIn("Shares its sprint with goal #", shared)
                self.assertEqual(self.b.js("document.querySelectorAll('.rm-item[data-shared=\"yes\"]').length"), 2)
                self.assertLessEqual(self.b.js(OVERFLOW), 0)
                self.b.js("document.querySelector('.rm-item.is-planned').scrollIntoView({block: 'center'}), 1")
                time.sleep(0.2)
                self.b.shot("one-goal-roadmap-%d" % w)

    def test_run_chip_sentence_case_and_whole_phrases(self):
        b = self.b
        for w in (1440, 1024, 390):
            with self.subTest(width=w):
                if w == 390:
                    b.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=844, deviceScaleFactor=1,
                               mobile=True)
                else:
                    b.size(w, 900)
                b.open("/?project=demo")
                b.wait("!!document.querySelector('#board .card .run-chip.running')", 10)
                time.sleep(0.5)
                chips = b.js("""[...document.querySelectorAll('#board .card .run-chip.running')]
                  .filter(c => c.getClientRects().length).map(c => {
                    const parts = [...c.querySelectorAll('.run-what, .since')].map(p => new Set([...p.getClientRects()].map(r => Math.round(r.top))).size);
                    return [c.textContent, parts]; })""")
                self.assertTrue(chips)
                for text, parts in chips:
                    self.assertRegex(text, r"^Running, run \d+, (under a minute|\d+[mhd]\b)")
                    # Each phrase is one box: no break inside a phrase.
                    self.assertEqual(parts, [1, 1], text)
                self.assertNotIn("last run failed", b.js("document.body.innerText"))
                self.assertLessEqual(b.js(OVERFLOW), 0)
                b.js("document.querySelector('#board .card .run-chip.running').scrollIntoView({block: 'center'}), 1")
                time.sleep(0.2)
                b.shot("one-goal-run-chip-%d" % w)


if __name__ == "__main__":
    unittest.main()
