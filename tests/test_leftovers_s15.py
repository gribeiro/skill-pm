"""Sprint 14 leftovers (leftovers-s15): small fixes, one test class each.

The Chrome checks need PM_BROWSER_TESTS=1 (and Chrome); each sets its
window size first."""

import json
import os
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER, prepare as demo_extras
from tests.test_board_leftovers_4 import Browser

read = board_files.read
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SHOWN = "(s => { const n = document.querySelector(s); return !!n && n.getClientRects().length > 0; })(%s)"
RECT = "(s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })(%s)"


# ------------------------------------------------------------ Simple view and hidden controls

class TestSimpleViewDecisionsDocumented(unittest.TestCase):
    def test_direction_md(self):
        with open(os.path.join(ROOT, "docs", "design", "direction.md"), encoding="utf-8") as f:
            text = " ".join(f.read().split())
        self.assertIn("a needs-you card keeps its `--you` left edge", text)
        self.assertIn("the card's project tag stays hidden", text)


class TestSimpleViewAnchorsWired(unittest.TestCase):
    """The popovers whose buttons Simple view hides anchor to (and give focus
    back to) the visible Simple view button: simple-view.js's anchorFor()."""

    def test_anchor_for_is_used(self):
        self.assertIn("export function anchorFor(", read("simple-view.js"))
        for f in ("display-ui.js", "views-menu.js", "requests.js"):
            with self.subTest(f=f):
                self.assertIn("anchorFor(btn)", read(f))

    def test_requests_panel_shows_while_open(self):
        css = read("css/680-simple-view-popovers.css")
        self.assertIn("#requests-panel:not([hidden])", css)

    def test_show_activity_not_offered_in_simple_view(self):
        self.assertIn('!document.documentElement.hasAttribute("data-simple")', read("cmdk.js"))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSimpleViewHiddenControlsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=20, prepare=demo_extras)

    def setUp(self):
        self.b.size(1440, 900)
        self.b.open("/?project=demo")
        self.b.js("import('/simple-view.js').then(m => m.setSimpleView(true, true))")
        self.b.wait("document.documentElement.hasAttribute('data-simple')")
        self.b.js("document.activeElement && document.activeElement.blur(), 1")

    def tearDown(self):
        self.b.js("import('/simple-view.js').then(m => m.setSimpleView(false, true))")
        time.sleep(0.6)

    def shown(self, sel):
        return self.b.js(SHOWN % json.dumps(sel))

    def under(self, pop, anchor):
        p, a = self.b.js(RECT % json.dumps(pop)), self.b.js(RECT % json.dumps(anchor))
        self.assertGreaterEqual(p[1], a[3], (pop, p, anchor, a))  # below the button
        self.assertLess(p[1] - a[3], 16, (pop, p, anchor, a))
        self.assertGreater(p[0], 8.5 if a[0] > 400 else -1, (pop, p, anchor, a))  # not at the left edge

    def check_popover(self, open_it, pop, anchor):
        b = self.b
        open_it()
        b.wait("(s => { const n = document.querySelector(s); return !!n && !n.hidden; })(%s)" % json.dumps(pop))
        self.assertTrue(self.shown(pop))
        self.under(pop, anchor)
        b.key("Escape")
        b.wait("!document.querySelector(%s) || document.querySelector(%s).hidden" % (json.dumps(pop), json.dumps(pop)))
        self.assertEqual(b.js("'#' + document.activeElement.id"), anchor)

    def test_display_popover_shift_v(self):
        self.assertFalse(self.shown("#display-btn"))
        self.check_popover(lambda: self.b.key("V", shift=True), "#display-pop", "#simple-toggle")

    def test_views_popover_v(self):
        self.assertFalse(self.shown("#views-btn"))
        self.check_popover(lambda: self.b.key("v"), "#views-pop", "#simple-toggle")

    def test_requests_panel_from_the_command_menu(self):
        b = self.b
        self.assertFalse(self.shown("#requests-toggle"))

        def run():
            b.js("document.getElementById('cmdk-open').click(), 1")
            b.wait("document.getElementById('cmdk').open")
            b.js("(() => { const q = document.getElementById('cmdk-q'); q.value = 'show requests'; q.dispatchEvent(new Event('input')); return 1; })()")
            b.wait("document.getElementById('cmdk-list').textContent.includes('Show requests to the PM')")
            b.key("Enter")
        run()
        b.wait("!document.getElementById('requests-panel').hidden")
        self.assertTrue(self.shown("#requests-panel"))
        b.key("Escape")
        b.wait("document.getElementById('requests-panel').hidden")
        self.assertEqual(b.js("document.activeElement.id"), "simple-toggle")

    def test_tablet_anchors_to_the_header_button(self):
        b = self.b
        b.size(900, 800)
        time.sleep(0.3)
        self.assertTrue(self.shown("#simple-head"))
        self.check_popover(lambda: b.key("V", shift=True), "#display-pop", "#simple-head")

    def test_pages_still_open(self):
        b = self.b
        for letter, view in (("i", "#inbox-view"), ("t", "#triage-view"), ("n", "#insights-view")):
            with self.subTest(page=view):
                b.open("/?project=demo")
                b.key("g")
                b.key(letter)
                b.wait("(s => { const n = document.querySelector(s); return !!n && n.getClientRects().length > 0; })(%s)"
                       % json.dumps(view))
                self.assertTrue(self.on())

    def test_no_show_activity_command(self):
        b = self.b
        b.js("document.getElementById('cmdk-open').click(), 1")
        b.wait("document.getElementById('cmdk').open")
        b.js("(() => { const q = document.getElementById('cmdk-q'); q.value = 'activity'; q.dispatchEvent(new Event('input')); return 1; })()")
        time.sleep(0.3)
        self.assertNotIn("Show Activity", b.js("document.getElementById('cmdk-list').textContent"))
        b.key("Escape")

    def on(self):
        return self.b.js("document.documentElement.hasAttribute('data-simple')")

    def test_needs_you_edge_stays_project_tag_hidden(self):
        """The PM's two Simple view decisions (docs/design/direction.md)."""
        b = self.b
        edge = ("(() => { const c = document.querySelector('#board .card.you');"
                " return c && [getComputedStyle(c).borderLeftWidth, getComputedStyle(c).borderLeftColor,"
                " getComputedStyle(document.documentElement).getPropertyValue('--you')]; })()")
        w, color, _ = b.wait(edge)
        self.assertEqual(w, "3px")
        b.js("import('/simple-view.js').then(m => m.setSimpleView(false, true))")
        b.wait("!document.documentElement.hasAttribute('data-simple')")
        self.assertEqual(b.js(edge)[1], color)  # the same purple as with Simple view off
        b.js("(() => { const s = document.getElementById('project'); s.value = ''; s.dispatchEvent(new Event('change')); return 1; })()")
        b.wait("!!document.querySelector('#board .card .proj')")
        self.assertTrue(self.shown("#board .card .proj"))
        b.js("import('/simple-view.js').then(m => m.setSimpleView(true, true))")
        b.wait("document.documentElement.hasAttribute('data-simple')")
        self.assertFalse(b.js("[...document.querySelectorAll('#board .card .proj')].some(n => n.getClientRects().length)"))


if __name__ == "__main__":
    unittest.main()
