"""Board phone layout (static/phone.js and the phone rules in app.css).

The layout itself (lane bar, swiping, the Filters disclosure, heights) is
checked in headless Chrome at 390x844; these tests pin the wiring, that every
phone rule stays inside a <= 640 px media query (so wider screens are
unchanged), and, when Node is installed, the initial-lane and filter-count
functions."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from pmtool import server
from tests import board_files

STATIC = server.STATIC_DIR
PHONE_MEDIA = "(max-width: 640px)"


def read(name):
    # index.html as served; "app.css" is every stylesheet (tests/board_files.py).
    return board_files.served(name)


def top_level_blocks(css):
    """[(prelude, body)] for each top-level rule or at-rule of ``css``."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out, depth, start, prelude = [], 0, 0, ""
    for i, ch in enumerate(css):
        if ch == "{":
            if depth == 0:
                prelude, start = css[start:i].strip(), i + 1
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                out.append((prelude, css[start:i]))
                start = i + 1
    return out


class TestPhoneWiring(unittest.TestCase):
    def test_app_js_binds_the_phone_module(self):
        app = read("app.js")
        self.assertNotIn("phone.js", app)
        self.assertRegex(read("phone.js"), r'(?m)^feature\(\{ name: "phone", order: 90, renderOrder: 980, bind: bindPhone, render: afterRender \}\);$')

    def test_breakpoint_matches_the_css(self):
        js = read("phone.js")
        self.assertIn('PHONE_QUERY = "%s"' % PHONE_MEDIA, js)
        self.assertIn("window.matchMedia(PHONE_QUERY)", js)
        self.assertIn("@media %s" % PHONE_MEDIA, read("app.css"))

    def test_needs_cap_lives_in_needs_js_only(self):
        js = read("phone.js")
        for gone in ("NEEDS_SHOWN", "needs-more", "needsMore", "needs-strip", "capped"):
            self.assertNotIn(gone, js)

    def test_no_markup_strings(self):
        js = read("phone.js")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(bad, js)


class TestPhoneCss(unittest.TestCase):
    # Selectors only the phone layout uses: none may apply outside the
    # phone media query, or the desktop page would change.
    # (.needs-more is not here: needs.js caps the needs-you strip at every
    # width now, test_board_needs.py.)
    PHONE_ONLY = (".lane-bar", ".lane-tab", ".filters-open", ".filters-toggle",
                  ".filters-label", ".sprint-toggle", ".compact", "#activity-toggle {")

    def setUp(self):
        self.blocks = top_level_blocks(read("app.css"))

    def test_phone_selectors_only_inside_phone_media_queries(self):
        for prelude, body in self.blocks:
            # The Filters disclosure also folds the pickers up to 1023 px
            # (phone.js FOLD_QUERY, css/560-header-tablet.css). A narrow
            # phone (below 390 px) is inside the phone layout too.
            phone = prelude.startswith("@media") and any(
                q in prelude for q in ("max-width: 389px", "max-width: 640px", "max-width: 767px",
                                       "max-width: 1023px"))
            text = prelude + "{" + body if not prelude.startswith("@media") else body
            for sel in self.PHONE_ONLY:
                with self.subTest(block=prelude, selector=sel):
                    if not phone:
                        self.assertNotIn(sel, text)

    def test_phone_block_has_the_layout(self):
        phone = "".join(b for p, b in self.blocks if p == "@media %s" % PHONE_MEDIA)
        for sel in (".lane-bar", ".lane-tab[aria-current=\"true\"]", ".sprint-strip.compact",
                    "header.top:not(.filters-open) label.filter", "scroll-snap-align: start"):
            with self.subTest(selector=sel):
                self.assertIn(sel, phone)

    def test_needs_strip_keeps_40px_button_and_no_own_cap(self):
        # The cap moved to needs.js; the phone block only sizes it.
        phone = "".join(b for p, b in self.blocks if p == "@media %s" % PHONE_MEDIA)
        m = re.search(r"\.needs-more \{[^}]*min-height: (\d+)px", phone)
        self.assertTrue(m)
        self.assertGreaterEqual(int(m.group(1)), 40)
        self.assertNotIn(".capped", read("app.css"))

    def test_lane_buttons_are_at_least_40px(self):
        phone = "".join(b for p, b in self.blocks if p == "@media %s" % PHONE_MEDIA)
        m = re.search(r"\.lane-tab \{[^}]*min-height: (\d+)px", phone)
        self.assertTrue(m)
        self.assertGreaterEqual(int(m.group(1)), 40)


