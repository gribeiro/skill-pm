"""Header and shortcuts-help leftovers (header-and-shortcut-help-leftovers):

1. A plugin's header link (board.navLink; the built-in Knowledge one),
   Roadmap's and Insights's show on every view, in the same place, from
   1024 px: where the Board's row is full, the row's later items give way
   first, step by step (nav-room.js STEPS, css/800-nav-room.css), before a
   view link is hidden; Insights is last in the views and gives way first
   (insights-link-same-rule), so its going moves no other link.
2. /squads's summary was the header row's filler (wrapping onto two lines
   there); the page heads pass (design-page-heads-meta) moved it into the
   Squads page head, so the header is the same row on every view.
3. The shortcuts help lists `/`, Shift+V, V and Ctrl/Cmd+B under "On the
   board", where they work; every key under "Anywhere" works off the Board.

Static checks always run; the Chrome checks need PM_BROWSER_TESTS=1 (and
Chrome); PM_SHOTS_DIR=<dir> keeps their screenshots."""
import re
import time
import unittest

from tests import board_files
from tests.test_ask_shortcut_every_view import plain_key
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import BIG_COUNTS, HEADER_ROWS, Browser

read = board_files.read

WIDTHS = (1024, 1280, 1440, 1600, 1920)
# Every view, and the header link that leads to it (None: by its address).
VIEWS = (("/", "#nav-board"), ("/squads", "#nav-squads"), ("/insights", "#nav-insights"),
         ("/triage", ".triage-open"), ("/inbox", "#inbox-open"), ("/settings", "#settings-open"),
         ("/kb", "a.plugin-nav"), ("/roadmap", "#nav-roadmap"),
         # A plugin page's own inner view (s20-small-design): a Knowledge entry.
         ("/kb#entry=" + "kb-entry-place", None))
STATE = """(() => { const k = document.querySelector('header.top nav.views a.plugin-nav');
  const ins = document.getElementById('nav-insights'), bar = document.querySelector('header.top .bar');
  const shown = n => !!n && n.getClientRects().length > 0;
  const rm = document.getElementById('nav-roadmap');
  return { kb: shown(k) ? Math.round(k.getBoundingClientRect().left) : null,
           rm: shown(rm) ? Math.round(rm.getBoundingClientRect().left) : null,
           ins: shown(ins) ? Math.round(ins.getBoundingClientRect().left) : null,
           afterInsights: ins.nextElementSibling?.id,
           h: Math.round(document.querySelector('header.top .bar').getBoundingClientRect().height),
           room: bar.getAttribute('data-room') || '',
           // The items every view's row has, shown or given way.
           shown: Object.fromEntries(['.theme-switch', '.cmdk-open', '#live-text', '.inbox-label', '.triage-open-text',
                                      '.requests-label', '.closed-show'].map(s => {
             const n = bar.querySelector(s);
             return [s, !!n && n.getClientRects().length > 0 && n.getBoundingClientRect().width > 2]; })
             .concat([['project label', parseFloat(getComputedStyle(bar.querySelector('label.filter[for="project"]')).fontSize) > 0]])) }; })()"""
VISIBLE = "(n => !!n && n.getClientRects().length > 0)(document.querySelector(%r))"
SIMPLE = "document.documentElement.hasAttribute('data-simple')"


