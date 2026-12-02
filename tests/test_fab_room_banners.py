"""On a phone the floating Ask the PM button never covers a banner, and the
Label filter looks like the other pickers (phone-ask-button-covers-advice-card).

1. The button stepped aside only for the Needs you strip (fab-room.js). With
   Filters open, the PM's advice card ("2 of 3 worker slots free, 3 tasks
   ready...") sat at the bottom of the screen and the button covered the end
   of its first line. The rule (docs/design/direction.md, Phone) now covers
   every banner: main .wrap's visible children before the lanes
   (fab-room.js banners()). At 360 and 390 px, light and dark, with Filters
   closed and open, at every scroll position from the top to the bottom of
   the page: the button is aside exactly when a banner reaches into its
   band (the bottom 72 px), so while it shows no banner is under it.
2. In the phone Filters panel the Label filter, a native select, was
   narrower than the Project, Squad and Sprint comboboxes and drew the
   browser's arrow. css/885-phone-label-picker.css gives it their width,
   height (44 px on touch, 40 px with a mouse), look, name over it and
   chevron. At 1024 and 1440 px the header and the board measure the same
   with that stylesheet taken out (the wide look is
   css/886-label-picker-wide.css's, which stays on here; it is checked by
   tests/test_label_picker_wide.py).

The static checks always run; the Chrome checks need PM_BROWSER_TESTS=1
(and Chrome) and run on the demo story (scripts/demo_story.py, project
``bookings``, which has the advice card); PM_SHOTS_DIR=<dir> keeps their
screenshots."""
import os
import re
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_nits_from_demo_shots import Browser

CSS = "css/885-phone-label-picker.css"
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir)

# The button, the banners and whether one reaches into the button's band.
STATE = """(() => {
  const f = document.getElementById('new-task-fab'), fr = f.getBoundingClientRect(), h = innerHeight;
  const under = document.elementFromPoint(fr.left + fr.width / 2, fr.top + fr.height / 2);
  const banners = []; let n = document.querySelector('main > .wrap > .board-layout');
  while (n && (n = n.previousElementSibling)) if (n.getClientRects().length) banners.push(n);
  const box = n => { const r = n.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
  const over = n => { const r = n.getBoundingClientRect();
    return r.left < fr.right && r.right > fr.left && r.top < fr.bottom && r.bottom > fr.top; };
  return { y: Math.round(scrollY), max: document.documentElement.scrollHeight - h,
           aside: f.classList.contains('is-aside'), seen: getComputedStyle(f).visibility === 'visible',
           onTop: !!under && f.contains(under), fab: box(f),
           banners: banners.map(n => n.id || n.className),
           inBand: banners.filter(n => { const r = n.getBoundingClientRect(); return r.top < h && r.bottom > h - 72; })
                          .map(n => n.id || n.className),
           under: banners.filter(over).map(n => n.id || n.className),
           overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth }; })()"""

# Scroll, then wait two frames: the scroll's queued placeFab() has run.
SCROLL = ("(y => { window.__fabTick = 0; window.scrollTo(0, y);"
          " requestAnimationFrame(() => requestAnimationFrame(() => { window.__fabTick = 1; })); return 1; })(%d)")

# The Label select and the Sprint combobox, their names and chevrons.
PICK = """(() => {
  const r = n => { const b = n.getBoundingClientRect(); return {l: b.left, r: b.right, t: b.top, b: b.bottom, h: b.height}; };
  const look = (n, pseudo) => { const s = getComputedStyle(n, pseudo);
    return {radius: s.borderRadius, border: s.borderTopColor, bw: s.borderTopWidth, bg: s.backgroundColor,
            color: s.color, size: s.fontSize, family: s.fontFamily, weight: s.fontWeight,
            padL: s.paddingLeft, padR: s.paddingRight}; };
  const wrap = document.getElementById('filter-label-wrap'), sel = document.getElementById('filter-label');
  const sp = document.querySelector('#sprint-wrap .combo-input'), spName = document.querySelector('#sprint-wrap .filter-name');
  const name = wrap.querySelector('.filter-name'), chev = document.querySelector('#sprint-wrap .combo-chev');
  const after = getComputedStyle(wrap, '::after'), cs = getComputedStyle(chev);
  return { shown: !!wrap.getClientRects().length, label: r(sel), sprint: r(sp), labelLook: look(sel), sprintLook: look(sp),
           appearance: getComputedStyle(sel).appearance,
           name: r(name), spName: r(spName), nameLook: look(name), spNameLook: look(spName),
           after: {content: after.content, w: after.width, h: after.height, bg: after.backgroundColor,
                   end: after.marginInlineEnd, mask: after.maskImage || after.webkitMaskImage},
           chev: {w: cs.width, h: cs.height, stroke: cs.stroke, end: cs.marginInlineEnd},
           overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth }; })()"""

