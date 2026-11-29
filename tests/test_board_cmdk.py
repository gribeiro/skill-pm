"""The command menu (static/cmdk.js): markup, wiring and the matching logic.

The pure parts (score, rank, collect, registerCommand) run in node against
stub modules, as in test_board_phone.py; the dialog itself is checked in a
real browser (scripts/board_shots.py's CDP client)."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.test_board_lanes import read
from tests.prefs_stub import PREFS_STUB


class TestCmdkMarkup(unittest.TestCase):
    def setUp(self):
        self.html = read("index.html")

    def dialog(self, ident):
        d = self.html[self.html.index('<dialog id="%s"' % ident):]
        return d[:d.index("</dialog>")]

    def test_dialog_after_main_with_a_combobox_and_listbox(self):
        tail = self.html[self.html.index("</main>"):]
        self.assertIn('<dialog id="cmdk" aria-labelledby="cmdk-title">', tail)
        d = self.dialog("cmdk")
        self.assertIn('id="cmdk-title">Command menu</h2>', d)
        for part in ('id="cmdk-q" role="combobox"', 'aria-label="Search tasks and commands"',
                     'aria-controls="cmdk-list"', 'aria-autocomplete="list"',
                     'id="cmdk-list" role="listbox"', 'aria-label="Close command menu"',
                     'id="cmdk-status" role="status"', 'id="cmdk-empty" hidden>No matches<'):
            self.assertIn(part, d)
        # The only explicit aria-live stays the sprint count.
        self.assertNotIn("aria-live", d)

    def test_header_button_names_the_menu_and_its_shortcut(self):
        bar = self.html[:self.html.index('id="filter-row"')]
        self.assertIn('id="cmdk-open" aria-haspopup="dialog" aria-keyshortcuts="Control+K Meta+K" '
                      'aria-label="Command menu"', bar)
        self.assertLess(bar.index('id="activity-toggle"'), bar.index('id="cmdk-open"'))

    def test_shortcuts_dialog_lists_the_menu(self):
        d = self.dialog("shortcuts")
        self.assertIn("<kbd>Ctrl</kbd> or <kbd>Cmd</kbd> + <kbd>K</kbd>", d)
        self.assertIn("<h3>Command menu</h3>", d)

    def test_phone_button_sits_in_the_filters_disclosure(self):
        # The phone header row has no room left: the button is a labelled
        # row in the Filters disclosure there, as the mode switch.
        self.assertIn('<span class="cmdk-open-text">Command menu</span></button>', self.html)
        css = read("app.css")
        block = css[css.index("/* Command menu (cmdk.js)"):]
        self.assertIn("header.top:not(.filters-open) .cmdk-open { display: none; }", block)
        self.assertIn(".filters-open .cmdk-open { order: 9; flex: 1 1 100%;", block)
        self.assertIn(".cmdk-item { min-height: 44px;", block)
        # Mid widths keep the header one row: touch screens only there.
        self.assertIn("@media (min-width: 641px) and (max-width: 1279px) and (pointer: fine) "
                      "{ .cmdk-open { display: none; } }", block)

    def test_module_is_preloaded_and_wired(self):
        self.assertIn('<link rel="modulepreload" href="/cmdk.js">', self.html)
        app = read("app.js")
        self.assertNotIn("cmdk.js", app)
        self.assertIn('feature({ name: "cmdk", order: 100, bind: bindCmdk });', read("cmdk.js"))


class TestCmdkScript(unittest.TestCase):
    def setUp(self):
        self.js = read("cmdk.js")

    def test_exports(self):
        for fn in ("registerCommand(spec)", "score(q, text)", "rank(items, q, recent)",
                   "collect(c)", "openCmdk()", "closeCmdk()", "bindCmdk()"):
            self.assertIn("export function " + fn, self.js)

    def test_edits_go_through_the_optimistic_paths(self):
        self.assertIn('import { edit, openDetail } from "/detail.js";', self.js)
        self.assertIn('import { announce, moveTask, showHelp } from "/keys.js";', self.js)
        self.assertIn("export function showHelp()", read("keys.js"))
        self.assertNotIn("api(", self.js)
        self.assertNotIn("innerHTML", self.js)

    def test_keys(self):
        # Cmd/Ctrl+K in the capture phase (so it works in text boxes too);
        # Esc is handled here and stopped, so feed.js doesn't also close Activity.
        self.assertIn("(e.metaKey || e.ctrlKey)", self.js)
        self.assertIn('String(e.key).toLowerCase() !== "k"', self.js)
        self.assertIn("}, true);", self.js)
        self.assertIn('if (k === "Escape") { closeCmdk(); }', self.js)
        self.assertIn("e.stopPropagation();", self.js)
        self.assertIn('"aria-activedescendant"', self.js)
        # filter.js keeps `/` and the search box's Esc.
        self.assertNotIn('"/"', self.js)
        self.assertNotIn("filter-q", self.js)

    def test_survives_a_poll(self):
        self.assertIn("new MutationObserver(function () { if (ctx) refresh(); }).observe(boardEl", self.js)
        self.assertIn("var keep = typed !== true && shown[active] && shown[active].key", self.js)
        # Typing highlights the top match (fixes-s14); only a render keeps the row.
        self.assertIn('input.addEventListener("input", function () { refresh(true); });', self.js)

    def test_recent_rows_are_a_pref(self):
        # The same in every browser (prefs.js), not localStorage.
        self.assertNotIn("localStorage", self.js)
        self.assertIn('RECENT_KEY = "board.cmdk-recent"', self.js)
        self.assertIn("setPref(RECENT_KEY,", self.js)


NODE = shutil.which("node")
SETUP = """
globalThis.window = {};
globalThis.document = { querySelector() { return null; } };
globalThis.navigator = { platform: "" };
"""
STUB = """
export function feature() {}  // state.js's registry: not used here
export var LANES = [["backlog", "Backlog"], ["in_progress", "In progress"],
                    ["review", "Review"], ["blocked", "Blocked"], ["done", "Done"]];
