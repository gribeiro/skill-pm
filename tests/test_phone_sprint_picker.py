"""The phone's open Filters: the Sprint picker takes its own row
(css/882-phone-sprint-picker.css; phone-sprint-picker-cut-at-360).

At 360 px the Sprint picker shared its row with "Show closed (1 hidden)"
and showed "Board polish (a...". Now, at 360 and 390 px, light and dark,
it takes the full row, shows an ordinary name whole, and Show closed sits
on its own 44 px line below it; nothing overflows sideways, and the
1024 px fold is laid out exactly as without the stylesheet. Static checks
always run; the Chrome ones need PM_BROWSER_TESTS=1 (and Chrome)."""
import os
import unittest

from tests import board_files
from tests.test_board_phone import top_level_blocks
from tests.test_header_pin import BROWSER, enter, make_browser, shot

SHEET = "css/882-phone-sprint-picker.css"
NAME = "Board polish (active)"   # the demo's active sprint (board_shots.seed)
SIZES = ((360, 640, True, True, 360), (390, 844, True, True, 508))

GEOMETRY = """(() => {
  const r = n => { const b = n.getBoundingClientRect();
    return {top: Math.round(b.top), left: Math.round(b.left), w: Math.round(b.width), h: Math.round(b.height)}; };
  const sprint = document.getElementById('sprint-wrap'), closed = document.getElementById('closed-wrap');
  const input = sprint.querySelector('.combo input') || document.getElementById('sprint');
  const box = closed.querySelector('input'), d = document.documentElement;
  return {sprint: r(sprint), closed: r(closed), input: r(input), box: r(box),
          project: r(document.querySelector('label.filter[for="project"]')), squad: r(document.getElementById('squad-wrap')),
          bar: r(document.querySelector('header.top .bar')), value: input.value,
          cut: input.scrollWidth > input.clientWidth + 0.5, overflowX: d.scrollWidth > d.clientWidth,
          closedShown: !!closed.getClientRects().length};
})()"""

# Every header control's box, with this task's stylesheet on or off.
BOXES = """((off) => {
  for (const s of document.styleSheets) if ((s.href || '').endsWith('/%s')) s.disabled = off;
  return [...document.querySelectorAll('header.top .bar > *, header.top .filter-row > *')]
    .filter(n => n.getClientRects().length)
    .map(n => { const b = n.getBoundingClientRect(); return [n.id || n.className, Math.round(b.left), Math.round(b.top),
                                                             Math.round(b.width), Math.round(b.height)]; });
})""" % SHEET


class TestPhoneSprintPickerStatic(unittest.TestCase):
    def test_linked_after_the_phone_filters(self):
        sheets = board_files.board_assets.stylesheets()
        self.assertIn("/" + SHEET, sheets)
        self.assertGreater(sheets.index("/" + SHEET), sheets.index("/css/880-phone-filters.css"))

    def test_phone_only_and_structural(self):
        css = board_files.read(SHEET)
        blocks = top_level_blocks(css)
        self.assertEqual([p for p, _ in blocks], ["@media (max-width: 640px)"])
        body = blocks[0][1]
        self.assertIn("header.top.filters-open .bar > #sprint-wrap { flex: 1 1 100%; }", body)
        self.assertIn("header.top.filters-open .bar > #closed-wrap { flex: 1 1 100%; align-self: stretch; }", body)
        for bad in ("#", "rgb", "hsl", "display:", "display :"):
            with self.subTest(bad=bad):
                self.assertNotIn(bad, body.replace("#sprint-wrap", "").replace("#closed-wrap", ""))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPhoneSprintPickerInChrome(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.b = make_browser(cls)

    def test_sprint_name_whole_and_show_closed_below(self):
        out = os.environ.get("PM_SHOTS_DIR")
        for size in SIZES:
            for scheme in ("light", "dark"):
                with self.subTest(w=size[0], scheme=scheme):
                    m = enter(self.b, size, "open", scheme)
                    self.assertTrue(m["open"])
                    self.b.wait("document.querySelector('#sprint-wrap .combo input').value === %r" % NAME, 10)
                    g = self.b.js(GEOMETRY)
                    self.assertEqual(g["value"], NAME)
                    self.assertFalse(g["cut"], g)
                    self.assertFalse(g["overflowX"], g)
                    # The picker takes the row; Show closed is on its own line below.
                    self.assertTrue(g["closedShown"], g)
                    self.assertGreaterEqual(g["sprint"]["w"], g["bar"]["w"] - 40, g)
                    self.assertGreaterEqual(g["closed"]["top"], g["sprint"]["top"] + g["sprint"]["h"], g)
                    # Project and Squad still share a row.
                    self.assertEqual(g["project"]["top"], g["squad"]["top"], g)
                    # Targets: Show closed keeps its 44 px row (090-phone.css);
                    # the picker keeps the height it had beside it (the
                    # Filters pickers are 40 px: 090-phone.css,
                    # 450-sprint-combobox.css).
                    self.assertGreaterEqual(g["closed"]["h"], 44, g)
                    self.b.js(BOXES + "(true)")
                    before = self.b.js(GEOMETRY)
                    self.b.js(BOXES + "(false)")
                    self.assertGreaterEqual(g["input"]["h"], max(40, before["input"]["h"]), (g, before))
                    # Without this stylesheet they shared a row (the bug).
                    self.assertGreater(before["closed"]["left"], before["sprint"]["left"], before)
                    for k in ("sprint", "closed"):
                        self.assertLessEqual(g[k]["left"] + g[k]["w"], size[0], (k, g))
                    if out:
                        self.b.js("document.getElementById('filters-toggle').scrollIntoView({block: 'start'}), 1")
                        shot(self.b, os.path.join(out, "phone-sprint-picker-%d-%s.png" % (size[0], scheme)))

    def test_1024_fold_unchanged(self):
        b = self.b
        # 1024 px (pickers in the row) and 768 px (the tablet's open Filters
        # fold): every header box the same with and without the stylesheet.
        for size in ((1024, 768, False, False, 768), (768, 1024, False, True, 700)):
            for scheme in ("light", "dark"):
                with self.subTest(w=size[0], scheme=scheme):
                    enter(b, size, "open", scheme)
                    on = b.js(BOXES + "(false)")
                    off = b.js(BOXES + "(true)")
                    b.js(BOXES + "(false)")
                    self.assertTrue(any(x[0] == "sprint-wrap" for x in on), on)
                    self.assertEqual(on, off)
                    out = os.environ.get("PM_SHOTS_DIR")
                    if out:
                        shot(b, os.path.join(out, "phone-sprint-picker-%d-%s.png" % (size[0], scheme)))


if __name__ == "__main__":
    unittest.main()
