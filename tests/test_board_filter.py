"""Board search and quick filters (static/filter.js).

The behaviour in a browser (debounce timing, `/`, back/forward) is checked in
headless Chrome; these tests pin the markup, the wiring and, when Node is
installed, the URL and matching functions themselves."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from pmtool import server
from tests.test_server import ServerTestCase
from tests import board_files

STATIC = server.STATIC_DIR


def read(name):
    # index.html as served; "app.css" is every stylesheet (tests/board_files.py).
    return board_files.served(name)


class TestFilterMarkup(unittest.TestCase):
    def setUp(self):
        self.html = read("index.html")

    def test_search_box_is_labelled_and_in_the_header(self):
        header = re.search(r'<header class="top">(.*?)</header>', self.html, re.S).group(1)
        self.assertIn('id="filter-row"', header)
        self.assertRegex(header, r'<input type="search" id="filter-q"[^>]*>')
        self.assertIn('<label class="sr-only" for="filter-q">Search tasks</label>', header)
        self.assertIn('aria-keyshortcuts="/"', header)

    def test_chips_are_toggle_buttons_per_group(self):
        chips = re.findall(r'<button type="button" class="chip" data-group="(\w+)" '
                           r'data-value="(\w+)" aria-pressed="false">(\w+)</button>', self.html)
        self.assertEqual([(g, v) for g, v, _ in chips],
                         [("pri", "P0"), ("pri", "P1"), ("pri", "P2"),
                          ("owner", "pm"), ("owner", "worker"), ("owner", "you")])
        self.assertTrue(all(v == text for _, v, text in chips))
        for label in ("Priority", "Owner"):
            self.assertIn('role="group" aria-label="%s"' % label, self.html)

    def test_count_and_clear_start_hidden(self):
        self.assertRegex(self.html, r'id="filter-count"[^>]*hidden')
        self.assertRegex(self.html, r'<button type="button" class="link" id="filter-clear" hidden>Clear filters</button>')


class TestFilterWiring(unittest.TestCase):
    def test_board_applies_the_predicate_where_it_computes_tasks(self):
        board = read("board.js")
        self.assertIn('import { taskMatches } from "/filter.js";', board)
        # Once, on the list both the lanes and the needs strip come from;
        # the sprint strip keeps the unfiltered list.
        self.assertEqual(board.count("taskMatches"), 2)
        self.assertIn("var inSprint = state.tasks.filter(sprintMatch).filter(taskMatches);", board)
        self.assertIn("ui.renderSprint(state.tasks.filter(sprintMatch),", board)
        self.assertIn("var needs = inSprint.filter(needsYou);", board)

    def test_app_wires_filter_before_popstate(self):
        app = read("app.js")
        # ui.render() is board.js's render, then the feed's, then the filters'.
        self.assertIn('render: chain("render")', app)
        self.assertIn("render: renderFilters", read("filter.js"))
        # Every bind() runs before the popstate listener.
        self.assertLess(app.index('features("bind").forEach'),
                        app.index('window.addEventListener("popstate", applyRoute);'))

    def test_filter_module_uses_replace_state_only(self):
        js = read("filter.js")
        self.assertIn("history.replaceState(", js)
        self.assertNotIn("pushState", js)
        self.assertIn("DEBOUNCE_MS = 150", js)
        self.assertNotIn("innerHTML", js)

    def test_css_block_sits_after_the_sprint_strip(self):
        css = read("app.css")
        start = css.index("/* Search and quick filters (filter.js)")
        self.assertLess(css.index("/* Sprint strip (sprint.js)"), start)
        self.assertLess(start, css.index("/* Board */"))


class TestFilterRoutes(ServerTestCase):
    def test_filtered_urls_serve_the_page(self):
        for path in ("/?project=alpha&q=api&pri=P0,P1&owner=you",
                     "/squad/front?project=alpha&q=x%20y&owner=pm",
                     "/?q=%2F"):
            with self.subTest(path=path):
                resp, html = self.request("GET", path)
                self.assertEqual(resp.status, 200)
                self.assertIn(b'id="filter-q"', html)


NODE = shutil.which("node")
STUB = """
export function feature() {}  // state.js's registry: not used here
export var PRIORITIES = ["P0", "P1", "P2"];
export var OWNERS = ["pm", "worker", "you"];
export var state = {};
export var ui = {};
export function $() { return null; }
export function needsYou() { return false; }
export function sprintMatch() { return true; }
"""
RUN = """
import { _setFilters, parseFilters, withFilters, taskMatches, filtersActive } from "./filter.mjs";
const out = {};
out.parse = parseFilters("?project=a%20b&q=Foo+bar&pri=P2,P0,P9,P0&owner=you,nobody");
out.parseEmpty = parseFilters("");
out.parseLabel = [parseFilters("?label=%20Needs%20%20Design"), parseFilters("?label=-bad"),
                  parseFilters("?label=" + "x".repeat(33))].map(f => f.label);