NODE = shutil.which("node")
SETUP = """
globalThis.window = {};
globalThis.document = { querySelector() { return null; } };
"""
STUB = """
export function feature() {}  // state.js's registry: not used here
export var LANES = [["backlog", "Backlog"], ["in_progress", "In progress"],
                    ["review", "Review"], ["blocked", "Blocked"], ["done", "Done"]];
export var ALL = "", SPRINT_PREFIX = "s:";
export var state = {};
export var boardEl = null;
export function $() { return null; }
export function el() { return null; }
export function cssEscape(s) { return s; }
"""
FILTER_STUB = "export var filters = {};\n"
RUN = """
import "./setup.mjs";
import { initialLane, activeFilterCount, SHORT_LABEL, INITIAL_ORDER } from "./phone.mjs";
const out = {};
const z = {backlog: 0, in_progress: 0, review: 0, blocked: 0, done: 0};
out.lanes = {
  all: initialLane({...z, backlog: 3, in_progress: 2, review: 1, done: 4}),
  noDoing: initialLane({...z, backlog: 3, review: 1, done: 4}),
  blockedOnly: initialLane({...z, backlog: 3, blocked: 2}),
  doneOnly: initialLane({...z, done: 7}),
  backlogOnly: initialLane({...z, backlog: 5}),
  empty: initialLane(z),
};
const none = {q: "", pri: [], owner: []};
out.count = {
  none: activeFilterCount(none, "", "s:A", "s:A"),
  blankQuery: activeFilterCount({...none, q: "   "}, "", "s:A", "s:A"),
  chips: activeFilterCount({q: "x", pri: ["P0", "P1"], owner: ["you"]}, "", "s:A", "s:A"),
  squadSprint: activeFilterCount(none, "web", "", "s:A"),
  noSprints: activeFilterCount(none, "", "", ""),
};
out.short = SHORT_LABEL;
out.order = INITIAL_ORDER;
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestPhoneFunctions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        src = read("phone.js").replace('from "/core.js"', 'from "./core.mjs"') \
                              .replace('from "/filter.js"', 'from "./filter.mjs"')
        files = (("phone.mjs", src), ("core.mjs", STUB), ("filter.mjs", FILTER_STUB),
                 ("setup.mjs", SETUP), ("run.mjs", RUN))
        for name, text in files:
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True,
                             text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_initial_lane_is_first_non_empty_from_in_progress(self):
        self.assertEqual(self.out["lanes"], {
            "all": "in_progress", "noDoing": "review", "blockedOnly": "blocked",
            "doneOnly": "done", "backlogOnly": "backlog", "empty": "backlog"})
        self.assertEqual(self.out["order"], ["in_progress", "review", "blocked", "done"])

    def test_filter_count(self):
        self.assertEqual(self.out["count"], {"none": 0, "blankQuery": 0, "chips": 4,
                                             "squadSprint": 2, "noSprints": 0})

    def test_short_labels_cover_every_lane(self):
        self.assertEqual(sorted(self.out["short"]),
                         ["backlog", "blocked", "done", "in_progress", "review"])
        # The tabs use the lanes' own names (pass-2.md copy sheet: "Doing"
        # was renamed); the lane bar sizes each tab to its name.
        self.assertEqual(self.out["short"]["in_progress"], "In progress")
        self.assertTrue(all(len(v) <= 7 for k, v in self.out["short"].items() if k != "in_progress"))


if __name__ == "__main__":
    unittest.main()
