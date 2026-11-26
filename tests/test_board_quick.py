"""Quick edits on cards (static/quick.js) and undo (static/undo.js).

The behaviour in a browser (S/P/A pickers on a focused or hovered card,
right-click and Shift+F10, focus after a poll, Ctrl/Cmd+Z, the toast at 390,
1024 and 1440 px) was checked in headless Chrome with real key and mouse
events; these pin the markup and wiring and, when Node is installed, run
undo.js's stack against stubs."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests import board_files
from tests.test_board_lanes import read, rule

NODE = shutil.which("node")


def shortcuts(html):
    d = html[html.index('<dialog id="shortcuts"'):]
    return d[:d.index("</dialog>")]


class TestQuickMarkup(unittest.TestCase):
    def setUp(self):
        self.html = read("index.html")

    def test_popup_and_toast_sit_outside_the_board(self):
        tail = self.html[self.html.index("</main>"):]
        self.assertIn('<div class="move-menu quick-menu" id="quick-menu" role="menu" hidden></div>', tail)
        toast = re.search(r'<div class="toast" id="undo-toast" hidden>(.*?)</div>', tail, re.S).group(1)
        self.assertIn('<span id="undo-text"></span>', toast)
        self.assertIn('<button type="button" id="undo-btn" aria-keyshortcuts="Control+Z Meta+Z">Undo</button>', toast)
        self.assertIn('id="undo-close" aria-label="Dismiss"', toast)
        # Not a second live region: messages go through the announcer.
        self.assertNotIn("aria-live", toast)
        self.assertNotIn("role=", toast)

    def test_shortcuts_dialog_lists_the_new_keys(self):
        d = shortcuts(self.html)
        sec = d[d.index("<h3>Quick edits"):]
        for k in ("S", "P", "A", "1", "5", "Shift", "F10", "Ctrl", "&#8984;", "Z", "Enter"):
            self.assertIn("<kbd>%s</kbd>" % k, sec)
        self.assertIn("Right-click a card", sec)
        # Every key the two modules handle is in the dialog.
        labels = {"ArrowDown": "&darr;", "ArrowUp": "&uarr;", "Escape": "Esc", " ": "Space", "z": "Z", "Z": "Z",
                  "ContextMenu": "Menu"}
        for name in ("quick.js", "undo.js"):
            found = set(re.findall(r'(?:\bk|e\.key) [!=]== "([^"]+)"', read(name)))
            # `k` is also a field name in their message code.
            for k in found - {"status", "priority", "owner"}:
                with self.subTest(module=name, key=k):
                    self.assertTrue("<kbd>%s</kbd>" % labels.get(k, k) in d, k)

    def test_modules_are_wired(self):
        app = read("app.js")
        self.assertNotIn("undo.js", app)
        self.assertIn('feature({ name: "undo", order: 120, bind: bindUndo });', read("undo.js"))
        self.assertIn('feature({ name: "quick", order: 130, bind: bindQuick });', read("quick.js"))
        page = board_files.page()
        for name in ("undo.js", "quick.js"):
            self.assertIn('<link rel="modulepreload" href="/%s">' % name, page)

    def test_card_title_advertises_the_keys(self):
        self.assertIn('"Enter Shift+ArrowLeft Shift+ArrowRight S P A Shift+F10"', read("board.js"))


class TestQuickScript(unittest.TestCase):
    def setUp(self):
        self.js = read("quick.js")
        self.undo = read("undo.js")

    def test_edits_go_through_board_edit_and_edit(self):
        self.assertIn('import { boardEdit, say } from "/undo.js";', self.js)
        self.assertIn("boardEdit(id, f);", self.js)
        self.assertIn('import { edit } from "/detail.js";', self.undo)
        for src in (self.js, self.undo):
            self.assertNotIn("api(", src)
        # Only the values the API accepts.
        self.assertIn("values: PRIORITIES", self.js)
        self.assertIn("values: OWNERS", self.js)
        self.assertIn("LANES.map(", self.js)

    def test_keys_it_takes_and_leaves(self):
        self.assertIn('var BY_KEY = { s: "status", p: "priority", a: "owner" };', self.js)
        # C, Cmd/Ctrl+K, `/` and `?` belong to other modules.
        for k in ('"c"', '"k"', '"/"', '"?"'):
            self.assertNotIn(k, self.js)
            self.assertNotIn(k, self.undo)
        self.assertIn("if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;", self.js)
        for src in (self.js, self.undo):
            self.assertIn("typing(e.target) || typing(document.activeElement)", src)
            self.assertIn('document.querySelector("dialog[open]")', src)
        self.assertIn('k === "ContextMenu" || (k === "F10" && e.shiftKey)', self.js)

    def test_native_context_menu_is_kept_where_it_matters(self):
        self.assertIn('e.target.closest("a, input, textarea, select, [contenteditable]")', self.js)
        self.assertIn("if (touch.down || Date.now() - touch.t < 1500) return; // a long-press", self.js)
        self.assertIn("!s.isCollapsed", self.js)
        self.assertIn('boardEl.addEventListener("contextmenu", onContextMenu);', self.js)

    def test_menu_roles_and_names(self):
        self.assertIn('item("menuitemradio", text(k, v), String(i + 1))', self.js)
        self.assertIn('b.setAttribute("aria-checked", v === cur ? "true" : "false");', self.js)
        self.assertIn('item("menuitem", a[1]', self.js)
        self.assertIn('"aria-label", "Actions for " + name(t)', self.js)
        self.assertIn('"aria-label", f.label + " of " + name(t)', self.js)
        self.assertIn('h.setAttribute("aria-hidden", "true");', self.js)
        for label in ('"Open"', '"Change status"', '"Change priority"', '"Change owner"', '"Copy slug"'):
            self.assertIn(label, self.js)

    def test_survives_renders(self):
        self.assertIn("new MutationObserver(afterRender).observe(boardEl, { childList: true });", self.js)
        self.assertIn('announce(title + " is no longer on the board");', self.js)

    def test_moves_report_to_undo(self):
        self.assertIn("ui.edited = edited;", self.undo)
        self.assertIn("if (ui.edited) ui.edited(id, { status: from }, { status: status }, true);", read("keys.js"))
        self.assertIn("ui.edited(id, { status: from }, { status: to });", read("drag.js"))

    def test_css(self):
        css = read("app.css")
        self.assertIn("position: fixed", rule(css, ".toast"))
        self.assertIn("max-width: calc(100vw - 32px)", rule(css, ".toast"))
        self.assertIn("#undo-btn { min-height: 44px;", css)


# Stubs for undo.js's imports; run.mjs drives the stack.
CORE = r"""
export function feature() {}  // state.js's registry: not used here
export var LANE_LABEL = { backlog: "Backlog", in_progress: "In progress", review: "Review", blocked: "Blocked", done: "Done" };
export var state = { tasks: [], errors: {} };
export var ui = {};
function node() {
  return { hidden: true, textContent: "", contains() { return false; }, focus() {},
           addEventListener() {} };
}
var nodes = {};
export function $(id) { return nodes[id] || (nodes[id] = node()); }
export var boardEl = { querySelector() { return null; } };
export function cssEscape(s) { return s; }
export function findTask(id) { return state.tasks.filter(function (t) { return t.id === id; })[0] || null; }
"""
DETAIL = r"""
import { state, findTask } from "./core.mjs";
export var calls = [];
export var fail = { msg: null };
export function edit(id, fields) {
  calls.push([id, fields]);
  var t = findTask(id);
  if (fail.msg) {
    state.errors[id] = "Couldn't update " + Object.keys(fields).join(", ") + " of “" + t.title + "”: " + fail.msg;
    fail.msg = null;
  } else { delete state.errors[id]; Object.assign(t, fields); }
  return Promise.resolve();
}
"""
KEYS = r"""
export var said = [];
export function announce(m) { said.push(m); }
export function typing() { return false; }
"""
RUN = r"""
globalThis.document = { activeElement: null, addEventListener() {}, querySelector() { return null; } };
const core = await import("./core.mjs");
const det = await import("./detail.mjs");
const keys = await import("./keys.mjs");
const u = await import("./undo.mjs");
const { state, $ } = core;
state.tasks.push({ id: "t1", title: "Parser", slug: "parser", status: "in_progress", priority: "P1", owner: "pm" });
const out = {};
const toast = () => ({ text: $("undo-text").textContent, undo: !$("undo-btn").hidden, shown: !$("undo-toast").hidden });
u.bindUndo();
out.hook = core.ui.edited === u.edited;

