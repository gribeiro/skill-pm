"""A theme keeps the board's layout rules (docs/design/themes.md, "Check a
theme"): with its fonts, sizes and corner radii, at phone, tablet and
desktop widths, with a mouse and on a touch screen, every page has no
horizontal overflow, the header is one row from 641 px, header and card
controls are 44 px tall on touch screens, and the search row has as many
lines as with the default theme.

Chrome only (PM_BROWSER_TESTS=1). The theme is PM_THEME (default: the
default theme); PM_THEME=all sweeps every theme file. One theme:
``scripts/theme_check.py <id>``, which also runs the other layout sweeps
under that theme."""
import os
import time
import unittest

from pmtool import themes
from tests import theme_env
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import BIG_COUNTS, HEADER_ROWS, Browser
from tests.test_board_leftovers_5 import ROW_LINES

PAGES = ("/", "/squads", "/inbox", "/insights", "/triage", "/settings")
# (width, touch)
SIZES = ((390, True), (641, False), (800, True), (1024, False), (1024, True),
         (1280, False), (1440, False), (1440, True), (1600, True))

TARGETS = """(() => [...document.querySelectorAll(
    'header.top .bar :is(button, a, select), #board .card :is(.move, .grip, .bulk-check-label)')]
  .filter(n => n.offsetParent && n.getBoundingClientRect().width > 2 && !n.closest('h1'))
  .filter(n => n.getBoundingClientRect().height < 43.5).map(n => n.id || n.className))()"""


def theme_ids():
    want = (os.environ.get("PM_THEME") or "").strip()
    if want == "all":
        return [themes.DEFAULT_ID] + themes.theme_ids()
    return [theme_env.theme() or themes.DEFAULT_ID]


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestThemeLayoutInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=30)
        # Each page load picks the theme under test (this device's pick).
        cls.b.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=(
            "try { var t = sessionStorage.getItem('test-theme');"
            " if (t) localStorage.setItem('pm-theme-name', t); } catch (e) {}"))
        cls.b.open("/?project=demo")

    def measure(self, theme_id, path, w, touch):
        b = self.b
        b.size(w, 900, touch=touch)
        b.js("sessionStorage.setItem('test-theme', %r), 1" % theme_id)
        b.open(path + "?project=demo")
        want = None if theme_id == themes.DEFAULT_ID else theme_id
        b.wait("document.documentElement.getAttribute('data-theme-name') === %s"
               % ("null" if want is None else repr(want)))
        b.js(BIG_COUNTS)
        time.sleep(0.05)
        out = {"header": b.js(HEADER_ROWS)}
        if touch:
            out["small"] = b.js(TARGETS)
        if path == "/" and w >= 641:
            out["search"] = len(b.js(ROW_LINES)["lines"])
        return out

    def test_layout(self):
        bad = []
        for tid in theme_ids():
            # A theme that breaks the contract is not served (the board
            # shows the default instead): say why first.
            if tid != themes.DEFAULT_ID:
                self.assertEqual(themes.problems(tid), [], tid)
            for w, touch in SIZES:
                for path in PAGES:
                    got = self.measure(tid, path, w, touch)
                    where = "%s %s %d%s" % (tid, path, w, " touch" if touch else "")
                    if got["header"]["overflow"]:
                        bad.append("%s: horizontal overflow" % where)
                    if w >= 641 and got["header"]["rows"] != 1:
                        bad.append("%s: header has %d rows" % (where, got["header"]["rows"]))
                    if got.get("small"):
                        bad.append("%s: under 44 px on touch: %s" % (where, got["small"]))
                    if "search" in got:
                        # One line from 840 px (900 on touch), two below.
                        one = w >= (900 if touch else 840)
                        if got["search"] != (1 if one else 2):
                            bad.append("%s: search row has %d lines" % (where, got["search"]))
                if tid != themes.DEFAULT_ID and (w, touch) in ((390, True), (1440, False)):
                    self.b.shot("theme-%s-%d" % (tid, w))
        self.assertEqual(bad, [], "\n".join(bad))


if __name__ == "__main__":
    unittest.main()
