"""The sticky header keeps to its share of the screen (header-pin.js,
css/850-header-pin.css; qa-bug-phone-filters-taller-than-screen).

On a phone the open Filters disclosure (page links, plugin pages, pickers,
Show closed, the mode switch and the search row) made the sticky header
1,124 px tall on an 844 px screen: nothing under it could be reached. The
rule: the header sticks only while it is at most PIN_SHARE of the visible
screen; taller (Filters open, the on-screen keyboard up, a landscape
phone), it scrolls away with the page like any other block.

The invariant, at every phone and tablet size and in every header state,
light and dark: a sticky header is at most PIN_SHARE of the visual
viewport; the first lane can be scrolled into view with at least
LANE_ROOM px of it showing; every control of the open disclosure can be
scrolled to and is the element under its own centre; no horizontal
overflow. Static checks always run; the Chrome sweep needs
PM_BROWSER_TESTS=1 (and Chrome)."""
import base64
import os
import re
import shutil
import tempfile
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER, KEYS, Browser as _Browser

read = board_files.read
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PIN_SHARE = 0.4        # header-pin.js SHARE
LANE_ROOM = 120        # a lane's min-height (040-board.css)

# (width, height, mobile viewport, touch, the visible height with the
# on-screen keyboard up): a phone's keyboard takes about 40 % of a portrait
# screen and over half of a landscape one; a tablet's about a third.
SIZES = ((360, 640, True, True, 360),
         (390, 844, True, True, 508),
         (844, 390, True, True, 180),
         (768, 1024, False, True, 700))
STATES = ("closed", "open", "open-many", "search")

# More of everything the disclosure holds: four more plugin page rows,
# Show closed, the label filter, a notice, three-digit counts.
MANY = """(() => {
  const bar = document.querySelector('header.top .bar'), row = bar.querySelector('.plugin-nav-row');
  if (row && !document.querySelector('.plugin-nav-row[data-qa-extra]')) {
    ['Reports', 'Releases', 'Incidents', 'Budgets'].forEach(t => { const c = row.cloneNode(true);
      c.dataset.qaExtra = '1'; c.setAttribute('href', '#'); c.lastChild.textContent = t; row.after(c); });
  }
  const c = document.getElementById('closed-wrap'); if (c) c.hidden = false;
  const l = document.getElementById('filter-label-wrap'); if (l) l.hidden = false;
  const n = document.getElementById('notice'); n.hidden = false;
  document.getElementById('notice-text').textContent = 'Could not reach the board server; retrying.';
  document.querySelectorAll('#needs .count, #inbox-open .count').forEach(x => { x.textContent = '999'; x.hidden = false; });
  return true; })()"""

MEASURE = """(() => {
  const hd = document.querySelector('header.top'), cs = getComputedStyle(hd);
  const vv = window.visualViewport, vh = Math.min(innerHeight, vv ? vv.height : innerHeight);
  const r = hd.getBoundingClientRect(), d = document.documentElement;
  return {h: Math.round(r.height), vh: Math.round(vh), pinned: cs.position === 'sticky' || cs.position === 'fixed',
          overflowX: d.scrollWidth > d.clientWidth,
          open: (document.getElementById('filters-toggle') || {getAttribute: () => null}).getAttribute('aria-expanded') === 'true'};
})()"""

# Scroll the first lane in view to the top of the visible screen (as a
# finger would, as far as the page goes) and measure how much of it shows
# below whatever of the header is still on the screen.
LANE = """(() => {
  const lane = [...document.querySelectorAll('#board > .lane')].find(l => { const r = l.getBoundingClientRect();
    return r.width > 0 && r.left > -2 && r.left < innerWidth; });
  if (!lane) return {lane: false};
  const hd = document.querySelector('header.top');
  const y = scrollY + lane.getBoundingClientRect().top - (getComputedStyle(hd).position === 'sticky' ? hd.offsetHeight : 0) - 8;
  window.scrollTo(0, Math.max(0, y));
  const vv = window.visualViewport, vh = Math.min(innerHeight, vv ? vv.height : innerHeight);
  const lr = lane.getBoundingClientRect(), hr = hd.getBoundingClientRect();
  const covered = Math.max(0, Math.min(hr.bottom, vh));
  const shown = Math.min(lr.bottom, vh) - Math.max(lr.top, covered);
  const h2 = lane.querySelector('h2').getBoundingClientRect();
  const at = document.elementFromPoint(h2.left + h2.width / 2, h2.top + h2.height / 2);
  return {lane: true, shown: Math.round(shown), height: Math.round(lr.height), head: !!at && lane.contains(at)};
})()"""

