"""The needs-you strip's cap and keyboard model (static/needs.js).

Behaviour (5 rows on desktop, 3 at phone width, "Show all N", one Tab stop,
arrow keys, focus kept across re-renders) is checked in headless Chrome;
these tests pin the hooks it relies on and, when Node is installed, the
row-count function."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests.test_board_lanes import decl, read, rule


class TestNeedsCapScript(unittest.TestCase):
    def setUp(self):
        self.js = read("needs.js")

    def test_breakpoint_matches_the_phone_layout(self):
        q = re.search(r'PHONE_QUERY = "([^"]+)"', self.js).group(1)
        self.assertIn('PHONE_QUERY = "%s"' % q, read("phone.js"))
        self.assertIn("window.matchMedia(PHONE_QUERY)", self.js)
        # Reacts to a width change, not only on the next render.
        self.assertIn('mq.addEventListener("change", rerender)', self.js)

    def test_row_counts(self):
        # Three at every width since pass 2 (the lanes start in the first screen).
        self.assertIn("export var SHOWN = 3, SHOWN_PHONE = 3;", self.js)
        self.assertIn("export function shownCount(n, phone, open)", self.js)

    def test_hidden_rows_are_hidden_not_clipped(self):
        # [hidden] is display: none: not focusable, not announced.
        self.assertIn("r.li.hidden = i >= shown;", self.js)
        self.assertIn("[hidden] { display: none !important; }", read("app.css"))

    def test_show_all_button(self):
        self.assertIn('more = el("button", "needs-more");', self.js)
        self.assertIn('var text = expanded ? "Show fewer" : "Show all " + n;', self.js)
        self.assertIn('more.type = "button";', self.js)
        self.assertIn('more.setAttribute("aria-controls", "needs-list");', self.js)
        self.assertIn('more.setAttribute("aria-expanded", expanded ? "true" : "false");', self.js)
        self.assertIn('list.id = "needs-list";', self.js)

    def test_expanded_state_is_kept_for_the_session(self):
        self.assertIn('window.sessionStorage.getItem(KEY) === "1"', self.js)
        self.assertIn('window.sessionStorage.setItem(KEY, expanded ? "1" : "")', self.js)
        # Every storage access is guarded.
        for m in re.finditer(r"window\.sessionStorage", self.js):
            line = self.js[self.js.rindex("\n", 0, m.start()):self.js.index("\n", m.start())]
            self.assertIn("try {", line)

    def test_roving_tabindex(self):
        self.assertIn("b.tabIndex = -1;", self.js)
        self.assertIn("function applyRoving(strip)", self.js)
        self.assertIn("b.tabIndex = b === stop ? 0 : -1;", self.js)
        for k in ('"ArrowDown"', '"ArrowUp"', '"Home"', '"End"'):
            self.assertIn(k, self.js)
        self.assertIn('strip.addEventListener("keydown", onKey);', self.js)
        self.assertIn('strip.addEventListener("focusin", onFocus);', self.js)
        # Handled keys go no further (keys.js and other document listeners).
        self.assertIn("e.stopPropagation();", self.js)

    def test_focus_survives_a_rerender(self):
        # needs-focus.js since needs-focus-after-send-and-undo: the kept or
        # rebuilt row, the rebuilt receipt's Undo, "Show all", the Tab stop.
        self.assertIn("var mark = focusMark(strip);", self.js)
        self.assertIn("restoreFocus(strip, mark, {", self.js)
        focus = read("needs-focus.js")
        self.assertIn("var target = shownRow(p, mark.row) || undoOf(p, mark.receipt) ||", focus)
        self.assertIn("(mark.more && p.more && p.more.isConnected && p.more) || p.stop", focus)

    def test_rows_are_reconciled_by_task_id(self):
        # Unchanged rows keep their nodes (focus, hover): syncChildren, a
        # per-row key, no wholesale rebuild of the strip.
        self.assertIn('import { syncChildren } from "/reconcile.js";', self.js)
        self.assertNotIn("replaceChildren", self.js)
        self.assertIn("syncChildren(list, lis);", self.js)
        self.assertIn("if (!r || r.key !== key) {", self.js)
        body = self.js[self.js.index("function rowFor"):self.js.index("function label")]
        for part in ("t.title", "t.priority", "t.status", "t.updated", "needsReason(t)",
                     "!!state.pending[t.id]"):
            self.assertIn(part, body)
        # The hidden/shown cap is toggled on the kept <li>s.
        self.assertIn("if (r.li.hidden !== (i >= shown)) r.li.hidden = i >= shown;", self.js)

    def test_strip_is_outside_the_board_keys_js_listens_on(self):
        # keys.js's card arrows listen on #board only, and only for card titles.
        html = read("index.html")
        strip = html.index('id="needs-strip"')
        board = html.index('id="board"')
        self.assertLess(strip, board)
        self.assertIn("</section>", html[strip:board])  # a sibling, not a wrapper
        self.assertIn('boardEl.addEventListener("keydown", onBoardKey);', read("keys.js"))
        self.assertIn('c.classList.contains("card-title")', read("keys.js"))
        # The sheet still returns focus to the strip row it was opened from.
        self.assertIn('$("needs-strip").querySelector(".needs-row" + sel)', read("detail.js"))


class TestNeedsCapCss(unittest.TestCase):
    def setUp(self):
        self.css = read("app.css")

    def test_button_and_focus_ring_apply_at_every_width(self):
        self.assertEqual(decl(rule(self.css, ".needs-more"), "width"), "100%")
        self.assertEqual(decl(rule(self.css, ".needs-row:focus-visible"), "outline-offset"), "-2px")

    def test_expanded_list_still_scrolls(self):
        body = rule(self.css, ".needs-list")
        self.assertEqual(decl(body, "max-height"), "260px")
        self.assertEqual(decl(body, "overflow-y"), "auto")


NODE = shutil.which("node")
STUB = """
export function $() { return null; }
export var ALL = "";
export var state = {pending: {}};
export function ago() { return ""; }
export function cssEscape(s) { return s; }
export function el() { return null; }
export function isEscalation() { return false; }
export function needsYou() { return true; }
export function when() { return ""; }
"""
RUN = """
globalThis.window = {};
const { shownCount } = await import("./needs.mjs");
console.log(JSON.stringify([shownCount(23, false, false), shownCount(23, true, false),
  shownCount(23, false, true), shownCount(23, true, true), shownCount(4, false, false),
  shownCount(2, true, false), shownCount(6, false, false), shownCount(0, false, false)]));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestShownCount(unittest.TestCase):
    def test_counts(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        src = read("needs.js").replace('from "/core.js"', 'from "./core.mjs"') \
                              .replace('from "/reconcile.js"', 'from "./reconcile.mjs"') \
                              .replace('from "/needs-ask-data.js"', 'from "./data.mjs"') \
                              .replace('from "/needs-rows.js"', 'from "./rows.mjs"') \
                              .replace('from "/needs-focus.js"', 'from "./focus.mjs"')
        data = ("export var data = {}; export function freshFor() { return true; }\n"
                "export function onNeedsData() {} export function reload() {}\n"
                "export function loadFull() {} export function stripRows() {}\n")
        rows = ("export function askLine() {} export function badgeFor() {} export function doneLine() {}\n"
                "export function fillRow() {} export function receiptList() {}\n")
        for name, text in (("needs.mjs", src), ("core.mjs", STUB), ("run.mjs", RUN),
                           ("reconcile.mjs", "export function syncChildren() { return false; }\n"),
                           ("data.mjs", data), ("rows.mjs", rows),
                           ("focus.mjs", "export function focusAfter() {} export function focusMark() {}\n"
                                         "export function restoreFocus() {}\n")):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True,
                             text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), [3, 3, 23, 23, 3, 2, 3, 0])


if __name__ == "__main__":
    unittest.main()
