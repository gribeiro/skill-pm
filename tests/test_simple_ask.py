"""Simple view's Ask the PM button (simple-view-ask-button): with Simple view
on, an "Ask the PM" button in the header row from 641 px opens the Ask the
PM box as C does and carries the Requests count; on a phone the floating
Ask the PM button stays; with Simple view off nothing changes
(static/simple-ask.js, requests.js's paintButton, css/690-simple-ask.css).

Static checks always run; the Chrome checks need PM_BROWSER_TESTS=1 (and
Chrome), and each sets its window size first."""
import json
import os
import re
import time
import unittest

from tests import board_files, width_bands
from tests.test_board_leftovers_3 import BROWSER, prepare as demo_extras
from tests.test_board_leftovers_4 import BIG_COUNTS, HEADER_ROWS, Browser
from tests.test_header_tablet_widths import LONG_PROJECT, LONG_SQUAD, PAGES, WORST, prepare as long_names

read = board_files.read
JS = "simple-ask.js"
CSS_FILE = "css/690-simple-ask.css"


def code_only(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(^|[^:\\])//[^\n]*", r"\1", text)


class TestWiring(unittest.TestCase):
    def test_feature(self):
        f = board_files.features()
        self.assertIn("simple-ask", f)
        name, order, call = f["simple-ask"]
        self.assertEqual(name, JS)
        self.assertEqual(order, 690)
        self.assertLessEqual(len(read(JS).splitlines()), 400)

    def test_button(self):
        js = code_only(read(JS))
        self.assertIn('b.id = ID', js)
        self.assertIn('export var ID = "ask-head"', js)
        self.assertIn('el("span", "ask-head-label", "Ask the PM")', js)
        self.assertIn('b.setAttribute("aria-keyshortcuts", "c")', js)
        self.assertIn("b.hidden = true", js)
        # The same box as C, with focus coming back to the button.
        self.assertIn("ui.openAsk({ from: b })", js)
        # Where Requests was: before it in the header row.
        self.assertIn('$("requests-toggle")', js)
        self.assertIn("bar.insertBefore(b, at)", js)
        # Built once, never on a render or a poll.
        self.assertNotIn("render", js)

    def test_requests_paints_its_count_and_hidden_state(self):
        js = code_only(read("requests.js"))
        self.assertIn('paintAsk($("new-task-fab"), n);', js)
        self.assertIn('var head = $("ask-head");', js)
        self.assertIn("head.hidden = btn.hidden", js)
        self.assertIn("paintAsk(head, n);", js)
        self.assertIn('"Ask the PM" + (n ? ", " + needYou(n, "request") : "")', js)
        self.assertIn('"Requests" + (n ? ", " + needYou(n) : "")', js)

    def test_requests_focus_returns_to_ask_head(self):
        js = code_only(read("simple-view.js"))
        self.assertIn('var STAND_IN = { "requests-toggle": "ask-head" };', js)
        self.assertIn("return shown(stand) ? stand : buttons.filter(shown)[0] || null;", js)

    def test_stylesheet(self):
        css = code_only(read(CSS_FILE))
        self.assertIn(CSS_FILE, board_files.page())
        self.assertIn("header.top .bar > #ask-head { display: none; }", css)
        # Only with Simple view on, only above phone width, [hidden] respected.
        self.assertIn("@media (min-width: 641px) {\n  html:root[data-simple] header.top .bar > #ask-head:not([hidden])"
                      " { display: inline-flex !important; }", css)
        self.assertIn("min-height: 44px", css)
        self.assertIsNone(re.search(r":\s*#[0-9a-fA-F]{3,8}\b", css))
        for bad in ("rgb", "hsl", "box-shadow"):
            self.assertNotIn(bad, css)
        # 660's keep-list is left to other branches; this file adds to it.
        self.assertNotIn("ask-head", read("css/660-simple-view.css"))

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("Ask the PM", entry("simple-view-ask-button"))


SHOWN = "(s => { const n = document.querySelector(s); return !!n && n.getClientRects().length > 0; })(%s)"
SIMPLE = "import('/simple-view.js').then(m => m.setSimpleView(%s, true))"
# Every visible header-row item's id or class and box: what "exactly as
# before" compares.
LAYOUT = """[...document.querySelector('header.top .bar').children].filter(n => n.getClientRects().length)
  .map(n => { const r = n.getBoundingClientRect(); return [n.id || n.className, Math.round(r.left), Math.round(r.top),
  Math.round(r.width), Math.round(r.height)]; })"""
# One request waiting on the user, plus two older ones that do.
FAKE_REQUESTS = """(() => { if (!window.__realFetch) window.__realFetch = window.fetch;
  window.fetch = function (u, o) { if (String(u).includes('/api/requests?')) return Promise.resolve(new Response(JSON.stringify(
    { requests: [{ id: 7, phase: 'waiting', label: 'Waiting on you', body: 'Add a CSV export', created: '2026-11-01T10:00:00' }],
      older: { count: 2, need_you: 2 } }), { headers: { 'Content-Type': 'application/json' } }));
    return window.__realFetch(u, o); };
  return import('/core.js').then(m => { m.ui.refreshRequests(); return 1; }); })()"""

FAKE_ONE = FAKE_REQUESTS.replace("need_you: 2", "need_you: 0").replace("count: 2", "count: 0")


def shown(b, sel):
    return b.js(SHOWN % json.dumps(sel))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestAskButtonInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=30, prepare=demo_extras)

    def load(self, w, touch=False, on=True):
        b = self.b
        b.size(w, 844 if w <= 640 else 900, touch=touch)
        b.open("/?project=demo")
        b.js(SIMPLE % json.dumps(on))
        b.wait("document.documentElement.hasAttribute('data-simple') === %s" % json.dumps(on))
        time.sleep(0.3)

    def tearDown(self):
        self.b.js(SIMPLE % "false")
        time.sleep(0.3)

    def test_off_the_header_is_exactly_as_before(self):
        b = self.b
        for w, touch in ((768, True), (1024, False), (1440, False)):
            with self.subTest(width=w):
                self.load(w, touch, on=False)
                self.assertFalse(shown(b, "#ask-head"))
                self.assertTrue(shown(b, "#requests-toggle"))
                with_it = b.js(LAYOUT)
                b.js("document.getElementById('ask-head').remove(), 1")
                self.assertEqual(b.js(LAYOUT), with_it)

    def test_on_it_shows_and_opens_the_box(self):
        b = self.b
        for w, touch in ((700, False), (768, True), (1024, False), (1024, True), (1440, False)):
            with self.subTest(width=w, touch=touch):
                self.load(w, touch)
                self.assertTrue(shown(b, "#ask-head"))
                self.assertFalse(shown(b, "#requests-toggle"))
                self.assertFalse(shown(b, "#new-task-fab"))
                self.assertEqual(b.js("document.querySelector('#ask-head .ask-head-label').textContent"), "Ask the PM")
                self.assertEqual(b.js("document.getElementById('ask-head').getAttribute('aria-label')"), "Ask the PM")
                h = b.js("document.getElementById('ask-head').getBoundingClientRect().height")
                self.assertGreaterEqual(h, 44 if touch else 24)
                self.assertEqual(b.js(HEADER_ROWS), {"rows": 1, "overflow": False})
                x, y = b.center("#ask-head")
                b.click(x, y)
                b.wait("document.getElementById('ask').open")
                b.key("Escape")
                b.wait("!document.getElementById('ask').open")
                self.assertEqual(b.js("document.activeElement.id"), "ask-head")

    def test_keyboard(self):
        b = self.b
        self.load(1440)
        self.assertEqual(b.js("document.getElementById('ask-head').getAttribute('aria-keyshortcuts')"), "c")
        # Tab reaches it in header order: from the control before it.
        prev = b.js("""(() => { const all = [...document.querySelectorAll('header.top .bar :is(button, a, select, input)')]
          .filter(n => n.getClientRects().length && n.tabIndex >= 0); const i = all.indexOf(document.getElementById('ask-head'));
          all[i - 1].focus(); return all[i - 1].id || all[i - 1].className; })()""")
        self.assertTrue(prev)
        b.key("Tab")
        self.assertEqual(b.js("document.activeElement.id"), "ask-head")
        self.assertNotEqual(b.js("getComputedStyle(document.activeElement).outlineStyle"), "none")
        b.key("Enter")
        b.wait("document.getElementById('ask').open")
        b.key("Escape")
        b.wait("!document.getElementById('ask').open")
        self.assertEqual(b.js("document.activeElement.id"), "ask-head")
        # Space opens it too.
        b.cdp.call("Input.dispatchKeyEvent", type="keyDown", key=" ", code="Space", text=" ", windowsVirtualKeyCode=32)
        b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key=" ", code="Space", windowsVirtualKeyCode=32)
        b.wait("document.getElementById('ask').open")
        b.key("Escape")
        b.wait("!document.getElementById('ask').open")

    def test_count_and_polls(self):
        b = self.b
        self.load(1024)
        b.js("document.getElementById('ask-head').dataset.mark = 'same', document.getElementById('ask-head').focus(), 1")
        b.js(FAKE_REQUESTS)
        b.wait("document.getElementById('ask-head').getAttribute('aria-label') === 'Ask the PM, 3 requests need you'")
        self.assertEqual(b.js("document.querySelector('#ask-head .count').textContent"), "3")
        self.assertTrue(shown(b, "#ask-head .count"))
        self.assertIn("3 need you", b.js("document.getElementById('requests-toggle').getAttribute('aria-label')"))
        # A render (what a poll does) leaves the same button, focused.
        b.js("import('/core.js').then(m => { m.ui.render(); return 1; })")
        time.sleep(0.5)
        self.assertEqual(b.js("document.activeElement.id"), "ask-head")
        self.assertEqual(b.js("document.getElementById('ask-head').dataset.mark"), "same")
        self.assertEqual(b.js("document.querySelectorAll('#ask-head').length"), 1)
        b.js("window.fetch = window.__realFetch, 1")

    def test_one_request_needs_you(self):
        b = self.b
        self.load(390, touch=True, on=False)
        names = b.js("""import('/requests.js').then(m => [m.needYou(1), m.needYou(2), m.needYou(1, 'request'),
          m.needYou(3, 'request')])""")
        self.assertEqual(names, ["1 needs you", "2 need you", "1 request needs you", "3 requests need you"])
        b.js(FAKE_ONE)
        # The floating button on a phone...
        b.wait("document.getElementById('new-task-fab').getAttribute('aria-label') === 'Ask the PM, 1 request needs you'")
        # ... and the header's in Simple view.
        self.load(1024)
        b.js(FAKE_ONE)
        b.wait("document.getElementById('ask-head').getAttribute('aria-label') === 'Ask the PM, 1 request needs you'")
        self.assertIn("Requests, 1 needs you", b.js("document.getElementById('requests-toggle').getAttribute('aria-label')"))
        b.js("window.fetch = window.__realFetch, 1")

    def test_requests_panel_gives_focus_back_to_ask_head(self):
        b = self.b
        for w, back in ((1024, "ask-head"), (1440, "ask-head")):
            with self.subTest(width=w):
                self.load(w)
                self.assertFalse(shown(b, "#requests-toggle"))
                b.js("document.getElementById('cmdk-open').click(), 1")
                b.wait("document.getElementById('cmdk').open")
                b.js("(() => { const q = document.getElementById('cmdk-q'); q.value = 'show requests';"
                     " q.dispatchEvent(new Event('input')); return 1; })()")
                b.wait("document.getElementById('cmdk-list').textContent.includes('Show requests to the PM')")
                b.key("Enter")
                b.wait("!document.getElementById('requests-panel').hidden")
                b.key("Escape")
                b.wait("document.getElementById('requests-panel').hidden")
                self.assertEqual(b.js("document.activeElement.id"), back)
        # With Simple view off the Requests button is the anchor, as before.
        self.load(1440, on=False)
        self.assertEqual(b.js("import('/simple-view.js').then(m => m.anchorFor(document.getElementById('requests-toggle')).id)"),
                         "requests-toggle")

    def test_phone_keeps_the_floating_button(self):
        b = self.b
        self.load(390, touch=True)
        self.assertFalse(shown(b, "#ask-head"))
        self.assertTrue(shown(b, "#new-task-fab"))
        self.assertLessEqual(b.js("document.scrollingElement.scrollWidth"), 390)
        x, y = b.center("#new-task-fab")
        b.click(x, y)
        b.wait("document.getElementById('ask').open")
        b.key("Escape")
        b.wait("!document.getElementById('ask').open")

    def test_hidden_until_there_is_a_project(self):
        b = self.b
        self.load(1440)
        b.js("document.getElementById('ask-head').hidden = true, 1")
        self.assertFalse(shown(b, "#ask-head"))
        b.js("import('/core.js').then(m => { m.ui.render(); return 1; })")
        b.wait("!document.getElementById('ask-head').hidden")

    def test_widths_and_themes(self):
        b = self.b
        out = os.environ.get("PM_SHOTS_DIR")
        for w, touch in ((390, True), (1024, False), (1440, False)):
            for theme in ("light", "dark"):
                for on in (True, False):
                    with self.subTest(width=w, theme=theme, on=on):
                        self.load(w, touch, on=on)
                        b.cdp.call("Emulation.setEmulatedMedia",
                                   features=[{"name": "prefers-color-scheme", "value": theme}])
                        time.sleep(0.3)
                        self.assertLessEqual(b.js("document.scrollingElement.scrollWidth"), w)
                        self.assertEqual(shown(b, "#ask-head"), on and w > 640)
                        if out:
                            b.shot("simple-ask-%d-%s-%s" % (w, theme, "on" if on else "off"))
        b.cdp.call("Emulation.setEmulatedMedia", features=[])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestOneRowWithSimpleViewInChrome(unittest.TestCase):
    """Simple view on, worst case: long project, squad and sprint names,
    three-digit counts (the Ask the PM button's too), a third view link,
    Needs you pressed and Show closed checked: one header row, no
    overflow, the button shown, 44 px targets on touch."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10, prepare=long_names)

    def load(self, w, path, touch, fresh=True):
        # fresh=False: resize the loaded page instead (a width of the same
        # JavaScript band, tests/width_bands.py), then set the same content
        # again; Simple view is already on.
        b = self.b
        if not fresh:
            width_bands.resize(b, w)
        else:
            b.size(w, 900, touch=touch)
            b.open(path + "?project=" + LONG_PROJECT)
        b.js(SIMPLE % "true")
        b.wait("document.documentElement.hasAttribute('data-simple')")
        b.js(BIG_COUNTS)
        b.js(WORST)
        b.js("""(() => { const c = document.querySelector('#ask-head .count'); c.textContent = '999'; c.hidden = false;
          const n = document.getElementById('needs'); if (n) n.setAttribute('aria-pressed', 'true');
          const k = document.querySelector('#closed-wrap input'); if (k) k.checked = true; return 1; })()""")
        time.sleep(0.15)

    def test_one_row(self):
        b = self.b
        # Each side of the header's width steps (768, 1024, 1280), its
        # narrowest width (641) and the two desktop widths. Touch (44 px
        # targets) is the tightest case, so it gets every page; with a
        # mouse, the board and the long-named squad's page (the widest
        # header) are enough. 72 widths instead of 156 (about 270 s); each
        # page is loaded at the first width of each JavaScript band and
        # resized to the others (tests/width_bands.py): 32 loads.
        widths = (641, 767, 768, 1023, 1024, 1279, 1280, 1440, 1600)
        mouse_pages = ("/", "/squad/" + LONG_SQUAD)
        for touch in (True, False):
            for path in (PAGES if touch else mouse_pages):
                for w, fresh in width_bands.steps(widths):
                    with self.subTest(touch=touch, width=w, path=path):
                        self.load(w, path, touch, fresh)
                        self.assertEqual(b.js(HEADER_ROWS), {"rows": 1, "overflow": False})
                        self.assertTrue(shown(b, "#ask-head"))
                        r = b.js("document.getElementById('ask-head').getBoundingClientRect().height")
                        self.assertGreaterEqual(r, 43.5 if touch else 24)
                        if path == "/squad/" + LONG_SQUAD and w in (641, 1024):
                            b.shot("simple-ask-worst-%s-%d" % ("touch" if touch else "mouse", w))
        b.js(SIMPLE % "false")