# Every control of the header that shows: scrolled to (as the browser does
# for a tap target or a focused control), is it the element under its
# centre? Returns the ones that are not.
REACH = """(() => {
  const bad = [];
  // Visually hidden (an sr-only box, the phone's clipped title): not a target.
  const hiddenBox = n => { for (let p = n; p && p !== document.body; p = p.parentElement)
    if (p.getBoundingClientRect().width <= 1) return true; return false; };
  const ctl = [...document.querySelectorAll('header.top :is(button, a[href], select, input)')]
    .filter(n => n.getClientRects().length && n.getBoundingClientRect().width > 2 && getComputedStyle(n).visibility !== 'hidden'
                 && !hiddenBox(n));
  for (const n of ctl) {
    n.scrollIntoView({block: 'nearest'});
    const vv = window.visualViewport, vh = Math.min(innerHeight, vv ? vv.height : innerHeight);
    const r = n.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
    const at = y >= 0 && y < vh ? document.elementFromPoint(x, y) : null;
    if (!at || !(at === n || n.contains(at) || (n.labels && [...n.labels].some(l => l.contains(at)))))
      bad.push((n.id || n.className || n.tagName) + ' at ' + Math.round(y));
  }
  window.scrollTo(0, 0);
  return bad;
})()"""


class Browser(_Browser):
    """A phone or tablet: mobile viewport and touch."""

    def size(self, w, h, mobile=False, touch=False):
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=touch, maxTouchPoints=5 if touch else 1)

    def tap(self, selector):
        self.js("document.querySelector(%r).scrollIntoView({block: 'nearest'}), 1" % selector)
        x, y = self.center(selector)
        self.click(x, y)
        time.sleep(0.3)


def make_browser(case_cls):
    """A demo board with the example Hello plugin (a page row in Filters),
    the Knowledge base, squads, labels, owners and saved views."""
    from unittest import mock
    from pmtool.plugins import kernel as kernel_mod
    home = tempfile.mkdtemp()
    case_cls.addClassCleanup(shutil.rmtree, home, True)
    env = {k: v for k, v in os.environ.items() if k != "PM_NO_PLUGINS"}
    env["PM_HOME"] = home
    patch = mock.patch.dict(os.environ, env, clear=True)
    patch.start()
    case_cls.addClassCleanup(patch.stop)
    kernel_mod.reset()
    case_cls.addClassCleanup(kernel_mod.reset)
    root = os.path.join(home, "plugins", "hello")
    shutil.copytree(os.path.join(ROOT, "examples", "plugins", "hello"), root,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    def prepare(conn):
        from pmtool import squads, views
        from pmtool.plugins import manifest as manifest_mod, state as state_mod
        os.environ["PM_DB"] = conn.execute("PRAGMA database_list").fetchone()[2]
        state_mod.enable(conn, manifest_mod.load(root, "user"))
        squads.add_squad(conn, "demo", "payments-and-billing", goal="g")
        for name, d in (("Mine", {"owner": ["you"]}), ("Urgent", {"pri": ["P0"]}),
                        ("Front end", {"labels": ["ux"]}), ("Workers", {"owner": ["worker"]})):
            views.add_view(conn, "demo", name, d)
    return Browser(case_cls, n_tasks=24, prepare=prepare)


def enter(b, size, state, scheme="light"):
    """Open the board at ``size`` in ``state``; returns MEASURE."""
    w, h, mobile, touch, kb = size
    b.size(w, h, mobile, touch)
    b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])
    b.open("/?project=demo")
    b.wait("!!document.querySelector('#board > .lane')", 10)
    b.wait("!!document.querySelector('.plugin-nav-row, a.plugin-nav')", 10)
    b.js("window.scrollTo(0, 0)")
    if state in ("open", "open-many") or (state == "search" and w <= 640):
        if b.js("!document.getElementById('filters-toggle').hidden"):
            b.tap("#filters-toggle")
    if state == "open-many":
        b.js(MANY)
    if state == "search":
        b.tap("#filter-q")
        # The on-screen keyboard: the visible screen gets shorter.
        b.size(w, kb, mobile, touch)
        b.js("document.getElementById('filter-q').scrollIntoView({block: 'nearest'}), 1")
    time.sleep(0.35)
    return b.js(MEASURE)


