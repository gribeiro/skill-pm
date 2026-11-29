"""Simple view (simple-view-mode): one switch that strips the whole board down
to card titles, priority, sprint and labels, and back (static/simple-view.js,
static/css/660-simple-view.css, theme.js's first-paint attribute, Settings >
Board's switch, the M key).

Static checks always run; the theme.js check runs in node when it is
installed; the Chrome checks need PM_BROWSER_TESTS=1 (and Chrome), and each
sets its window size first."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER, prepare as demo_extras
from tests.test_board_leftovers_4 import Browser

read = board_files.read
JS = "simple-view.js"
CSS_FILE = "css/660-simple-view.css"
NODE = shutil.which("node")


def code_only(js):
    js = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    return re.sub(r"(^|[^:\\])//[^\n]*", r"\1", js)


# ------------------------------------------------------------ static wiring

class TestModuleWiring(unittest.TestCase):
    def test_feature_and_hooks(self):
        f = board_files.features()
        self.assertIn("simple-view", f)
        name, order, call = f["simple-view"]
        self.assertEqual(name, JS)
        self.assertTrue(660 <= order <= 669)
        self.assertIn("render: follow", call)
        self.assertLessEqual(len(read(JS).splitlines()), 400)

    def test_pref_through_prefs_js_only(self):
        js = read(JS)
        self.assertIn('import { getPref, onPref, setPref } from "/prefs.js";', js)
        self.assertIn('export var PREF_KEY = "board.simple";', js)
        # Per project (All projects: the global pref), and read the same way.
        self.assertIn("setPref(PREF_KEY, on, p === ALL ? undefined : p);", js)
        self.assertIn("getPref(PREF_KEY, null, p)", js)
        self.assertIn("getPref(PREF_KEY, false)", js)
        code = code_only(js)
        for banned in ("localStorage", "sessionStorage", "board.display", "changeDisplay", "setDisplay",
                       "holdDisplay", "fetch("):
            self.assertNotIn(banned, code)

    def test_one_root_attribute(self):
        js = read(JS)
        self.assertIn('export var ATTR = "data-simple";', js)
        self.assertIn("root.setAttribute(ATTR, \"\")", js)
        self.assertIn("root.removeAttribute(ATTR)", js)

    def test_entry_points(self):
        js = read(JS)
        self.assertIn('registerCommand({ id: "simple-view", title: "Toggle Simple view", group: "Display", hint: "M",', js)
        self.assertIn('row.append(button("simple-toggle", "simple-row"));', js)
        self.assertIn('var head = button("simple-head", "simple-bar");', js)
        self.assertIn('b.setAttribute("aria-pressed"', js)
        self.assertIn('el("span", "simple-toggle-text", "Simple view")', js)
        self.assertIn('document.addEventListener("keydown", onKey);', js)
        self.assertIn("typing(e.target) || typing(document.activeElement)", js)
        # Turning it on or off is announced; hidden focus goes to the toggle.
        self.assertIn('announce(on ? "Simple view on: cards show the title, priority, sprint and labels" : "Simple view off")', js)
        self.assertIn("function keepFocus()", js)

    def test_settings_switch_next_to_density(self):
        js = read("settings-board.js")
        self.assertIn('switchRow({ id: "simple-view", label: "Simple view",', js)
        self.assertIn("ui.simpleViewOn()", js)
        self.assertIn("ui.setSimpleView(on)", js)
        self.assertIn("ui: { simpleViewOn: simpleViewOn, setSimpleView: setSimpleView }", read(JS))
        # Still right after density; the mode is first and the theme gallery
        # last since design-settings-gallery.
        self.assertIn("mode.field, density.field, simple, closed, rail, optionBox, keys);", js)

    def test_shortcut_listed_and_reserved(self):
        html = read("shortcuts/231-simple-view.html")
        self.assertIn('<!-- section order="10" title="Anywhere" -->', html)
        self.assertIn("<dt><kbd>M</kbd></dt>", html)
        page = board_files.page()
        # Under Anywhere (it works on every view); the Display shortcuts are
        # under "On the board" (header-and-shortcut-help-leftovers).
        self.assertLess(page.index("Simple view on or off"), page.index("<h3>On the board</h3>"))
        self.assertLess(page.index("<h3>On the board</h3>"), page.index("Switch between the board and the list"))
        from pmtool.plugins import keys
        plain = {x["key"]: x["where"] for x in keys.reserved_keys()["keys"]}
        self.assertEqual(plain.get("m"), ["Anywhere"])

    def test_theme_js_applies_it_before_the_first_paint(self):
        js = read("theme.js")
        self.assertIn('var SIMPLE = "board.simple"', js)
        self.assertIn('root.setAttribute("data-simple", "")', js)

    def test_changelog_fragment(self):
        path = os.path.join(os.path.dirname(os.path.dirname(board_files.STATIC)), "changes", "simple-view-mode.md")
        with open(path, encoding="utf-8") as f:
            self.assertIn("Simple view", f.read())


class TestStylesheet(unittest.TestCase):
    def setUp(self):
        self.css = read(CSS_FILE)
        self.rules = code_only(self.css)

    def test_served_last_enough(self):
        self.assertIn(CSS_FILE, board_files.page())

    def test_hides_with_display_none_only(self):
        # Hidden parts leave the Tab order and the accessibility tree:
        # display: none, never clipping or transparency.
        for bad in ("visibility", "clip", "opacity", "rgb", "hsl", "!important; }"):
            self.assertNotIn(bad, self.rules.replace("display: none !important; }", ""))
        self.assertIsNone(re.search(r":\s*#[0-9a-fA-F]{3,8}\b", self.rules))  # no hex colours
        self.assertIn("display: none !important", self.rules)

    def test_cards_keep_a_list_not_hide_a_list(self):
        # Default hidden, with what stays listed: a chip added later is hidden too.
        self.assertIn(":root[data-simple] #board .card > :not(.head, .meta, .bulk-pick),", self.rules)
        self.assertIn(":root[data-simple] #board .card > .head > :not(.pri, h3, .bulk-pick),", self.rules)
        self.assertIn(":root[data-simple] #board .card > .meta > :not(.labels, .sprint-tag, .drag-handle, .move)", self.rules)

    def test_chrome_keeps_a_list(self):
        for part in ("header.top > :not(", "header.top .bar > :not(", "#filter-row > :not(",
                     "main .wrap > :not(", "#sprint-strip > :not(", "main .board-layout > :not("):
            self.assertIn(":root[data-simple] " + part, self.rules)
        bar = re.search(r"header\.top \.bar > :not\(([^{]*)\),\n", self.rules).group(1)
        for keep in ('label[for="project"]', "#sprint-wrap", "#settings-open", "#simple-head", "#filters-toggle"):
            self.assertIn(keep, bar)
        for gone in ("#activity-toggle", "#cmdk-open", "#inbox-open", ".theme-switch"):
            self.assertNotIn(gone, bar)

    def test_contrast_comments(self):
        self.assertIn("/* contrast: accent on accent-soft text:", self.css)


@unittest.skipUnless(NODE, "node is not installed")
class TestThemeJsFirstPaint(unittest.TestCase):
    """theme.js sets data-simple from prefs.js's local copy: the project's
    own choice, else the global one, for ?project= or the last project."""

    def run_theme(self, layers, search):
        stub = """