# Boxes the wide header and board are made of: compared with the stylesheet out.
WIDE = """(() => {
  const r = sel => { const n = document.querySelector(sel); if (!n || !n.getClientRects().length) return null;
    const b = n.getBoundingClientRect(); return [b.left, b.top, b.width, b.height].map(v => Math.round(v * 10) / 10); };
  const f = document.getElementById('new-task-fab');
  return { sel: r('#filter-label'), wrap: r('#filter-label-wrap'), name: r('#filter-label-wrap .filter-name'),
           row: r('#filter-row'), header: r('header.top'), sprint: r('#sprint-strip'), needs: r('#needs-strip'),
           idle: r('#idle-slots'), lanes: r('.board-layout'),
           look: ['appearance', 'paddingRight', 'color', 'fontSize', 'display'].map(k => getComputedStyle(document.getElementById('filter-label'))[k])
             .concat([getComputedStyle(document.getElementById('filter-label-wrap'), '::after').content]),
           fab: [getComputedStyle(f).display, f.classList.contains('is-aside')] }; })()"""

# Turn this task's stylesheet off (true when found), or back on.
SHEET = """(on => { let found = false;
  for (const l of document.querySelectorAll('link[rel="stylesheet"]'))
    if (l.href.endsWith('/885-phone-label-picker.css')) { l.disabled = !on; found = true; }
  return found; })(%s)"""


