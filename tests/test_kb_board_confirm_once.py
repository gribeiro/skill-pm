"""The board's Confirm and Refute record one observation once
(board-kb-confirm-twice-adds-duplicate).

The knowledge base page's outcome route sends a correction with what you
saw through `pm kb confirm`'s check (kb.confirm): the same observation sent
again (a double click, a retried request) adds nothing and answers 200 with
``already_recorded`` true; the page says so under the attempt and announces
it. The form sends one request while one is in flight. The Chrome checks
need PM_BROWSER_TESTS=1 (and Chrome); PM_SHOTS_DIR=<dir> keeps their
screenshots."""

import unittest

from pmtool import kb, text_mask
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_kb_board import KBBoardCase, kb_db, open_kb, plugin_file, scheme, seed_kb

WORKER = {"writer": text_mask.AGENT, "author": "worker", "host": "claude-code"}
ROUTE = "/merge-lock/attempts/1/outcome"


class TestKBBoardConfirmOnceRoute(KBBoardCase):
    def setUp(self):
        super().setUp()
        kb.add_attempt(self.conn, "alpha", "merge-lock", "Retry", outcome="worked", observed="20/20",
                       writer=text_mask.AGENT, prov=WORKER)

    def outcomes(self):
        return [(o["status"], o["basis"], o["observed"])
                for o in kb.get_entry(self.conn, "alpha", "merge-lock")["attempts"][0]["outcomes"]]

    def kb_events(self):
        rows = self.conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'kb_outcome'").fetchone()
        return rows[0]

    def test_the_same_confirmation_twice_stores_one(self):
        body = {"status": "worked", "observed": "Ran it twice on the board: 40/40.", "correct": True}
        a = self.post(ROUTE, body)
        self.assertFalse(a["already_recorded"])
        once, events = self.outcomes(), self.kb_events()
        self.assertEqual(once, [("worked", "claimed", "20/20"),
                                ("worked", "observed", "Ran it twice on the board: 40/40.")])
        again = self.post(ROUTE, body)                 # a retried request: 200, nothing added
        self.assertTrue(again["already_recorded"])
        self.assertEqual(len(again["outcomes"]), 2)
        self.assertEqual((self.outcomes(), self.kb_events()), (once, events))

    def test_the_same_refutation_twice_stores_one(self):
        body = {"status": "failed", "observed": "The lock came back on Monday.", "correct": True}
        self.assertFalse(self.post(ROUTE, body)["already_recorded"])
        once = self.outcomes()
        self.assertEqual(once[-1], ("failed", "observed", "The lock came back on Monday."))
        self.assertTrue(self.post(ROUTE, body)["already_recorded"])
        self.assertEqual(self.outcomes(), once)

    def test_a_different_observation_is_still_stored(self):
        self.post(ROUTE, {"status": "worked", "observed": "40/40", "correct": True})
        for body in ({"status": "worked", "observed": "60/60", "correct": True},   # other words
                     {"status": "failed", "observed": "60/60", "correct": True}):  # other status
            with self.subTest(body=body):
                n = len(self.outcomes())
                self.assertFalse(self.post(ROUTE, body)["already_recorded"])
                self.assertEqual(len(self.outcomes()), n + 1)

    def test_other_writes_are_as_before(self):
        # A first outcome is once only, and a correction without words is
        # still a plain correction; a bad status is refused before anything.
        kb.add_attempt(self.conn, "alpha", "merge-lock", "Lock file", writer=text_mask.AGENT, prov=WORKER)
        path = "/merge-lock/attempts/2/outcome"
        self.assertFalse(self.post(path, {"status": "failed", "observed": "14 of 20"})["already_recorded"])
        r, body = self.request("POST", "/api/x/kb/alpha" + path, body={"status": "failed", "observed": "14 of 20"})
        self.assertEqual(r.status, 400)
        self.assertIn(b"already has an outcome", body)
        a = self.post(path, {"status": "worked", "correct": True})
        self.assertEqual([o["status"] for o in a["outcomes"]], ["failed", "worked"])
        r, body = self.request("POST", "/api/x/kb/alpha" + ROUTE, body={"status": "fine", "observed": "x",
                                                                       "correct": True})
        self.assertEqual(r.status, 400)
        self.assertEqual(len(self.outcomes()), 1)


class TestKBBoardConfirmOnceSource(unittest.TestCase):
    def test_the_form_sends_one_request_at_a_time(self):
        src = plugin_file("kb-forms.js")
        self.assertIn("if (busy) return;", src)
        self.assertIn("already_recorded", plugin_file("kb-entry.js"))


def mouse(b, selector, clicks):
    """Real mouse presses on `selector`'s centre: clicks=2 is a double
    click (two presses, the second with clickCount 2)."""
    x, y = b.center(selector)
    b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
    for n in range(1, clicks + 1):
        for t in ("mousePressed", "mouseReleased"):
            b.cdp.call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=n)


