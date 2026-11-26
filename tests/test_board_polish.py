"""Board leftovers (board-polish-leftovers): the compact theme switch, the
Filters button's aria-controls, the shortcuts dialog, app.js's module list,
filters in nav hrefs, "//" paths and the Blocked lane colour.

The behaviour in a browser (header heights, the six theme cases, a new tab
from a filtered href, //?project=, label colours) was checked in headless
Chrome; these pin the files and, when Node is installed, routeUrl()."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from pmtool import server
from tests.test_board_lanes import read, rule
from tests.test_server import ServerTestCase


def header(html):
    return re.search(r'<header class="top">(.*?)</header>', html, re.S).group(1)


class TestThemeSwitchCompact(unittest.TestCase):
    def setUp(self):
        self.html = read("index.html")
        self.css = read("app.css")

    def test_three_icon_buttons_with_names_titles_and_pressed_state(self):
        sw = re.search(r'<div class="theme-switch" id="theme-switch" role="group" '
                       r'aria-labelledby="theme-label">(.*?)</div>', self.html, re.S).group(1)
        self.assertIn('<span class="theme-label" id="theme-label">Theme</span>', sw)
        btns = re.findall(r'<button type="button" data-theme-choice="(\w+)" aria-pressed="(\w+)" '
                          r'aria-label="(\w+) theme" title="([^"]+)">(<svg [^>]*aria-hidden="true"[^>]*>.*?</svg>)'
                          r'<span class="theme-text">(\w+)</span></button>', sw)
        self.assertEqual([(c, p, n, t) for c, p, n, _, _, t in btns],
                         [("system", "true", "System", "System"), ("light", "false", "Light", "Light"),
                          ("dark", "false", "Dark", "Dark")])
        for _, _, name, title, svg, _ in btns:
            self.assertTrue(title.startswith(name + " theme"))
            # Inline SVG drawn with CSS strokes: no fonts, no CDN, no inline style (CSP).
            self.assertNotIn("style=", svg)
            self.assertNotIn("href", svg)

    def test_label_and_words_are_hidden_on_wide_screens_only(self):
        self.assertIn(".theme-switch .theme-label { position: absolute; width: 1px; height: 1px;", self.css)
        self.assertIn("display: none", rule(self.css, ".theme-text"))
        phone = self.css[self.css.index("header.top:not(.filters-open) .theme-switch"):]
        phone = phone[:phone.index("\n}")]
        self.assertIn(".theme-switch .theme-label { position: static;", phone)
        self.assertIn(".theme-text { display: inline; }", phone)

    def test_targets_stay_24_and_44(self):
        self.assertIn(".theme-opts button { min-width: 24px; min-height: 24px;", self.css)
        self.assertGreater(self.css.index(".theme-opts button { min-width: 44px; min-height: 44px;"),
                           self.css.index(".theme-opts button { min-width: 24px;"))

    def test_mid_width_header_rules(self):
        m = re.search(r"@media \(min-width: 641px\) and \(max-width: 1279px\) \{(.*?)\n\}", self.css, re.S)
        self.assertIsNotNone(m)
        self.assertIn(".bar { column-gap: 8px; }", m.group(1))
        self.assertIn("#live-text, .filter-name { position: absolute;", m.group(1))
        head = header(self.html)
        for name in ("Squad", "Sprint"):
            self.assertIn('hidden><span class="filter-name">%s</span>' % name, head)


class TestFiltersControls(unittest.TestCase):
    def test_aria_controls_names_every_revealed_part_and_they_exist(self):
        js = read("phone.js")
        ids = re.search(r'filtersBtn\.setAttribute\("aria-controls", "([^"]+)"\)', js).group(1).split()
        self.assertEqual(ids, ["project", "squad", "sprint", "filter-row", "theme-switch"])
        head = header(read("index.html"))
        for i in ids:
            self.assertIn('id="%s"' % i, head)


# Keys the needs-you strip, keys.js and filter.js handle, and the <kbd>
# labels that document them in the `?` dialog.
KEY_LABELS = {"ArrowUp": "&uarr;", "ArrowDown": "&darr;", "ArrowLeft": "&larr;",
              "ArrowRight": "&rarr;", "Home": "Home", "End": "End", "Enter": "Enter",
              " ": "Space", "Escape": "Esc", "Tab": "Tab", "/": "/", "?": "?"}


class TestShortcutsDialog(unittest.TestCase):
    def setUp(self):
        html = read("index.html")
        d = html[html.index('<dialog id="shortcuts"'):]
        self.dialog = d[:d.index("</dialog>")]

    def handled(self, name):
        js = read(name)
        return set(re.findall(r'(?:\bk|e\.key) [!=]== "([^"]+)"', js))

    def test_every_handled_key_is_listed(self):
        for name in ("needs.js", "keys.js", "filter.js"):
            keys = self.handled(name)
            self.assertTrue(keys, name)
            for k in keys:
                with self.subTest(module=name, key=k):
                    self.assertIn(k, KEY_LABELS)
                    self.assertIn("<kbd>%s</kbd>" % KEY_LABELS[k], self.dialog)

    def test_needs_you_section(self):
        self.assertEqual(self.handled("needs.js"), {"ArrowDown", "ArrowUp", "Home", "End"})
        sec = self.dialog[self.dialog.index("<h3>Needs you list</h3>"):]
        sec = sec[:sec.index("</dl>")]
        for label in ("&uarr;", "&darr;", "Home", "End", "Enter"):
            self.assertIn("<kbd>%s</kbd>" % label, sec)


class TestAppComment(unittest.TestCase):
    def test_every_script_says_what_it_does(self):
        # app.js no longer lists the modules (each new feature would edit
        # that list): every script opens with its own "PM local board" line.
        for name in sorted(os.listdir(server.STATIC_DIR)):
            if name.endswith(".js"):
                with self.subTest(module=name):
                    self.assertRegex(read(name), r"^// PM local board\b")


class TestBlockedLaneColour(unittest.TestCase):
    def test_red_only_when_the_lane_has_tasks(self):
        css = read("app.css")
        self.assertNotIn(".lane.blocked h2 {", css)
        self.assertIn(".lane.blocked:not(.is-empty) h2 { color: var(--blocked); }", css)
        self.assertNotIn(".lane-tab.blocked .lane-tab-name {", css)
        self.assertIn(".lane-tab.blocked:not(.is-empty) .lane-tab-name { color: var(--blocked); }", css)
        # The lane nodes are kept across renders (board-incremental-refresh).
        self.assertIn('L.lane.classList.toggle("is-empty", !items.length);', read("board.js"))
        self.assertIn('b.classList.toggle("is-empty", !n);', read("phone.js"))


class TestDoubleSlash(ServerTestCase):
    def test_server_serves_the_page_at_double_slash(self):
        for path in ("//?project=alpha", "//"):
            with self.subTest(path=path):
                resp, html = self.request("GET", path)
                self.assertEqual(resp.status, 200)
                self.assertIn(b'id="filter-q"', html)

    def test_filter_js_rebuilds_urls_from_a_clean_path(self):
        js = read("filter.js")
        self.assertIn('history.replaceState(history.state, "", path + search)', js)
        self.assertIn("var path = cleanPath(window.location.pathname);", js)
        self.assertNotIn("window.location.pathname + search", js)


NODE = shutil.which("node")
STATE = """
export var ALL = "";
export var state = { project: "a b", view: "board", squad: "" };
export var ui = {};
export function enc(s) { return encodeURIComponent(s); }
export function needsProject() { return false; }
"""
CORE = """
export function feature() {}  // state.js's registry: not used here
export { ui, state } from "./state.js";
export var PRIORITIES = ["P0", "P1", "P2"];
export var OWNERS = ["pm", "worker", "you"];
export function $() { return null; }
export function needsYou() { return false; }
export function sprintMatch() { return true; }
"""
RUN = """
const calls = [];
globalThis.window = { location: { pathname: "//", search: "?project=a%20b" } };
globalThis.history = { state: null, replaceState(s, t, url) {
  if (url.startsWith("//")) throw new Error("SecurityError"); calls.push(url); } };
