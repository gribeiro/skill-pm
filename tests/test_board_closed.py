"""Hiding closed sprints on the board (static/closed.js, sprintMatch).

Off by default: the Sprint picker lists only active and planned sprints and
"All sprints" leaves out closed sprints' tasks; a "Show closed" checkbox next
to the picker (the "board.show-closed" pref, static/prefs.js) turns that off. These tests pin the
markup and wiring and, when Node is installed, run state.js and closed.js
against a small fake DOM. The layout at 390/1024/1440 px is checked in
headless Chrome (scripts/board_shots.py)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from pmtool import server
from tests import board_files
from tests.prefs_stub import PREFS_STUB

STATIC = server.STATIC_DIR


def read(name):
    # index.html as served; "app.css" is every stylesheet (tests/board_files.py).
    return board_files.served(name)


class TestClosedMarkup(unittest.TestCase):
    def setUp(self):
        self.html = read("index.html")

    def test_checkbox_follows_the_sprint_picker_and_starts_hidden(self):
        header = re.search(r'<header class="top">(.*?)</header>', self.html, re.S).group(1)
        sprint = header.index('id="sprint-wrap"')
        wrap = re.search(r'<label class="filter closed-filter" for="closed-toggle" id="closed-wrap" hidden>', header)
        self.assertIsNotNone(wrap)
        self.assertLess(sprint, wrap.start())
        self.assertLess(wrap.start(), header.index('id="needs"'))
        # A real checkbox; its name is the label's text, "Show closed".
        self.assertIn('<input type="checkbox" id="closed-toggle"', header)
        label = re.search(r'id="closed-wrap" hidden>(.*?)</label>', header, re.S).group(1)
        self.assertEqual(re.sub(r"<[^>]+>", "", label).split()[:2], ["Show", "closed"])

    def test_note_and_empty_state(self):
        self.assertRegex(self.html, r'<span class="closed-note" id="closed-note" hidden>')
        self.assertIn('aria-label="Show closed sprints">Show</button>', self.html)
        m = re.search(r'<div class="empty" id="closed-empty" hidden>(.*?)</div>', self.html, re.S)
        self.assertIsNotNone(m)
        self.assertIn('<button type="button" id="closed-empty-show">Show closed sprints</button>', m.group(1))
        # In the board layout, where the lanes would be.
        layout = self.html.index('<div class="board-layout">')
        self.assertLess(layout, self.html.index('id="closed-empty"'))
        self.assertLess(self.html.index('id="closed-empty"'), self.html.index('id="board"'))


class TestClosedWiring(unittest.TestCase):
    def test_board_and_app_use_the_module(self):
        board, app = read("board.js"), read("app.js")
        self.assertIn('from "/closed.js";', board)
        self.assertIn("state.sprints.filter(sprintListed).forEach", board)
        self.assertIn("closedEmpty()", board)
        # closed.js wires itself (feature() in state.js), not app.js.
        self.assertNotIn("closed.js", app)
        self.assertIn('feature({ name: "closed", order: 20, bind: bindClosed });',
                      read("closed.js"))

    def test_every_task_view_goes_through_sprint_match(self):
        # The lanes, the needs-you strip and the filter count all start from
        # state.tasks.filter(sprintMatch); keyboard navigation walks the cards.
        self.assertEqual(read("board.js").count("state.tasks.filter(sprintMatch)"), 2)
        self.assertIn("state.tasks.filter(sprintMatch)", read("filter.js"))

    def test_choice_is_a_pref(self):
        # Kept with prefs.js (the same in every browser), not localStorage.
        js = read("closed.js")
        self.assertNotIn("localStorage", js)
        self.assertIn('export var SHOW_CLOSED = "board.show-closed";', js)
        self.assertIn("setPref(SHOW_CLOSED, on)", js)
        self.assertIn("onPref(SHOW_CLOSED,", js)
        self.assertNotIn("innerHTML", js)


NODE = shutil.which("node")
CORE = """
export function feature() {}  // state.js's registry: not used here
export { $, ALL, NO_SPRINT, SPRINT_PREFIX, closedSprints, inClosedSprint, sprintMatch, state, ui } from "./state.js";
"""
RUN = r"""
const els = {};
function node(id) {
  if (!els[id]) els[id] = { id, hidden: false, textContent: "", title: "", checked: false,
    offsetParent: null, handlers: {}, addEventListener(k, f) { this.handlers[k] = f; }, focus() {} };
  return els[id];
}
globalThis.document = { getElementById: node };
const store = globalThis.__prefs = process.argv[2] === "on" ? { "board.show-closed": true } : {};
globalThis.window = { addEventListener: () => {} };
const S = await import("./state.js");
const C = await import("./closed.js");
const { state, ui } = S;
const out = { loaded: state.showClosed };
let calls = [];
ui.renderSprintPicker = () => calls.push("picker");
ui.render = () => calls.push("render");

