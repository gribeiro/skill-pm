"""The open Filters page links on a 360 px phone (css/880-phone-filters.css;
phone-filters-page-links-take-four-lines-at-360).

At 390 px the mark and the page links (Inbox, Triage, Roadmap, Insights,
Hello, Knowledge, Settings, Command menu) take three lines; at 360 px
Command menu took a fourth. Below 390 px the links' insets and icon gap go
one step down. The rule, light and dark, at 360 and 390 px: at most three
lines, every link at least 44 px by 44 px with its whole label showing, no
horizontal overflow. The static check always runs; the Chrome check needs
PM_BROWSER_TESTS=1 (and Chrome)."""
import os
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_header_pin import SIZES, enter, make_browser

LINKS = ("h1, #inbox-open, .triage-open, .settings-open, .cmdk-open, #roadmap-open, #insights-open,"
         " .plugin-nav-row")

# The links that show, each with its line (its top), its size and whether
# every word of it is drawn (no child is cut short).
MEASURE = """(() => {
  const links = [...document.querySelectorAll('header.top .bar > :is(%s)')].filter(n => n.getClientRects().length);
  const d = document.documentElement;
  return {overflowX: d.scrollWidth > d.clientWidth,
          links: links.map(n => { const r = n.getBoundingClientRect();
            const cut = [...n.querySelectorAll('span')].filter(s => s.getClientRects().length
              && (s.scrollWidth > s.clientWidth + 0.5 || s.getBoundingClientRect().right > r.right + 0.5));
            return {name: n.textContent.trim().replace(/\\s+/g, ' '), top: Math.round(r.top),
                    w: Math.round(r.width * 10) / 10, h: Math.round(r.height * 10) / 10,
                    right: Math.round(r.right), cut: cut.length}; })};
})()""" % LINKS


class TestPhoneFiltersNarrowStatic(unittest.TestCase):
    def test_rule_below_390(self):
        css = board_files.read("css/880-phone-filters.css")
        self.assertIn("@media (max-width: 389px)", css)
        narrow = css.split("@media (max-width: 389px)", 1)[1]
        self.assertIn("padding-inline: var(--space-0)", narrow)
        self.assertIn("gap: var(--space-1)", narrow)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPhoneFiltersNarrowInChrome(unittest.TestCase):
    """At 360 and 390 px, light and dark, with the Hello and Knowledge pages."""

    @classmethod
    def setUpClass(cls):
        cls.b = make_browser(cls)

    def test_links_take_three_lines(self):
        names = ("SkillPM", "Inbox", "Triage", "Roadmap", "Insights", "Hello", "Knowledge", "Settings",
                 "Command menu")
        for size in (SIZES[0], SIZES[1]):
            for scheme in ("light", "dark"):
                key = "%dx%d %s" % (size[0], size[1], scheme)
                m = enter(self.b, size, "open", scheme)
                self.assertTrue(m["open"], key)
                out = os.environ.get("PM_SHOTS_DIR")
                if out:
                    self.b.js("window.scrollTo(0, 0), 1")
                    self.b.shot("phone-filters-links-%d-%s" % (size[0], scheme))
                got = self.b.js(MEASURE)
                links = got["links"]
                shown = [l["name"] for l in links]
                for name in names:
                    self.assertTrue(any(s == name or s.startswith(name) for s in shown),
                                    "%s: %s missing from %r" % (key, name, shown))
                lines = sorted({l["top"] for l in links})
                self.assertLessEqual(len(lines), 3, "%s: the page links take %d lines: %r" % (key, len(lines), links))
                for l in links:
                    self.assertGreaterEqual(l["h"], 44, "%s: %r under 44 px tall" % (key, l))
                    self.assertGreaterEqual(l["w"], 44, "%s: %r under 44 px wide" % (key, l))
                    self.assertEqual(l["cut"], 0, "%s: %r label cut short" % (key, l))
                    self.assertLessEqual(l["right"], size[0], "%s: %r past the screen" % (key, l))
                self.assertFalse(got["overflowX"], "%s: horizontal overflow" % key)


if __name__ == "__main__":
    unittest.main()