await u.boardEdit("t1", { priority: "P0" });
out.edit = { calls: det.calls.slice(), toast: toast(), said: keys.said.slice(-1)[0] };
await u.undo();
out.undo = { last: det.calls[det.calls.length - 1], toast: toast(), pri: state.tasks[0].priority };
await u.undo();
out.empty = toast().text;

// A move keys.js made, then the task changed again before Undo.
state.tasks[0].status = "review";
u.edited("t1", { status: "in_progress" }, { status: "review" }, true);
out.moveToast = toast();
out.quietSaid = keys.said[keys.said.length - 1];
state.tasks[0].status = "blocked";
let n = det.calls.length;
await u.undo();
out.conflict = { text: toast().text, calls: det.calls.length - n, status: state.tasks[0].status };

// The server refuses: rolled back, said, nothing to undo.
det.fail.msg = "no such owner";
await u.boardEdit("t1", { owner: "worker" });
out.refused = toast();
await u.undo();
out.afterRefused = toast().text;

// Same value: no write.
n = det.calls.length;
await u.boardEdit("t1", { owner: "pm" });
out.same = { calls: det.calls.length - n, said: keys.said[keys.said.length - 1] };

// The task left the board.
await u.boardEdit("t1", { priority: "P2" });
state.tasks.length = 0;
await u.undo();
out.gone = toast().text;
out.describe = u.describe("X", { status: "done" }, true);
console.log(JSON.stringify(out));
process.exit(0);
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestUndoStack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        src = (read("undo.js").replace('from "/core.js"', 'from "./core.mjs"')
               .replace('from "/detail.js"', 'from "./detail.mjs"')
               .replace('from "/keys.js"', 'from "./keys.mjs"'))
        for name, text in (("undo.mjs", src), ("core.mjs", CORE), ("detail.mjs", DETAIL),
                           ("keys.mjs", KEYS), ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True,
                             text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_registers_the_hook(self):
        self.assertTrue(self.out["hook"])

    def test_edit_then_undo_through_the_same_edit(self):
        e = self.out["edit"]
        self.assertEqual(e["calls"], [["t1", {"priority": "P0"}]])
        self.assertEqual(e["toast"], {"text": "Changed priority of Parser to P0", "undo": True, "shown": True})
        self.assertEqual(e["said"], "Changed priority of Parser to P0")
        u = self.out["undo"]
        self.assertEqual(u["last"], ["t1", {"priority": "P1"}])
        self.assertEqual(u["pri"], "P1")
        self.assertEqual(u["toast"], {"text": "Changed priority of Parser back to P1", "undo": False, "shown": True})
        self.assertEqual(self.out["empty"], "Nothing to undo")

    def test_a_move_from_keys_js_is_quiet_but_undoable(self):
        self.assertEqual(self.out["moveToast"]["text"], "Moved Parser to Review")
        self.assertTrue(self.out["moveToast"]["undo"])
        self.assertEqual(self.out["quietSaid"], "Nothing to undo")

    def test_a_task_changed_since_is_left_alone(self):
        c = self.out["conflict"]
        self.assertEqual(c["text"], "Can't undo: Parser changed since (status is now Blocked)")
        self.assertEqual(c["calls"], 0)
        self.assertEqual(c["status"], "blocked")

    def test_a_refused_edit_is_said_and_not_undoable(self):
        self.assertEqual(self.out["refused"]["text"], "Couldn't change owner of Parser: no such owner")
        self.assertFalse(self.out["refused"]["undo"])
        self.assertEqual(self.out["afterRefused"], "Nothing to undo")

    def test_same_value_writes_nothing(self):
        self.assertEqual(self.out["same"], {"calls": 0, "said": "Parser already has owner pm"})

    def test_task_gone(self):
        self.assertEqual(self.out["gone"], "Can't undo: Parser isn't on this board any more")
        self.assertEqual(self.out["describe"], "Moved X back to Done")


if __name__ == "__main__":
    unittest.main()