state.sprints = [{ name: "Old", status: "closed" }, { name: "Older", status: "closed" },
                 { name: "Now", status: "active" }, { name: "Next", status: "planned" }];
state.tasks = [{ id: 1, sprint: "Old" }, { id: 2, sprint: "Now" }, { id: 3, sprint: "" },
               { id: 4, sprint: "Next" }, { id: 5, sprint: "Gone" }];
const ids = () => state.tasks.filter(S.sprintMatch).map((t) => t.id);
const match = {};
for (const on of [false, true]) {
  state.showClosed = on;
  for (const sel of ["", "none", "s:Old", "s:Now"]) { state.sprint = sel; match[(on ? "on" : "off") + ":" + sel] = ids(); }
}
out.match = match;
state.showClosed = false;
out.listed = state.sprints.filter(C.sprintListed).map((s) => s.name);
out.fallback = C.fallbackSprint();

// closedEmpty: only under "All sprints", only when every task is hidden.
state.sprint = "";
const empty = [C.closedEmpty()];
const keep = state.tasks;
state.tasks = [{ id: 1, sprint: "Old" }, { id: 6, sprint: "Older" }];
empty.push(C.closedEmpty());
state.sprint = "s:Now"; empty.push(C.closedEmpty()); state.sprint = "";
state.showClosed = true; empty.push(C.closedEmpty()); state.showClosed = false;
state.tasks = []; empty.push(C.closedEmpty());
out.empty = empty;

// Rendering: the checkbox, the strip's note and the empty state.
state.tasks = [{ id: 1, sprint: "Old" }, { id: 6, sprint: "Older" }];
node("sprint-wrap").hidden = false;
C.renderClosed(true);
out.off = { wrap: node("closed-wrap").hidden, checked: node("closed-toggle").checked,
            note: node("closed-note").hidden, text: node("closed-note-text").textContent,
            count: node("closed-count").textContent, title: node("closed-wrap").title,
            empty: node("closed-empty").hidden, head: node("closed-empty-title").textContent,
            body: node("closed-empty-text").textContent };
state.sprints = state.sprints.filter((s) => s.status === "closed");
C.renderClosed(true);
out.allClosedHead = node("closed-empty-title").textContent;
state.sprints = [{ name: "Now", status: "active" }];
C.renderClosed(false);
out.noneClosed = { wrap: node("closed-wrap").hidden, note: node("closed-note").hidden, empty: node("closed-empty").hidden };