def shot(b, path):
    data = b.cdp.call("Page.captureScreenshot", format="png")["data"]
    with open(path, "wb") as f:
        f.write(base64.b64decode(data))


class TestHeaderPinStatic(unittest.TestCase):
    def test_served(self):
        self.assertIn("/css/850-header-pin.css", board_files.board_assets.stylesheets())
        self.assertIn("header-pin", board_files.features())

    def test_share_is_the_tests(self):
        js = read("header-pin.js")
        self.assertIn("export var SHARE = %s;" % PIN_SHARE, js)
        # Against the visible screen (the keyboard shrinks it), not the window.
        self.assertIn("window.visualViewport", js)

    def test_unpinned_header_scrolls_away(self):
        css = re.sub(r"/\*.*?\*/", "", read("css/850-header-pin.css"), flags=re.S)
        self.assertIn("header.top.is-unpinned { position: relative; }", css)
        # Nothing under it reserves room for a header that no longer sticks.
        self.assertRegex(css, r"body:has\(> header\.top\.is-unpinned\) \{ --top-h: 0px; \}")

    def test_escape_closes_filters(self):
        js = read("header-pin.js")
        self.assertIn('e.key !== "Escape"', js)
        self.assertIn("toggle.focus()", js)

    def test_direction_states_the_rule(self):
        doc = read_doc("docs/design/direction.md")
        self.assertIn("40 % of the visible screen", doc)
        self.assertIn("header-pin.js", doc)


def read_doc(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestHeaderPinInChrome(unittest.TestCase):
    """The invariant at every phone and tablet size, every header state,
    light and dark."""

    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.b = make_browser(cls)

    def test_header_never_takes_the_screen(self):
        bad = {}
        for size in SIZES:
            for state in STATES:
                for scheme in ("light", "dark"):
                    key = "%dx%d %s %s" % (size[0], size[1], state, scheme)
                    m = enter(self.b, size, state, scheme)
                    probs = []
                    if m["pinned"] and m["h"] > PIN_SHARE * m["vh"] + 0.5:
                        probs.append("sticky and %d of %d px" % (m["h"], m["vh"]))
                    if m["overflowX"]:
                        probs.append("horizontal overflow")
                    if state != "search":
                        unreached = self.b.js(REACH)
                        if unreached:
                            probs.append("out of reach: %r" % unreached)
                    lane = self.b.js(LANE)
                    if not lane["lane"] or lane["shown"] < min(LANE_ROOM, lane["height"]) or not lane["head"]:
                        probs.append("first lane: %r" % lane)
                    if probs:
                        bad[key] = [m] + probs
        self.assertEqual(bad, {}, "\n".join("%s: %r" % kv for kv in bad.items()))

    def test_escape_closes_and_focus_returns(self):
        b = self.b
        enter(b, SIZES[1], "open")
        b.js("document.getElementById('filter-q').focus(), 1")
        b.key("Escape")
        time.sleep(0.2)
        self.assertEqual(b.js("document.getElementById('filters-toggle').getAttribute('aria-expanded')"), "false")
        self.assertEqual(b.js("document.activeElement.id"), "filters-toggle")
        # Closed again, the header sticks.
        self.assertTrue(b.js("getComputedStyle(document.querySelector('header.top')).position === 'sticky'"))
        # Escape with Filters closed leaves focus alone.
        b.js("document.getElementById('needs').focus(), 1")
        b.key("Escape")
        self.assertEqual(b.js("document.activeElement.id"), "needs")

    def test_simple_view_reached_by_a_tap(self):
        # The QA case: at 390 px, open Filters and tap Simple view.
        b = self.b
        for scheme in ("light", "dark"):
            enter(b, SIZES[1], "open", scheme)
            b.tap("#simple-toggle")
            b.wait("document.documentElement.hasAttribute('data-simple')")
            b.js("document.getElementById('simple-toggle').click(), 1")
            b.wait("!document.documentElement.hasAttribute('data-simple')")


assert "Escape" in KEYS
