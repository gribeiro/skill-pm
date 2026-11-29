"""Two header and shortcut bugs (ask-shortcut-every-view):

- ``C`` opens Ask the PM on every view where asking is possible (ask.js
  canAsk), not only the Board, with the same guards: not while typing, not
  with a dialog or a menu open, not with Shift, Ctrl, Cmd or Alt. Esc closes
  it and leaves the user on the same view.
- The Knowledge header link (the built-in kb plugin's board.navLink) stays on
  Squads wherever it shows on the Board. /squads's summary line took the
  spacer's place in the row and gave up room by wrapping; plugin-pages.js
  fit() counted it as a fixed-size item, so any link that narrowed it was
  refused. (Since design-page-heads-meta the summary is in the Squads page
  head, not the row.)

Static checks always run; the Chrome checks need PM_BROWSER_TESTS=1 (and
Chrome); PM_SHOTS_DIR=<dir> keeps their screenshots."""
import re
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import BIG_COUNTS, HEADER_ROWS, Browser

read = board_files.read

KNOWLEDGE = ("(() => { const a = document.querySelector('header.top nav.views a.plugin-nav');"
             " return !!a && a.getClientRects().length > 0; })()")
ASK_OPEN = "document.getElementById('ask').open"
SIMPLE = "document.documentElement.hasAttribute('data-simple')"


class TestStatic(unittest.TestCase):
    def test_c_has_no_view_check(self):
        js = read("ask.js")
        handler = js[js.index('document.addEventListener("keydown"'):js.index("openAsk({ from: document.activeElement })")]
        self.assertNotIn("state.view", handler)
        self.assertIn("!canAsk()", handler)
        for guard in ("e.shiftKey", "e.ctrlKey", "e.metaKey", "e.altKey", "e.repeat", "typing(e.target)",
                      'dialog[open], [role="menu"]:not([hidden])'):
            self.assertIn(guard, handler)

    def test_help_lists_c_anywhere(self):
        html = read("shortcuts/200-ask.html")
        self.assertRegex(html, r'title="Anywhere" -->\s*<dt><kbd>C</kbd>')

    def test_fit_has_no_summary_to_treat_as_filler(self):
        # The summary was measured by its lines in nav-room.js until the
        # page heads pass (design-page-heads-meta) moved it out of the
        # header row into the Squads page head: the row has no filler now.
        js = read("nav-room.js")
        self.assertNotIn(".summary", js)
        self.assertNotIn("lines(b)", js)
        self.assertIn('id="squads-summary"', read("index.html"))


