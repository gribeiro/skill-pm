"""QA Sprint 18's board and docs bugs (fix-s18-board-docs):

1. Header (qa-bug-nav-later-link-stays-after-one-gives-way): the shown view
   links are always the first ones in the views' order, plus the current
   page's, which never gives way (nav-room.js): once a link does not fit,
   no narrower link after it shows.
2. Ellipses (qa-bug-phone-sprint-name-cut-mid-word,
   qa-bug-ellipsis-cuts-words-in-update-and-triage): the folded strip's
   sprint name on a phone, the sprint update line and Triage's task names
   end at a word (word-fit.js, shared with the theme gallery), the whole
   text stays the title and the accessible name.
3. The command menu's "Show requests to the PM" on a phone opens the Ask
   the PM box (qa-bug-phone-show-requests-command-does-nothing).
4. The docs say what the board shows (qa-bug-docs-readme-pass2,
   qa-bug-docs-readme-agents-pass2,
   qa-bug-docs-contributing-shortcut-sections).

Static checks always run; the Chrome checks need PM_BROWSER_TESTS=1 (and
Chrome); PM_SHOTS_DIR=<dir> keeps their screenshots."""
import html
import pathlib
import re
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import BIG_COUNTS, Browser

read = board_files.read
ROOT = pathlib.Path(__file__).resolve().parents[1]

# The fit links in the views and which show: the invariant of the fix.
LINKS = """(() => [...document.querySelectorAll('header.top nav.views > a[data-nav-fit]')].map(a => ({
  id: a.id || a.textContent.trim(), current: a.getAttribute('aria-current') === 'page',
  own: getComputedStyle(a).display === 'none' && !a.classList.contains('nav-nofit'),
  shown: a.getClientRects().length > 0 })))()"""


def prefix_breaches(links):
    """Links shown after a link that gave way (the current page's aside)."""
    out, gone = [], None
    for ln in links:
        if ln["current"] or ln["own"]:
            continue
        if not ln["shown"]:
            gone = gone or ln["id"]
        elif gone:
            out.append("%s shows after %s gave way" % (ln["id"], gone))
    return out


class TestStatic(unittest.TestCase):
    def test_nav_room_stops_at_the_first_link_that_gives_way(self):
        js = read("nav-room.js")
        self.assertIn("var level = floor, gone = false;", js)   # floor: 0, or the Board's steps off the Board
        self.assertIn("if (gone) return;", js)
        self.assertIn("if (!place(a)) level = top;", js)   # the current page's never gives way

    def test_one_word_fit_helper(self):
        wf = read("word-fit.js")
        self.assertIn("export function fitWords(node, text)", wf)
        self.assertIn("export function keepFitting(node, text, opts)", wf)
        self.assertIn('import { fitWords } from "/word-fit.js";', read("theme-gallery.js"))
        self.assertNotIn("function cut(", read("theme-gallery.js"))
        self.assertIn("ui.keepFitting(name, sc.title, { named: name });", read("sprint.js"))
        self.assertIn("ui.keepFitting(said, text);", read("sprint-updates.js"))
        self.assertIn("ui.keepFitting = keepFitting;", wf)
        self.assertIn('keepFitting(name, title || slug, { named: b, label: (prefix || "") + (title || slug) });',
                      read("triage-pane.js"))
        self.assertIn("-webkit-line-clamp: 2;", read("css/840-word-fit.css"))
        self.assertIn("/css/840-word-fit.css", board_files.board_assets.stylesheets())

    def test_requests_command_on_a_phone(self):
        js = read("requests.js")
        self.assertIn("run: function () { setTimeout(showRequests, 0); } });", js)
        self.assertIn("if (anchor(btn) || !ui.openAsk) { toggle(true); return; }", js)


