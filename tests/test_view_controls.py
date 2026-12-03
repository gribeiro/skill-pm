"""A header control shows only on views where it does something
(view-controls.js, css/870-view-controls.css; s20-header-and-phone).

The rule, checked on every view: the header's Activity button shows only
where the Activity rail can open (the Board and a squad's board), and
pressing it there opens a rail you can see; the floating Ask the PM button
(a phone's) shows on the views of one project's work (the Board, a squad's
board, Squads, Roadmap, Insights, plugin pages) and not on Inbox, Triage or
Settings. A page added later must be listed in VIEWS (the static test finds
every html.view-* class the board's modules set), so it is covered too.
Static checks always run; the Chrome sweep needs PM_BROWSER_TESTS=1."""
import re
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_header_pin import make_browser

read = board_files.read

# path, its html.view-* class (None: the board), the rail can open, the
# floating Ask the PM button shows.
VIEWS = (("/", None, True, True),
         ("/squad/payments-and-billing", None, True, True),
         ("/squads", "view-squads", False, True),
         ("/roadmap", "view-roadmap", False, True),
         ("/insights", "view-insights", False, True),
         ("/skills", "view-skills", False, True),
         ("/kb", "view-plugin", False, True),
         ("/hello", "view-plugin", False, True),
         ("/inbox", "view-inbox", False, False),
         ("/triage", "view-triage", False, False),
         ("/settings", "view-settings", False, False))

SHOWN = "(n => !!n && n.getClientRects().length > 0)(document.querySelector(%r))"
# The rail is open and on the screen.
RAIL_SEEN = """(() => { const a = document.getElementById('activity'); if (!a || !a.getClientRects().length) return false;
  const r = a.getBoundingClientRect(); return r.width > 100 && r.height > 100 && r.left < innerWidth && r.right > 0; })()"""


class TestViewControlsStatic(unittest.TestCase):
    def test_served(self):
        self.assertIn("/css/870-view-controls.css", board_files.board_assets.stylesheets())
        self.assertEqual(board_files.features()["view-controls"][:2], ("view-controls.js", 870))
        css = re.sub(r"/\*.*?\*/", "", read("css/870-view-controls.css"), flags=re.S)
        self.assertIn("header.top #activity-toggle.no-rail { display: none !important; }", css)
        js = read("view-controls.js")
        self.assertIn('rail.closest(".board-layout")', js)
        self.assertIn("renderOrder: 982", js)   # after phone.js (980), before nav-room.js (985)

    def test_every_view_is_listed(self):
        # Every page class a module sets is a row of VIEWS, so a new page is
        # checked by the Chrome sweep below once it is listed.
        found = set()
        for name in board_files.features().values():
            found.update(re.findall(r'classList\.toggle\("(view-[a-z-]+)"', read(name[0])))
        self.assertTrue(found)
        self.assertEqual(found - {v[1] for v in VIEWS}, set(), "add the new page to VIEWS")

    def test_pages_do_not_hide_the_button_one_by_one(self):
        # The Activity button follows the one rule, not a line per page.
        for name in ("css/530-squads-header.css", "css/540-insights.css", "css/600-plugin-pages.css",
                     "css/800-roadmap.css", "css/870-view-controls.css"):
            css = re.sub(r"/\*.*?\*/", "", read(name), flags=re.S)
            self.assertNotRegex(css, r"html\.view-[a-z]+ #activity-toggle", name)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestViewControlsInChrome(unittest.TestCase):
    """Every view, at 390 (a phone), 1024 and 1440 px, light: the Activity
    button shows only where it opens a rail you can see; the floating Ask
    the PM button only on the views of a project's work."""

    @classmethod
    def setUpClass(cls):
        cls.b = make_browser(cls)

    def open(self, w, path):
        b = self.b
        b.size(w, 844 if w < 641 else 900, mobile=w < 641, touch=w < 641)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "light"}])
        b.open(path + ("&" if "?" in path else "?") + "project=demo")
        time.sleep(0.4)

    def test_rule_on_every_view(self):
        b = self.b
        for w in (390, 1024, 1440):
            for path, cls, rail, fab in VIEWS:
                where = "%s at %d px" % (path, w)
                with self.subTest(width=w, path=path):
                    self.open(w, path)
                    if cls:
                        b.wait("document.documentElement.classList.contains(%r)" % cls, 10)
                    shown = b.js(SHOWN % "#activity-toggle")
                    if not rail:
                        self.assertFalse(shown, "%s: the Activity button shows but the rail cannot open" % where)
                    elif shown:
                        b.js("document.getElementById('activity-toggle').click(), 1")
                        time.sleep(0.3)
                        self.assertTrue(b.js(RAIL_SEEN), "%s: Activity opens a rail you can see" % where)
                        b.js("document.getElementById('activity-toggle').click(), 1")
                    else:
                        # Wide enough for the rail beside the lanes: it is already there.
                        self.assertTrue(b.js(RAIL_SEEN), "%s: no Activity button and no rail" % where)
                    if w < 641:
                        self.assertEqual(b.js(SHOWN % "#new-task-fab"), fab,
                                         "%s: the floating Ask the PM button %s" % (where, "shows" if fab else "is hidden"))

    def test_leaving_the_board_closes_the_drawer(self):
        b = self.b
        self.open(1024, "/")
        b.js("document.getElementById('activity-toggle').click(), 1")
        b.wait("document.getElementById('activity').classList.contains('open')")
        b.js("document.getElementById('nav-squads').click(), 1")
        b.wait("document.documentElement.classList.contains('view-squads')", 10)
        time.sleep(0.2)
        self.assertFalse(b.js("document.getElementById('activity').classList.contains('open')"))
        self.assertEqual(b.js("document.getElementById('activity-toggle').getAttribute('aria-expanded')"), "false")
        b.js("document.getElementById('nav-board').click(), 1")
        time.sleep(0.4)
        self.assertTrue(b.js(SHOWN % "#activity-toggle"), "back on the Board the button shows again")


if __name__ == "__main__":
    unittest.main()