def plain_key(b, k, mods=0):
    """A real key press through CDP (user activation, as a person types)."""
    for t in ("keyDown", "keyUp"):
        params = dict(type=t, key=k, code="Key" + k.upper(), windowsVirtualKeyCode=ord(k.upper()), modifiers=mods)
        if t == "keyDown" and not mods & 2:
            params["text"] = k
        b.cdp.call("Input.dispatchKeyEvent", **params)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestAskKeyInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=12)

    def setUp(self):
        self.b.size(1280, 900)

    def press_c_on(self, path):
        b = self.b
        b.open(path)
        time.sleep(0.4)
        b.click(4, 880)  # an empty part of the page: nothing focused
        b.js("document.activeElement && document.activeElement.blur(), 1")
        plain_key(b, "c")
        return b

    def test_c_opens_ask_on_every_view(self):
        for path in ("/", "/squads", "/inbox", "/insights", "/triage", "/settings", "/kb"):
            with self.subTest(path=path):
                b = self.press_c_on(path)
                b.wait(ASK_OPEN, 5)
                self.assertEqual(b.js("document.getElementById('ask-h').textContent"), "Ask the PM")
                if path in ("/squads", "/inbox"):
                    time.sleep(0.4)  # the open transition
                    b.shot("ask-on-" + path[1:])
                b.key("Escape")
                b.wait("!" + ASK_OPEN, 5)
                self.assertEqual(b.js("location.pathname").rstrip("/") or "/", path)
                time.sleep(0.3)

    def test_focus_comes_back_and_the_view_stays(self):
        b = self.b
        b.open("/squads")
        time.sleep(0.4)
        b.js("document.getElementById('nav-board').focus(), 1")
        plain_key(b, "c")
        b.wait(ASK_OPEN, 5)
        b.key("Escape")
        b.wait("!" + ASK_OPEN, 5)
        self.assertEqual(b.js("document.activeElement.id"), "nav-board")
        self.assertEqual(b.js("location.pathname"), "/squads")

    def test_guards_hold_off_the_board(self):
        b = self.b
        # Typing in a field: the C goes into the field.
        for path, field in (("/kb", "kb-q"), ("/settings", "set-goal")):
            b.open(path)
            b.wait("!!document.getElementById(%r)" % field, 5)
            time.sleep(0.3)
            b.click(*b.center("#" + field))
            b.wait("document.activeElement.id === %r" % field, 5)
            before = b.js("document.getElementById(%r).value" % field)
            plain_key(b, "c")
            time.sleep(0.3)
            self.assertFalse(b.js(ASK_OPEN), path)
            self.assertEqual(b.js("document.getElementById(%r).value" % field), before + "c")
            b.js("document.getElementById(%r).blur(), 1" % field)
        b.open("/squads")
        time.sleep(0.4)
        # A dialog open (the shortcuts help): C does nothing.
        b.click(4, 880)
        for t in ("keyDown", "keyUp"):
            params = dict(type=t, key="?", code="Slash", windowsVirtualKeyCode=191, modifiers=8)
            if t == "keyDown":
                params["text"] = "?"
            b.cdp.call("Input.dispatchKeyEvent", **params)
        b.wait("document.getElementById('shortcuts').open", 5)
        plain_key(b, "c")
        time.sleep(0.3)
        self.assertFalse(b.js(ASK_OPEN))
        b.key("Escape")
        b.wait("!document.querySelector('dialog[open]')", 5)
        # Modifiers: Shift, Ctrl, Alt, Cmd + C do nothing.
        for mods in (8, 2, 1, 4):
            plain_key(b, "c", mods)
            time.sleep(0.2)
            self.assertFalse(b.js(ASK_OPEN), mods)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestKnowledgeLinkInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=20)

    def shown(self, big=True):
        b = self.b
        if big:
            b.js(BIG_COUNTS)
        time.sleep(0.15)  # fit() runs on the next frame after a header change
        return b.js(KNOWLEDGE)

    def go(self, sel):
        b = self.b
        b.click(*b.center(sel))
        time.sleep(0.6)

    def simple(self, on):
        b = self.b
        if bool(b.js(SIMPLE)) != on:
            b.click(4, 880)
            plain_key(b, "m")
            b.wait(SIMPLE if on else "!" + SIMPLE, 5)

    def test_same_on_every_view_at_desktop_widths(self):
        b, seen = self.b, []
        for touch in (False, True):
            for simple in (False, True):
                for w in (1024, 1279, 1280, 1439, 1440, 1599, 1600, 1920):
                    with self.subTest(touch=touch, simple=simple, w=w):
                        b.size(w, 900, touch=touch)
                        b.open("/")
                        self.simple(simple)
                        on_board = self.shown()
                        seen.append(on_board)
                        for sel, path in (("#nav-squads", "/squads"), ("#nav-insights", "/insights"),
                                          ("a.plugin-nav", "/kb"), ("#nav-board", "/"), ("#nav-squads", "/squads")):
                            # A link that gave way (Insights on the Board at 1024 px)
                            # is opened by its address.
                            if b.js("(n => !!n && n.getClientRects().length > 0)(document.querySelector(%r))" % sel):
                                self.go(sel)
                            else:
                                b.open(path)
                            self.assertEqual(b.js("location.pathname"), path)
                            # Where it shows on the Board it shows here too. The
                            # Board's row is the fullest, so other views may show it
                            # where the Board can't (1024 px with a mouse).
                            if path == "/" or on_board:
                                self.assertEqual(self.shown(), on_board, path)
                            self.assertEqual(b.js(HEADER_ROWS), {"rows": 1, "overflow": False}, path)
                        # /squads opened directly (reload).
                        b.open("/squads")
                        self.assertTrue(self.shown() or not on_board, "reload")
                        if not touch and not simple and w == 1280:
                            b.shot("knowledge-on-squads-1280")
        self.simple(False)
        self.assertGreater(seen.count(True), 8)  # the sweep did see it on the Board

    def test_other_pages_match_the_board(self):
        b = self.b
        for w in (1024, 1440):
            b.size(w, 900)
            b.open("/")
            on_board = self.shown()
            for path in ("/triage", "/inbox", "/settings"):
                with self.subTest(w=w, path=path):
                    b.open(path)
                    # These pages have fewer header items: the link is at
                    # least as shown as on the Board.
                    self.assertTrue(self.shown() or not on_board)

    def test_survives_a_poll_on_squads(self):
        from pmtool import comments, db
        b = self.b
        b.size(1280, 900)  # shows on the Board with the demo's counts
        b.open("/")
        self.assertTrue(self.shown(big=False))
        self.go("#nav-squads")
        self.assertTrue(self.shown(big=False))
        conn = db.connect(b.db_path)
        try:
            slug = db.list_tasks(conn, "demo")[0]["slug"]
            comments.add_comment(conn, "demo", slug, "A poll comes in.")
        finally:
            conn.close()
        time.sleep(4.5)  # the board polls every 2 s and re-renders on the event
        self.assertEqual(b.js("location.pathname"), "/squads")
        self.assertTrue(self.shown(big=False))
        b.shot("knowledge-on-squads-after-poll-1280")

    def test_phone_keeps_it_in_the_filters_row(self):
        b = self.b
        b.size(390, 844, touch=True)
        for path in ("/", "/squads", "/insights"):
            with self.subTest(path=path):
                b.open(path)
                self.assertFalse(b.js(KNOWLEDGE))
                self.assertTrue(b.js("!!document.querySelector('header.top a.plugin-nav-row')"))
                self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))


if __name__ == "__main__":
    unittest.main()
