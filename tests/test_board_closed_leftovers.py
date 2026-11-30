"""Closed sprints, the leftovers (board-closed-leftovers): no Sprint picker or
"Show closed" on /squads (squads-header.js; on the Board, Show closed where
the header's fitting keeps it, nav-room.js, and Settings > Board where it
does not), closed sprints' tasks hidden
under All projects too (poll.js loads every project's sprints from
GET /api/sprints; state.js inClosedSprint), a closed sprint picked by a
saved view or a link stays picked with "Show closed" off, the phone's
Filters count leaves "Show closed" out (and counts nothing off the board),
and a long project name can't push the phone's Filters rows past 390 px.
Static and Node checks always run (Node when installed); the Chrome checks
need PM_BROWSER_TESTS=1 (and Chrome)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from pmtool import db
from tests import board_files
from tests.prefs_stub import PREFS_STUB
from tests.test_board_leftovers_3 import BROWSER, Browser
from tests.test_server import ServerTestCase

read = board_files.served


class TestSquadsHeader(unittest.TestCase):
    def test_module_marks_the_squads_page(self):
        js = read("squads-header.js")
        self.assertTrue(js.startswith("// PM local board: "))
        self.assertIn('classList.toggle("view-squads", state.view === "squads")', js)
        # Set at load too, so the first paint of /squads has the right header.
        self.assertIn('/^\\/+squads\\/?$/.test(window.location.pathname)', js)
        self.assertRegex(js, r'feature\(\{ name: "squads-header", order: 530, bind: markView, render: markView \}\);\s*$')

    def test_css_hides_both_there(self):
        css = board_files.css()
        self.assertRegex(css, r"html\.view-squads #sprint-wrap,\s*html\.view-squads #closed-wrap \{ display: none !important; \}")

    def test_squads_page_does_not_ask_for_a_sprint(self):
        # What makes hiding right: the overview counts every sprint.
        poll = read("poll.js")
        self.assertIn('api("GET", "/api/squads" + q)', poll)
        self.assertNotIn("/api/squads?sprint", poll)


class TestAllProjectsWiring(unittest.TestCase):
    def test_poll_loads_every_projects_sprints_under_all_projects(self):
        poll = read("poll.js")
        self.assertIn('api("GET", "/api/sprints" + q).catch(', poll)
        self.assertIn("state.sprints = p ? sprints : [];", poll)
        self.assertIn("state.allSprints = p ? [] : sprints;", poll)
        self.assertIn("state.allSprints = [];", poll)  # switchProject

    def test_counts_use_the_same_test(self):
        self.assertIn("inClosedSprint(t)", read("archive.js"))
        self.assertIn("inClosedSprint(t)", read("closed.js"))

    def test_phone_filters_count(self):
        js = read("phone.js")
        self.assertIn('var n = folded() && state.view === "board" ? activeFilterCount(', js)
        self.assertNotIn("showClosed", js)

    def test_phone_filter_rows_can_shrink(self):
        css = board_files.css()
        self.assertRegex(css, r"\.filters-open \.bar > label\.filter,\s*\.filters-open label\.filter select \{ min-width: 0; \}")


class TestSprintsApiForAllProjects(ServerTestCase):
    def test_without_project_every_sprint_with_its_project(self):
        conn = db.connect()
        try:
            for p in ("alpha", "beta"):
                db.add_sprint(conn, p, "S1")
                db.start_sprint(conn, p, "S1")
            db.close_sprint(conn, "alpha", "S1")
        finally:
            conn.close()
        resp, data = self.request("GET", "/api/sprints")
        self.assertEqual(resp.status, 200)
        rows = [(s["project"], s["name"], s["status"]) for s in json.loads(data)["sprints"]]
        self.assertEqual(rows, [("alpha", "S1", "closed"), ("beta", "S1", "active")])


NODE = shutil.which("node")
CORE = """
export function feature() {}
export { $, ALL, NO_SPRINT, SPRINT_PREFIX, closedSprints, inClosedSprint, sprintMatch, state, ui } from "./state.js";
"""
RUN = r"""
const els = {};
function node(id) {
  if (!els[id]) els[id] = { id, hidden: false, textContent: "", title: "", checked: false, options: [],
    offsetParent: null, handlers: {}, addEventListener(k, f) { this.handlers[k] = f; }, focus() {} };
  return els[id];
}
globalThis.document = { getElementById: node };
globalThis.window = { addEventListener: () => {} };
const S = await import("./state.js");
const C = await import("./closed.js");
const { state, ui } = S;
let calls = [];
ui.renderSprintPicker = () => calls.push("picker");
ui.render = () => calls.push("render");
const out = {};

// All projects: no project's sprints, every project's in allSprints. The
// same sprint name is closed in one project and active in another.
state.project = "";
state.sprint = "";
state.sprints = [];
state.allSprints = [{ project: "a", name: "S1", status: "closed" }, { project: "b", name: "S1", status: "active" },
                    { project: "b", name: "Old", status: "closed" }];
