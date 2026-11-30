"""qa-bug-squad-card-unread-stays-after-reading: a lead's reply you read in
the open thread must not stay "1 new" on the squad's card.

The cause was a race in the page: a reply's squad_message event fetches
the card counts (GET /api/squad-messages/<p>) and refreshes the open
thread at the same time; when the thread came back first, it marked the
reply read (POST .../read), and the counts' answer, computed before that
mark, then overwrote the card with "1 new". A read mark logs no event, so
nothing fetched them again. squad-thread-data.js now remembers the read
marks this page wrote and corrects an older answer with them, takes the
read POST's own thread as the counts, and asks for the counts again once
the mark is saved (onRead).

The rule for when a reply counts as read (unchanged, now kept by the
card): the thread is open, the tab is visible and the thread is scrolled
to its end. Hidden tab: read when the tab is shown again. Scrolled up:
read when you scroll to the end. Closed: new until you open it. Another
tab's card catches up when it is shown or focused. The PM's mark is its
own: the user reading never clears needs_pm's squads.

Static checks always run; the Chrome checks need PM_BROWSER_TESTS=1."""
import json
import time
import unittest
from unittest import mock

from pmtool import db, squad_messages as sm, squad_reach
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_server import ServerTestCase
from tests.test_squad_msg_board import PROJECT, ctrl_enter, key, seed, typed

read = board_files.read
CARD = '.squad-card[data-squad="web"] .sq-card-btn'

# The card counts' answer held back in the page (a slow GET), so the open
# thread's refresh and read mark win the race every time.
DELAY_BRIEF = """(function (ms) {
  window.__briefDelay = ms;
  if (!window.__briefFetch) {
    window.__briefFetch = window.fetch;
    window.fetch = function (u) {
      var p = window.__briefFetch.apply(this, arguments), d = window.__briefDelay;
      if (d && String(u).indexOf('/api/squad-messages/') >= 0) {
        return p.then(function (r) { return new Promise(function (res) { setTimeout(function () { res(r); }, d); }); });
      }
      return p;
    };
  }
  return 1;
})(%d)"""

# document.hidden as a test sets it, with the visibilitychange the browser sends.
HIDE = """(function (h) {
  Object.defineProperty(document, 'hidden', { configurable: true, get: function () { return h; } });
  Object.defineProperty(document, 'visibilityState', { configurable: true,
    get: function () { return h ? 'hidden' : 'visible'; } });
  document.dispatchEvent(new Event('visibilitychange'));
  return 1;
})(%s)"""


class TestStatic(unittest.TestCase):
    def test_read_marks_are_kept_in_the_data_module(self):
        js = read("squad-thread-data.js")
        for want in ("export function onRead(", "var marks = {}", "r.last_id <= m"):
            self.assertIn(want, js)
        self.assertIn("onRead(", read("squad-thread-entry.js"))
        self.assertIn('"visibilitychange"', read("squad-thread.js"))

    def test_read_post_goes_through_api(self):
        # A read mark is a write: api() sends the page token with it.
        self.assertIn('api("POST", base(project, name) + "/read"', read("squad-thread-data.js"))

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("new", entry("qa-bug-squad-card-unread-stays-after-reading"))


