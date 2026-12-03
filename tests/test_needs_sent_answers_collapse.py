"""The Needs you receipt list, driven with real keys and clicks in Chrome."""
import unittest
from contextlib import closing

from pmtool import db, needs_ask
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_needs_ask_board import P, digit, enter, key, seed

TOGGLE = ".needs-sent-toggle"
TOGGLE_JS = "document.querySelector('.needs-sent-toggle')"
LIST = "document.getElementById('needs-sent-list')"
FOCUSED = "document.activeElement === " + TOGGLE_JS


def seed_receipts(conn):
    seed(conn)
    needs_ask.answer(conn, P, "task:n-drop", [{"selected": ["Merge it"]}])
    db.upsert_project(conn, "other")
    db.upsert_project(conn, "empty")
    for slug in ("first", "second"):
        db.add_task(conn, "other", slug, slug.capitalize())
        db.update_task(conn, "other", slug, status="review", owner="you", branch="pm/" + slug)
        needs_ask.answer(conn, "other", "task:" + slug, [{"selected": ["Merge it"]}])


class TestNeedsSentAnswersStatic(unittest.TestCase):
    def test_receipt_fold_uses_the_board_storage_helpers(self):
        source = board_files.read("needs-rows.js")
        self.assertIn('import { readLocal, writeLocal } from "/prefs.js";', source)
        self.assertIn('var SENT_KEY = "pm-needs-sent-collapsed";', source)
        self.assertIn("var sentCollapsed = readLocal(SENT_KEY) === true;", source)
        self.assertIn("writeLocal(SENT_KEY, sentCollapsed);", source)

    def test_control_points_at_the_hidden_list(self):
        source = board_files.read("needs-rows.js")
        self.assertIn('el("button", "needs-sent-toggle")', source)
        self.assertIn('toggle.type = "button";', source)
        self.assertIn('toggle.setAttribute("aria-controls", ul.id);', source)
        self.assertIn('toggle.setAttribute("aria-expanded", String(!sentCollapsed));', source)
        self.assertIn("ul.hidden = sentCollapsed;", source)


class NeedsSentChromeCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=6, prepare=seed_receipts)

    def load(self, w=1024, mode="light", project=P):
        self.b.size(w, 844 if w == 390 else 900, touch=w == 390)
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": mode}])
        self.b.open("/?project=" + project, rendered=False)
        if project != "empty":
            self.b.wait("!!" + TOGGLE_JS, 10)

    def tab_to(self, focused):
        for _ in range(80):
            if self.b.js(focused):
                return
            self.b.key("Tab")
        self.fail("Tab did not reach " + focused)

    def click(self, selector):
        self.b.js("document.querySelector(%r).scrollIntoView({block: 'center'})" % selector)
        self.b.click(*self.b.center(selector))

    def assert_fold(self, label, collapsed):
        self.b.wait("%s?.textContent === %r" % (TOGGLE_JS, label), 10)
        self.assertEqual(self.b.js(TOGGLE_JS + ".getAttribute('aria-expanded')"), str(not collapsed).lower())
        self.assertEqual(self.b.js(TOGGLE_JS + ".getAttribute('aria-controls')"), "needs-sent-list")
        self.assertEqual(self.b.js(LIST + ".hidden"), collapsed)
        self.assertEqual(self.b.js(LIST + ".getBoundingClientRect().height === 0"), collapsed)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestNeedsSentAnswersInChrome(NeedsSentChromeCase):
    def test_controls_at_every_width_in_both_themes(self):
        b = self.b
        for width in (390, 1024, 1440):
            for theme in ("light", "dark"):
                with self.subTest(width=width, theme=theme):
                    self.load(width, theme)
                    self.assert_fold("Hide answers", False)
                    self.tab_to(FOCUSED)
                    self.assertTrue(b.js(TOGGLE_JS + ".matches(':focus-visible')"))
                    self.assertEqual(b.js("getComputedStyle(" + TOGGLE_JS + ").outlineStyle"), "solid")
                    self.assertGreaterEqual(b.js(TOGGLE_JS + ".offsetHeight"), 44 if width == 390 else 24)
                    enter(b)
                    self.assert_fold("Show 1 answer", True)
                    self.assertTrue(b.js(FOCUSED))
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                    b.key("Tab")
                    self.assertFalse(b.js("document.activeElement.classList.contains('needs-undo')"))
                    b.key("Tab", shift=True)
                    self.assertTrue(b.js(FOCUSED))
                    b.shot("needs-sent-%s-%s-collapsed" % (width, theme))
                    b.js("window.beforeReload = true")
                    b.cdp.call("Page.reload")
                    b.wait("!window.beforeReload && " + TOGGLE_JS + "?.textContent === 'Show 1 answer'", 10)
                    self.assert_fold("Show 1 answer", True)
                    self.click(TOGGLE)
                    self.assert_fold("Hide answers", False)
                    self.assertTrue(b.js(FOCUSED))
                    self.assertTrue(b.js("!!document.querySelector('.needs-undo').offsetHeight"))
                    self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
                    b.shot("needs-sent-%s-%s-expanded" % (width, theme))
                    key(b, " ", vk=32, text=" ", code="Space")
                    self.assert_fold("Show 1 answer", True)
                    self.assertTrue(b.js(FOCUSED))
                    key(b, " ", vk=32, text=" ", code="Space")
                    self.assert_fold("Hide answers", False)

    def test_project_changes_keep_the_fold_and_use_that_projects_count(self):
        b = self.b
        self.load()
        self.click(TOGGLE)
        self.assert_fold("Show 1 answer", True)
        for project, label in (("other", "Show 2 answers"), ("empty", None),
                               (P, "Show 1 answer")):
            b.wait("[...document.getElementById('project').options].some(o => o.value === %r)"
                   % project, 10)
            b.js("(() => { const p = document.getElementById('project'); p.value = %r;"
                 " p.dispatchEvent(new Event('change', {bubbles: true})); })()" % project)
            if label:
                self.assert_fold(label, True)
            else:
                b.wait("!document.querySelector('.needs-sent')", 10)
        self.click(TOGGLE)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestNeedsSentActionFocusInChrome(NeedsSentChromeCase):
    def test_send_and_pending_undo_while_collapsed(self):
        b = self.b
        self.load()
        self.click(TOGGLE)
        self.assert_fold("Show 1 answer", True)
        row = "document.activeElement.dataset.id === '%s--n-rev'" % P
        self.tab_to("document.activeElement.classList.contains('needs-row')")
        for _ in range(3):
            if b.js(row):
                break
            key(b, "ArrowDown", vk=40)
        self.assertTrue(b.js(row))
        digit(b, 1)
        b.wait("document.activeElement.classList.contains('needs-send')")
        enter(b)
        self.assert_fold("Show 2 answers", True)
        b.wait(FOCUSED, 10)

        # A poll replaces the receipt box when the PM reads the older answer.
        b.js("window.beforePoll = " + TOGGLE_JS)
        height = b.js("document.getElementById('needs-strip').offsetHeight")
        with closing(db.connect(b.db_path)) as conn:
            older = [a for a in needs_ask.unread_for_pm(conn, P) if a["task"] == "n-drop"]
            self.assertEqual(len(older), 1)
            needs_ask.mark_read(conn, P, older)
        b.wait("!!document.querySelector('.needs-sent-state[data-read=\"1\"]')"
               " && window.beforePoll !== " + TOGGLE_JS, 15)
        self.assert_fold("Show 2 answers", True)
        self.assertTrue(b.js(FOCUSED))
        self.assertEqual(b.js("document.getElementById('needs-strip').offsetHeight"), height)

        # Start Undo from the expanded list, then fold it before Undo returns.
        enter(b)
        self.assert_fold("Hide answers", False)
        self.tab_to("document.activeElement.classList.contains('needs-undo')")
        b.js("""(() => {
          const fetch = window.fetch;
          window.fetch = function (url, options) {
            if (!url.endsWith('/undo')) return fetch(url, options);
            window.fetch = fetch;
            return new Promise(resolve => {
              window.finishUndo = () => resolve(fetch(url, options));
            });
          };
        })()""")
        enter(b)
        b.wait("typeof window.finishUndo === 'function'")
        self.click(TOGGLE)
        self.assert_fold("Show 2 answers", True)
        self.assertTrue(b.js(FOCUSED))
        b.js("window.finishUndo()")
        self.assert_fold("Show 1 answer", True)
        b.wait(row, 15)
        self.assertEqual(b.js("document.activeElement.tabIndex"), 0)