state.tasks = [{ id: 1, project: "a", sprint: "S1" }, { id: 2, project: "b", sprint: "S1" },
               { id: 3, project: "b", sprint: "Old" }, { id: 4, project: "a", sprint: "" }];
const ids = () => state.tasks.filter(S.sprintMatch).map((t) => t.id);
out.allOff = ids();
state.showClosed = true; out.allOn = ids(); state.showClosed = false;
node("sprint-wrap").hidden = true;  // no Sprint picker under All projects
C.renderClosed(false);
out.allRender = { wrap: node("closed-wrap").hidden, count: node("closed-count").textContent };
state.tasks = [{ id: 1, project: "a", sprint: "S1" }, { id: 3, project: "b", sprint: "Old" }];
out.allEmpty = C.closedEmpty();
C.renderClosed(true);
out.allEmptyHead = node("closed-empty-title").textContent;

// One project: a closed sprint picked (a view or a link) stays listed.
state.project = "b";
state.allSprints = [];
state.sprints = [{ name: "Old", status: "closed" }, { name: "Now", status: "active" }];
state.sprint = "s:Old";
out.listedPicked = state.sprints.filter(C.sprintListed).map((s) => s.name);
node("sprint-wrap").hidden = false;
C.renderClosed();
out.notePicked = node("closed-note").hidden;
state.sprint = "s:Now";
out.listedOther = state.sprints.filter(C.sprintListed).map((s) => s.name);
C.renderClosed();
out.noteOther = node("closed-note").hidden;

