"""From 641 px the search row's Label filter looks like the header's
comboboxes (label-filter-is-a-native-select-at-1024-and-1440).

At 1024 and 1440 px the Label filter (#filter-label, a native select) drew
the browser's arrow beside the Project, Squad and Sprint comboboxes.
css/886-label-picker-wide.css gives it their height, border, radius,
padding, text and chevron, as css/885-phone-label-picker.css does on a
phone, and leaves it a native select. Checked at 1024 and 1440 px, light
and dark, against the Sprint combobox; and with the stylesheet taken out,
the header row, the search row and every item in them keep their rows and
heights at the widths around the header's and the search row's
breakpoints, and the select is no wider.

The static checks always run; the Chrome checks need PM_BROWSER_TESTS=1
(and Chrome) and run on the demo story (scripts/demo_story.py, project
``bookings``, which has labels); PM_SHOTS_DIR=<dir> keeps their
screenshots (the whole page and the header at twice the size, with the
stylesheet out: "-before", and in: "-after")."""
import base64
import os
import re
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_nits_from_demo_shots import Browser

NAME = "886-label-picker-wide.css"
CSS = "css/" + NAME
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir)

# Turn this task's stylesheet off (true when found), or back on.
SHEET = """(on => { let found = false;
  for (const l of document.querySelectorAll('link[rel="stylesheet"]'))
    if (l.href.endsWith('/%s')) { l.disabled = !on; found = true; }
  return found; })(%%s)""" % NAME

# The Label select and the Sprint combobox: boxes, look and chevrons.
PICK = """(() => {
  const r = n => { const b = n.getBoundingClientRect(); return {l: b.left, r: b.right, t: b.top, b: b.bottom, w: b.width, h: b.height}; };
  const look = n => { const s = getComputedStyle(n);
    return {radius: s.borderRadius, border: s.borderTopColor, bw: s.borderTopWidth, bs: s.borderTopStyle,
            bg: s.backgroundColor, color: s.color, size: s.fontSize, family: s.fontFamily, weight: s.fontWeight,
            line: s.lineHeight, padL: s.paddingLeft, padR: s.paddingRight, padT: s.paddingTop, padB: s.paddingBottom}; };
  const wrap = document.getElementById('filter-label-wrap'), sel = document.getElementById('filter-label');
  const sp = document.querySelector('#sprint-wrap .combo-input'), chev = document.querySelector('#sprint-wrap .combo-chev');
  const a = getComputedStyle(wrap, '::after'), cs = getComputedStyle(chev);
  // Where the ::after is drawn: absolutely placed in the wrap, whose end is the select's.
  const wr = wrap.getBoundingClientRect(), aw = parseFloat(a.width), ah = parseFloat(a.height);
  const top = wr.top + parseFloat(a.top) + parseFloat(a.marginTop);
  const right = wr.right - parseFloat(a.right) - parseFloat(a.marginRight);
  return { shown: !!wrap.getClientRects().length && !!sp && !!sp.getClientRects().length,
           tag: sel.tagName, role: sel.getAttribute('role'), appearance: getComputedStyle(sel).appearance,
           label: r(sel), sprint: r(sp), wrap: r(wrap), labelLook: look(sel), sprintLook: look(sp),
           after: {content: a.content, w: a.width, h: a.height, bg: a.backgroundColor, end: a.marginInlineEnd,
                   pos: a.position, events: a.pointerEvents, mask: a.maskImage || a.webkitMaskImage,
                   box: {l: right - aw, r: right, t: top, b: top + ah}},
           chev: {w: cs.width, h: cs.height, stroke: cs.stroke, end: cs.marginInlineEnd, box: r(chev)},
           overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth }; })()"""

# The header row and the search row: their boxes, the steps nav-room.js
# took, and every shown item's top and height (its row).
ROWS = """(() => {
  const r = n => { const b = n.getBoundingClientRect(); return [b.top, b.height].map(v => Math.round(v * 10) / 10); };
  const bar = document.querySelector('header.top .bar'), row = document.getElementById('filter-row');
  const items = p => { const o = {}; [...p.children].forEach((n, i) => {
    if (n.getClientRects().length) o[(n.id || n.className || n.tagName) + '#' + i] = r(n); }); return o; };
  const sel = document.getElementById('filter-label').getBoundingClientRect();
  return { header: r(document.querySelector('header.top')), bar: r(bar), row: r(row),
           room: bar.getAttribute('data-room') || '', barItems: items(bar), rowItems: items(row),
           selW: sel.width, selH: sel.height, filtersOpen: document.querySelector('header.top').classList.contains('filters-open'),
           overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth }; })()"""