# Counts the page's outcome POSTs; with window.__kbLose set, the first one
# reaches the server but its answer is lost (a dropped connection).
COUNT_POSTS = """
window.__kbPosts = 0;
if (!window.__kbFetch) window.__kbFetch = window.fetch;
window.fetch = function (url, opts) {
  var p = window.__kbFetch.apply(this, arguments);
  if (opts && opts.method === 'POST' && /\\/outcome$/.test(String(url))) {
    window.__kbPosts++;
    if (window.__kbLose) { window.__kbLose = 0; return p.then(function () { throw new TypeError('Failed to fetch'); }); }
  }
  return p;
};
1"""

ALREADY = "Already recorded: attempt %d already has this observation from you, so nothing was added."


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestKBBoardConfirmOnceInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10, prepare=lambda c: seed_kb(c, long_attempts=6))

    def setUp(self):
        self.b.size(1440, 900)
        scheme(self.b, "light")

    def outcomes(self, slug, seq):
        conn = kb_db(self.b)
        try:
            return [(o["status"], o["observed"]) for o in
                    [a for a in kb.get_entry(conn, "demo", slug)["attempts"] if a["seq"] == seq][0]["outcomes"]]
        finally:
            conn.close()

    def open_attempt(self, slug, seq):
        b = self.b
        open_kb(b, "entry=" + slug)
        b.wait("!!document.getElementById('kb-attempt-%d')" % seq)
        b.js("document.getElementById('kb-attempt-%d').scrollIntoView({block: 'center'})" % seq)
        b.js(COUNT_POSTS)

    def test_double_click_confirm_stores_one_outcome(self):
        b = self.b
        self.open_attempt("merge-lock-timeout", 2)
        self.assertEqual(b.js("document.getElementById('kb-attempt-2').dataset.awaiting"), "true")
        before = self.outcomes("merge-lock-timeout", 2)
        # A double click on Confirm opens one form.
        mouse(b, '[data-k="outcome:2"]', 2)
        b.wait("document.getElementById('kb-dialog').open")
        self.assertEqual(b.js("document.getElementById('kb-dialog-h').textContent"), "Confirm attempt 2")
        b.js("document.querySelector('#kb-dialog textarea').value = 'Merged three branches at once: no lock.'")
        # A double click on the form's Confirm sends one request.
        mouse(b, "#kb-dialog button.primary", 2)
        b.wait("!document.getElementById('kb-dialog').open && "
               "document.getElementById('kb-attempt-2').dataset.awaiting !== 'true'", 10)
        self.assertEqual(b.js("window.__kbPosts"), 1)
        after = self.outcomes("merge-lock-timeout", 2)
        self.assertEqual(after, before + [("mixed", "Merged three branches at once: no lock.")])
        self.assertIsNone(b.js("document.querySelector('.kb-already')"))

    def test_a_retry_says_already_recorded(self):
        b = self.b
        self.open_attempt("flaky-browser-test", 3)
        self.assertEqual(b.js("document.getElementById('kb-attempt-3').dataset.awaiting"), "true")
        before = self.outcomes("flaky-browser-test", 3)
        mouse(b, '[data-k="refute:3"]', 1)
        b.wait("document.getElementById('kb-dialog').open")
        b.js("document.querySelector('#kb-dialog input[value=failed]').click();"
             "document.querySelector('#kb-dialog textarea').value = 'Failed twice on the phone layout.'")
        # The first answer is lost: the page says it couldn't save, though
        # the server stored it. The second try: click Refute again.
        b.js("window.__kbLose = 1")
        mouse(b, "#kb-dialog button.primary", 1)
        b.wait("!document.querySelector('#kb-dialog .kb-form-error').hidden", 10)
        self.assertEqual(len(self.outcomes("flaky-browser-test", 3)), len(before) + 1)
        mouse(b, "#kb-dialog button.primary", 1)
        b.wait("!document.getElementById('kb-dialog').open && !!document.querySelector('#kb-attempt-3 .kb-already')", 10)
        self.assertEqual(b.js("window.__kbPosts"), 2)
        self.assertEqual(self.outcomes("flaky-browser-test", 3),
                         before + [("failed", "Failed twice on the phone layout.")])
        self.assertEqual(b.js("document.querySelector('#kb-attempt-3 .kb-already').textContent"), ALREADY % 3)
        b.wait("document.getElementById('announcer').textContent === %r" % (ALREADY % 3))
        self.assertEqual(b.js("document.activeElement.dataset.k"), "outcome:3")
        # It survives a poll's redraw, and the page fits every width.
        for w, h in ((1440, 900), (390, 844)):
            for sch in ("light", "dark"):
                b.size(w, h)
                scheme(b, sch)
                b.js("document.querySelector('#kb-attempt-3 .kb-already').scrollIntoView({block: 'center'})")
                self.assertLessEqual(b.js("document.documentElement.scrollWidth - innerWidth"), 0)
                b.shot("kb-already-%d-%s" % (w, sch))
        self.assertTrue(b.js("!!document.querySelector('#kb-attempt-3 .kb-already')"))


if __name__ == "__main__":
    unittest.main()