class TestStatic(unittest.TestCase):
    def test_nav_room_module(self):
        js = read("nav-room.js")
        self.assertEqual(board_files.features()["nav-room"][:2], ("nav-room.js", 601))
        self.assertIn('export var STEPS = ["labels", "needs", "mode", "closed", "names", "words", "activity", "pickers"];', js)
        self.assertIn('export var DESKTOP_QUERY = "(min-width: 1024px)";', js)
        self.assertIn('querySelectorAll("nav.views > a[data-nav-fit]")', js)
        self.assertLessEqual(len(js.splitlines()), 400)
        pages = read("plugin-pages.js")
        self.assertIn('a.dataset.navFit = "";', pages)
        self.assertIn('import { fitNav, fitNavSoon } from "/nav-room.js";', pages)
        self.assertNotIn("function fits(", pages)
        # Insights and Skill board follow the same rule, after plugin views.
        self.assertIn('link.dataset.navFit = "end";', read("insights.js"))
        self.assertIn('desktop.dataset.navFit = "end";', read("skills.js"))
        self.assertIn("""nav.insertBefore(a, nav.querySelector(':scope > a[data-nav-fit="end"]'));""", pages)
        self.assertNotIn("(max-width: 1599px)", read("css/540-insights.css"))  # its old width rule

    def test_current_view_is_not_heavier(self):
        # A semibold current view was wider: the links after it moved 1-2 px.
        css = read("css/870-view-links-place.css")
        self.assertIn('header.top .views a[aria-current="page"] { font-weight: var(--weight-medium); }', css)
        self.assertIn("/css/870-view-links-place.css", board_files.board_assets.stylesheets())

    def test_every_step_has_its_rule(self):
        css = read("css/800-nav-room.css")
        for step in ("words", "labels", "needs", "activity", "mode", "closed"):
            self.assertIn('[data-room~="%s"]' % step, css)
        self.assertIn("header.top .views a.nav-nofit { display: none; }", css)
        self.assertIn("/css/800-nav-room.css", board_files.board_assets.stylesheets())

    def test_squads_summary_is_in_the_page_head(self):
        html, nav = read("index.html"), read("nav-room.js")
        self.assertNotIn('id="summary"', html)
        self.assertIn('<p class="page-head-sub" id="squads-summary"></p>', html)
        self.assertNotIn(".summary", nav)
        for name in ("css/010-header.css", "css/090-phone.css", "css/490-touch-header.css", "css/800-nav-room.css"):
            self.assertNotIn(".summary", read(name), name)

    def test_board_keys_are_under_on_the_board(self):
        sections = {t: "\n".join(e) for _, t, e in board_files.board_assets.shortcut_sections()}
        anywhere, board = sections["Anywhere"], sections["On the board"]
        for key in ("<kbd>/</kbd>", "<kbd>Shift</kbd> + <kbd>V</kbd>", "<dt><kbd>V</kbd></dt>",
                    "<kbd>Ctrl</kbd> + <kbd>B</kbd>"):
            self.assertIn(key, board)
            self.assertNotIn(key, anywhere)
        self.assertIn("<dd>Clear the search box</dd>", board)
        self.assertIn("<dd>Close a dialog or menu</dd>", anywhere)
        order = [t for _, t, _ in board_files.board_assets.shortcut_sections()]
        self.assertEqual(order[:3], ["Anywhere", "On the board", "On a card"])


def key(b, k, code, vk, mods=0, text=None):
    """A real key press through CDP (mods: 1 Alt, 2 Ctrl, 4 Cmd, 8 Shift)."""
    for t in ("keyDown", "keyUp"):
        params = dict(type=t, key=k, code=code, windowsVirtualKeyCode=vk, modifiers=mods)
        if t == "keyDown" and text:
            params["text"] = text
        b.cdp.call("Input.dispatchKeyEvent", **params)


def add_entry(conn):
    from pmtool import kb
    kb.add_entry(conn, "demo", "kb-entry-place", "An entry whose view keeps the header still",
                 summary="The entry view is a view like the others.")