class TestFabRoomBannersStatic(unittest.TestCase):
    def test_rule_covers_every_banner(self):
        js = board_files.read("fab-room.js")
        self.assertIn("export function banners()", js)
        self.assertIn('document.querySelector("main > .wrap > .board-layout")', js)
        self.assertIn("previousElementSibling", js)
        self.assertIn("aside = banners().some(", js)
        self.assertIn("document.activeElement !== fab", js)
        # The banners are main .wrap's rows before the lanes.
        page = board_files.served("index.html")
        main = page[page.index("<main>"):]
        for row in ('id="sprint-strip"', 'id="needs-strip"', 'id="goal"', 'id="crumb"'):
            self.assertLess(main.index(row), main.index('class="board-layout"'), row)

    def test_direction_names_the_rule(self):
        with open(os.path.join(ROOT, "docs", "design", "direction.md"), encoding="utf-8") as f:
            doc = re.sub(r"\s+", " ", f.read())
        self.assertIn("It never covers a banner", doc)
        self.assertIn("`main .wrap`'s visible children before `.board-layout`", doc)
        self.assertIn("tests/test_fab_room_banners.py", doc)
        self.assertIn("css/885-phone-label-picker.css", doc)

    def test_label_stylesheet(self):
        css = board_files.read(CSS)
        body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        self.assertTrue(body.strip().startswith("@media (max-width: 640px) {"), body[:80])
        self.assertEqual(body.count("@media"), 1)
        self.assertIn("#filter-label-wrap:not([hidden])", body)    # hidden still hides it
        self.assertIn("appearance: none", body)
        self.assertIn('url("/css/icons/chevron-down.svg")', body)
        self.assertNotRegex(body, r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "pmtool", "static", "css", "icons", "chevron-down.svg")))
        names = sorted(os.listdir(os.path.join(ROOT, "pmtool", "static", "css")))
        for other in ("090-phone.css", "450-sprint-combobox.css", "880-phone-filters.css", "884-phone-pickers-touch.css"):
            self.assertLess(names.index(other), names.index("885-phone-label-picker.css"), other)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestFabRoomBannersInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls)

    def phone(self, w, scheme, touch=True):
        b = self.b
        b.size(w, 844, mobile=True, touch=touch, scheme=scheme)
        b.go("/")
        b.wait("!!document.querySelector('.needs-row')", 10)
        b.wait("!!document.querySelector('#idle-slots:not([hidden])')", 10)

    def filters(self, want):
        b = self.b
        if b.js("document.querySelector('header.top').classList.contains('filters-open')") != want:
            b.js("document.getElementById('filters-toggle').click(), 1")
        b.wait("document.querySelector('header.top').classList.contains('filters-open') === %s"
               % ("true" if want else "false"), 5)
        time.sleep(0.4)

    def at(self, y):
        self.b.js(SCROLL % y)
        self.b.wait("window.__fabTick === 1", 5)
        return self.b.js(STATE)

    def sweep(self, key):
        got = self.at(0)
        y, seen = 0, set()
        while True:
            k = "%s y=%d" % (key, got["y"])
            self.assertFalse(got["overflowX"], k)
            # The rule, exactly: aside while a banner is in the band.
            self.assertEqual(got["aside"], bool(got["inBand"]), "%s: %r" % (k, got))
            if not got["aside"]:
                self.assertEqual(got["under"], [], "%s: the button is over a banner: %r" % (k, got))
                self.assertTrue(got["onTop"], "%s: %r" % (k, got))
            seen.add(got["aside"])
            if got["y"] >= got["max"]:
                break
            y += 37
            got = self.at(y)
        return seen

    def test_never_over_a_banner(self):
        b = self.b
        for w in (360, 390):
            for scheme in ("light", "dark"):
                key = "%d %s" % (w, scheme)
                self.phone(w, scheme)
                # Filters closed, at the top: the banners end above the band.
                self.filters(False)
                got = self.at(0)
                self.assertEqual(got["inBand"], [], key)
                self.assertTrue(got["seen"] and got["onTop"] and not got["aside"], "%s: %r" % (key, got))
                self.assertIn("idle-slots", got["banners"], key)
                self.sweep(key + " closed")
                # Filters open, at the top (the reported case): the advice
                # card is at the foot of the screen, and the button gives way.
                self.filters(True)
                got = self.at(0)
                self.assertIn("idle-slots", got["inBand"], "%s: %r" % (key, got))
                self.assertTrue(got["aside"], "%s: %r" % (key, got))
                time.sleep(0.4)
                self.assertFalse(self.b.js(STATE)["seen"], key)
                b.shot("fab-banners-open-top-%d-%s" % (w, scheme))
                self.assertEqual(self.sweep(key + " open"), {True, False}, key)
                # At the bottom, over the lanes, it is back.
                got = self.b.js(STATE)
                time.sleep(0.4)
                self.assertTrue(self.b.js(STATE)["seen"] and not got["aside"], "%s: %r" % (key, got))
                b.shot("fab-banners-open-bottom-%d-%s" % (w, scheme))
                self.filters(False)

    def test_label_filter_matches_the_pickers(self):
        b = self.b
        cases = [(w, s, True) for w in (360, 390) for s in ("light", "dark")] + [(390, "light", False)]
        for w, scheme, touch in cases:
            key = "%d %s touch=%s" % (w, scheme, touch)
            self.phone(w, scheme, touch)
            self.filters(True)
            b.js("document.getElementById('filter-label').scrollIntoView({block: 'center'}), 1")
            time.sleep(0.2)
            got = b.js(PICK)
            self.assertTrue(got["shown"], key)
            self.assertFalse(got["overflowX"], key)
            lab, sp = got["label"], got["sprint"]
            # The whole row, as Sprint: the panel's edges.
            self.assertAlmostEqual(lab["l"], sp["l"], delta=0.5, msg=key)
            self.assertAlmostEqual(lab["r"], sp["r"], delta=0.5, msg=key)
            self.assertAlmostEqual(lab["l"], 16, delta=0.5, msg=key)
            self.assertAlmostEqual(lab["r"], w - 16, delta=0.5, msg=key)
            self.assertAlmostEqual(lab["h"], sp["h"], delta=0.5, msg=key)
            self.assertAlmostEqual(lab["h"], 44 if touch else 40, delta=0.5, msg=key)
            self.assertEqual(got["labelLook"], got["sprintLook"], key)
            self.assertEqual(got["appearance"], "none", key)
            # Its name over it, as the pickers' names.
            self.assertEqual(got["nameLook"], got["spNameLook"], key)
            self.assertAlmostEqual(got["name"]["l"], lab["l"], delta=0.5, msg=key)
            self.assertAlmostEqual(lab["t"] - got["name"]["b"], sp["t"] - got["spName"]["b"], delta=0.5, msg=key)
            # The combobox's chevron, not the browser's arrow.
            a, c = got["after"], got["chev"]
            self.assertEqual((a["w"], a["h"], a["end"]), (c["w"], c["h"], c["end"]), key)
            self.assertEqual(a["bg"], c["stroke"], key)
            self.assertIn("chevron-down.svg", a["mask"], key)
            b.shot("label-picker-%d-%s%s" % (w, scheme, "" if touch else "-mouse"))
            self.assertTrue(b.js(SHEET % "false"), key)
            old = b.js(PICK)
            b.js(SHEET % "true")
            self.assertLess(old["label"]["r"] - old["label"]["l"], lab["r"] - lab["l"], key)

    def test_wide_screens_unchanged(self):
        b = self.b
        for w in (1024, 1440):
            for scheme in ("light", "dark"):
                key = "%d %s" % (w, scheme)
                b.size(w, 900, scheme=scheme)
                b.go("/")
                b.wait("!!document.querySelector('#idle-slots:not([hidden])')", 10)
                time.sleep(0.3)
                got = b.js(WIDE)
                self.assertIsNotNone(got["sel"], key)
                self.assertEqual(got["fab"], ["none", False], key)
                self.assertTrue(b.js(SHEET % "false"), key)
                time.sleep(0.1)
                old = b.js(WIDE)
                b.js(SHEET % "true")
                self.assertEqual(got, old, key)
                b.shot("fab-banners-wide-%d-%s" % (w, scheme))


if __name__ == "__main__":
    unittest.main()