var store = {"pm-prefs": JSON.stringify({v: 1, layers: %s})};
var attrs = {};
global.window = { localStorage: { getItem: function (k) { return k in store ? store[k] : null; },
                                  setItem: function () {} },
                  location: { search: %s }, addEventListener: function () {} };
global.document = { readyState: "complete", documentElement: {
    setAttribute: function (k, v) { attrs[k] = v; }, removeAttribute: function (k) { delete attrs[k]; },
    classList: { add: function () {} } },
  querySelector: function () { return null; }, querySelectorAll: function () { return []; },
  addEventListener: function () {} };
global.CustomEvent = function () {};
require("./theme.js");
process.stdout.write(JSON.stringify("data-simple" in attrs));
""" % (json.dumps(layers), json.dumps(search))
        tmp = tempfile.mkdtemp()
        try:
            with open(os.path.join(tmp, "theme.js"), "w", encoding="utf-8") as f:
                f.write(read("theme.js"))
            with open(os.path.join(tmp, "main.js"), "w", encoding="utf-8") as f:
                f.write(stub)
            res = subprocess.run([NODE, "main.js"], capture_output=True, text=True, cwd=tmp, timeout=60)
            self.assertEqual(res.returncode, 0, res.stderr)
            return json.loads(res.stdout)
        finally:
            shutil.rmtree(tmp, True)

    def test_cases(self):
        g = {"board.last-project": "demo"}
        self.assertFalse(self.run_theme({"": g}, ""))
        self.assertTrue(self.run_theme({"": g, "demo": {"board.simple": True}}, ""))
        self.assertFalse(self.run_theme({"": g, "demo": {"board.simple": True}}, "?project=other"))
        self.assertTrue(self.run_theme({"": dict(g, **{"board.simple": True})}, "?project=other"))
        # A project's own "off" wins over the global "on".
        self.assertFalse(self.run_theme({"": dict(g, **{"board.simple": True}), "demo": {"board.simple": False}}, ""))
        self.assertTrue(self.run_theme({"": g, "x y": {"board.simple": True}}, "?project=x+y"))


# ------------------------------------------------------------ Chrome

# What a card shows: [class or tag of every visible element inside it].
CARD_PARTS = """(() => [...document.querySelectorAll('#board .card')].slice(0, 40).map(c =>
  [...c.querySelectorAll('*')].filter(n => n.getClientRects().length && !n.closest('svg, .labels'))
    .map(n => n.classList[0] || n.tagName.toLowerCase())))()"""
ALLOWED = {"head", "pri", "h3", "card-title", "meta", "labels", "sprint-tag", "drag-handle", "move", "bulk-pick",
           "bulk-check", "span"}
SHOWN = "(s => { const n = document.querySelector(s); return !!n && n.getClientRects().length > 0; })(%s)"
PREFS = "fetch('/api/prefs?project=demo').then(r => r.json())"


def shown(b, sel):
    return b.js(SHOWN % json.dumps(sel))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSimpleViewInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=30, prepare=demo_extras)
        cls.out = os.environ.get("PM_SHOTS_DIR")

    def setUp(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        if b.js("document.documentElement.hasAttribute('data-simple')"):
            b.js("import('/simple-view.js').then(m => m.setSimpleView(false, true))")
            time.sleep(0.6)

    def on(self):
        return self.b.js("document.documentElement.hasAttribute('data-simple')")

    def click(self, sel):
        # In view first: the theme gallery put Settings > Board's switches
        # below a 900 px window, where a click at the centre missed them.
        # Twice, until it stays put: the gallery's cards take their fonts
        # as they scroll into view, which can move what is below them.
        last = None
        for _ in range(10):
            self.b.js("document.querySelector(%r).scrollIntoView({block: 'center'}), 1" % sel)
            time.sleep(0.1)
            x, y = self.b.center(sel)
            if (x, y) == last:
                break
            last = (x, y)
        self.b.click(x, y)

    def test_click_strips_reload_keeps_click_restores(self):
        b = self.b
        b.js("import('/display.js').then(m => m.setDisplay({density: 'compact', fields: {slug: true, owner: false}}))")
        time.sleep(1.5)  # the display pref's write
        display_before = b.js(PREFS)["prefs"].get("board.display")
        attrs_before = b.js("['data-density','data-hide','data-show'].map(a => document.getElementById('board').getAttribute(a))")
        parts_before = b.js(CARD_PARTS)
        self.assertTrue(shown(b, "#activity"))
        self.assertTrue(shown(b, "#needs"))
        self.assertTrue(shown(b, "#burnup"))
        self.click("#simple-toggle")
        b.wait("document.documentElement.hasAttribute('data-simple')")
        self.assertEqual(b.js("document.getElementById('simple-toggle').getAttribute('aria-pressed')"), "true")
        for parts in b.js(CARD_PARTS):
            self.assertLessEqual(set(parts), ALLOWED, parts)
        self.assertIn("labels", sum(b.js("[...document.querySelectorAll('#board .card')].map(c =>"
                                         " [...c.children].concat([...c.querySelectorAll('.meta > *')])"
                                         ".filter(n => n.getClientRects().length).map(n => n.classList[0]))"), []))
        for gone in ("#activity", "#needs", "#needs-strip", "#burnup", "#sprint-bar", "#inbox-open", "#cmdk-open",
                     "#theme-switch", "#display-btn", ".views-ctl", "#filter-row .chips"):
            self.assertFalse(shown(b, gone), gone)
        for kept in ("label[for=project]", "#sprint-wrap", "#settings-open", "#filter-q", "#simple-toggle", "#board .lane",
                     "#board .card-title", ".sprint-head h2"):
            self.assertTrue(shown(b, kept), kept)
        self.assertLessEqual(b.js("document.scrollingElement.scrollWidth"), 1440)
        time.sleep(1)  # the pref's write
        self.assertIs(b.js(PREFS)["overrides"].get("board.simple"), True)
        self.assertEqual(b.js(PREFS)["prefs"].get("board.display"), display_before)
        # A reload keeps it.
        b.open("/?project=demo")
        self.assertTrue(self.on())
        self.assertEqual(b.js("document.getElementById('simple-toggle').getAttribute('aria-pressed')"), "true")
        # Clicking again brings back exactly what was there.
        self.click("#simple-toggle")
        b.wait("!document.documentElement.hasAttribute('data-simple')")
        self.assertEqual(b.js(CARD_PARTS), parts_before)
        self.assertEqual(b.js("['data-density','data-hide','data-show'].map(a => document.getElementById('board').getAttribute(a))"),
                         attrs_before)
        time.sleep(1)
        self.assertEqual(b.js(PREFS)["prefs"].get("board.display"), display_before)
        self.assertIs(b.js(PREFS)["overrides"].get("board.simple"), False)
        b.js("import('/display.js').then(m => m.setDisplay(null))")
        time.sleep(1.2)

    def test_an_unknown_chip_or_panel_is_hidden(self):
        b = self.b
        b.js("""(() => { const c = document.querySelector('#board .card');
          const mk = (cls) => { const s = document.createElement('span'); s.className = cls; s.textContent = 'x'; return s; };
          c.querySelector('.meta').prepend(mk('future-chip'));
          c.querySelector('.head').append(mk('future-badge'));
          const row = document.createElement('div'); row.className = 'future-row'; row.textContent = 'row'; c.append(row);
          const p = document.createElement('section'); p.className = 'future-panel'; p.textContent = 'panel';
          document.querySelector('main .wrap').insertBefore(p, document.querySelector('main .board-layout'));
          const btn = document.createElement('button'); btn.className = 'future-btn'; btn.textContent = 'Plugin';
          document.querySelector('header.top .bar').append(btn); return 1; })()""")
        sels = (".future-chip", ".future-badge", ".future-row", ".future-panel", ".future-btn")
        for s in sels:
            self.assertTrue(shown(b, s), s)
        b.js("import('/simple-view.js').then(m => m.setSimpleView(true, true))")
        b.wait("document.documentElement.hasAttribute('data-simple')")
        for s in sels:
            self.assertFalse(shown(b, s), s)
            self.assertEqual(b.js("getComputedStyle(document.querySelector(%s)).display" % json.dumps(s)), "none")
        b.js("import('/simple-view.js').then(m => m.setSimpleView(false, true))")
        b.wait("!document.documentElement.hasAttribute('data-simple')")
        for s in sels:
            self.assertTrue(shown(b, s), s)

    def test_keyboard(self):
        b = self.b
        # Focus on a control Simple view hides: it moves to the toggle.
        b.js("document.getElementById('display-btn').focus(), 1")
        b.key("m")
        b.wait("document.documentElement.hasAttribute('data-simple')")
        self.assertEqual(b.js("document.activeElement.id"), "simple-toggle")
        self.assertIn("Simple view on", b.wait("document.getElementById('announcer').textContent"))
        # Enter on the toggle turns it off; focus stays there.
        b.key("Enter")
        b.wait("!document.documentElement.hasAttribute('data-simple')")
        self.assertEqual(b.js("document.activeElement.id"), "simple-toggle")
        # Not while typing in the search box.
        b.js("document.getElementById('filter-q').focus(), 1")
        b.key("m")
        time.sleep(0.3)
        self.assertFalse(self.on())
        b.js("(() => { const q = document.getElementById('filter-q'); q.value = ''; q.dispatchEvent(new Event('input')); q.blur(); return 1; })()")
        time.sleep(0.5)

    def test_command_menu_entry(self):
        b = self.b
        b.js("document.getElementById('cmdk-open').click(), 1")
        b.wait("document.getElementById('cmdk').open")
        b.js("(() => { const q = document.getElementById('cmdk-q'); q.value = 'simple'; q.dispatchEvent(new Event('input')); return 1; })()")
        b.wait("document.getElementById('cmdk-list').textContent.includes('Toggle Simple view')")
        b.key("Enter")
        b.wait("document.documentElement.hasAttribute('data-simple')")
        b.js("import('/simple-view.js').then(m => m.setSimpleView(false, true))")

    def test_settings_switch(self):
        b = self.b
        b.open("/settings/board?project=demo")
        b.wait("!!document.getElementById('set-simple-view')")
        self.click("#set-simple-view")
        b.wait("document.documentElement.hasAttribute('data-simple')")
        # On a page without the search row, the header's button shows it is on.
        self.assertTrue(shown(b, "#simple-head"))
        self.assertEqual(b.js("document.getElementById('simple-head').getAttribute('aria-pressed')"), "true")
        self.click("#simple-head")
        b.wait("!document.documentElement.hasAttribute('data-simple')")
        self.assertFalse(b.js("document.getElementById('set-simple-view').checked"))

    def test_layouts_widths_and_themes(self):
        b = self.b
        for display, name in ((None, "lanes"), ({"layout": "list"}, "list"), ({"group": "priority"}, "rows")):
            with self.subTest(layout=name):
                b.js("import('/display.js').then(m => m.setDisplay(%s))" % json.dumps(display))
                b.js("import('/simple-view.js').then(m => m.setSimpleView(true, true))")
                time.sleep(0.5)
                self.assertTrue(shown(b, "#board .card-title"))
                if name == "rows":
                    self.assertTrue(shown(b, "#board .swim-toggle"))
                for parts in b.js(CARD_PARTS):
                    self.assertLessEqual(set(parts), ALLOWED, parts)
        b.js("import('/display.js').then(m => m.setDisplay(null))")
        for w, touch in ((390, True), (1024, False), (1440, False)):
            for theme in ("light", "dark"):
                for state in ("on", "off"):
                    with self.subTest(width=w, theme=theme, state=state):
                        b.size(w, 900 if w > 390 else 844, touch=touch)
                        b.cdp.call("Emulation.setEmulatedMedia",
                                   features=[{"name": "prefers-color-scheme", "value": theme}])
                        b.js("import('/simple-view.js').then(m => m.setSimpleView(%s, true))" % json.dumps(state == "on"))
                        time.sleep(0.4)
                        self.assertLessEqual(b.js("document.scrollingElement.scrollWidth"), w)
                        if w == 390:
                            self.assertTrue(shown(b, "#lane-bar"))
                            # On: the header row says so; off: the button is in Filters.
                            self.assertEqual(shown(b, "#simple-head"), state == "on")
                        else:
                            self.assertTrue(shown(b, "#simple-toggle"))
                        if self.out:
                            b.shot("simple-%d-%s-%s" % (w, theme, state))
        b.cdp.call("Emulation.setEmulatedMedia", features=[])

    def test_tablet_toggle_in_filters_then_in_the_row(self):
        b = self.b
        for w in (700, 900):
            with self.subTest(width=w):
                b.size(w, 800)
                b.open("/?project=demo")
                self.assertFalse(shown(b, "#simple-toggle"))
                self.assertFalse(shown(b, "#simple-head"))
                b.js("document.getElementById('filters-toggle').click(), 1")
                self.assertTrue(shown(b, "#simple-head"))
                self.click("#simple-head")
                b.wait("document.documentElement.hasAttribute('data-simple')")
                b.js("document.getElementById('filters-toggle').click(), 1")
                self.assertTrue(shown(b, "#simple-head"))
                self.assertEqual(b.js("document.querySelector('header.top .bar').scrollWidth"),
                                 b.js("document.querySelector('header.top .bar').clientWidth"))
                b.js("import('/simple-view.js').then(m => m.setSimpleView(false, true))")
                time.sleep(0.4)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestNoFlashOfTheFullBoardInChrome(unittest.TestCase):
    """Held-back modules (a loaded machine): the first paint already has
    data-simple, from theme.js and the local copy of the prefs."""

    @classmethod
    def setUpClass(cls):
        def prepare(conn):
            from pmtool import prefs
            prefs.set_pref(conn, "project", "board.simple", True, project="demo")
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def test_slow_modules(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")  # fills the local copy of the prefs
        b.wait("document.documentElement.hasAttribute('data-simple')")
        b.cdp.call("Fetch.enable", patterns=[{"urlPattern": "*/app.js*", "requestStage": "Request"}])
        b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=(
            "window.__simpleAtPaint = null; new PerformanceObserver((l) => { if (window.__simpleAtPaint === null)"
            " window.__simpleAtPaint = document.documentElement.hasAttribute('data-simple'); })"
            ".observe({ type: 'paint', buffered: true });"))
        cdp, paused = b.cdp, None
        try:
            cdp.next_id += 1
            cdp.ws.send_text(json.dumps({"id": cdp.next_id, "method": "Page.navigate",
                                         "params": {"url": b.url.rstrip("/") + "/?project=demo"}}))
            end = time.monotonic() + 15
            while paused is None and time.monotonic() < end:
                msg = json.loads(cdp.ws.recv_text())
                if msg.get("method") == "Fetch.requestPaused":
                    paused = msg["params"]
            self.assertIsNotNone(paused, "app.js was never requested")
            b.wait("window.__simpleAtPaint !== null && window.__simpleAtPaint !== undefined", 5)
            painted = b.js("window.__simpleAtPaint")
            self.assertTrue(b.js("!document.getElementById('board').children.length"))
            # The rail is already out of the layout before any module ran.
            self.assertEqual(b.js("getComputedStyle(document.getElementById('activity')).display"), "none")
        finally:
            if paused:
                cdp.call("Fetch.continueRequest", requestId=paused["requestId"])
            cdp.call("Fetch.disable")
        self.assertIs(painted, True)
        b.wait("document.getElementById('board').children.length > 0", 10)
        self.assertTrue(b.js("document.documentElement.hasAttribute('data-simple')"))


if __name__ == "__main__":
    unittest.main()