class _Sweep(unittest.TestCase):
    """The header on every view at every desktop width, for one pointer."""
    touch = False

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=20, prepare=add_entry)

    def simple(self, on):
        b = self.b
        if bool(b.js(SIMPLE)) != on:
            b.click(4, 880)
            plain_key(b, "m")
            b.wait(SIMPLE if on else "!" + SIMPLE, 5)
            time.sleep(0.2)

    def state(self, big):
        b = self.b
        if big:
            b.js(BIG_COUNTS)
        time.sleep(0.15)  # the fit runs on the next frame after a header change
        # On a loaded machine a late count or font refits the row later:
        # the same twice, 0.3 s apart (at most 5 s).
        got, end = b.js(STATE), time.monotonic() + 5
        while time.monotonic() < end:
            time.sleep(0.3)
            again = b.js(STATE)
            if again == got:
                break
            got = again
        return got

    def sweep(self):
        b, touch = self.b, self.touch
        for simple in (False, True):
            for big in (False, True):
                for w in WIDTHS:
                    with self.subTest(simple=simple, big=big, w=w):
                        b.size(w, 900, touch=touch)
                        b.open("/")
                        self.simple(simple)
                        board = self.state(big)
                        self.assertIsNotNone(board["kb"], "Knowledge on the Board")
                        self.assertIsNotNone(board["rm"], "Roadmap on the Board")
                        self.assertEqual(board["afterInsights"], "nav-skills")
                        if board["ins"] is None:
                            # It gives way only once every step is taken.
                            self.assertIn("pickers", board["room"].split(), board)
                        self.assertEqual(b.js(HEADER_ROWS), {"rows": 1, "overflow": False})
                        if w == 1024 and big and not simple:
                            b.shot("nav-room-board-%s-1024-big" % ("touch" if touch else "mouse"))
                        for path, sel in VIEWS[1:] + VIEWS[:1]:
                            # Real mouse clicks on the header's links where they show.
                            if sel and b.js(VISIBLE % sel):
                                b.click(*b.center(sel))
                                b.wait("location.pathname === %r" % path, 5)
                                time.sleep(0.5)
                            else:
                                b.open(path)
                                if "#entry=" in path:
                                    b.wait("!!document.querySelector('.kb-entry-title')", 10)
                            got = self.state(big)
                            # The same place on every view, Insights included where
                            # the Board shows it; on /insights it always shows.
                            self.assertIsNotNone(got["kb"], path)
                            if board["ins"] is not None or path == "/insights":
                                self.assertIsNotNone(got["ins"], path)
                            # Not a pixel off (1 for rounding): the current view is
                            # not heavier than the others (css/870-view-links-place.css).
                            if board["ins"] is not None:
                                self.assertLessEqual(abs(got["ins"] - board["ins"]), 1, (path, got, board))
                            self.assertIsNotNone(got["rm"], path)
                            self.assertLessEqual(abs(got["rm"] - board["rm"]), 1, (path, got, board))
                            self.assertLessEqual(abs(got["kb"] - board["kb"]), 1, (path, got, board))
                            self.assertEqual(got["h"], board["h"], path)  # the header's height
                            # The same steps, so the same items shown (board-nits-from-
                            # demo-shots: the Roadmap showed the mode switch and the
                            # live word at 1440 px where the Board did not).
                            # (Simple view keeps its own short row: the current
                            # page's button shows there.)
                            if not simple:
                                self.assertEqual(got["room"], board["room"], (path, w, big, got, board))
                                self.assertEqual(got["shown"], {**board["shown"], ".closed-show": got["shown"][".closed-show"]},
                                                 (path, got, board))
                                if board["ins"] is None and path != "/insights":
                                    self.assertIsNone(got["ins"], (path, got, board))
                            self.assertEqual(b.js(HEADER_ROWS), {"rows": 1, "overflow": False}, path)
        self.simple(False)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestNavLinkEveryViewMouse(_Sweep):
    touch = False

    def test_same_place_on_every_view(self):
        self.sweep()

    def test_steps_only_as_far_as_needed(self):
        b = self.b
        # Room to spare: no step. A full row: the first steps, in order, and
        # more of them on a narrower row (Roadmap and Knowledge, widest counts).
        from_js = re.search(r"export var STEPS = (\[.*?\]);", read("nav-room.js")).group(1)
        steps = [s.strip(' "') for s in from_js.strip("[]").split(",")]
        taken = {}
        for w in (1920, 1600, 1440, 1280, 1024):
            with self.subTest(w=w):
                b.size(w, 900)
                b.open("/")
                room = self.state(True)["room"].split()
                self.assertEqual(room, steps[:len(room)])
                taken[w] = len(room)
        # No step at 1920; the most at 1024. (Not strictly more on every
        # narrower row: below 1440 px the words are gone anyway, so 1280
        # can need fewer steps than 1440.)
        self.assertEqual(taken[1920], 0)
        self.assertEqual(taken[1024], max(taken.values()))
        self.assertLessEqual(taken[1600], taken[1280])
        # Off the Board the row takes the Board's steps (board-nits-from-
        # demo-shots): the same items show on every view, though it has room.
        b.size(1024, 900)
        b.open("/")
        board = self.state(True)["room"]
        for path in ("/squads", "/settings", "/kb"):
            b.open(path)
            self.assertEqual(self.state(True)["room"], board, path)
        # Every accessible name stays while the words and labels are hidden.
        b.size(1024, 900)
        b.open("/")
        self.state(True)
        self.assertIn("Inbox", b.js("document.getElementById('inbox-open').textContent"))
        self.assertIn("demo", b.js("document.getElementById('project').closest('label').textContent"))
        self.assertIn("Needs you", b.js("document.getElementById('needs').textContent"))

    def test_survives_a_poll(self):
        from pmtool import comments, db
        b = self.b
        b.size(1024, 900)
        b.open("/")
        before = self.state(True)
        self.assertIsNotNone(before["kb"])
        conn = db.connect(b.db_path)
        try:
            slug = db.list_tasks(conn, "demo")[0]["slug"]
            comments.add_comment(conn, "demo", slug, "A poll comes in.")
        finally:
            conn.close()
        # Watch it through the re-render: the link never disappears.
        seen = b.js("""new Promise(r => { const k = document.querySelector('a.plugin-nav'), out = [];
          const t0 = performance.now(); (function f() { out.push(k.getClientRects().length > 0);
            if (performance.now() - t0 < 4500) requestAnimationFrame(f); else r(out); })(); })""")
        self.assertTrue(all(seen), "the link flickered")
        b.js(BIG_COUNTS)
        time.sleep(0.2)
        self.assertEqual(b.js(STATE), before)
        b.shot("nav-room-board-mouse-1024-after-poll")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestNavLinkEveryViewTouch(_Sweep):
    touch = True

    def test_same_place_on_every_view(self):
        self.sweep()

    def test_targets_stay_44(self):
        b = self.b
        for w in (1024, 1280):
            b.size(w, 900, touch=True)
            b.open("/")
            self.state(True)
            small = b.js("[...document.querySelectorAll('header.top .bar :is(button, a, select)')]"
                         ".filter(n => n.offsetParent && n.getBoundingClientRect().width > 2"
                         " && !n.closest('h1') && n.getBoundingClientRect().height < 43.5).map(n => n.id)")
            self.assertEqual(small, [], w)

    def test_phone_keeps_it_in_the_filters_row(self):
        b = self.b
        b.size(390, 844, touch=True)
        for path in ("/", "/squads", "/kb"):
            with self.subTest(path=path):
                b.open(path)
                self.assertFalse(b.js(VISIBLE % "header.top nav.views a.plugin-nav"))
                b.click(*b.center("#filters-toggle"))
                b.wait("document.querySelector('header.top').classList.contains('filters-open')", 5)
                self.assertTrue(b.js(VISIBLE % "header.top a.plugin-nav-row"))
                self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                if path == "/":
                    b.shot("nav-room-phone-390-filters")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSquadsSummaryHeight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=20)

    def test_header_keeps_its_height(self):
        # The header on /squads is the Board's height; the summary is the
        # Squads page head's sentence, not a header item.
        b = self.b
        for touch in (False, True):
            for w in WIDTHS:
                for simple in (False, True):
                    with self.subTest(touch=touch, w=w, simple=simple):
                        b.size(w, 900, touch=touch)
                        b.open("/")
                        if bool(b.js(SIMPLE)) != simple:
                            b.click(4, 880)
                            plain_key(b, "m")
                            b.wait(SIMPLE if simple else "!" + SIMPLE, 5)
                        h = b.js("document.querySelector('header.top .bar').getBoundingClientRect().height")
                        b.click(*b.center("#nav-squads"))
                        b.wait("location.pathname === '/squads'", 5)
                        time.sleep(0.5)
                        got = b.js("""(() => { const s = document.getElementById('squads-summary');
                          return { h: document.querySelector('header.top .bar').getBoundingClientRect().height,
                                   inHead: !!s.closest('#squads-view .page-head'), text: s.textContent,
                                   inBar: !!document.querySelector('header.top .summary') }; })()""")
                        self.assertEqual(got["h"], h)
                        self.assertTrue(got["inHead"])
                        self.assertFalse(got["inBar"])
                        self.assertRegex(got["text"], r"^(Nothing needs you\. \d+ squads?[:.]|.+ (is|are) waiting "
                                                      r"for you|.+ needs? a resume|.+ can't be woken)")
                        if w == 1024 and simple and not touch:
                            b.shot("squads-simple-1024")
        b.click(4, 880)
        if b.js(SIMPLE):
            plain_key(b, "m")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestShortcutsWhereTheyWork(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=12)

    def setUp(self):
        self.b.size(1280, 900)

    def at(self, path):
        b = self.b
        b.open(path)
        time.sleep(0.4)
        b.click(4, 880)  # nothing focused
        b.js("document.activeElement && document.activeElement.blur(), 1")

    def board_keys(self):
        """What each board-only key did: [/, Shift+V, V, Ctrl+B]."""
        b, out = self.b, []
        key(b, "/", "Slash", 191, text="/")
        time.sleep(0.2)
        out.append(b.js("document.activeElement.id === 'filter-q'"))
        b.js("document.activeElement.blur(), 1")
        key(b, "V", "KeyV", 86, mods=8, text="V")
        time.sleep(0.3)
        out.append(b.js("document.getElementById('display-btn').getAttribute('aria-expanded') === 'true'"))
        b.key("Escape")
        time.sleep(0.3)
        b.click(4, 880)
        key(b, "v", "KeyV", 86, text="v")
        time.sleep(0.3)
        out.append(b.js("document.getElementById('views-btn').getAttribute('aria-expanded') === 'true'"))
        b.key("Escape")
        time.sleep(0.3)
        b.click(4, 880)
        layout = "document.getElementById('board').getAttribute('data-layout') || ''"
        was = b.js(layout)
        key(b, "b", "KeyB", 66, mods=2)
        time.sleep(0.4)
        out.append(b.js(layout) != was)
        if out[-1]:
            key(b, "b", "KeyB", 66, mods=2)  # back to the board
            b.wait(layout + " === %r" % was, 5)
        return out

    def test_board_keys_work_only_on_the_board(self):
        self.at("/")
        self.assertEqual(self.board_keys(), [True, True, True, True])
        for path in ("/squads", "/insights", "/triage", "/inbox", "/settings", "/kb"):
            with self.subTest(path=path):
                self.at(path)
                self.assertEqual(self.board_keys(), [False, False, False, False])
                self.assertEqual(self.b.js("location.pathname"), path)

    def test_anywhere_keys_work_off_the_board(self):
        b = self.b
        go = {"s": "/settings", "i": "/inbox", "t": "/triage", "n": "/insights", "k": "/kb"}
        for path in ("/squads", "/settings", "/kb"):
            with self.subTest(path=path):
                # ? opens the help; Esc closes it.
                self.at(path)
                key(b, "?", "Slash", 191, mods=8, text="?")
                b.wait("document.getElementById('shortcuts').open", 5)
                b.key("Escape")
                b.wait("!document.querySelector('dialog[open]')", 5)
                time.sleep(0.3)
                # Ctrl+K opens the command menu; again closes it.
                key(b, "k", "KeyK", 75, mods=2)
                b.wait("!!document.querySelector('dialog[open]')", 5)
                key(b, "k", "KeyK", 75, mods=2)
                b.wait("!document.querySelector('dialog[open]')", 5)
                time.sleep(0.3)
                # C asks the PM.
                b.click(4, 880)
                plain_key(b, "c")
                b.wait("document.getElementById('ask').open", 5)
                b.key("Escape")
                b.wait("!document.querySelector('dialog[open]')", 5)
                time.sleep(0.3)
                # M turns Simple view on and off.
                b.click(4, 880)
                plain_key(b, "m")
                b.wait(SIMPLE, 5)
                plain_key(b, "m")
                b.wait("!" + SIMPLE, 5)
        # G then a letter goes to that page from off the Board.
        for letter, dest in go.items():
            with self.subTest(go=letter):
                self.at("/squads" if dest != "/squads" else "/settings")
                plain_key(b, "g")
                plain_key(b, letter)
                b.wait("location.pathname === %r" % dest, 5)

    def test_help_shows_the_section(self):
        b = self.b
        self.at("/squads")
        key(b, "?", "Slash", 191, mods=8, text="?")
        b.wait("document.getElementById('shortcuts').open", 5)
        time.sleep(0.4)
        # The dialog is grouped (keys-help.js): three group headings, the
        # served sections as h4s under them, Anywhere and On the board first.
        groups = b.js("[...document.querySelectorAll('#shortcuts h3')].map(h => h.textContent)")
        self.assertEqual(groups[:3], ["Anywhere and on the board", "Cards", "Pages and dialogs"])
        heads = b.js("[...document.querySelectorAll('#shortcuts h4')].map(h => h.textContent)")
        self.assertEqual(heads[:2], ["Anywhere", "On the board"])
        self.assertIn("On a card", heads)
        sec = """(() => { const h = [...document.querySelectorAll('#shortcuts h4')].find(h => h.textContent === %r);
          return h.nextElementSibling.textContent; })()"""
        board, anywhere = b.js(sec % "On the board"), b.js(sec % "Anywhere")
        for word in ("Search tasks", "Display options", "Views:", "Switch between the board and the list"):
            self.assertIn(word, board)
            self.assertNotIn(word, anywhere)
        b.shot("shortcuts-help-on-the-board")
        b.key("Escape")


if __name__ == "__main__":
    unittest.main()
