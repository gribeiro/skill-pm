"""Needs you: where the focus goes after Send and after Undo
(needs-focus-after-send-and-undo, static/needs-focus.js). Send takes the
row out of the list and Undo takes the receipt away; the focus used to end
on the page body. Now it lands on that answer's Undo after Send (the Tab
stop of the list when the answer has no receipt) and on the reopened row
after Undo, and stays there through the poll that follows. Static checks
always run; the Chrome checks need PM_BROWSER_TESTS=1 and drive the page
with real keys only at 390, 1024 and 1440 px, light and dark;
PM_SHOTS_DIR=<dir> keeps their screenshots."""
import json
import time
import unittest
from unittest import mock

from pmtool import db
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_needs_ask_board import P, digit, enter, key, seed

read = board_files.read


class TestNeedsFocusStatic(unittest.TestCase):
    def test_module_is_served_small_and_wired(self):
        self.assertIn("needs-focus.js", board_files.MODULES)
        js = read("needs-focus.js")
        self.assertTrue(js.startswith("// PM local board: "))
        self.assertLessEqual(len(js.splitlines()), 400)
        needs = read("needs.js")
        self.assertIn('focusAfter("sent", item.task && item.task.id); rerender();', needs)
        self.assertIn('focusAfter("undo", r.task.id); rerender();', needs)
        # The receipt names its task, so its Undo is found again by it.
        self.assertIn("li.dataset.task = r.task.id;", read("needs-rows.js"))

    def test_no_timer_guess(self):
        self.assertNotIn("setTimeout", read("needs-focus.js"))

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("focus", entry("needs-focus-after-send-and-undo"))


ACTIVE = """(function () {
  var a = document.activeElement;
  if (!a || a === document.body) return "body";
  var r = a.closest(".needs-sent-row");
  if (r) return "receipt:" + r.dataset.key + ":" + a.className;
  if (a.classList.contains("needs-row")) return "row:" + a.dataset.id;
  return a.tagName.toLowerCase() + "." + a.className;
})()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestNeedsFocusInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=6, prepare=seed)

    def conn(self):
        c = db.connect(self.b.db_path)
        self.addCleanup(c.close)
        return c

    def load(self, w, mode):
        b = self.b
        b.size(w, 900)
        b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": mode}])
        b.open("/?project=" + P)
        b.js("sessionStorage.setItem('pm-needs-expanded', '1'), 1")
        b.open("/?project=" + P)
        b.wait("document.querySelectorAll('#needs-list .needs-q').length >= 1", 10)
        time.sleep(0.3)
        return b

    def active(self):
        return self.b.js(ACTIVE)

    def tab_to_strip(self):
        """Tab from the top of the page to the strip's one Tab stop."""
        for _ in range(80):
            self.b.key("Tab")
            if self.active().startswith("row:"):
                return
        self.fail("Tab never reached the Needs you strip: " + self.active())

    def arrow_to(self, row_id):
        for _ in range(12):
            if self.active() == "row:" + row_id:
                return
            key(self.b, "ArrowDown", vk=40)
        self.fail("ArrowDown never reached %s: %s" % (row_id, self.active()))

    def assert_in_sight(self):
        """The focused control is on screen, not under the sticky header."""
        self.assertTrue(self.b.js(
            "(function () { var n = document.activeElement, r = n.getBoundingClientRect();"
            " var at = document.elementFromPoint(r.left + r.width / 2, r.top + Math.min(r.height / 2, 12));"
            " return !!at && n.contains(at); })()"), self.active())

    def cursor(self):
        return self.b.js("import('/core.js').then(c => c.state.latestId)")

    def after_poll(self, since):
        """Wait for the poll that brings the action's events, then a render."""
        self.b.wait("import('/core.js').then(c => c.state.latestId > %d)" % since, 15)
        time.sleep(0.6)

    def shot(self, name):
        self.b.shot("needs-focus-" + name)

    def test_1_send_lands_on_undo_and_undo_on_the_reopened_row_1024_light(self):
        b = self.load(1024, "light")
        rid = "%s--n-rev" % P
        self.tab_to_strip()
        self.arrow_to(rid)
        digit(b, 1)  # Merge it: focus on Send answer
        b.wait("document.activeElement.classList.contains('needs-send')")
        since = self.cursor()
        enter(b)  # Send: the button is disabled while it sends
        undo = "receipt:task:n-rev:needs-undo"
        b.wait("(%s) === %s" % (ACTIVE, json.dumps(undo)), 8)
        self.assert_in_sight()
        self.shot("1024-light-after-send")
        self.after_poll(since)
        self.assertEqual(self.active(), undo)
        since = self.cursor()
        enter(b)  # Undo, by its key
        # Until the poll brings the task back to you, the heading holds it.
        b.wait("!document.querySelector('.needs-sent-row[data-key=\"task:n-rev\"]')", 8)
        self.assertIn(self.active(), ("h2.needs-strip-title", "row:" + rid))
        b.wait("(%s) === %s" % (ACTIVE, json.dumps("row:" + rid)), 15)
        self.assertEqual(db.get_task(self.conn(), P, "n-rev")["owner"], "you")
        self.after_poll(since)
        self.assertEqual(self.active(), "row:" + rid)
        self.assertEqual(b.js("document.activeElement.tabIndex"), 0)  # the list's Tab stop
        self.assert_in_sight()
        self.shot("1024-light-after-undo")

    def test_2_send_from_the_words_box_at_390_dark(self):
        b = self.load(390, "dark")
        rid = "%s--n-blk" % P
        self.tab_to_strip()
        self.arrow_to(rid)
        digit(b, 1)  # a choice that takes words: focus in its box
        b.wait("document.activeElement.classList.contains('ask-other')")
        b.cdp.call("Input.insertText", text="Violet")
        since = self.cursor()
        enter(b)
        undo = "receipt:task:n-blk:needs-undo"
        b.wait("(%s) === %s" % (ACTIVE, json.dumps(undo)), 8)
        self.after_poll(since)
        self.assertEqual(self.active(), undo)
        self.assertFalse(b.js("document.documentElement.scrollWidth > innerWidth"))
        self.assert_in_sight()
        self.shot("390-dark-after-send")
        since = self.cursor()
        key(b, " ", vk=32, text=" ", code="Space")  # Undo by Space
        b.wait("(%s) === %s" % (ACTIVE, json.dumps("row:" + rid)), 15)
        self.after_poll(since)
        self.assertEqual(self.active(), "row:" + rid)
        self.assert_in_sight()
        self.shot("390-dark-after-undo")

    def test_3_an_answer_with_no_receipt_goes_to_the_list_1440_dark(self):
        b = self.load(1440, "dark")
        sid = "squad:web"
        self.tab_to_strip()
        self.arrow_to(sid)
        digit(b, 1)
        b.wait("document.activeElement.classList.contains('needs-send')")
        since = self.cursor()
        with mock.patch("pmtool.squad_reach.kick", return_value="none"):
            enter(b)
            b.wait("!document.querySelector('.needs-row[data-id=\"squad:web\"]')", 8)
        b.wait("(%s).indexOf('row:') === 0" % ACTIVE, 8)
        self.after_poll(since)
        self.assertTrue(self.active().startswith("row:"), self.active())
        self.assertEqual(b.js("document.activeElement.tabIndex"), 0)
        self.assert_in_sight()
        self.shot("1440-dark-after-squad-send")


if __name__ == "__main__":
    unittest.main()