out.with4 = withFilters("?project=demo&label=old", {q: "", pri: [], owner: [], label: "needs design"});
out.with1 = withFilters("?project=a%20b", {q: "x y/&", pri: ["P0", "P1"], owner: ["you"]});
out.with2 = withFilters("?project=demo&q=old&pri=P2&owner=pm", {q: "  ", pri: [], owner: []});
out.with3 = withFilters("?q=old&project=demo", {q: "new", pri: [], owner: ["pm"]});
const tasks = [
  {slug: "t1-parser", title: "Parser", notes: "", detail: "", priority: "P0", owner: "you"},
  {slug: "t2-ui", title: "UI", notes: "fix the PARSER call", detail: null, priority: "P1", owner: "pm"},
  {slug: "t3-docs", title: "Docs", notes: null, detail: "mentions parser", priority: "P2", owner: "worker"},
  {slug: "t4-other", title: "Other", priority: "P0", owner: "pm", labels: ["bug", "ux"]},
  {slug: "t5-lab", title: "Lab", priority: "P1", owner: "you", labels: ["needs design"]},
];
function run(f) {
  _setFilters(parseFilters(f));
  return tasks.filter(taskMatches).map(t => t.slug);
}
out.matches = {};
for (const f of ["", "?q=parser", "?pri=P0", "?pri=P0,P1&owner=pm", "?q=parser&owner=pm,worker", "?q=zzz",
                 "?label=bug", "?label=needs%20design&owner=you", "?label=bug&pri=P1", "?label=nope"]) {
  out.matches[f] = run(f);
}
out.active = filtersActive();
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestFilterFunctions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        src = read("filter.js").replace('from "/core.js"', 'from "./core.mjs"') \
                               .replace('from "/keys.js"', 'from "./keys.mjs"')
        # The module reads its controls at load; none exist here.
        src = src.replace('var row = $("filter-row"), box = $("filter-q"), labelSel = $("filter-label");',
                          "var row = null, box = null, labelSel = null;")
        # Expose the internal setter so the needle follows the filters.
        src += "\nexport { setFilters as _setFilters };\n"
        files = (("filter.mjs", src), ("core.mjs", STUB), ("run.mjs", RUN),
                 ("keys.mjs", "export function announce() {}\n"))
        for name, text in files:
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True,
                             text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_parse_keeps_known_values_in_canonical_order(self):
        self.assertEqual(self.out["parse"], {"q": "Foo bar", "pri": ["P0", "P2"], "owner": ["you"],
                                             "label": ""})
        self.assertEqual(self.out["parseEmpty"], {"q": "", "pri": [], "owner": [], "label": ""})

    def test_label_param_is_cleaned_like_the_server(self):
        self.assertEqual(self.out["parseLabel"], ["needs design", "", ""])
        self.assertEqual(self.out["with4"], "?project=demo&label=needs%20design")

    def test_with_filters_keeps_project_and_appends_filters(self):
        self.assertEqual(self.out["with1"], "?project=a%20b&q=x%20y%2F%26&pri=P0,P1&owner=you")
        self.assertEqual(self.out["with2"], "?project=demo")
        self.assertEqual(self.out["with3"], "?project=demo&q=new&owner=pm")

    def test_groups_and_values(self):
        m = self.out["matches"]
        self.assertEqual(m[""], ["t1-parser", "t2-ui", "t3-docs", "t4-other", "t5-lab"])
        # Title, notes and detail, case-insensitive.
        self.assertEqual(m["?q=parser"], ["t1-parser", "t2-ui", "t3-docs"])
        self.assertEqual(m["?pri=P0"], ["t1-parser", "t4-other"])
        # A label: only tasks that have it (tasks without labels never match).
        self.assertEqual(m["?label=bug"], ["t4-other"])
        self.assertEqual(m["?label=needs%20design&owner=you"], ["t5-lab"])
        self.assertEqual(m["?label=bug&pri=P1"], [])
        self.assertEqual(m["?label=nope"], [])
        # OR inside a group, AND across groups.
        self.assertEqual(m["?pri=P0,P1&owner=pm"], ["t2-ui", "t4-other"])
        self.assertEqual(m["?q=parser&owner=pm,worker"], ["t2-ui", "t3-docs"])
        self.assertEqual(m["?q=zzz"], [])
        self.assertTrue(self.out["active"])


if __name__ == "__main__":
    unittest.main()