export var LANE_LABEL = {backlog: "Backlog", in_progress: "In progress", review: "Review",
                         blocked: "Blocked", done: "Done"};
export var PRIORITIES = ["P0", "P1", "P2"], OWNERS = ["pm", "worker", "you"];
export var ALL = "", NO_SPRINT = "none";
export var state = { tasks: [], view: "board", squad: "", errors: {} };
export var boardEl = null;
export function $() { return null; }
export function el() { return null; }
export function cssEscape(s) { return s; }
export function findTask(id) { return state.tasks.filter(t => t.id === id)[0] || null; }
export function byPriorityThenUpdated(a, b) { return a.priority.localeCompare(b.priority); }
"""
DETAIL_STUB = "export function edit() {} export function openDetail() {}\n"
KEYS_STUB = "export function announce() {} export function moveTask() {} export function showHelp() {}\n"
RUN = """
import "./setup.mjs";
import { score, rank, collect, registerCommand } from "./cmdk.mjs";
import { state } from "./core.mjs";
const out = {};
out.score = {
  prefix: score("mov", "Move to Review"),
  word: score("rev", "Move to Review"),
  inside: score("ove", "Move to Review"),
  fuzzy: score("mtr", "Move to Review"),
  none: score("xyz", "Move to Review"),
  twoWords: score("move rev", "Move to Review status lane"),
  oneMissing: score("move zzz", "Move to Review"),
  caseless: score("MOVE", "move to review"),
};
state.tasks = [
  {id: "a", slug: "api-auth", title: "Add login", status: "in_progress", priority: "P1", owner: "worker"},
  {id: "b", slug: "board-cmdk", title: "Command menu", status: "backlog", priority: "P0", owner: "you"},
];
registerCommand({id: "extra", title: "Extra thing", group: "Other", run() {}});
registerCommand(c => c.task ? [{id: "for-task", title: "Only with a task", group: "Other", run() {}}] : []);
registerCommand({id: "never", title: "Hidden", when: () => false, run() {}});
const none = collect({task: null});
const withTask = collect({task: state.tasks[0]});
out.keysNone = none.map(i => i.key);
out.keysTask = withTask.map(i => i.key);
const groups = (items, q, recent) => rank(items, q, recent).map(g => [g.name, g.items.map(i => i.key)]);
out.empty = groups(none, "", []);
out.emptyRecent = groups(none, "", ["task:a", "cmd:gone", "cmd:extra"]);
out.query = groups(withTask, "board", []);
out.slug = groups(withTask, "api", []);
out.miss = groups(withTask, "qqqq", []);
out.cmdFirst = groups([{key: "task:t", text: "t08-dark-theme Dark theme tokens", group: "Open task"},
                       {key: "cmd:theme:dark", text: "Mode: Dark mode appearance light dark", group: "Mode"}], "dark", []);