# Widths around the header's and the search row's breakpoints.
WIDTHS = (641, 700, 767, 768, 839, 840, 899, 900, 1023, 1024, 1279, 1280, 1439, 1440, 1599, 1600)


def _body():
    return re.sub(r"/\*.*?\*/", "", board_files.read(CSS), flags=re.S)


class TestLabelPickerWideStatic(unittest.TestCase):
    def test_served_after_what_it_follows(self):
        self.assertIn("/" + CSS, board_files.board_assets.stylesheets())
        names = sorted(os.listdir(os.path.join(ROOT, "pmtool", "static", "css")))
        for other in ("010-header.css", "030-filter.css", "450-sprint-combobox.css", "610-board-fixes-s12.css",
                      "620-leftovers-s13.css", "660-simple-view.css", "885-phone-label-picker.css"):
            self.assertLess(names.index(other), names.index(NAME), other)

    def test_wide_only_and_tokens(self):
        body = _body()
        self.assertTrue(body.strip().startswith("@media (min-width: 641px) {"), body[:80])
        self.assertEqual(body.count("@media"), 1)
        self.assertIn("appearance: none", body)
        self.assertIn('url("/css/icons/chevron-down.svg")', body)
        self.assertIn("pointer-events: none", body)
        self.assertNotRegex(body, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|\d+px\s*;\s*border-radius")
        # It never sets a width: the caps in 610, 620 and 660 stay in charge.
        rule = re.search(r"#filter-label\s*\{([^}]*)\}", body).group(1)
        self.assertNotRegex(rule, r"(?<![-\w])(min-|max-)?width\s*:")

    def test_still_a_native_select(self):
        page = board_files.served("index.html")
        self.assertIn('<select id="filter-label">', page)

    def test_direction_names_it(self):
        with open(os.path.join(ROOT, "docs", "design", "direction.md"), encoding="utf-8") as f:
            doc = re.sub(r"\s+", " ", f.read())
        self.assertIn("css/886-label-picker-wide.css", doc)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestLabelPickerWideInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls)

    def load(self, w, scheme):
        b = self.b
        b.size(w, 900, scheme=scheme)
        b.go("/")
        b.wait("!!document.querySelector('#filter-label-wrap:not([hidden])')", 10)
        b.wait("!!document.querySelector('#sprint-wrap .combo-input')", 10)
        time.sleep(0.3)

    def settle(self):
        # Two frames: layout and nav-room.js's resize steps have run.
        self.b.js("window.__lpw = 0, requestAnimationFrame(() => requestAnimationFrame(() => { window.__lpw = 1; })), 1")
        self.b.wait("window.__lpw === 1", 5)
        time.sleep(0.15)

    def sheet(self, on):
        self.assertTrue(self.b.js(SHEET % ("true" if on else "false")))
        self.settle()

    def shots(self, name):
        out = os.environ.get("PM_SHOTS_DIR")
        if not out:
            return
        self.b.shot(name)
        h = self.b.js("Math.ceil(document.querySelector('header.top').getBoundingClientRect().bottom)")
        w = self.b.js("innerWidth")
        data = self.b.cdp.call("Page.captureScreenshot", format="png",
                               clip={"x": 0, "y": 0, "width": w, "height": h, "scale": 2})["data"]
        with open(os.path.join(out, name + "-header.png"), "wb") as f:
            f.write(base64.b64decode(data))

    def test_matches_the_sprint_combobox(self):
        b = self.b
        for w in (1024, 1440):
            for scheme in ("light", "dark"):
                key = "%d %s" % (w, scheme)
                self.load(w, scheme)
                self.sheet(False)
                old = b.js(PICK)
                self.assertNotEqual(old["appearance"], "none", key)    # the browser's arrow, before
                self.shots("label-wide-%d-%s-before" % (w, scheme))
                self.sheet(True)
                got = b.js(PICK)
                self.shots("label-wide-%d-%s-after" % (w, scheme))
                self.assertTrue(got["shown"], key)
                self.assertFalse(got["overflowX"], key)
                # Still the native select, without the browser's arrow.
                self.assertEqual((got["tag"], got["role"], got["appearance"]), ("SELECT", None, "none"), key)
                lab, sp = got["label"], got["sprint"]
                # Same height, border, radius, padding and text.
                self.assertAlmostEqual(lab["h"], sp["h"], delta=0.5, msg=key)
                self.assertEqual(got["labelLook"], got["sprintLook"], key)
                # No wider than it was (the row fits as before).
                self.assertLessEqual(lab["w"], old["label"]["w"] + 0.5, key)
                # The combobox's chevron: size, colour, inset; centred on its box.
                a, c = got["after"], got["chev"]
                self.assertEqual((a["w"], a["h"], a["end"]), (c["w"], c["h"], c["end"]), key)
                self.assertEqual(a["bg"], c["stroke"], key)
                self.assertEqual((a["pos"], a["events"]), ("absolute", "none"), key)
                self.assertIn("chevron-down.svg", a["mask"], key)
                ab, cb = a["box"], c["box"]
                self.assertAlmostEqual(lab["r"] - ab["r"], sp["r"] - cb["r"], delta=0.5, msg=key)
                self.assertAlmostEqual((ab["t"] + ab["b"]) / 2 - lab["t"], (cb["t"] + cb["b"]) / 2 - sp["t"],
                                       delta=0.5, msg=key)
                self.assertAlmostEqual(got["wrap"]["r"], lab["r"], delta=0.5, msg=key)
                # A long label ends before the chevron: the end padding clears it.
                self.assertGreaterEqual(float(got["labelLook"]["padR"][:-2]), lab["r"] - ab["l"] - 0.5, key)

    def test_focus_ring_and_keys(self):
        b = self.b
        for w in (1024, 1440):
            for scheme in ("light", "dark"):
                key = "%d %s" % (w, scheme)
                self.load(w, scheme)
                # Tab in from the control before it, with real key events.
                b.js("(() => { const c = [...document.querySelectorAll('#filter-row .chip')]; c[c.length - 1].focus(); return 1; })()")
                b.key("Tab")
                b.wait("document.activeElement && document.activeElement.id === 'filter-label'", 5)
                ring = b.js("(() => { const s = getComputedStyle(document.getElementById('filter-label'));"
                            " return [document.getElementById('filter-label').matches(':focus-visible'),"
                            " s.outlineStyle, parseFloat(s.outlineWidth)]; })()")
                self.assertTrue(ring[0], key)
                self.assertNotEqual(ring[1], "none", key)
                self.assertGreater(ring[2], 0, key)
                self.shots("label-wide-%d-%s-focus" % (w, scheme))
                b.key("Tab", shift=True)
                b.wait("document.activeElement && document.activeElement.classList.contains('chip')", 5)

    def test_rows_and_breakpoints_unchanged(self):
        b = self.b
        for scheme in ("light", "dark"):
            self.load(1440, scheme)
            # A long label picked: the select at its widest (its cap).
            for pick in (False, True):
                if pick:
                    b.js("(() => { const s = document.getElementById('filter-label');"
                         " const o = [...s.options].slice(1).sort((x, y) => y.text.length - x.text.length)[0];"
                         " s.value = o.value; s.dispatchEvent(new Event('change', {bubbles: true})); return 1; })()")
                    b.wait("document.getElementById('filter-label').value !== ''", 5)
                for w in WIDTHS:
                    key = "%s %d picked=%s" % (scheme, w, pick)
                    b.size(w, 900, scheme=scheme)
                    self.settle()
                    got = b.js(ROWS)
                    self.sheet(False)
                    old = b.js(ROWS)
                    self.sheet(True)
                    self.assertFalse(got["overflowX"], key)
                    self.assertLessEqual(got["selW"], old["selW"] + 0.5, key)
                    self.assertAlmostEqual(got["selH"], old["selH"], delta=0.5, msg=key)
                    for k in ("header", "bar", "row", "room", "barItems", "filtersOpen"):
                        self.assertEqual(got[k], old[k], "%s %s" % (key, k))
                    self.assertEqual(got["rowItems"], old["rowItems"], key)
            b.js("(() => { const s = document.getElementById('filter-label'); s.value = '';"
                 " s.dispatchEvent(new Event('change', {bubbles: true})); return 1; })()")


if __name__ == "__main__":
    unittest.main()