class TestDocs(unittest.TestCase):
    def doc(self, name):
        return (ROOT / name).read_text(encoding="utf-8")

    def test_readme(self):
        readme = self.doc("README.md")
        self.assertIn('each with "Open on the board"', readme)
        self.assertIn('open.textContent = "Open on the board";', read("roadmap-rows.js"))
        self.assertNotIn('with "Open sprint"', readme)
        self.assertNotIn("(System / Light / Dark, in the header)", readme)
        self.assertIn("**Needs you:**", readme)

    def test_readme_agents_shortcut_groups(self):
        text = self.doc("README_AGENTS.md")
        anywhere = re.search(r"^- \*\*Anywhere:\*\*(.*)$", text, re.M).group(1)
        board = re.search(r"^- \*\*On the board:\*\*(.*)$", text, re.M).group(1)
        for key in ("`/`", "`Shift+V`", "`Ctrl+B`", "`V`"):
            self.assertNotIn(key, anywhere)
            self.assertIn(key, board)
        sections = {html.unescape(t): "\n".join(e) for _, t, e in board_files.board_assets.shortcut_sections()}
        self.assertIn("Shift</kbd> + <kbd>V", sections["On the board"])

    def test_readme_agents_settings_board_and_mode(self):
        text = self.doc("README_AGENTS.md")
        line = re.search(r"^- \*\*Board:\*\* in this order,(.*)$", text, re.M).group(1)
        labels = re.findall(r'switchRow\(\{ id: "[^"]+", label: "([^"]+)"', read("settings-board.js"))
        self.assertIn("Simple view", labels)
        for label in labels:
            self.assertIn('"%s"' % label, line)
        self.assertNotIn("buttons at the right of the header (labelled", text)

    def test_contributing_lists_the_board_sections(self):
        text = self.doc("CONTRIBUTING.md")
        for order, title, _ in board_files.board_assets.shortcut_sections():
            if order < 70:
                self.assertIn("`%s` %d" % (title, order), text)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestHeaderPrefixInChrome(unittest.TestCase):
    """The give-way order, asserted directly on every view and width, with
    a mouse and touch, normal and Simple view, demo and widest counts; and
    the case QA found, forced: a wide link before a narrow one."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=20)

    def simple(self, on):
        b = self.b
        if bool(b.js("document.documentElement.hasAttribute('data-simple')")) != on:
            b.js("import('/simple-view.js').then(m => m.setSimpleView(%s))" % ("true" if on else "false"))
            b.wait("document.documentElement.hasAttribute('data-simple') === %s" % ("true" if on else "false"))
            time.sleep(0.2)

    def test_shown_links_are_a_prefix_on_every_view(self):
        b, bad, seen = self.b, [], 0
        views = ("/", "/roadmap", "/squads", "/inbox", "/triage", "/settings", "/kb", "/insights")
        for touch in (False, True):
            for simple in (False, True):
                for path in views:
                    b.size(1920, 900, touch=touch)
                    b.open(path + "?project=demo")
                    self.simple(simple)
                    for w in (1920, 1600, 1440, 1280, 1024, 1023, 800, 641):
                        for big in (False, True):
                            b.size(w, 900, touch=touch)
                            if big:
                                b.js(BIG_COUNTS)
                            time.sleep(0.15)
                            links = b.js(LINKS)
                            seen += 1
                            tag = "%s %d %s%s%s" % (path, w, "touch" if touch else "mouse",
                                                    " simple" if simple else "", " big" if big else "")
                            bad += ["%s: %s" % (tag, x) for x in prefix_breaches(links)]
                            cur = [ln for ln in links if ln["current"] and not ln["own"]]
                            if cur and not cur[0]["shown"]:
                                bad.append("%s: the current page's link %s is hidden" % (tag, cur[0]["id"]))
                self.simple(False)
        self.assertGreater(seen, 400)
        self.assertEqual(bad, [])

    def test_a_wide_link_before_a_narrow_one(self):
        """QA's case: Knowledge goes while the narrower Insights after it
        would fit. A wide plugin-like link before Insights gives way, and
        so does every link after it."""
        b = self.b
        for touch in (False, True):
            with self.subTest(touch=touch):
                b.size(1440, 900, touch=touch)
                b.open("/squads?project=demo")
                self.assertTrue(b.js("document.getElementById('nav-insights').getClientRects().length > 0"))
                # A link far too wide for the row, before Insights, which fits.
                b.js("""(() => { const nav = document.querySelector('header.top nav.views');
                  const a = document.createElement('a'); a.href = '#wide'; a.id = 'nav-wide';
                  a.dataset.navFit = ''; a.textContent = 'A very long plugin page name';
                  a.style.minWidth = '900px';
                  nav.insertBefore(a, document.getElementById('nav-insights')); return 1; })()""")
                b.js("import('/nav-room.js').then(m => m.fitNav())")
                time.sleep(0.3)
                links = b.js(LINKS)
                ids = [ln["id"] for ln in links]
                self.assertLess(ids.index("nav-wide"), ids.index("nav-insights"))
                shown = {ln["id"]: ln["shown"] for ln in links}
                self.assertFalse(shown["nav-wide"], links)
                self.assertFalse(shown["nav-insights"], links)
                self.assertEqual(prefix_breaches(links), [])
                self.assertEqual(b.js("document.documentElement.scrollWidth <= innerWidth"), True)
                b.shot("fix-s18-header-wide-link-1440-%s" % ("touch" if touch else "mouse"))


LONG_UPDATE = ("Transcripts need another pass; the model form is waiting on review, and the phone"
               " layout waits for offline reading.")


def strip_prepare(conn):
    from pmtool import db, sprint_updates, triage
    sprint_updates.add_sprint_update(conn, "demo", "Board polish", "at-risk", LONG_UPDATE)
    slug = db.list_tasks(conn, "demo")[0]["slug"]
    conn.execute("UPDATE tasks SET title = ? WHERE project = 'demo' AND slug = ?",
                 ("Comment thread on the detail sheet keeps its draft while the board polls", slug))
    conn.commit()
    triage.add_item(conn, "demo", "The thread loses focus", "Seen on a phone.", from_task=slug)


ENDS = """(sel => { const n = document.querySelector(sel); if (!n) return null;
  return { text: n.textContent, title: n.title || '', fits: n.scrollWidth <= n.clientWidth + 1 &&
           n.scrollHeight <= n.clientHeight + 1, w: n.clientWidth }; })(%r)"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestWordsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=20, prepare=strip_prepare)

    def assert_whole_words(self, got, full):
        self.assertIsNotNone(got)
        self.assertTrue(got["fits"], got)
        if got["text"] == full:
            return
        self.assertTrue(got["text"].endswith("…"), got)
        kept = got["text"][:-1]
        self.assertTrue(full.startswith(kept), (got, full))
        self.assertRegex(full[len(kept):], r"^[\s,;:.]", "cut mid-word: %r" % got["text"])
        self.assertEqual(got["title"], full)

    def phone(self, theme="light"):
        b = self.b
        b.cdp.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
        b.cdp.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": theme}])

    def test_phone_strip_shows_the_whole_short_name(self):
        b = self.b
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                self.phone(theme)
                b.open("/?project=demo")
                b.wait("document.getElementById('sprint-strip').classList.contains('compact')"
                       " && document.getElementById('sprint-name').textContent.length > 0")
                time.sleep(0.4)
                got = b.js(ENDS % "#sprint-name")
                self.assertEqual(got["text"], "Board polish", got)
                self.assertTrue(got["fits"], got)
                self.assertLessEqual(b.js("document.documentElement.scrollWidth"), 390)
                b.shot("fix-s18-phone-strip-390-%s" % theme)

    def test_phone_strip_cuts_a_long_name_at_a_word(self):
        b = self.b
        self.phone()
        b.open("/?project=demo")
        b.wait("document.getElementById('sprint-strip').classList.contains('compact')")
        full = "Board polish and the long tail of phone layout fixes"
        b.js("import('/word-fit.js').then(m => m.keepFitting(document.getElementById('sprint-name'), %r,"
             " { named: document.getElementById('sprint-name') }))" % full)
        time.sleep(0.3)
        got = b.js(ENDS % "#sprint-name")
        self.assert_whole_words(got, full)
        self.assertNotEqual(got["text"], full)
        self.assertEqual(b.js("document.getElementById('sprint-name').getAttribute('aria-label')"), full)
        # Opened, the strip has room: the whole name again, no label needed.
        b.js("document.querySelector('.sprint-toggle').click()")
        b.wait("!document.getElementById('sprint-strip').classList.contains('compact')")
        b.wait("document.getElementById('sprint-name').textContent === %r" % full)
        self.assertIsNone(b.js("document.getElementById('sprint-name').getAttribute('aria-label')"))
        b.shot("fix-s18-phone-strip-390-opened")

    def test_update_line_ends_at_a_word(self):
        b = self.b
        b.size(1440, 900)
        b.cdp.call("Emulation.setTouchEmulationEnabled", enabled=False, maxTouchPoints=1)
        for w in (1440, 1024):
            with self.subTest(w=w):
                b.size(w, 900)
                b.open("/?project=demo")
                b.wait("!!document.querySelector('#sprint-update-open .su-text')")
                time.sleep(0.4)
                got = b.js(ENDS % "#sprint-update-open .su-text")
                self.assert_whole_words(got, LONG_UPDATE)
                self.assertNotEqual(got["text"], LONG_UPDATE)   # too long for one line: cut
                self.assertIn(LONG_UPDATE, b.js("document.getElementById('sprint-update-open').getAttribute('aria-label')"))
        b.shot("fix-s18-update-line-1024")

    def test_triage_task_name_ends_at_a_word(self):
        b = self.b
        self.phone()
        b.open("/triage?project=demo")
        b.wait("!!document.querySelector('.triage-task-name')")
        time.sleep(0.4)
        full = "Comment thread on the detail sheet keeps its draft while the board polls"
        for n in range(b.js("document.querySelectorAll('.triage-task-name').length")):
            sel = ".triage-task-name"
            got = b.js("(() => { const n = document.querySelectorAll(%r)[%d]; return { text: n.textContent,"
                       " title: n.title || '', fits: n.scrollWidth <= n.clientWidth + 1,"
                       " label: n.closest('button').getAttribute('aria-label') }; })()" % (sel, n))
            self.assert_whole_words(got, full)
            if got["text"] != full:
                self.assertTrue(got["label"].endswith(full), got)
        b.shot("fix-s18-triage-390")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestRequestsCommandInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        def prepare(conn):
            from pmtool import requests_store as rq
            rq.add_request(conn, "demo", "Add a CSV export to the board")
        cls.b = Browser(cls, n_tasks=10, prepare=prepare)

    def run_command(self):
        b = self.b
        b.open("/?project=demo")
        b.wait("!!document.getElementById('requests-toggle')")
        time.sleep(0.5)
        b.cdp.call("Input.dispatchKeyEvent", type="keyDown", key="k", code="KeyK", windowsVirtualKeyCode=75,
                   modifiers=2)
        b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key="k", code="KeyK", windowsVirtualKeyCode=75,
                   modifiers=2)
        b.wait("!!document.querySelector('dialog#cmdk[open], #cmdk[open]')")
        b.cdp.call("Input.insertText", text="Show requests to the PM")
        time.sleep(0.4)
        b.key("Enter")
        time.sleep(0.8)
        return b.js("""(() => { const p = document.getElementById('requests-panel'), a = document.activeElement;
          return { drawn: !!p && !p.hidden && p.getClientRects().length > 0,
                   ask: !!document.querySelector('dialog#ask[open]'),
                   focusDrawn: !!a && a !== document.body && a.getClientRects().length > 0,
                   focusRow: !!a && !!a.closest('#ask .ask-recent') }; })()""")

    def test_phone_opens_ask_the_pm_with_the_list(self):
        b = self.b
        b.cdp.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
        b.cdp.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
        got = self.run_command()
        self.assertTrue(got["ask"], got)
        self.assertTrue(got["focusDrawn"], got)
        self.assertTrue(got["focusRow"], got)
        b.shot("fix-s18-requests-command-390")
        b.key("Escape")

    def test_mouse_still_opens_the_panel(self):
        b = self.b
        b.cdp.call("Emulation.setTouchEmulationEnabled", enabled=False, maxTouchPoints=1)
        b.size(1440, 900)
        got = self.run_command()
        self.assertTrue(got["drawn"] and not got["ask"], got)
        self.assertTrue(got["focusDrawn"], got)


if __name__ == "__main__":
    unittest.main()