out.boost = groups([{key: "x", text: "Show sprint S1", group: "Sprint"},
                    {key: "y", text: "Show sprint S2", group: "Sprint"}], "show", ["y"]);
out.taskRow = none.filter(i => i.key === "task:a")[0];
delete out.taskRow.run;
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestCmdkFunctions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        src = read("cmdk.js").replace('from "/core.js"', 'from "./core.mjs"') \
                             .replace('from "/detail.js"', 'from "./detail.mjs"') \
                             .replace('from "/keys.js"', 'from "./keys.mjs"') \
                             .replace('from "/prefs.js"', 'from "./prefs.mjs"')
        files = (("cmdk.mjs", src), ("core.mjs", STUB), ("detail.mjs", DETAIL_STUB), ("prefs.mjs", PREFS_STUB),
                 ("keys.mjs", KEYS_STUB), ("setup.mjs", SETUP), ("run.mjs", RUN))
        for name, text in files:
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True,
                             text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_score_order(self):
        s = self.out["score"]
        self.assertIsNone(s["none"])
        self.assertIsNone(s["oneMissing"])
        self.assertGreater(s["prefix"], s["word"])
        self.assertGreater(s["word"], s["inside"])
        self.assertGreater(s["inside"], s["fuzzy"])
        self.assertGreater(s["fuzzy"], 0)
        self.assertGreater(s["twoWords"], s["prefix"])
        self.assertIsNotNone(s["caseless"])

    def test_task_commands_need_a_selected_task(self):
        none, task = self.out["keysNone"], self.out["keysTask"]
        self.assertFalse([k for k in none if k.startswith(("cmd:move:", "cmd:priority:", "cmd:owner:"))])
        self.assertNotIn("cmd:for-task", none)
        # Every other lane, priority and owner than the task's own.
        for k in ("cmd:move:backlog", "cmd:move:review", "cmd:move:blocked", "cmd:move:done",
                  "cmd:priority:P0", "cmd:priority:P2", "cmd:owner:pm", "cmd:owner:you",
                  "cmd:for-task"):
            self.assertIn(k, task)
        for k in ("cmd:move:in_progress", "cmd:priority:P1", "cmd:owner:worker", "cmd:never"):
            self.assertNotIn(k, task)
        # Built-ins that need no DOM, the registered extras, then the tasks by priority.
        self.assertIn("cmd:go:squads", none)
        self.assertIn("cmd:shortcuts", none)
        self.assertEqual(none[-2:], ["task:b", "task:a"])

    def test_empty_query_groups_and_recent_first(self):
        names = [g[0] for g in self.out["empty"]]
        self.assertEqual(names[-1], "Open task")
        self.assertIn("Other", names)
        rec = self.out["emptyRecent"]
        # Unknown recent keys are dropped; recent rows leave their own group.
        self.assertEqual(rec[0], ["Recent", ["task:a", "cmd:extra"]])
        self.assertNotIn("task:a", dict(rec)["Open task"])

    def test_query_ranks_and_searches_slugs(self):
        # "board" is the slug's prefix; "keyboard" (shortcuts) only contains it.
        self.assertEqual(self.out["query"][0][1][0], "task:b")
        self.assertEqual(self.out["slug"][0][1][0], "task:a")
        self.assertEqual(self.out["miss"], [])
        self.assertEqual(self.out["boost"], [["Results", ["y", "x"]]])
        self.assertEqual(self.out["cmdFirst"], [["Results", ["cmd:theme:dark", "task:t"]]])

    def test_task_row_shows_slug_and_lane(self):
        r = self.out["taskRow"]
        self.assertEqual(r["label"], "Add login")
        self.assertEqual(r["hint"], "api-auth, In progress")  # pass 2: no " · " in page text
        self.assertEqual(r["group"], "Open task")


if __name__ == "__main__":
    unittest.main()