// Picking another sprint drops the closed one from the picker at once.
C.bindClosed();
node("sprint").options = [{ value: "" }, { value: "s:Now" }, { value: "s:Old" }, { value: "none" }];
calls = [];
node("sprint").handlers.change();
out.afterPick = calls.slice();
node("sprint").options = [{ value: "" }, { value: "s:Now" }, { value: "none" }];
calls = [];
node("sprint").handlers.change();
out.afterPickClean = calls.slice();
console.log(JSON.stringify(out));
"""


def run_node():
    tmp = tempfile.mkdtemp()
    try:
        files = {"state.js": read("state.js"),
                 "closed.js": read("closed.js").replace('from "/core.js"', 'from "./core.js"')
                                               .replace('from "/prefs.js"', 'from "./prefs.js"'),
                 "prefs.js": PREFS_STUB, "core.js": CORE, "run.mjs": RUN,
                 "package.json": '{"type": "module"}'}
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True, text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        return json.loads(res.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(NODE, "node is not installed")
class TestClosedBehaviour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run_node()

    def test_all_projects_hides_closed_sprints_tasks_per_project(self):
        # Task 1 is in a's closed S1; task 2 in b's active S1 stays.
        self.assertEqual(self.out["allOff"], [2, 4])
        self.assertEqual(self.out["allOn"], [1, 2, 3, 4])

    def test_all_projects_shows_the_checkbox_on_its_own(self):
        self.assertEqual(self.out["allRender"], {"wrap": False, "count": " (2 hidden)"})
        self.assertTrue(self.out["allEmpty"])
        self.assertEqual(self.out["allEmptyHead"], "Nothing in the open sprints")

    def test_a_picked_closed_sprint_stays(self):
        self.assertEqual(self.out["listedPicked"], ["Old", "Now"])
        self.assertTrue(self.out["notePicked"])  # no "1 closed sprint hidden" over it
        self.assertEqual(self.out["listedOther"], ["Now"])
        self.assertFalse(self.out["noteOther"])
        self.assertEqual(self.out["afterPick"], ["picker", "render"])
        self.assertEqual(self.out["afterPickClean"], [])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestInChrome(unittest.TestCase):
    LONG = "customer-onboarding-and-billing-platform"

    @classmethod
    def setUpClass(cls):
        def prepare(conn):
            db.upsert_project(conn, cls.LONG, base="main")
            db.add_sprint(conn, cls.LONG, "Q3 hardening and the long-awaited billing migration")
            db.add_sprint(conn, cls.LONG, "Q4 onboarding revamp with partner integrations")
            db.start_sprint(conn, cls.LONG, "Q3 hardening and the long-awaited billing migration")
            db.add_task(conn, cls.LONG, "old", "Old billing task",
                        sprint="Q3 hardening and the long-awaited billing migration")
            db.update_task(conn, cls.LONG, "old", status="done")
            db.close_sprint(conn, cls.LONG, "Q3 hardening and the long-awaited billing migration")
            db.start_sprint(conn, cls.LONG, "Q4 onboarding revamp with partner integrations")
        cls.b = Browser(cls, prepare=prepare)

    def js(self, expr):
        return self.b.js(expr)

    def shown(self, id_):
        return self.js("getComputedStyle(document.getElementById(%r)).display !== 'none' && "
                       "!document.getElementById(%r).hidden" % (id_, id_))

    def room(self):
        # The header's fitting steps taken (nav-room.js STEPS); "closed"
        # hides Show closed while it is off, by design.
        return self.js("(document.querySelector('header.top .bar').getAttribute('data-room') || '')"
                       ".split(' ').filter(Boolean)")

    def test_squads_page_has_no_sprint_controls(self):
        # Whether the header has room for Show closed is nav-room.js's
        # call and changes with the content and the step order, so this
        # reads its answer instead of expecting it at a width: on the Board
        # the Sprint picker shows, Show closed shows where the header kept
        # it (the next test: Settings > Board has it where the header did
        # not); on /squads neither shows at any width.
        for w in (1440, 2400):
            with self.subTest(width=w):
                self.b.size(w, 900)
                self.b.open("/?project=demo")
                self.assertTrue(self.shown("sprint-wrap"))
                room = self.room()
                self.assertEqual(self.shown("closed-wrap"), "closed" not in room, (w, room))
                self.b.open("/squads?project=demo")
                self.assertFalse(self.shown("sprint-wrap"))
                self.assertFalse(self.shown("closed-wrap"))
        self.b.shot("closed-leftovers-squads")

    def saved_show_closed(self, on):
        # The pref is saved after a short delay (prefs.js): wait for the
        # server's answer before leaving the page.
        self.b.wait("fetch('/api/prefs').then(r => r.json())"
                    ".then(j => (j.global || {})['board.show-closed'] === %s)" % ("true" if on else "false"),
                    timeout=10)

    def test_show_closed_is_reachable_where_the_header_hides_it(self):
        # Settings > Board's "Show closed sprints" reaches it at any width;
        # it is the way where the header took its "closed" step (1440 px
        # with the demo's content today). Ticked there, the header's Show
        # closed shows, ticked, whatever the step (a ticked one stays).
        self.b.size(1440, 900)
        self.b.open("/?project=demo")
        room = self.room()
        self.assertEqual(self.shown("closed-wrap"), "closed" not in room, room)
        self.b.open("/settings/board?project=demo")
        self.b.wait("!!document.getElementById('set-show-closed')", timeout=30)
        self.assertIn("Show closed sprints",
                      self.js("document.getElementById('set-show-closed').parentElement.textContent"))
        self.assertFalse(self.js("document.getElementById('set-show-closed').checked"))
        self.js("document.getElementById('set-show-closed').click()")
        try:
            self.saved_show_closed(True)
            self.b.open("/?project=demo")
            self.b.wait("document.getElementById('closed-toggle').checked")
            self.assertTrue(self.shown("closed-wrap"))
        finally:
            self.b.open("/settings/board?project=demo")
            self.b.wait("!!document.getElementById('set-show-closed')", timeout=30)
            if self.js("document.getElementById('set-show-closed').checked"):
                self.js("document.getElementById('set-show-closed').click()")
                self.saved_show_closed(False)
            self.b.open("/?project=demo")
            self.b.wait("!document.getElementById('closed-toggle').checked")

    def test_all_projects_hides_closed_sprints_tasks(self):
        self.b.size(1440, 900)
        self.b.open("/?project=demo")
        self.js("(function(){var s=document.getElementById('project');s.value='';"
                "s.dispatchEvent(new Event('change'))})()")
        self.b.wait("document.getElementById('project').value === '' && "
                    "!document.getElementById('closed-wrap').hidden")
        titles = self.js("[...document.querySelectorAll('#board .card')].map(c => c.textContent)")
        self.assertFalse(any("Old billing task" in t for t in titles))
        self.assertIn("in closed sprints hidden", self.js("document.getElementById('archive-note').textContent"))
        self.b.shot("closed-leftovers-all-projects")

    def test_link_to_a_closed_sprint_keeps_it(self):
        self.b.size(1440, 900)
        self.b.open("/?project=demo&d=sp:Foundations")
        self.assertEqual(self.js("document.getElementById('sprint').value"), "s:Foundations")
        self.assertFalse(self.js("document.getElementById('closed-toggle').checked"))

    def test_long_names_one_row_and_no_overflow(self):
        for w in (1024, 1440):
            self.b.size(w, 800)
            self.b.open("/?project=" + self.LONG)
            # One row: every shown item centred on the same line.
            mids = self.js("[...document.querySelectorAll('header.top .bar > *')]"
                           ".filter(e => e.offsetParent && e.getBoundingClientRect().height > 2)"
                           ".map(e => { var r = e.getBoundingClientRect(); return Math.round(r.top + r.height / 2); })")
            self.assertLessEqual(max(mids) - min(mids), 4, (w, mids))
            self.assertEqual(self.js("document.documentElement.scrollWidth"), w)
        self.b.cdp.call("Emulation.setDeviceMetricsOverride", width=390, height=844,
                        deviceScaleFactor=1, mobile=False)
        self.b.open("/?project=" + self.LONG)
        self.js("document.getElementById('filters-toggle').click()")
        self.assertEqual(self.js("document.documentElement.scrollWidth"), 390)
        self.b.shot("closed-leftovers-phone-filters")


if __name__ == "__main__":
    unittest.main()