// The checkbox: on, pick a closed sprint, off -> back to the active sprint.
state.sprints = [{ name: "Old", status: "closed" }, { name: "Now", status: "active" }];
C.bindClosed();
node("closed-toggle").handlers.change({ target: { checked: true } });
out.afterOn = { show: state.showClosed, stored: store["board.show-closed"], calls: calls.slice() };
calls = [];
state.sprint = "s:Old";
node("closed-toggle").handlers.change({ target: { checked: false } });
out.afterOff = { show: state.showClosed, sprint: state.sprint, stored: store["board.show-closed"], calls: calls.slice() };
state.sprints = [{ name: "Old", status: "closed" }];
state.sprint = "s:Old";
node("closed-empty-show").handlers.click();
node("closed-toggle").handlers.change({ target: { checked: false } });
out.offNoActive = state.sprint;
// A planned sprint stays selected when closed ones are hidden.
state.sprints = [{ name: "Old", status: "closed" }, { name: "Next", status: "planned" }];
state.sprint = "s:Next";
node("closed-toggle").handlers.change({ target: { checked: true } });
node("closed-toggle").handlers.change({ target: { checked: false } });
out.keepsPlanned = state.sprint;
// Another browser turns it on: shown, and not saved back.
state.sprints = [{ name: "Old", status: "closed" }, { name: "Now", status: "active" }];
calls = [];
globalThis.__firePref("board.show-closed", true);
out.remote = { show: state.showClosed, checked: node("closed-toggle").checked, calls: calls.slice() };
console.log(JSON.stringify(out));
"""


def run_node(mode):
    tmp = tempfile.mkdtemp()
    try:
        files = {"state.js": read("state.js"),
                 "closed.js": read("closed.js").replace('from "/core.js"', 'from "./core.js"')
                                               .replace('from "/prefs.js"', 'from "./prefs.js"'),
                 "prefs.js": PREFS_STUB,
                 "core.js": CORE, "run.mjs": RUN, "package.json": '{"type": "module"}'}
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs"), mode], capture_output=True,
                             text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        return json.loads(res.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(NODE, "node is not installed")
class TestClosedBehaviour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run_node("off")

    def test_default_is_off_and_stored_choice_is_read(self):
        self.assertFalse(self.out["loaded"])
        self.assertTrue(run_node("on")["loaded"])


    def test_sprint_match(self):
        m = self.out["match"]
        # Off: "All sprints" drops closed sprints' tasks only; a sprint the
        # page doesn't know (5) still shows.
        self.assertEqual(m["off:"], [2, 3, 4, 5])
        self.assertEqual(m["on:"], [1, 2, 3, 4, 5])
        for on in ("off", "on"):
            self.assertEqual(m[on + ":none"], [3])
            self.assertEqual(m[on + ":s:Old"], [1])
            self.assertEqual(m[on + ":s:Now"], [2])

    def test_picker_lists_open_sprints_and_falls_back_to_the_active_one(self):
        self.assertEqual(self.out["listed"], ["Now", "Next"])
        self.assertEqual(self.out["fallback"], "s:Now")

    def test_closed_empty(self):
        # tasks still shown; only closed tasks; another sprint selected;
        # toggle on; no tasks at all.
        self.assertEqual(self.out["empty"], [False, True, False, False, False])

    def test_render(self):
        off = self.out["off"]
        self.assertFalse(off["wrap"])
        self.assertFalse(off["checked"])
        self.assertFalse(off["note"])
        self.assertEqual(off["text"], "2 closed sprints hidden")
        self.assertEqual(off["count"], " (2 hidden)")
        self.assertEqual(off["title"], "2 closed sprints hidden")
        self.assertFalse(off["empty"])
        self.assertEqual(off["head"], "Nothing in the open sprints")
        self.assertEqual(off["body"], "The 2 tasks here are in 2 closed sprints, which are hidden. "
                                      "Nothing was deleted.")
        self.assertEqual(self.out["allClosedHead"], "Every sprint is closed")
        # No closed sprints: no checkbox, no note, no empty state.
        self.assertEqual(self.out["noneClosed"], {"wrap": True, "note": True, "empty": True})

    def test_toggle(self):
        self.assertEqual(self.out["afterOn"], {"show": True, "stored": True, "calls": ["picker", "render"]})
        # Off with a closed sprint selected: back to the active sprint.
        self.assertEqual(self.out["afterOff"], {"show": False, "sprint": "s:Now", "stored": False,
                                                "calls": ["picker", "render"]})
        # ... or to "All sprints" when there is none.
        self.assertEqual(self.out["offNoActive"], "")
        self.assertEqual(self.out["keepsPlanned"], "s:Next")
        self.assertEqual(self.out["remote"]["show"], True)
        self.assertEqual(self.out["remote"]["calls"], ["picker", "render"])


if __name__ == "__main__":
    unittest.main()