const route = await import("./route.js");
const filter = await import("./filter.js");
const { ui, state } = await import("./state.js");
const out = {};
out.plain = [route.routeUrl("board", ""), route.routeUrl("squads", ""), route.routeUrl("board", "web")];
// What bindFilter() registers.
ui.withFilters = function (search) { return filter.withFilters(search, filter.filters); };
filter._setFilters({ q: "x y", pri: ["P0"], owner: ["you"] });
out.filtered = [route.routeUrl("board", ""), route.routeUrl("squads", ""), route.routeUrl("board", "web")];
out.route = [route.parseRoute()];
window.location.pathname = "//squads";
out.route.push(route.parseRoute());
window.location.pathname = "///squad/web/";
out.route.push(route.parseRoute());
window.location.pathname = "//";
route.syncUrl();
out.calls = calls;
out.clean = [filter.cleanPath("//"), filter.cleanPath("///squads"), filter.cleanPath("/squad/a//b")];
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestRouteUrl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        route = read("route.js").replace('"/api.js"', '"./api.js"').replace('"/poll.js"', '"./poll.js"') \
                                .replace('"/state.js"', '"./state.js"')
        filt = read("filter.js").replace('"/core.js"', '"./core.js"').replace('"/keys.js"', '"./keys.js"')
        filt = filt.replace('var row = $("filter-row"), box = $("filter-q");', "var row = null, box = null;")
        filt += "\nexport { setFilters as _setFilters };\n"
        files = {"route.js": route, "filter.js": filt, "state.js": STATE, "core.js": CORE, "run.mjs": RUN,
                 "api.js": "export function showNotice() {}\n",
                 "poll.js": "export function refresh() {}\nexport function switchProject() {}\n",
                 "keys.js": "export function announce() {}\n",
                 "package.json": '{"type": "module"}'}
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True, text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_without_filters(self):
        self.assertEqual(self.out["plain"], ["/?project=a%20b", "/squads?project=a%20b", "/squad/web?project=a%20b"])

    def test_board_links_carry_filters_squads_link_does_not(self):
        f = "&q=x%20y&pri=P0&owner=you"
        self.assertEqual(self.out["filtered"], ["/?project=a%20b" + f, "/squads?project=a%20b",
                                                "/squad/web?project=a%20b" + f])

    def test_leading_slashes_collapse(self):
        self.assertEqual(self.out["route"], [{"view": "board", "squad": ""}, {"view": "squads", "squad": ""},
                                             {"view": "board", "squad": "web"}])
        # syncUrl() at "//" writes a same-origin URL instead of throwing.
        self.assertEqual(self.out["calls"], ["/?project=a%20b&q=x%20y&pri=P0&owner=you"])
        self.assertEqual(self.out["clean"], ["/", "/squads", "/squad/a//b"])


if __name__ == "__main__":
    unittest.main()
