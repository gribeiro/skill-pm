"""The expanded Needs you list exposes the whole last row in Chrome."""
import unittest

from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_needs_ask_board import P, key, seed


ROW = "#needs-list > li:last-child"
MORE = "#needs-more"
# Layout edges are fractional CSS pixels: at 390 x 844 the last row ended at
# 844.078125 against a viewport edge of 844 while its last choice was fully
# visible and hit-tested (qa-sprint-25). Allow under one pixel of rounding;
# a row cut off by a whole pixel or more still fails.
SUBPIXEL = 0.5
MEASURE = """(() => {
  const row = document.querySelector('%s');
  const list = row.parentElement;
  const listRect = list.getBoundingClientRect();
  const listBottom = getComputedStyle(list).overflowY === "visible"
    ? listRect.bottom : listRect.top + list.clientHeight;
  const strip = list.closest('.needs-strip').getBoundingClientRect();
  const header = document.querySelector('header.top').getBoundingClientRect();
  const rect = row.getBoundingClientRect();
  return {
    row: [rect.top, rect.bottom],
    visible: [Math.max(0, header.bottom, strip.top, listRect.top),
              Math.min(innerHeight, strip.bottom, listBottom)],
    overflow: list.scrollWidth > list.clientWidth ||
              document.documentElement.scrollWidth > document.documentElement.clientWidth
  };
})()""" % ROW


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestNeedsShowAllLastRowInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=6, prepare=seed)
        cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument",
                       source="sessionStorage.removeItem('pm-needs-expanded')")

    def load_expanded(self, width, scheme):
        b = self.b
        b.size(width, 844 if width == 390 else 900, touch=width == 390)
        b.cdp.call("Emulation.setEmulatedMedia",
                   features=[{"name": "prefers-color-scheme", "value": scheme},
                             {"name": "prefers-reduced-motion", "value": "reduce"}])
        b.open("/?project=" + P)
        b.wait("!!document.querySelector('#needs-more[aria-expanded=false]')")
        b.js("document.querySelector('#needs-more').scrollIntoView({block: 'center'}), 1")
        b.click(*b.center(MORE))
        b.wait("!!document.querySelector('#needs-more[aria-expanded=true]') && "
               "document.querySelectorAll('#needs-list > li:not([hidden]) .needs-q').length === 8")

    def assert_last_row_visible(self):
        got = self.b.js(MEASURE)
        self.assertFalse(got["overflow"], got)
        self.assertGreaterEqual(got["row"][0], got["visible"][0] - SUBPIXEL, got)
        self.assertLessEqual(got["row"][1], got["visible"][1] + SUBPIXEL, got)
        # Hit-test the last choice too, including when the phone FAB steps aside.
        self.b.wait("""(() => {
          const choice = document.querySelector('%s .needs-choice:last-child');
          const r = choice.getBoundingClientRect();
          return choice.contains(document.elementFromPoint(
            r.left + r.width / 2, r.top + r.height / 2));
        })()""" % ROW)

    def test_end_reveals_the_whole_last_row(self):
        b = self.b
        for width in (390, 1024, 1440):
            for scheme in ("light", "dark"):
                with self.subTest(width=width, scheme=scheme):
                    self.load_expanded(width, scheme)
                    b.js("document.querySelector('#needs-list .needs-row').focus(), 1")
                    key(b, "End", vk=35)
                    self.assertTrue(b.js("document.activeElement === "
                                         "document.querySelector('%s > .needs-row')" % ROW))
                    b.shot(f"end-{width}-{scheme}")
                    self.assert_last_row_visible()

    def test_last_row_fits_after_scrolling_with_and_without_a_form(self):
        b = self.b
        for width in (390, 1024, 1440):
            for scheme in ("light", "dark"):
                self.load_expanded(width, scheme)
                for form in ("closed", "open"):
                    with self.subTest(width=width, scheme=scheme, form=form):
                        if form == "open":
                            b.js("document.querySelector('#needs-list > li:nth-last-child(2) "
                                 "> .needs-row').focus(), 1")
                            b.key("Enter")
                            b.wait("!!document.querySelector('#needs-list li.is-open form')")
                        b.js("document.querySelector('%s').scrollIntoView({block: 'end'}), 1" % ROW)
                        self.assert_last_row_visible()
                        if form == "open":
                            # Keep Show fewer in frame with the last row.
                            b.js("document.querySelector('#needs-more').scrollIntoView({block: 'end'}), 1")
                        b.shot(f"last-row-{width}-{scheme}-{form}")


if __name__ == "__main__":
    unittest.main()
