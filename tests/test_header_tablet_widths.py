"""The header from 641 to 1023 px (header-tablet-widths): one row, no
horizontal overflow, the pickers folded into the Filters disclosure
(css/560-header-tablet.css, phone.js FOLD_QUERY; docs/design/direction.md,
Header). Static checks always run; the Chrome sweep needs
PM_BROWSER_TESTS=1 (and Chrome)."""
import pathlib
import re
import unittest

from tests import board_files, width_bands
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import BIG_COUNTS, HEADER_ROWS, Browser

read = board_files.read
ROOT = pathlib.Path(__file__).resolve().parent.parent
TABLET = "@media (min-width: 641px) and (max-width: 1023px)"
NARROW = "@media (min-width: 641px) and (max-width: 767px)"

LONG_PROJECT = "customer-onboarding-platform-migration"
LONG_SQUAD = "payments-and-billing-integrations"
LONG_SPRINT = "Q4 hardening and accessibility follow-ups"
WIDTHS = (641, 660, 700, 740, 767, 768, 800, 820, 860, 900, 960, 1000, 1023)
PAGES = ("/", "/squad/" + LONG_SQUAD, "/squads", "/inbox", "/triage", "/settings")


def block(css, prelude):
    """The bodies of every top-level ``prelude { ... }`` block, joined."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out, i = [], 0
    while True:
        i = css.find(prelude + " {", i)
        if i < 0:
            return "".join(out)
        j, depth = i + len(prelude) + 2, 1
        start = j
        while depth:
            depth += {"{": 1, "}": -1}.get(css[j], 0)
            j += 1
        out.append(css[start:j - 1])
        i = j


class TestTabletHeaderStatic(unittest.TestCase):
    def setUp(self):
        self.css = read("css/560-header-tablet.css")

    def test_served(self):
        self.assertIn("/css/560-header-tablet.css", board_files.board_assets.stylesheets())

    def test_pickers_fold_in_the_whole_range(self):
        body = block(self.css, TABLET)
        self.assertIn("header.top:not(.filters-open) .bar > label.filter", body)
        self.assertIn("header.top:not(.filters-open) .theme-switch", body)
        self.assertRegex(body, r"header\.top\.filters-open \.bar \{ flex-wrap: wrap;")
        # The words are visually hidden or sized to 0, never display: none.
        self.assertIn("#activity-toggle { font-size: 0;", body)

    def test_page_links_fold_below_768(self):
        body = block(self.css, NARROW)
        self.assertIn(':is(#inbox-open, .settings-open, .cmdk-open):not([aria-current="page"])', body)
        self.assertIn('.triage-open:not([aria-current="page"]):not(.has-new)', body)
        self.assertNotIn("requests-toggle", body)

    def test_long_names_ellipsize(self):
        css = re.sub(r"/\*.*?\*/", "", self.css, flags=re.S)
        self.assertRegex(css, r"(?m)^header\.top label\.filter select \{ text-overflow: ellipsis; \}")

    def test_phone_js_shows_filters_up_to_1023(self):
        js = read("phone.js")
        self.assertIn('FOLD_QUERY = "(max-width: 1023px)"', js)
        self.assertIn("filtersBtn.hidden = !folded();", js)
        self.assertIn('feedIcon.toggleAttribute("hidden", !folded());', js)
        self.assertIn("if (!folded()) setFiltersOpen(false);", js)
        # From 641 px the search row is not in the disclosure: it is not counted.
        self.assertIn('var f = phone() ? filters : { q: "", pri: [], owner: [], label: "" };', js)

    def test_insights_link_follows_the_rule_for_view_links(self):
        # No width rule of its own any more (insights-link-same-rule): it
        # carries data-nav-fit (nav-room.js) and follows the plugin links.
        css = re.sub(r"/\*.*?\*/", "", read("css/540-insights.css"), flags=re.S)
        # Only the phone's rules (640 px and less) name it.
        self.assertNotIn("(max-width: 1599px)", css)
        self.assertNotIn("(min-width: 768px) and (max-width: 799px)", css)
        self.assertIn('link.dataset.navFit = "end";', read("insights.js"))
        self.assertIn("nav.insertBefore(a, nav.querySelector(':scope > a[data-nav-fit=\"end\"]'));",
                      read("plugin-pages.js"))

    def test_direction_states_the_rule(self):
        doc = (ROOT / "docs" / "design" / "direction.md").read_text(encoding="utf-8")
        self.assertIn("From 641 to 1023 px", doc)
        self.assertIn("| 641-767 |", doc)
        self.assertIn("| 768-1023 |", doc)
        self.assertIn("css/560-header-tablet.css", doc)


# Long names everywhere, a squad with tasks in a running sprint, and a
# closed sprint so "Show closed" is there.
def prepare(conn):
    import importlib.util
    from pmtool import db, squads
    spec = importlib.util.spec_from_file_location("board_shots", ROOT / "scripts" / "board_shots.py")
    shots = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shots)
    shots.seed(conn, 20, project=LONG_PROJECT)
    squads.add_squad(conn, LONG_PROJECT, LONG_SQUAD, goal="g")
    db.add_sprint(conn, LONG_PROJECT, LONG_SPRINT, goal="g")
    db.close_sprint(conn, LONG_PROJECT, "Board polish")
    db.start_sprint(conn, LONG_PROJECT, LONG_SPRINT)
    db.add_task(conn, LONG_PROJECT, "sq-1", "Squad task", squad=LONG_SQUAD, sprint=LONG_SPRINT)


# A third view link the size of "Insights" when there are only two (room
# for the next nav entry), and Show closed showing.
WORST = """(() => { const v = document.querySelector('header.top .views');
  if (v.children.length < 3) { const a = document.createElement('a'); a.href = '#'; a.textContent = 'Insights'; v.append(a); }
  const c = document.getElementById('closed-wrap'); if (c) c.hidden = false; return true; })()"""

SMALL_TARGETS = """[...document.querySelectorAll('header.top .bar :is(button, a, select, input)')]
  .filter(n => n.offsetParent && n.getBoundingClientRect().width > 2 && !n.closest('h1')
          && n.getBoundingClientRect().height < 43.5).map(n => n.id || n.textContent.trim())"""

NAMELESS = """[...document.querySelectorAll('header.top .bar :is(button, a, select)')]
  .filter(n => n.offsetParent && !(n.getAttribute('aria-label') || n.textContent.trim() || n.labels && n.labels.length))
  .map(n => n.id || n.className)"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestTabletHeaderInChrome(unittest.TestCase):
    """One header row and no horizontal overflow at every width from 641 to
    1023 px, with a mouse and on a touch screen, on every page, with
    three-digit counts, long names and a third view link."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def load(self, w, path, touch, scheme="light"):
        b = self.b
        b.size(w, 900, touch=touch)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": scheme}])
        b.open(path + "?project=" + LONG_PROJECT)
        b.js(BIG_COUNTS)
        b.js(WORST)

    def resize(self, w):
        """The loaded page at another width of the same JavaScript band
        (tests/width_bands.py), then the same content as load() sets: the
        counts and the extra link are already there (WORST adds it once),
        and nav-room.js refits on the row's changes and on resize alike."""
        width_bands.resize(self.b, w)
        self.b.js(BIG_COUNTS)
        self.b.js(WORST)

    def step(self, w, fresh, path, touch):
        if fresh:
            self.load(w, path, touch)
        else:
            self.resize(w)

    def test_one_row_at_every_width(self):
        # A fresh load at the first width of each JavaScript band (641,
        # 768, 861: phone.js, filters-order.js, triage.js) and a resize for
        # the other widths in it: 36 loads instead of 156.
        for touch in (False, True):
            for path in PAGES:
                for w, fresh in width_bands.steps(WIDTHS):
                    with self.subTest(touch=touch, width=w, path=path):
                        self.step(w, fresh, path, touch)
                        self.assertEqual(self.b.js(HEADER_ROWS), {"rows": 1, "overflow": False})
                        self.assertTrue(self.b.js("!document.getElementById('filters-toggle').hidden"))
                        self.assertEqual(self.b.js(NAMELESS), [])
                        if touch:
                            self.assertEqual(self.b.js(SMALL_TARGETS), [])
                        if w in (641, 1023) and path == "/":
                            self.b.shot("tablet-header-%s-%d" % ("touch" if touch else "mouse", w))

    def test_the_seams(self):
        # 1024 px keeps the pickers in the row; 640 px is the phone row.
        b = self.b
        for touch in (False, True):
            with self.subTest(touch=touch, width=1024):
                self.load(1024, "/", touch)
                self.assertTrue(b.js("document.getElementById('filters-toggle').hidden"))
                self.assertTrue(b.js("!!(document.getElementById('project-combo') || document.getElementById('project')).offsetParent"))
                self.assertEqual(b.js(HEADER_ROWS), {"rows": 1, "overflow": False})
            with self.subTest(touch=touch, width=1023):
                self.load(1023, "/", touch)
                self.assertFalse(b.js("!!(document.getElementById('project-combo') || document.getElementById('project')).offsetParent"))

    def test_the_disclosure_holds_the_pickers(self):
        b = self.b
        for touch in (False, True):
            for w in (641, 768, 900):
                with self.subTest(touch=touch, width=w):
                    self.load(w, "/squad/" + LONG_SQUAD, touch)
                    # The squad pick is counted; the search row isn't.
                    self.assertEqual(b.js("document.getElementById('filters-toggle').getAttribute('aria-label')"),
                                     "Filters, 1 active")
                    b.js("document.getElementById('filter-q').value = 'x', document.getElementById('filter-q')"
                         ".dispatchEvent(new Event('input', {bubbles: true})), 1")
                    b.js("document.getElementById('filters-toggle').click(), 1")
                    self.assertEqual(b.js("document.getElementById('filters-toggle').getAttribute('aria-expanded')"), "true")
                    # The Project and Squad selects are comboboxes (project-picker.js).
                    shown = b.js("['project', 'squad', 'closed-toggle'].map(id => !!(document.getElementById(id + '-combo')"
                                 " || document.getElementById(id)).offsetParent)")
                    self.assertEqual(shown, [True, True, True])
                    self.assertTrue(b.js("!!(document.querySelector('#sprint-wrap .combo-input') || document.getElementById('sprint')).offsetParent"))
                    # Below the row, with no overflow; the labels show.
                    self.assertTrue(b.js("(document.getElementById('project-combo') || document.getElementById('project')).getBoundingClientRect().top >"
                                         " document.getElementById('filters-toggle').getBoundingClientRect().bottom"))
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                    self.assertGreater(b.js("document.querySelector('#squad-wrap .filter-name').getBoundingClientRect().width"), 20)
                    # The long name ends in an ellipsis.
                    self.assertEqual(b.js("getComputedStyle((document.getElementById('project-combo') || document.getElementById('project'))).textOverflow"), "ellipsis")
                    if w < 768:
                        self.assertTrue(b.js("!!document.getElementById('inbox-open').offsetParent"))
                    if w == 768:
                        b.shot("tablet-header-open-%s-%d" % ("touch" if touch else "mouse", w))
                    # Wider than 1023 px the disclosure closes itself.
                    b.size(1100, 900, touch=touch)
                    b.wait("document.getElementById('filters-toggle').getAttribute('aria-expanded') === 'false'")

    def test_page_links_fold_below_768(self):
        b = self.b
        for touch in (False, True):
            with self.subTest(touch=touch):
                self.load(700, "/", touch)
                b.js("(() => { const t = document.querySelector('.triage-open'); t.classList.remove('has-new'); return 1; })()")
                shown = b.js("['inbox-open', 'requests-toggle'].map(id => !!document.getElementById(id).offsetParent)"
                             ".concat([!!document.querySelector('.settings-open').offsetParent,"
                             " !!document.querySelector('.triage-open').offsetParent])")
                self.assertEqual(shown, [False, True, False, False])
                self.load(700, "/inbox", touch)
                self.assertTrue(b.js("!!document.getElementById('inbox-open').offsetParent"))
                self.load(768, "/", touch)
                self.assertTrue(b.js("!!document.getElementById('inbox-open').offsetParent"))

    def test_dark(self):
        for touch in (False, True):
            for w in (641, 1023):
                with self.subTest(touch=touch, width=w):
                    self.load(w, "/", touch, "dark")
                    self.assertEqual(self.b.js(HEADER_ROWS), {"rows": 1, "overflow": False})

    def test_where_the_insights_link_shows(self):
        # From 641 to 1023 px no step is taken (nav-room.js): a view link
        # shows where it fits. The last links give way first without moving
        # the earlier ones. The current page’s link always shows.
        b = self.b
        links = """[...document.querySelectorAll('header.top nav.views > a[data-nav-fit]')].map(a =>
          [a.id || a.textContent.trim(), a.getClientRects().length ? Math.round(a.getBoundingClientRect().left) : null])"""
        # Each page once per JavaScript band, resized through its other
        # widths (tests/width_bands.py): the Board's row at every width
        # first, then /insights' compared with it. 12 loads instead of 32.
        widths = (641, 700, 767, 768, 799, 800, 900, 1023)
        for touch in (False, True):
            boards = {}
            for w, fresh in width_bands.steps(widths):
                with self.subTest(touch=touch, width=w, path="/"):
                    self.step(w, fresh, "/", touch)
                    board = boards[w] = b.js(links)
                    names = [name for name, _ in board]
                    self.assertEqual(names[names.index("nav-insights") + 1], "nav-skills")
                    self.assertEqual(b.js(HEADER_ROWS), {"rows": 1, "overflow": False})
            for w, fresh in width_bands.steps(widths):
                with self.subTest(touch=touch, width=w):
                    self.step(w, fresh, "/insights", touch)
                    board = boards.get(w) or []
                    here = dict(b.js(links))
                    self.assertIsNotNone(here["nav-insights"])
                    self.assertEqual(b.js(HEADER_ROWS), {"rows": 1, "overflow": False})
                    # /insights hides the Board's Needs you: every link the
                    # Board shows is here too, in the same place.
                    for k, left in board:
                        if left is not None:
                            self.assertIsNotNone(here[k], (k, here, board))
                            self.assertLessEqual(abs(here[k] - left), 3, (k, here, board))
        # Where the row has room, it shows on the Board too.
        for touch in (False, True):
            with self.subTest(touch=touch, width=1023):
                self.load(1023, "/", touch)
                self.assertTrue(b.js("!!document.getElementById('nav-insights').offsetParent"))


if __name__ == "__main__":
    unittest.main()