class TestReadMarksApart(ServerTestCase):
    """The user's and the PM's read marks are separate: reading on the
    board (POST .../read, with the page token) never clears the PM's."""

    def setUp(self):
        super().setUp()
        conn = db.connect()
        self.addCleanup(conn.close)
        from pmtool import squads
        squads.add_squad(conn, "alpha", "web", goal="w")
        sm.say(conn, "alpha", "web", "Done with the nav.", by=sm.LEAD)
        self.conn = conn

    def test_user_reading_keeps_the_pm_unread(self):
        from pmtool import needs_pm
        r = self.post("/api/squads/alpha/web/read", {})
        self.assertEqual(r["thread"]["unread"]["you"], 0)
        self.assertEqual(r["thread"]["unread"]["pm"], 1)
        s = self.get("/api/squad-messages/alpha")["squads"][0]
        self.assertEqual((s["unread"]["you"], s["unread"]["pm"]), (0, 1))
        self.assertEqual([x["squad"] for x in squad_reach.for_pm(self.conn, "alpha")], ["web"])
        n = needs_pm.check(self.conn, "alpha")
        self.assertEqual([x["squad"] for x in n.get("squads", [])], ["web"])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestCardAfterReadingInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=12, prepare=seed)

    def conn(self):
        c = db.connect(self.b.db_path)
        self.addCleanup(c.close)
        return c

    def view(self):
        return sm.view(self.conn(), PROJECT, "web")

    def card(self):
        return self.b.js("(function (b) { return b.innerText.replace(/\\s+/g, ' ').trim() + ' | ' +"
                         " b.getAttribute('aria-label'); })(document.querySelector(%s))" % json.dumps(CARD))

    def load(self, w=1440, h=900, touch=False):
        b = self.b
        b.size(w, h, touch)
        b.open("/squads?project=" + PROJECT)
        b.wait("!!document.querySelector(%s)" % json.dumps(CARD), 8)
        b.js(DELAY_BRIEF % 0)
        return b

    def open_thread(self):
        b = self.b
        b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(CARD))
        b.click(*b.center(CARD))
        b.wait("document.getElementById('sq-thread').open && !!document.querySelector('#sq-msgs .sq-msg[data-id]')", 8)
        self.until(lambda: self.view()["unread"]["you"] == 0, "the thread read on opening")

    def until(self, fn, what, timeout=8):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if fn():
                return
            time.sleep(0.1)
        self.fail("timed out waiting for " + what)

    def write_and_reply(self, tag):
        b = self.b
        b.js("document.getElementById('sq-say').focus(), 1")
        typed(b, "Please (%s)." % tag)
        with mock.patch.object(squad_reach, "kick", return_value="none"):
            ctrl_enter(b)
            b.wait("document.getElementById('sq-say').value === ''", 8)
        c = self.conn()
        sm.mark_read(c, PROJECT, "web", sm.LEAD)
        sm.say(c, PROJECT, "web", "Reply (%s)." % tag, by=sm.LEAD)

    def close(self):
        key(self.b, "Escape", vk=27)
        self.b.wait("!document.getElementById('sq-thread').open")

    def assert_card_stays(self, new, what, settle=1.6):
        """The card says `new` ("1 new") or no count at all, also after a
        held-back answer of the counts has landed."""
        time.sleep(settle)
        for _ in range(4):
            txt = self.card()
            if new:
                self.assertIn(new, txt, what)
            else:
                self.assertNotIn("new", txt, what)
            time.sleep(0.25)

    def reply_while_open(self, tag, delay, shot=None):
        b = self.b
        self.open_thread()
        b.js(DELAY_BRIEF % delay)
        self.write_and_reply(tag)
        b.wait("document.getElementById('sq-thread').innerText.indexOf('Reply (%s).') >= 0" % tag, 15)
        v = self.view()
        self.until(lambda: self.view()["reads"]["you"] == v["last_id"], "your read mark on the reply")
        self.close()
        try:
            self.assert_card_stays(None, "card after reading %s" % tag)
        finally:
            b.js(DELAY_BRIEF % 0)
            if shot:
                b.shot(shot)

    def test_1_reply_read_in_the_open_thread_wide(self):
        self.load(1440, 900)
        for n, delay in enumerate((700, 0, 1500, 0)):
            with self.subTest(n=n, delay=delay):
                self.reply_while_open("wide %d" % n, delay, "card-after-read-1440" if n == 0 else None)

    def test_2_reply_read_in_the_open_thread_phone(self):
        self.load(390, 844, touch=True)
        for n, delay in enumerate((700, 0)):
            with self.subTest(n=n, delay=delay):
                self.reply_while_open("phone %d" % n, delay, "card-after-read-390" if n == 0 else None)

    def test_3_reply_while_the_tab_is_hidden(self):
        b = self.load(1440, 900)
        self.open_thread()
        b.js(DELAY_BRIEF % 700)
        b.js(HIDE % "true")
        c = self.conn()
        sm.say(c, PROJECT, "web", "Reply while hidden.", by=sm.LEAD)
        # Hidden: the poll is paused and nothing is marked read.
        time.sleep(2.5)
        self.assertEqual(self.view()["unread"]["you"], 1)
        b.js(HIDE % "false")
        b.wait("document.getElementById('sq-thread').innerText.indexOf('Reply while hidden.') >= 0", 15)
        self.until(lambda: self.view()["unread"]["you"] == 0, "read once the tab is shown")
        self.close()
        self.assert_card_stays(None, "card after the tab came back")

    def test_4_reply_while_scrolled_up(self):
        b = self.load(1440, 500)
        c = self.conn()
        for i in range(12):
            sm.say(c, PROJECT, "web", "Older note %d. " % i + "Words to fill the line. " * 6, by=sm.PM)
        self.open_thread()
        b.js("document.getElementById('sq-scroll').scrollTop = 0, 1")
        time.sleep(0.3)
        b.js(DELAY_BRIEF % 700)
        sm.say(c, PROJECT, "web", "Reply while scrolled up.", by=sm.LEAD)
        b.wait("document.getElementById('sq-thread').innerText.indexOf('Reply while scrolled up.') >= 0", 15)
        time.sleep(1.0)
        self.assertEqual(self.view()["unread"]["you"], 1)
        # Scrolling to the end reads it.
        b.js("(function (s) { s.scrollTop = s.scrollHeight; s.dispatchEvent(new Event('scroll')); return 1; })"
             "(document.getElementById('sq-scroll'))")
        self.until(lambda: self.view()["unread"]["you"] == 0, "read at the end")
        self.close()
        self.assert_card_stays(None, "card after scrolling to the end")

    def test_5_reply_while_the_thread_is_closed(self):
        b = self.load(1440, 900)
        self.open_thread()
        self.close()
        self.assert_card_stays(None, "card before the reply", settle=0.5)
        sm.say(self.conn(), PROJECT, "web", "Reply while closed.", by=sm.LEAD)
        b.wait("document.querySelector(%s).innerText.indexOf('1 new') >= 0" % json.dumps(CARD), 15)
        self.assert_card_stays("1 new", "card with the thread closed", settle=0.5)
        self.assertEqual(self.view()["unread"]["you"], 1)
        self.open_thread()
        self.close()
        self.assert_card_stays(None, "card once opened and read")

    def test_6_another_tab_read_it(self):
        # Another tab of the board read the reply (its POST .../read, as
        # you): this tab's card catches up when it is shown or focused.
        b = self.load(1440, 900)
        c = self.conn()
        sm.say(c, PROJECT, "web", "Reply read elsewhere.", by=sm.LEAD)
        b.wait("document.querySelector(%s).innerText.indexOf('new') >= 0" % json.dumps(CARD), 15)
        b.js(HIDE % "true")
        sm.mark_read(c, PROJECT, "web", sm.YOU)
        b.js(HIDE % "false")
        b.wait("document.querySelector(%s).innerText.indexOf('new') < 0" % json.dumps(CARD), 8)
        sm.say(c, PROJECT, "web", "One more.", by=sm.LEAD)
        b.wait("document.querySelector(%s).innerText.indexOf('1 new') >= 0" % json.dumps(CARD), 15)
        sm.mark_read(c, PROJECT, "web", sm.YOU)
        b.js("window.dispatchEvent(new Event('focus')), 1")
        b.wait("document.querySelector(%s).innerText.indexOf('new') < 0" % json.dumps(CARD), 8)

    def test_7_the_pm_keeps_its_own_unread(self):
        from pmtool import needs_pm
        self.load(1440, 900)
        self.open_thread()
        self.write_and_reply("pm")
        self.b.wait("document.getElementById('sq-thread').innerText.indexOf('Reply (pm).') >= 0", 15)
        self.until(lambda: self.view()["unread"]["you"] == 0, "your read mark")
        self.close()
        v = self.view()
        self.assertGreater(v["unread"]["pm"], 0)
        self.assertLess(v["reads"]["pm"], v["last_id"])
        self.assertIn("web", [x["squad"] for x in needs_pm.check(self.conn(), PROJECT).get("squads", [])])


if __name__ == "__main__":
    unittest.main()
